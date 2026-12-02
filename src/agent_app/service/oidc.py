"""Серверный OIDC Code Flow: одноразовый state, nonce, PKCE и SQL-сессия браузера."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import time
from urllib.parse import urlencode, urlsplit

import httpx2
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from agent_app.service.accounts import AccountStore, digest
from agent_app.service.browser_auth import set_browser_cookie

LOGGER = logging.getLogger(__name__)


def safe_return_path(value: str) -> str:
    """Принимает только локальные маршруты, без netloc, обратного слеша и управляющих символов."""
    parsed = urlsplit(value)
    if (
        not value.startswith("/")
        or value.startswith("//")
        or parsed.scheme
        or parsed.netloc
        or "\\" in value
        or any(ord(char) < 32 for char in value)
    ):
        raise HTTPException(422, "Недопустимый адрес возврата.")
    if parsed.query or parsed.fragment or "%" in value:
        raise HTTPException(422, "Адрес возврата должен содержать только маршрут.")
    return value


class OIDCService:
    """Провайдер подтверждает identity; приложение сохраняет и проверяет собственные роли."""

    def __init__(self, accounts: AccountStore):
        """Подключает общий SQL store для обмена state между несколькими API workers."""
        self.accounts = accounts
        self.config = accounts.config.oidc

    def initialize(self) -> None:
        """Создаёт только короткоживущие серверные транзакции авторизации."""
        with self.accounts.database.connection(self.accounts.path) as conn:
            if self.accounts.database.is_postgresql:
                conn.execute("SELECT pg_advisory_xact_lock(?)", (6384203,))
            conn.execute(
                "CREATE TABLE IF NOT EXISTS web_oidc_transactions (state TEXT PRIMARY KEY, browser_hash TEXT NOT NULL, nonce TEXT NOT NULL, verifier TEXT NOT NULL, return_path TEXT NOT NULL, expires_at REAL NOT NULL, rate_key TEXT NOT NULL)"
            )
            conn.execute(
                "DELETE FROM web_oidc_transactions WHERE expires_at <= ?",
                (time.time(),),
            )

    def _server_endpoint(self, endpoint: str) -> str:
        """Discovery не может направить secret на произвольный другой origin."""
        parsed, issuer = urlsplit(endpoint), urlsplit(self.config.issuer)
        allowed = {
            (issuer.scheme, issuer.netloc),
            *(
                (urlsplit(origin).scheme, urlsplit(origin).netloc)
                for origin in self.config.endpoint_origins
            ),
        }
        if (
            (parsed.scheme, parsed.netloc) not in allowed
            or parsed.username
            or parsed.password
        ):
            raise ValueError("OIDC endpoint не принадлежит настроенному issuer.")
        if parsed.scheme != "https" and not self.config.allow_http_development:
            raise ValueError("OIDC требует HTTPS.")
        if self.config.server_url and (parsed.scheme, parsed.netloc) == (
            issuer.scheme,
            issuer.netloc,
        ):
            public_root = self.config.issuer.rstrip("/")
            if not endpoint.startswith(public_root + "/"):
                raise ValueError("OIDC endpoint вне корня issuer.")
            return self.config.server_url.rstrip("/") + endpoint[len(public_root) :]
        return endpoint

    def _json(self, response: httpx2.Response) -> dict:
        """Ограничивает сетевой ответ и не публикует ошибки или токены провайдера."""
        response.raise_for_status()
        if len(response.content) > 1_000_000:
            raise ValueError("Слишком большой OIDC ответ.")
        value = response.json()
        if not isinstance(value, dict):
            raise ValueError("Некорректный OIDC ответ.")
        return value

    def _client(self) -> httpx2.Client:
        """TLS-проверка включена; redirects не обходят allowlist провайдера."""
        return httpx2.Client(
            timeout=self.config.timeout_seconds,
            trust_env=self.config.trust_env,
            follow_redirects=False,
        )

    def discovery(self, client: httpx2.Client) -> dict:
        """Сверяет буквальный issuer перед использованием authorization/token/JWKS endpoints."""
        document = self._json(
            client.get(
                self._server_endpoint(
                    self.config.issuer.rstrip("/") + "/.well-known/openid-configuration"
                )
            )
        )
        if document.get("issuer") != self.config.issuer:
            raise ValueError("OIDC discovery issuer не совпадает с конфигурацией.")
        for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            self._server_endpoint(document[field])
        return document

    def start(self, return_path: str, rate_key: str = "") -> tuple[str, str]:
        """Сохраняет verifier/nonce на сервере; браузер получает только binding-cookie и URL провайдера."""
        return_path = safe_return_path(return_path)
        if self.config.token_auth_method != "none" and not os.getenv(
            self.config.client_secret_env
        ):
            raise HTTPException(503, "OIDC client secret не настроен.")
        with self._client() as client:
            document = self.discovery(client)
        state, browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
        # S256 — стандарт PKCE; verifier никогда не помещается в redirect URL.
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        with self.accounts.database.connection(self.accounts.path) as conn:
            conn.execute("UPDATE web_auth_lock SET id = id WHERE id = 1")
            conn.execute(
                "DELETE FROM web_oidc_transactions WHERE expires_at <= ?",
                (time.time(),),
            )
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM web_oidc_transactions"
            ).fetchone()["n"]
            if count >= 1000:
                raise HTTPException(429, "Слишком много незавершённых входов.")
            conn.execute(
                "INSERT INTO web_oidc_transactions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    digest(state),
                    digest(browser),
                    nonce,
                    verifier,
                    return_path,
                    time.time() + self.config.transaction_ttl_seconds,
                    rate_key,
                ),
            )
        parameters = {
            "client_id": self.config.client_id,
            "redirect_uri": self.config.callback_url,
            "response_type": "code",
            "scope": " ".join(self.config.scopes),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        separator = "&" if "?" in document["authorization_endpoint"] else "?"
        return document["authorization_endpoint"] + separator + urlencode(
            parameters
        ), browser

    def complete(self, state: str, browser: str, code: str) -> tuple[str, str]:
        """Одноразово потребляет binding до обмена code и валидирует подписанный ID token."""
        if len(state) > 128 or len(browser) > 128:
            raise ValueError("Некорректный размер OIDC binding.")
        with self.accounts.database.connection(self.accounts.path) as conn:
            row = conn.execute(
                "DELETE FROM web_oidc_transactions WHERE state = ? AND browser_hash = ? AND expires_at > ? RETURNING *",
                (digest(state), digest(browser), time.time()),
            ).fetchone()
        if row is None:
            raise ValueError("OIDC state отсутствует, истёк или уже использован.")
        with self._client() as client:
            document = self.discovery(client)
            data = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.config.callback_url,
                "client_id": self.config.client_id,
                "code_verifier": row["verifier"],
            }
            secret = os.getenv(self.config.client_secret_env, "")
            auth = None
            if self.config.token_auth_method == "client_secret_post":
                data["client_secret"] = secret
            elif self.config.token_auth_method == "client_secret_basic":
                auth = httpx2.BasicAuth(self.config.client_id, secret)
            token = self._json(
                client.post(
                    self._server_endpoint(document["token_endpoint"]),
                    data=data,
                    auth=auth,
                )
            )
            id_token = token.get("id_token")
            if not isinstance(id_token, str):
                raise ValueError("OIDC не вернул ID token.")
            header = jwt.get_unverified_header(id_token)
            algorithm = header.get("alg")
            if algorithm not in self.config.algorithms:
                raise ValueError("Недопустимый алгоритм ID token.")
            jwks = self._json(client.get(self._server_endpoint(document["jwks_uri"])))
            keys = [
                key
                for key in jwks.get("keys", [])
                if isinstance(key, dict)
                and key.get("kid") == header.get("kid")
                and key.get("use", "sig") == "sig"
                and key.get("alg", algorithm) == algorithm
            ]
            if len(keys) != 1:
                raise ValueError("Не найден однозначный signing key.")
            key = jwt.PyJWK.from_dict(keys[0], algorithm=algorithm).key
            claims = jwt.decode(
                id_token,
                key,
                algorithms=self.config.algorithms,
                audience=self.config.client_id,
                issuer=self.config.issuer,
                leeway=30,
                options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
            )
        if not isinstance(claims["nonce"], str) or not secrets.compare_digest(
            claims["nonce"], row["nonce"]
        ):
            raise ValueError("OIDC nonce не совпадает.")
        if (
            isinstance(claims["aud"], list)
            and len(claims["aud"]) > 1
            and claims.get("azp") != self.config.client_id
        ) or claims.get("azp", self.config.client_id) != self.config.client_id:
            raise ValueError("OIDC authorized party не совпадает.")
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject or len(subject) > 512:
            raise ValueError("Некорректный OIDC subject.")
        claim_roles = claims
        for field in self.config.roles_claim.split("."):
            claim_roles = (
                claim_roles.get(field, {}) if isinstance(claim_roles, dict) else {}
            )
        roles = (
            {
                role
                for external in claim_roles
                if isinstance(external, str)
                for role in self.config.role_mapping.get(external, [])
            }
            if isinstance(claim_roles, list)
            else set()
        )
        label = (
            claims.get("name")
            or claims.get("preferred_username")
            or "Пользователь OIDC"
        )
        name = label[:200] if isinstance(label, str) else "Пользователь OIDC"
        session_token, _ = self.accounts.oidc_login(
            self.config.issuer,
            subject,
            name,
            sorted(roles) or self.config.default_roles,
        )
        if row["rate_key"]:
            self.accounts.release_login(row["rate_key"])
        return session_token, row["return_path"]


def install_oidc(app: FastAPI, config, accounts: AccountStore, enabled) -> None:
    """Регистрирует server callbacks; access/refresh/ID tokens никогда не возвращаются SPA."""
    service = OIDCService(accounts)
    cookie_name = config.web.cookie_name + "_oidc"

    def oidc_enabled() -> None:
        """Отключённый провайдер не запускает discovery или внешние запросы."""
        enabled()
        if not config.web.oidc.enabled:
            raise HTTPException(503, "OIDC вход отключён.")

    def finish(response: RedirectResponse) -> RedirectResponse:
        """Удаляет одноразовую binding-cookie и запрещает кеширование authorization response."""
        response.delete_cookie(
            cookie_name,
            path="/v1/auth/oidc",
            secure=config.web.cookie_secure,
            httponly=True,
            samesite="lax",
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get(
        "/v1/auth/oidc/start", tags=["Приложение"], dependencies=[Depends(oidc_enabled)]
    )
    def start(request: Request, next: str = "/conversations") -> RedirectResponse:
        """Начинает Code Flow; frontend не знает client secret и не хранит JWT."""
        service.initialize()
        rate_key = "oidc:" + (request.client.host if request.client else "unknown")
        accounts.limit_login(rate_key)
        try:
            location, browser = service.start(next, rate_key)
        except HTTPException:
            raise
        except (httpx2.HTTPError, ValueError, KeyError):
            LOGGER.warning("OIDC discovery недоступен или некорректен")
            return finish(
                RedirectResponse(
                    config.web.oidc.frontend_url.rstrip("/")
                    + "/login?auth_error=unavailable",
                    status_code=303,
                )
            )
        response = RedirectResponse(location, status_code=303)
        response.set_cookie(
            cookie_name,
            browser,
            path="/v1/auth/oidc",
            max_age=config.web.oidc.transaction_ttl_seconds,
            httponly=True,
            secure=config.web.cookie_secure,
            samesite="lax",
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get(
        "/v1/auth/oidc/callback",
        tags=["Приложение"],
        dependencies=[Depends(oidc_enabled)],
    )
    def callback(
        request: Request, state: str = "", code: str = "", error: str = ""
    ) -> RedirectResponse:
        """При успехе заменяет старую browser session; ошибка не раскрывает ответ IdP."""
        service.initialize()
        try:
            if error or not code or len(code) > 8192 or not state:
                raise ValueError("OIDC вход отклонён.")
            token, path = service.complete(
                state, request.cookies.get(cookie_name, ""), code
            )
        except (httpx2.HTTPError, jwt.PyJWTError, ValueError, KeyError, HTTPException):
            LOGGER.warning("OIDC вход отклонён: state/ID token/provider")
            return finish(
                RedirectResponse(
                    config.web.oidc.frontend_url.rstrip("/")
                    + "/login?auth_error=failed",
                    status_code=303,
                )
            )
        previous = request.cookies.get(config.web.cookie_name)
        if previous:
            accounts.logout(previous)
        response = RedirectResponse(
            config.web.oidc.frontend_url.rstrip("/") + path, status_code=303
        )
        set_browser_cookie(response, accounts, token)
        return finish(response)
