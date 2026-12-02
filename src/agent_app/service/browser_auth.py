"""Cookie-аутентификация интегрируется с существующим RBAC и API-контрактом."""

from __future__ import annotations

import secrets

from fastapi import Depends, FastAPI, HTTPException, Request, Response, Query

from agent_app.service.accounts import (
    AccountStore,
    BrowserSession,
    LoginRequest,
    UserAccount,
    UserCreate,
    UserUpdate,
    SessionInfo,
    PasswordChange,
)
from agent_app.service.auth import Permission, Principal


def set_browser_cookie(response: Response, accounts: AccountStore, token: str) -> None:
    """Выдаёт одинаковую защищённую cookie после локального входа и OIDC callback."""
    response.set_cookie(
        accounts.config.cookie_name,
        token,
        httponly=True,
        secure=accounts.config.cookie_secure,
        samesite="lax",
        max_age=accounts.config.session_ttl_seconds,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"


def clear_browser_cookie(response: Response, accounts: AccountStore) -> None:
    """Удаляет cookie с тем же scope, с которым она была выдана."""
    response.delete_cookie(
        accounts.config.cookie_name,
        path="/",
        secure=accounts.config.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"


def cookie_principal(request: Request, accounts: AccountStore) -> Principal:
    """Изменяющие запросы требуют привязанный к сессии CSRF-токен."""
    token = request.cookies.get(accounts.config.cookie_name, "")
    session = accounts.session(token)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        supplied = request.headers.get("X-CSRF-Token", "")
        if not secrets.compare_digest(supplied.encode(), session.csrf_token.encode()):
            raise HTTPException(403, "Некорректный CSRF-токен.")
    return accounts.principal(session)


def install_browser_auth(
    app: FastAPI, config, accounts: AccountStore, authenticate, require_permission
) -> None:
    """Регистрирует вход, отзыв сессии и административное управление аккаунтами."""

    def enabled() -> None:
        """Явно отключённый web-профиль не открывает альтернативный способ входа."""
        if not config.web.enabled:
            raise HTTPException(503, "Браузерный вход отключён.")

    @app.post(
        "/v1/auth/login",
        response_model=BrowserSession,
        tags=["Приложение"],
        dependencies=[Depends(enabled)],
    )
    def login(
        payload: LoginRequest, request: Request, response: Response
    ) -> BrowserSession:
        """Проверяет origin до выдачи host-only HttpOnly cookie с фиксированным сроком."""
        if not config.web.local_login_enabled:
            raise HTTPException(403, "Вход по локальному паролю отключён.")
        origin = request.headers.get("Origin")
        allowed = {str(request.base_url).rstrip("/"), *config.service.cors_origins}
        if config.service.public_base_url:
            allowed.add(config.service.public_base_url.rstrip("/"))
        if (origin and origin not in allowed) or request.headers.get(
            "Sec-Fetch-Site"
        ) == "cross-site":
            raise HTTPException(403, "Источник запроса не разрешён.")
        token, session = accounts.login(
            payload, client_id=request.client.host if request.client else "unknown"
        )
        previous = request.cookies.get(config.web.cookie_name)
        if previous:
            accounts.logout(previous)
        set_browser_cookie(response, accounts, token)
        return session

    @app.get(
        "/v1/auth/session",
        response_model=BrowserSession,
        tags=["Приложение"],
        dependencies=[Depends(enabled)],
    )
    def session(request: Request, response: Response) -> BrowserSession:
        """Восстанавливает identity и CSRF после перезагрузки страницы без продления TTL."""
        response.headers["Cache-Control"] = "no-store"
        return accounts.session(request.cookies.get(config.web.cookie_name, ""))

    @app.post(
        "/v1/auth/logout",
        status_code=204,
        tags=["Приложение"],
        dependencies=[Depends(enabled), Depends(authenticate)],
    )
    def logout(request: Request, response: Response) -> None:
        """Отзывает cookie в БД и очищает её в браузере."""
        accounts.logout(request.cookies.get(config.web.cookie_name, ""))
        clear_browser_cookie(response, accounts)

    @app.get(
        "/v1/auth/sessions",
        response_model=list[SessionInfo],
        tags=["Приложение"],
        dependencies=[Depends(enabled), Depends(authenticate)],
    )
    def own_sessions(request: Request) -> list[SessionInfo]:
        """Пользователь получает только собственные устройства независимо от административных прав."""
        return accounts.sessions(
            request.state.principal.subject,
            request.cookies.get(config.web.cookie_name, ""),
        )

    @app.delete(
        "/v1/auth/sessions/{session_id}",
        status_code=204,
        tags=["Приложение"],
        dependencies=[Depends(enabled), Depends(authenticate)],
    )
    def revoke_session(session_id: str, request: Request, response: Response) -> None:
        """Owner scope предотвращает отзыв чужой сессии по известному ID."""
        token = request.cookies.get(config.web.cookie_name, "")
        current = any(
            item.id == session_id and item.current
            for item in accounts.sessions(request.state.principal.subject, token)
        )
        accounts.revoke(session_id, request.state.principal.subject)
        if current:
            clear_browser_cookie(response, accounts)

    @app.post(
        "/v1/auth/logout-all",
        status_code=204,
        tags=["Приложение"],
        dependencies=[Depends(enabled), Depends(authenticate)],
    )
    def logout_all(request: Request, response: Response) -> None:
        """Отзывает все устройства этой identity и немедленно удаляет текущую cookie."""
        accounts.revoke_all(request.state.principal.subject)
        clear_browser_cookie(response, accounts)

    @app.post(
        "/v1/auth/password",
        status_code=204,
        tags=["Приложение"],
        dependencies=[Depends(enabled), Depends(authenticate)],
    )
    def change_password(
        payload: PasswordChange, request: Request, response: Response
    ) -> None:
        """После смены локального пароля требуется повторный вход на всех устройствах."""
        accounts.change_password(request.state.principal.subject, payload)
        clear_browser_cookie(response, accounts)

    @app.get(
        "/v1/admin/users",
        response_model=list[UserAccount],
        tags=["Безопасность"],
        dependencies=[
            Depends(enabled),
            Depends(require_permission(Permission.ADMIN_WRITE)),
        ],
    )
    def users(
        after: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> list[UserAccount]:
        """Возвращает следующую страницу пользователей без хешей паролей."""
        return accounts.list(after=after, limit=limit)

    @app.post(
        "/v1/admin/users",
        response_model=UserAccount,
        status_code=201,
        tags=["Безопасность"],
        dependencies=[
            Depends(enabled),
            Depends(require_permission(Permission.ADMIN_WRITE)),
        ],
    )
    def create_user(payload: UserCreate) -> UserAccount:
        """Саморегистрация отсутствует: аккаунт создаёт проверенный администратор."""
        return accounts.create(payload)

    @app.patch(
        "/v1/admin/users/{username}",
        response_model=UserAccount,
        tags=["Безопасность"],
        dependencies=[
            Depends(enabled),
            Depends(require_permission(Permission.ADMIN_WRITE)),
        ],
    )
    def update_user(
        username: str, payload: UserUpdate, request: Request
    ) -> UserAccount:
        """Блокировка и сброс пароля немедленно отзывают активные сессии."""
        if username == request.state.principal.subject and (
            payload.active is False
            or (payload.roles is not None and "admin" not in payload.roles)
        ):
            raise HTTPException(
                409, "Нельзя отозвать собственный административный доступ."
            )
        return accounts.update(username, payload)

    from agent_app.service.oidc import install_oidc

    install_oidc(app, config, accounts, enabled)
