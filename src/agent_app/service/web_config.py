"""Параметры браузерных сессий и управляемых длительных операций."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal
from urllib.parse import urlsplit


class OIDCConfig(BaseModel):
    """Параметры доверенного провайдера; credentials остаются в окружении backend."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    label: str = Field(default="Корпоративный вход", min_length=1, max_length=100)
    issuer: str = ""
    client_id: str = ""
    client_secret_env: str = Field(
        default="SUPPORT_OIDC_CLIENT_SECRET", pattern=r"^[A-Z_][A-Z0-9_]*$"
    )
    token_auth_method: Literal["client_secret_post", "client_secret_basic", "none"] = (
        "client_secret_post"
    )
    callback_url: str = ""
    frontend_url: str = ""
    # В Docker discovery сохраняет публичный issuer, но запросы идут по внутреннему адресу.
    server_url: str | None = None
    endpoint_origins: list[str] = Field(default_factory=list, max_length=10)
    scopes: list[str] = Field(default_factory=lambda: ["openid", "profile", "email"])
    algorithms: list[Literal["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"]] = (
        Field(default_factory=lambda: ["RS256"])
    )
    default_roles: list[Literal["viewer", "engineer", "operator", "admin"]] = Field(
        default_factory=lambda: ["viewer"], min_length=1
    )
    roles_claim: str = "realm_access.roles"
    role_mapping: dict[
        str, list[Literal["viewer", "engineer", "operator", "admin"]]
    ] = Field(default_factory=dict)
    transaction_ttl_seconds: int = Field(default=300, ge=60, le=900)
    timeout_seconds: float = Field(default=10, ge=1, le=60)
    allow_http_development: bool = False
    trust_env: bool = False

    @model_validator(mode="after")
    def validate_provider(self):
        """Включённый провайдер имеет фиксированные HTTPS-адреса и асимметричную проверку ID token."""
        if not self.enabled:
            return self
        if not self.client_id.strip() or "openid" not in self.scopes:
            raise ValueError("Для OIDC задайте client_id и scope openid.")
        for name in ("issuer", "callback_url", "frontend_url", "server_url"):
            value = getattr(self, name)
            if name == "server_url" and value is None:
                continue
            parsed = urlsplit(value or "")
            schemes = {"https", "http"} if self.allow_http_development else {"https"}
            if (
                parsed.scheme not in schemes
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(f"Недопустимый OIDC адрес {name}.")
        if not self.algorithms:
            raise ValueError("Укажите разрешённый алгоритм ID token.")
        for origin in self.endpoint_origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in schemes
                or not parsed.netloc
                or parsed.username
                or parsed.password
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "endpoint_origins должны содержать только доверенные origin."
                )
        return self


class WebConfig(BaseModel):
    """Отделяет браузерный вход и worker от конфигурации конкретного LLM."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    sqlite_path: Path = Path("data/agent/web.sqlite")
    cookie_name: str = Field(default="rag_session", pattern=r"^[A-Za-z0-9_]+$")
    cookie_secure: bool = True
    session_ttl_seconds: int = Field(default=28800, ge=300, le=2592000)
    session_idle_seconds: int = Field(default=1800, ge=60, le=86400)
    max_sessions_per_user: int = Field(default=10, ge=1, le=100)
    local_login_enabled: bool = True
    oidc: OIDCConfig = Field(default_factory=OIDCConfig)
    login_attempts: int = Field(default=8, ge=1, le=100)
    login_window_seconds: int = Field(default=900, ge=60, le=86400)
    operations_catalog: Path = Path("config/web_operations.yaml")
    data_dir: Path = Path("data/web")
    upload_max_bytes: int = Field(default=20971520, ge=1024, le=104857600)
    operation_timeout_seconds: int = Field(default=3600, ge=10, le=86400)
    max_pending_operations: int = Field(default=100, ge=1, le=10000)
    worker_lease_seconds: int = Field(default=60, ge=15, le=300)

    @model_validator(mode="after")
    def validate_browser_auth(self):
        """Не допускает web-вход без метода и production OIDC с незашифрованной cookie."""
        if self.enabled and not self.local_login_enabled and not self.oidc.enabled:
            raise ValueError("Для web включите локальный вход или OIDC.")
        if (
            self.oidc.enabled
            and not self.oidc.allow_http_development
            and not self.cookie_secure
        ):
            raise ValueError("Для production OIDC требуется cookie_secure=true.")
        return self
