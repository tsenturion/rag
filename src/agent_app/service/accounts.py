"""Учётные записи Argon2id и отзываемые браузерные сессии в общей БД."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from typing import Literal
from uuid import uuid4
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from agent_app.database import DatabaseRuntime
from agent_app.service.auth import Principal
from agent_app.service.web_config import WebConfig

ROLES = {"viewer", "engineer", "operator", "admin"}
HASHER = PasswordHasher()
LOGGER = logging.getLogger(__name__)


class UserAccount(BaseModel):
    """Публичная часть учётной записи без пароля и токенов сессии."""

    username: str
    display_name: str
    roles: list[str]
    active: bool
    auth_source: Literal["local", "oidc"] = "local"


class LoginRequest(BaseModel):
    """Ограничивает размер credentials до дорогостоящей проверки Argon2."""

    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128, pattern=r"^[\w.@+-]+$")
    password: SecretStr = Field(min_length=1, max_length=1024)


class UserCreate(LoginRequest):
    """Создание пользователя доступно администратору, роли задаются явно."""

    display_name: str = Field(min_length=1, max_length=200)
    roles: list[str] = Field(default_factory=lambda: ["engineer"], min_length=1)


class UserUpdate(BaseModel):
    """Изменение ролей или пароля отзывает все ранее выданные сессии."""

    model_config = ConfigDict(extra="forbid")
    roles: list[str] | None = None
    active: bool | None = None
    password: SecretStr | None = Field(default=None, min_length=12, max_length=1024)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)


class PasswordChange(BaseModel):
    """Смена собственного пароля требует знания текущего, а не только украденной cookie."""

    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=1024)
    new_password: SecretStr = Field(min_length=12, max_length=1024)


class SessionInfo(BaseModel):
    """Непрозрачный ID позволяет отозвать сессию, но не использовать её как credential."""

    id: str
    created_at: float
    last_seen_at: float
    expires_at: float
    current: bool
    auth_method: Literal["local", "oidc"]


class BrowserSession(BaseModel):
    """CSRF-токен связывается с HttpOnly-сессией, доступной только серверу."""

    user: UserAccount
    csrf_token: str
    expires_at: float


def digest(value: str) -> str:
    """Индексирует случайный токен, не сохраняя credential в открытом виде."""
    return hashlib.sha256(value.encode()).hexdigest()


class AccountStore:
    """Одинаковые транзакции для локального SQLite и нескольких PG workers."""

    def __init__(self, database: DatabaseRuntime, config: WebConfig):
        """Сохраняет общую БД; schema создаётся только при фактическом запуске."""
        self.database, self.config = database, config
        self.path: Path = config.sqlite_path
        self._dummy_hash: str | None = None

    def initialize(self) -> None:
        """Создаёт индексы сессий и общие счётчики неуспешных попыток входа."""
        self._dummy_hash = HASHER.hash(secrets.token_urlsafe(32))
        with self.database.connection(self.path) as conn:
            if self.database.is_postgresql:
                # IF NOT EXISTS не сериализует DDL двух впервые запущенных workers.
                conn.execute("SELECT pg_advisory_xact_lock(?)", (6384201,))
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_users (username TEXT PRIMARY KEY, display_name TEXT NOT NULL, password_hash TEXT NOT NULL, roles TEXT NOT NULL, active INTEGER NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES web_users(username) ON DELETE CASCADE, csrf TEXT NOT NULL, expires_at REAL NOT NULL)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS web_sessions_expiry ON web_sessions(expires_at)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_auth_lock (id INTEGER PRIMARY KEY)"
            )
            conn.execute(
                "INSERT INTO web_auth_lock VALUES (1) ON CONFLICT(id) DO NOTHING"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_oidc_identities (issuer TEXT NOT NULL, subject TEXT NOT NULL, username TEXT NOT NULL UNIQUE REFERENCES web_users(username), PRIMARY KEY(issuer, subject))"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_session_details (token_hash TEXT PRIMARY KEY REFERENCES web_sessions(token_hash) ON DELETE CASCADE, id TEXT NOT NULL UNIQUE, created_at REAL NOT NULL, last_seen_at REAL NOT NULL, auth_method TEXT NOT NULL)"
            )
            # Метаданные добавляются без пересоздания действующих аккаунтов/сессий.
            old = conn.execute(
                "SELECT s.token_hash, s.expires_at FROM web_sessions s LEFT JOIN web_session_details d ON d.token_hash = s.token_hash WHERE d.id IS NULL"
            ).fetchall()
            for row in old:
                conn.execute(
                    "INSERT INTO web_session_details VALUES (?, ?, ?, ?, 'local')",
                    (
                        row["token_hash"],
                        str(uuid4()),
                        row["expires_at"] - self.config.session_ttl_seconds,
                        time.time(),
                    ),
                )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_login_limits (key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, expires_at REAL NOT NULL)"
            )
            conn.execute(
                "DELETE FROM web_sessions WHERE expires_at <= ?", (time.time(),)
            )
            conn.execute(
                "DELETE FROM web_login_limits WHERE expires_at <= ?", (time.time(),)
            )

    def create(self, data: UserCreate) -> UserAccount:
        """Сохраняет только Argon2id-хеш; существующие имена не перезаписывает."""
        self._roles(data.roles)
        password = data.password.get_secret_value()
        if len(password) < 12:
            raise HTTPException(422, "Пароль должен содержать не менее 12 символов.")
        hashed = HASHER.hash(password)
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                "INSERT INTO web_users VALUES (?, ?, ?, ?, 1) ON CONFLICT(username) DO NOTHING RETURNING username",
                (data.username, data.display_name, hashed, json.dumps(data.roles)),
            ).fetchone()
            if row is None:
                raise HTTPException(409, "Имя пользователя уже занято.")
        LOGGER.info("Создан web-аккаунт", extra={"user_id": data.username})
        return UserAccount(
            username=data.username,
            display_name=data.display_name,
            roles=data.roles,
            active=True,
        )

    def list(self, *, after: str = "", limit: int = 50) -> list[UserAccount]:
        """Листает пользователей по уникальному стабильному имени."""
        with self.database.connection(self.path) as conn:
            rows = conn.execute(
                "SELECT u.*, i.issuer FROM web_users u LEFT JOIN web_oidc_identities i ON i.username = u.username WHERE u.username > ? ORDER BY u.username LIMIT ?",
                (after, limit),
            ).fetchall()
        return [self._user(row) for row in rows]

    def update(self, username: str, data: UserUpdate) -> UserAccount:
        """Обновляет аккаунт и отзывает сессии в одной транзакции."""
        if data.roles is not None:
            self._roles(data.roles)
        hashed = (
            HASHER.hash(data.password.get_secret_value()) if data.password else None
        )
        with self.database.connection(self.path) as conn:
            conn.execute("UPDATE web_auth_lock SET id = id WHERE id = 1")
            before = conn.execute(
                "SELECT u.*, i.issuer FROM web_users u LEFT JOIN web_oidc_identities i ON i.username = u.username WHERE u.username = ?",
                (username,),
            ).fetchone()
            if before is None:
                raise HTTPException(404, "Пользователь не найден.")
            if data.password is not None and before["issuer"]:
                raise HTTPException(
                    409, "Паролем этой учётной записи управляет identity provider."
                )
            if (
                before["active"]
                and "admin" in json.loads(before["roles"])
                and (
                    data.active is False
                    or (data.roles is not None and "admin" not in data.roles)
                )
            ):
                admins = conn.execute(
                    "SELECT roles FROM web_users WHERE active = 1"
                ).fetchall()
                if sum("admin" in json.loads(row["roles"]) for row in admins) <= 1:
                    raise HTTPException(
                        409, "Нельзя отключить последнего активного администратора."
                    )
            row = conn.execute(
                "UPDATE web_users SET roles = COALESCE(?, roles), active = COALESCE(?, active), password_hash = COALESCE(?, password_hash), display_name = COALESCE(?, display_name) WHERE username = ? RETURNING *",
                (
                    json.dumps(data.roles) if data.roles is not None else None,
                    int(data.active) if data.active is not None else None,
                    hashed,
                    data.display_name,
                    username,
                ),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Пользователь не найден.")
            conn.execute("DELETE FROM web_sessions WHERE username = ?", (username,))
        LOGGER.info("Изменён web-аккаунт; сессии отозваны", extra={"user_id": username})
        return self._user({**dict(row), "issuer": before["issuer"]})

    def login(
        self, data: LoginRequest, *, client_id: str
    ) -> tuple[str, BrowserSession]:
        """Ограничивает подбор одновременно по имени и IP через общую БД."""
        now = time.time()
        for key in ("user:" + data.username, "ip:" + client_id):
            self.limit_login(key)
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                "SELECT * FROM web_users WHERE username = ?", (data.username,)
            ).fetchone()
        # Для неизвестного пользователя также выполняется дорогая проверка.
        stored = (
            row["password_hash"] if row and row["password_hash"] else self._dummy_hash
        )
        if stored is None:
            raise RuntimeError("Хранилище аккаунтов не инициализировано.")
        try:
            HASHER.verify(stored, data.password.get_secret_value())
        except VerificationError:
            LOGGER.warning(
                "Отклонён вход в web-аккаунт", extra={"user_id": data.username}
            )
            raise HTTPException(401, "Неверные учётные данные.") from None
        if row is None or not row["active"]:
            raise HTTPException(401, "Неверные учётные данные.")
        token, csrf = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        expires = now + self.config.session_ttl_seconds
        with self.database.connection(self.path) as conn:
            conn.execute("UPDATE web_auth_lock SET id = id WHERE id = 1")
            # Условие active предотвращает выдачу сессии при блокировке аккаунта.
            inserted = conn.execute(
                "INSERT INTO web_sessions SELECT ?, username, ?, ? FROM web_users WHERE username = ? AND active = 1 AND password_hash = ? RETURNING token_hash",
                (digest(token), csrf, expires, data.username, stored),
            ).fetchone()
            if inserted is None:
                raise HTTPException(401, "Учётная запись изменилась, повторите вход.")
            self._session_details(conn, token, data.username, now, "local")
            conn.execute(
                "DELETE FROM web_login_limits WHERE key = ?",
                (digest("user:" + data.username),),
            )
            conn.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (now,))
        self.release_login("ip:" + client_id)
        LOGGER.info("Выполнен браузерный вход", extra={"user_id": data.username})
        return token, BrowserSession(
            user=self._user(row), csrf_token=csrf, expires_at=expires
        )

    def limit_login(self, key: str) -> None:
        """Общий SQL-счётчик ограничивает password и OIDC-вход независимо от числа API workers."""
        now = time.time()
        with self.database.connection(self.path) as conn:
            conn.execute("DELETE FROM web_login_limits WHERE expires_at <= ?", (now,))
            row = conn.execute(
                "INSERT INTO web_login_limits VALUES (?, 1, ?) ON CONFLICT(key) DO UPDATE SET attempts = web_login_limits.attempts + 1 RETURNING attempts",
                (digest(key), now + self.config.login_window_seconds),
            ).fetchone()
        if row["attempts"] > self.config.login_attempts:
            raise HTTPException(
                429,
                "Превышен лимит попыток входа.",
                headers={"Retry-After": str(self.config.login_window_seconds)},
            )

    def release_login(self, key: str) -> None:
        """Успешный вход снимает свою попытку, не стирая параллельные ошибки с того же NAT."""
        with self.database.connection(self.path) as conn:
            conn.execute(
                "UPDATE web_login_limits SET attempts = CASE WHEN attempts > 0 THEN attempts - 1 ELSE 0 END WHERE key = ?",
                (digest(key),),
            )

    def session(self, token: str) -> BrowserSession:
        """Каждый запрос проверяет срок, отзыв и текущие роли аккаунта."""
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                "SELECT u.*, s.csrf, s.expires_at, i.issuer FROM web_sessions s JOIN web_users u ON u.username = s.username JOIN web_session_details d ON d.token_hash = s.token_hash LEFT JOIN web_oidc_identities i ON i.username = u.username WHERE s.token_hash = ? AND s.expires_at > ? AND d.last_seen_at > ? AND u.active = 1",
                (
                    digest(token),
                    time.time(),
                    time.time() - self.config.session_idle_seconds,
                ),
            ).fetchone()
            if row is not None:
                conn.execute(
                    "UPDATE web_session_details SET last_seen_at = ? WHERE token_hash = ?",
                    (time.time(), digest(token)),
                )
        if row is None:
            raise HTTPException(401, "Сессия завершена. Выполните вход.")
        return BrowserSession(
            user=self._user(row), csrf_token=row["csrf"], expires_at=row["expires_at"]
        )

    def _session_details(
        self, conn, token: str, username: str, now: float, method: str
    ) -> None:
        """Ограничивает число устройств, сохраняя абсолютный срок независимо от активности."""
        conn.execute(
            "INSERT INTO web_session_details VALUES (?, ?, ?, ?, ?)",
            (digest(token), str(uuid4()), now, now, method),
        )
        old = conn.execute(
            "SELECT s.token_hash FROM web_sessions s JOIN web_session_details d ON d.token_hash = s.token_hash WHERE s.username = ? ORDER BY d.created_at DESC, d.id DESC LIMIT -1 OFFSET ?",
            (username, self.config.max_sessions_per_user),
        ).fetchall()
        for row in old:
            conn.execute(
                "DELETE FROM web_sessions WHERE token_hash = ?", (row["token_hash"],)
            )

    def sessions(self, username: str, current_token: str) -> list[SessionInfo]:
        """Показывает только активные собственные сессии, не раскрывая токены или IP."""
        with self.database.connection(self.path) as conn:
            rows = conn.execute(
                "SELECT d.*, s.expires_at FROM web_sessions s JOIN web_session_details d ON d.token_hash = s.token_hash WHERE s.username = ? AND s.expires_at > ? AND d.last_seen_at > ? ORDER BY d.created_at DESC",
                (username, time.time(), time.time() - self.config.session_idle_seconds),
            ).fetchall()
        current = digest(current_token)
        return [
            SessionInfo(
                id=row["id"],
                created_at=row["created_at"],
                last_seen_at=row["last_seen_at"],
                expires_at=row["expires_at"],
                current=secrets.compare_digest(current, row["token_hash"]),
                auth_method=row["auth_method"],
            )
            for row in rows
        ]

    def revoke(self, session_id: str, username: str) -> None:
        """Удаляет сессию только владельца, независимо от административной роли клиента."""
        with self.database.connection(self.path) as conn:
            result = conn.execute(
                "DELETE FROM web_sessions WHERE username = ? AND token_hash IN (SELECT token_hash FROM web_session_details WHERE id = ?) RETURNING token_hash",
                (username, session_id),
            ).fetchone()
        if result is None:
            raise HTTPException(404, "Сессия не найдена.")
        LOGGER.info("Сессия отозвана", extra={"user_id": username})

    def revoke_all(self, username: str) -> None:
        """Выход со всех устройств отзывает только сессии указанной identity."""
        with self.database.connection(self.path) as conn:
            conn.execute("DELETE FROM web_sessions WHERE username = ?", (username,))
        LOGGER.info("Отозваны все браузерные сессии", extra={"user_id": username})

    def change_password(self, username: str, data: PasswordChange) -> None:
        """Проверяет старый пароль и атомарно меняет credential с отзывом всех сессий."""
        self.limit_login("change-password:" + username)
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                "SELECT * FROM web_users WHERE username = ?", (username,)
            ).fetchone()
        if row is None or not row["password_hash"]:
            raise HTTPException(409, "Пароль изменяется у identity provider.")
        try:
            HASHER.verify(
                row["password_hash"], data.current_password.get_secret_value()
            )
        except VerificationError:
            raise HTTPException(400, "Текущий пароль неверен.") from None
        hashed = HASHER.hash(data.new_password.get_secret_value())
        with self.database.connection(self.path) as conn:
            conn.execute("UPDATE web_auth_lock SET id = id WHERE id = 1")
            changed = conn.execute(
                "UPDATE web_users SET password_hash = ? WHERE username = ? AND password_hash = ? AND active = 1",
                (hashed, username, row["password_hash"]),
            ).rowcount
            if changed != 1:
                raise HTTPException(409, "Учётная запись изменилась. Повторите вход.")
            conn.execute("DELETE FROM web_sessions WHERE username = ?", (username,))
        LOGGER.info("Пароль изменён; сессии отозваны", extra={"user_id": username})

    def oidc_login(
        self, issuer: str, subject: str, display_name: str, roles: list[str]
    ) -> tuple[str, BrowserSession]:
        """Связывает issuer/sub с отдельной identity; email не связывает чужую локальную учётку."""
        self._roles(roles)
        now = time.time()
        token, csrf = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        with self.database.connection(self.path) as conn:
            conn.execute("UPDATE web_auth_lock SET id = id WHERE id = 1")
            identity = conn.execute(
                "SELECT username FROM web_oidc_identities WHERE issuer = ? AND subject = ?",
                (issuer, subject),
            ).fetchone()
            if identity is None:
                username = "oidc-" + uuid4().hex
                conn.execute(
                    "INSERT INTO web_users VALUES (?, ?, '', ?, 1)",
                    (username, display_name, json.dumps(roles)),
                )
                conn.execute(
                    "INSERT INTO web_oidc_identities VALUES (?, ?, ?)",
                    (issuer, subject, username),
                )
            else:
                username = identity["username"]
            row = conn.execute(
                "SELECT * FROM web_users WHERE username = ?", (username,)
            ).fetchone()
            if not row["active"]:
                raise HTTPException(403, "Учётная запись отключена администратором.")
            expires = now + self.config.session_ttl_seconds
            conn.execute(
                "INSERT INTO web_sessions VALUES (?, ?, ?, ?)",
                (digest(token), username, csrf, expires),
            )
            self._session_details(conn, token, username, now, "oidc")
        LOGGER.info("Выполнен OIDC вход", extra={"user_id": username})
        return token, BrowserSession(
            user=self._user({**dict(row), "issuer": issuer}),
            csrf_token=csrf,
            expires_at=expires,
        )

    def logout(self, token: str) -> None:
        """Удаляет серверную сессию, поэтому копия старой cookie больше не работает."""
        with self.database.connection(self.path) as conn:
            conn.execute(
                "DELETE FROM web_sessions WHERE token_hash = ?", (digest(token),)
            )

    @staticmethod
    def principal(session: BrowserSession) -> Principal:
        """Передаёт проверенную identity существующему RBAC без клиентских claims."""
        return Principal(
            subject=session.user.username,
            roles=session.user.roles,
            auth_method="cookie",
        )

    @staticmethod
    def _user(row) -> UserAccount:
        """Исключает password_hash даже при SELECT всех столбцов хранилища."""
        return UserAccount(
            username=row["username"],
            display_name=row["display_name"],
            roles=json.loads(row["roles"]),
            active=bool(row["active"]),
            auth_source="oidc" if "issuer" in row.keys() and row["issuer"] else "local",
        )

    @staticmethod
    def _roles(roles: list[str]) -> None:
        """Сервисная роль не может назначаться браузерному пользователю."""
        if not roles or not set(roles) <= ROLES:
            raise HTTPException(422, "Недопустимый набор ролей.")
