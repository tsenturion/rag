"""HTTP-приложение и его обработчики для HTTP-сервиса поддержки."""

from __future__ import annotations

import json
import logging
import math
import os
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    Security,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import (
    APIKeyCookie,
    APIKeyHeader,
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from agent_app.config import AgentAppConfig, load_agent_config
from agent_app.database import DatabaseRuntime
from agent_app.guardrails import GuardrailPipeline
from agent_app.guardrails.models import HumanReviewRecord, SecurityAuditEvent
from agent_app.multi_agent.protocols.a2a import install_a2a_routes
from agent_app.multi_agent.protocols.mcp import build_mcp_server
from agent_app.multi_agent.sanitization import (
    public_run_reference,
    sanitize_comparison_report,
    sanitize_run_result,
)
from agent_app.orchestration.errors import JobNotFoundError, QueueCapacityError
from agent_app.orchestration.models import (
    JobEvent,
    JobRecord,
    JobSubmission,
    QueueStatus,
)
from agent_app.orchestration.service import OrchestrationService
from agent_app.service.runtime import SupportApplicationRuntime
from agent_app.service.auth import AuthManager, Permission, Principal
from agent_app.service.accounts import AccountStore
from agent_app.service.browser_auth import cookie_principal, install_browser_auth
from agent_app.service.chat_store import ChatStore
from agent_app.service.chat_routes import install_chat_routes
from agent_app.service.operation_store import OperationStore
from agent_app.service.operations import OperationService, public_data
from agent_app.service.resource_routes import install_resource_routes
from agent_app.service.rate_limit import TokenBucketRateLimiter
from agent_app.service.schemas import (
    ApiError,
    ApiValidationDetail,
    AppAuthenticationConfig,
    AppConfigResponse,
    AppFeatureFlags,
    AppLimitsConfig,
    ChatRequest,
    ChatResponse,
    CurrentPrincipalResponse,
    DeleteSessionResponse,
    HealthResponse,
    HumanReviewDecisionRequest,
    HumanReviewResponse,
    MultiAgentChatResponse,
    MultiAgentCompareRequest,
    MultiAgentCompareResponse,
    OrchestrationJobRequest,
    SecurityAuditResponse,
    SessionListResponse,
    SessionResponse,
)
from agent_app.observability import (
    configure_service_logging,
    current_trace_id,
    instrument_fastapi,
)
from agent_app.support.security import redact_local_paths, redact_secrets

LOGGER = logging.getLogger(__name__)

OPENAPI_TAGS = [
    {
        "name": "Приложение",
        "description": "Bootstrap-конфигурация web-клиента и текущая identity.",
    },
    {
        "name": "Диалог",
        "description": "Запросы к агенту, RAG, tools и памяти.",
    },
    {
        "name": "Мультиагентная система",
        "description": "Supervisor-граф, сравнение режимов и артефакты запусков.",
    },
    {
        "name": "Оркестрация",
        "description": (
            "Постановка заданий, паттерны выполнения, очередь, события и отмена."
        ),
    },
    {
        "name": "Сессии",
        "description": "Просмотр и очистка контекста инженерного расследования.",
    },
    {
        "name": "Состояние",
        "description": "Liveness, readiness и метрики наблюдаемости.",
    },
    {
        "name": "Безопасность",
        "description": "Human review, RBAC и append-only журнал решений безопасности.",
    },
]

API_KEY_HEADER = APIKeyHeader(
    name="X-API-Key",
    scheme_name="SupportApiKey",
    description=(
        "Сервисный API key из переменной SUPPORT_SERVICE_API_KEY. "
        "В локальном конфиге проверка может быть отключена."
    ),
    auto_error=False,
)
BEARER_SCHEME = HTTPBearer(
    scheme_name="SupportBearer",
    description="Bearer JWT с полями sub, roles, iat, exp, iss и aud.",
    auto_error=False,
)

REQUEST_ID_HEADER: dict[str, Any] = {
    "description": "Корреляционный идентификатор запроса.",
    "schema": {"type": "string", "format": "uuid"},
}


def _error_responses(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """Формирует стандартные HTTP-ответы с описаниями ошибок для заданных кодов, обеспечивая единообразие обработки ошибок в API."""
    descriptions = {
        400: "Запрос отклонён guardrail-проверкой.",
        401: "Учётные данные отсутствуют, недействительны или срок сессии истёк.",
        403: "Роль не имеет требуемого разрешения.",
        404: "Задание или ресурс не найден.",
        409: "Операция конфликтует с текущим состоянием задания.",
        413: "Размер запроса или сообщения превышает установленный предел.",
        429: "Очередь заполнена: сработал backpressure.",
        422: "Запрос не соответствует OpenAPI-схеме.",
        500: "Непредвиденная ошибка выполнения агента.",
        503: "Сервис, LLM или RAG временно не готов к обработке запроса.",
    }
    responses: dict[int | str, dict[str, Any]] = {}
    for code in status_codes:
        responses[code] = {
            "model": ApiError,
            "description": descriptions[code],
            "headers": {"X-Request-ID": REQUEST_ID_HEADER},
        }
    return responses


def create_app(
    config_path: str | Path | None = None,
    *,
    runtime: SupportApplicationRuntime | None = None,
) -> FastAPI:
    """Создаёт и настраивает экземпляр FastAPI с конфигурацией и жизненным циклом, обеспечивая готовность сервиса поддержки к обработке запросов."""
    if runtime is not None:
        config = runtime.config
    else:
        resolved_config_path = config_path or os.getenv("SUPPORT_AGENT_CONFIG")
        if not resolved_config_path:
            raise ValueError(
                "Задайте config_path или переменную окружения SUPPORT_AGENT_CONFIG."
            )
        config = load_agent_config(resolved_config_path)
    configure_service_logging(
        config.logging.level, json_format=config.logging.json_format
    )
    owns_runtime = runtime is None
    runtime_database = getattr(runtime, "database", None)
    owns_database = runtime_database is None
    database = runtime_database or DatabaseRuntime.from_config(config.persistence)
    accounts = AccountStore(database, config.web)
    operation_store = OperationStore(database, config.web)
    operation_service = OperationService(operation_store)
    chat_store = ChatStore(database, config.web)
    a2a_handler = None
    mcp_server = (
        build_mcp_server(max_log_chars=config.tools.max_log_chars)
        if config.multi_agent.enabled and config.multi_agent.protocols.mcp_enabled
        else None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Обеспечивает корректную инициализацию и завершение жизненного цикла приложения с управлением зависимостями и ресурсами."""
        if config.web.enabled:
            accounts.initialize()
            operation_store.initialize()
            chat_store.initialize()
        app.state.runtime = runtime or SupportApplicationRuntime(
            config,
            database=database,
        )
        async with AsyncExitStack() as stack:
            if mcp_server is not None:
                await stack.enter_async_context(mcp_server.session_manager.run())
            try:
                yield
            finally:
                rate_limiter.close()
                if a2a_handler is not None:
                    a2a_handler.close()
                if owns_runtime:
                    app.state.runtime.close()
                if owns_database:
                    database.close()

    app = FastAPI(
        title="ИИ-агент поддержки инженера",
        summary="LLM-агент с online RAG, tools и памятью",
        description=(
            "API итогового агента инженерной поддержки. Агент выбирает tools через "
            "LLM, извлекает подтверждённый контекст из Qdrant, возвращает citations "
            "и сохраняет user-scoped память. Защищённые операции принимают "
            "сервисный `X-API-Key`, ролевой `Bearer JWT` или браузерную HttpOnly "
            "cookie. Изменения через cookie требуют `X-CSRF-Token`."
        ),
        version="1.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        openapi_tags=OPENAPI_TAGS,
        swagger_ui_parameters={
            "persistAuthorization": True,
            "displayRequestDuration": True,
            "filter": True,
            "tryItOutEnabled": True,
        },
        lifespan=lifespan,
    )
    instrument_fastapi(app, config.observability)
    if mcp_server is not None:
        app.mount(
            config.multi_agent.protocols.mcp_path,
            mcp_server.streamable_http_app(),
            name="mcp-engineering-tools",
        )
    if config.service.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.service.cors_origins,
            allow_credentials=config.service.cors_allow_credentials
            or config.web.enabled,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-API-Key",
                "X-Request-ID",
                "X-CSRF-Token",
            ],
            expose_headers=["X-Request-ID", "Retry-After"],
            max_age=config.service.cors_max_age_seconds,
        )

    registry = CollectorRegistry()
    request_counter = Counter(
        "support_agent_requests_total",
        "Количество API-запросов агента",
        ["method", "path", "status"],
        registry=registry,
    )
    request_latency = Histogram(
        "support_agent_request_duration_seconds",
        "Длительность API-запросов агента",
        ["method", "path"],
        registry=registry,
    )
    retrieval_counter = Counter(
        "support_agent_retrieval_total",
        "Результаты online retrieval",
        ["status"],
        registry=registry,
    )
    multi_agent_counter = Counter(
        "support_agent_multi_runs_total",
        "Результаты мультиагентных запусков",
        ["status"],
        registry=registry,
    )
    orchestration_counter = Counter(
        "support_agent_orchestration_jobs_total",
        "Результаты постановки orchestration-заданий",
        ["pattern", "status", "deduplicated"],
        registry=registry,
    )
    guardrail_counter = Counter(
        "support_agent_guardrail_decisions_total",
        "Решения guardrails по этапам",
        ["stage", "action"],
        registry=registry,
    )
    review_counter = Counter(
        "support_agent_human_reviews_total",
        "Human-in-the-loop задачи по статусам",
        ["status"],
        registry=registry,
    )
    review_backlog = Gauge(
        "support_agent_human_reviews_pending",
        "Фактическое число незакрытых задач ручной проверки",
        registry=registry,
    )
    auth_manager = AuthManager(config.security)
    rate_limit_redis_url = (
        os.getenv(config.security.rate_limit_redis_url_env)
        if config.security.rate_limit_backend == "redis"
        else None
    )
    if (
        config.security.rate_limit_enabled
        and config.security.rate_limit_backend == "redis"
        and not rate_limit_redis_url
    ):
        raise ValueError(
            "Для security.rate_limit_backend=redis задайте переменную "
            f"{config.security.rate_limit_redis_url_env}"
        )
    rate_limiter = TokenBucketRateLimiter(
        requests_per_minute=config.security.rate_limit_requests_per_minute,
        burst=config.security.rate_limit_burst,
        redis_url=rate_limit_redis_url,
        key_prefix=config.security.rate_limit_key_prefix,
        bucket_ttl_seconds=config.security.rate_limit_bucket_ttl_seconds,
    )
    guardrail_pipeline = GuardrailPipeline(config.guardrails)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        """Гарантирует уникальный идентификатор запроса, контроль доступа по API-ключу и защиту от перегрузки по размеру тела запроса."""
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        protected_protocol_paths = (
            config.multi_agent.protocols.a2a_rpc_path,
            config.multi_agent.protocols.a2a_rest_path,
            config.multi_agent.protocols.mcp_path,
        )
        protocol_auth_enabled = (
            config.security.require_api_key
            or config.security.jwt_enabled
            or config.web.enabled
        )
        is_protected_protocol = any(
            request.url.path == path or request.url.path.startswith(path + "/")
            for path in protected_protocol_paths
            if path != "/"
        )
        if (
            request.method != "OPTIONS"
            and protocol_auth_enabled
            and is_protected_protocol
        ):
            authorization = request.headers.get("Authorization", "")
            bearer_token = (
                authorization[7:].strip()
                if authorization.casefold().startswith("bearer ")
                else None
            )
            try:
                principal = resolve_principal(
                    request, request.headers.get("X-API-Key"), bearer_token
                )
                auth_manager.authorize(principal, Permission.CHAT)
                if config.security.rate_limit_enabled:
                    retry_after = rate_limiter.consume(principal.subject)
                    if retry_after is not None:
                        raise HTTPException(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Превышен лимит запросов к агенту.",
                            headers={
                                "Retry-After": str(max(1, math.ceil(retry_after)))
                            },
                        )
                request.state.principal = principal
            except HTTPException as exc:
                return _error_response(
                    request,
                    exc.status_code,
                    (
                        "unauthorized"
                        if exc.status_code == status.HTTP_401_UNAUTHORIZED
                        else "forbidden"
                        if exc.status_code == status.HTTP_403_FORBIDDEN
                        else "rate_limited"
                        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS
                        else "security_not_configured"
                    ),
                    str(exc.detail),
                    headers=exc.headers,
                )
        content_length = request.headers.get("content-length")
        try:
            content_length_value = int(content_length) if content_length else 0
        except ValueError:
            content_length_value = 0
        is_upload = (
            request.url.path == "/v1/knowledge/sources" and request.method == "POST"
        )
        body_limit = (
            config.web.upload_max_bytes
            if is_upload
            else config.service.request_max_chars * 4
        )
        if content_length_value > body_limit:
            return _error_response(
                request,
                status.HTTP_413_CONTENT_TOO_LARGE,
                "request_too_large",
                "Размер HTTP-запроса превышает допустимый предел.",
            )
        if request.method in {"POST", "PUT", "PATCH"} and not is_upload:
            # Content-Length может отсутствовать при chunked transfer encoding.
            # Читаем тело один раз: Starlette кэширует bytes для FastAPI parser.
            body = await request.body()
            if len(body) > config.service.request_max_chars * 4:
                return _error_response(
                    request,
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "request_too_large",
                    "Размер HTTP-запроса превышает допустимый предел.",
                )
        started = perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        route_object = request.scope.get("route")
        route = getattr(route_object, "path", request.url.path)
        # StreamingResponse начинает исполнять generator уже после возврата из
        # middleware. Его метрики фиксирует сам generator после result/error.
        if route != "/v1/chat/stream":
            elapsed = perf_counter() - started
            request_counter.labels(
                request.method, route, str(response.status_code)
            ).inc()
            request_latency.labels(request.method, route).observe(elapsed)
            LOGGER.info(
                "HTTP request",
                extra={
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": route,
                    "status": response.status_code,
                    "duration_ms": round(elapsed * 1000, 3),
                },
            )
        if response.status_code in {
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        }:
            audit_store = getattr(request.app.state.runtime, "security_audit", None)
            if audit_store is not None:
                principal = getattr(request.state, "principal", None)
                audit_store.append(
                    SecurityAuditEvent(
                        event_type="authorization",
                        action="deny",
                        principal_id=principal.subject if principal else None,
                        role=(
                            principal.roles[0]
                            if principal is not None and principal.roles
                            else None
                        ),
                        request_id=request_id,
                        trace_id=current_trace_id(),
                        details={"path": route, "status": response.status_code},
                    )
                )
        return response

    browser_cookie = APIKeyCookie(
        name=config.web.cookie_name,
        scheme_name="BrowserSession",
        description=(
            "HttpOnly cookie выдаётся через /v1/auth/login. Изменяющие запросы "
            "дополнительно требуют X-CSRF-Token из /v1/auth/session."
        ),
        auto_error=False,
    )

    def authenticate(
        request: Request,
        supplied: str | None = Security(API_KEY_HEADER),
        credentials: HTTPAuthorizationCredentials | None = Security(BEARER_SCHEME),
        _cookie: str | None = Security(browser_cookie),
    ) -> Principal:
        """Объявляет способы входа в OpenAPI; проверка cookie и CSRF централизована в resolve_principal."""
        principal = resolve_principal(
            request, supplied, credentials.credentials if credentials else None
        )
        request.state.principal = principal
        return principal

    def resolve_principal(
        request: Request, api_key: str | None, bearer_token: str | None
    ) -> Principal:
        """Cookie не даёт обойти CSRF; явно переданные API credentials проверяются отдельно."""
        if config.web.enabled:
            if not (api_key or bearer_token):
                return cookie_principal(request, accounts)
            if api_key and not config.security.require_api_key:
                raise HTTPException(401, "API-key аутентификация отключена.")
        return auth_manager.authenticate(api_key=api_key, bearer_token=bearer_token)

    def require_permission(permission: Permission):
        """Проверяет, что вызывающий обладает требуемым разрешением, и прерывает выполнение при отсутствии прав."""

        def dependency(
            principal: Principal = Depends(authenticate),
        ) -> Principal:
            """Гарантирует, что вызывающий код получит аутентифицированного и авторизованного пользователя с требуемыми правами."""
            auth_manager.authorize(principal, permission)
            if permission is Permission.CHAT and config.security.rate_limit_enabled:
                retry_after = rate_limiter.consume(principal.subject)
                if retry_after is not None:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Превышен лимит запросов к агенту.",
                        headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
                    )
            return principal

        dependency.__name__ = f"require_{permission.value.replace(':', '_')}"
        return dependency

    def inspect_request(request: Request, payload: ChatRequest) -> str:
        """Проверяет, что входящее сообщение пользователя не нарушает guardrail-политику и блокирует опасные запросы."""
        principal: Principal = request.state.principal
        auth_manager.enforce_user_scope(principal, payload.user_id)
        decision = guardrail_pipeline.inspect_input(payload.message)
        guardrail_counter.labels("input", decision.action.value).inc()
        _audit_security(
            request,
            event_type="guardrail",
            action=decision.action.value,
            user_id=payload.user_id,
            session_id=payload.session_id,
            details={
                "stage": "input",
                "findings": [item.code for item in decision.findings],
            },
        )
        if decision.blocked:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Запрос заблокирован: обнаружена prompt injection.",
            )
        return decision.text

    def inspect_answer(
        request: Request,
        *,
        prompt: str,
        answer: str,
        user_id: str,
        session_id: str,
    ) -> tuple[str, str, str | None]:
        """Проверяет, что ответ ассистента соответствует guardrail-политике, инициирует ручную проверку при необходимости и фиксирует аудит."""
        decision = guardrail_pipeline.inspect_output(answer)
        guardrail_counter.labels("output", decision.action.value).inc()
        review_id = None
        if decision.action.value == "review":
            review_store = getattr(request.app.state.runtime, "review_store", None)
            if review_store is None:
                return decision.text, decision.action.value, None
            review = review_store.create(
                HumanReviewRecord(
                    user_id=user_id,
                    session_id=session_id,
                    request_id=request.state.request_id,
                    trace_id=current_trace_id(),
                    prompt=prompt,
                    answer=decision.text,
                    reason=", ".join(item.code for item in decision.findings),
                )
            )
            review_id = review.id
            review_counter.labels("pending").inc()
            public_answer = (
                "Ответ временно удержан и передан на ручную проверку. "
                f"Идентификатор review: {review_id}."
            )
        else:
            public_answer = decision.text
        _audit_security(
            request,
            event_type="guardrail",
            action=decision.action.value,
            user_id=user_id,
            session_id=session_id,
            details={
                "stage": "output",
                "findings": [item.code for item in decision.findings],
                "review_id": review_id,
            },
        )
        return public_answer, decision.action.value, review_id

    def _audit_security(
        request: Request,
        *,
        event_type: str,
        action: str,
        user_id: str | None = None,
        session_id: str | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        """Гарантирует запись события безопасности в аудит с привязкой к пользователю, роли и идентификаторам запроса."""
        principal: Principal | None = getattr(request.state, "principal", None)
        audit_store = getattr(request.app.state.runtime, "security_audit", None)
        if audit_store is None:
            return
        audit_store.append(
            SecurityAuditEvent(
                event_type=event_type,
                action=action,
                principal_id=principal.subject if principal else None,
                role=principal.roles[0] if principal and principal.roles else None,
                user_id=user_id,
                session_id=session_id,
                request_id=getattr(request.state, "request_id", None),
                trace_id=current_trace_id(),
                details=details or {},
            )
        )

    def require_orchestration(request: Request) -> OrchestrationService:
        """Обеспечивает доступ к сервису оркестрации с гарантией его инициализации, иначе возвращает ошибку 503, предотвращая вызовы при недоступности."""
        service = request.app.state.runtime.orchestration_service
        if service is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Оркестрация отключена или не инициализирована.",
            )
        return service

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        """Преобразует HTTP-исключения в стандартизированный ответ с кодом и сообщением, обеспечивая единообразную обработку ошибок клиента."""
        return _error_response(
            request,
            exc.status_code,
            "http_error",
            str(exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ):
        """Возвращает frontend безопасные ошибки полей в едином API-формате."""
        details = [
            ApiValidationDetail(
                field=".".join(str(item) for item in error.get("loc", [])),
                message=str(error.get("msg") or "Некорректное значение"),
                type=str(error.get("type") or "validation_error"),
            )
            for error in exc.errors()
        ]
        return _error_response(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "Запрос не соответствует API-схеме.",
            details=details,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        """Логирует необработанные ошибки и возвращает безопасный ответ с кодом 500, скрывая чувствительные данные из сообщения об ошибке."""
        LOGGER.exception("Необработанная ошибка API")
        return _error_response(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "Внутренняя ошибка сервиса. Используйте request_id для обращения к журналу.",
        )

    @app.get(
        "/v1/app/config",
        response_model=AppConfigResponse,
        tags=["Приложение"],
        summary="Получить bootstrap-конфигурацию web-клиента",
        description=(
            "Публично возвращает только возможности, способы авторизации и "
            "лимиты API. Секреты и внутренние пути в ответ не включаются."
        ),
    )
    def app_config() -> AppConfigResponse:
        """Формирует безопасный runtime-independent bootstrap для frontend."""
        rate_limit_enabled = config.security.rate_limit_enabled
        return AppConfigResponse(
            provider=config.agent.provider,
            model=config.agent.model,
            features=AppFeatureFlags(
                resource_management=config.web.enabled,
                operations=config.web.enabled,
                rag=config.rag.enabled,
                multi_agent=config.multi_agent.enabled,
                orchestration=config.orchestration.enabled,
                human_review=(
                    config.guardrails.enabled
                    and config.guardrails.output_review_enabled
                ),
                a2a=(
                    config.multi_agent.enabled
                    and config.multi_agent.protocols.a2a_enabled
                ),
                mcp=(
                    config.multi_agent.enabled
                    and config.multi_agent.protocols.mcp_enabled
                ),
            ),
            authentication=AppAuthenticationConfig(
                browser_session_enabled=config.web.enabled,
                local_login_enabled=config.web.local_login_enabled,
                oidc_login_enabled=config.web.enabled and config.web.oidc.enabled,
                oidc_label=config.web.oidc.label,
                oidc_start_url="/v1/auth/oidc/start"
                if config.web.oidc.enabled
                else None,
                api_key_enabled=config.security.require_api_key,
                jwt_enabled=config.security.jwt_enabled,
                user_scope_enforced=config.security.enforce_user_scope,
            ),
            limits=AppLimitsConfig(
                request_max_chars=config.service.request_max_chars,
                upload_max_bytes=config.web.upload_max_bytes,
                operation_timeout_seconds=config.web.operation_timeout_seconds,
                max_history_messages=config.agent.max_history_messages,
                max_summary_chars=config.agent.max_summary_chars,
                rate_limit_enabled=rate_limit_enabled,
                rate_limit_requests_per_minute=(
                    config.security.rate_limit_requests_per_minute
                    if rate_limit_enabled
                    else None
                ),
                rate_limit_burst=(
                    config.security.rate_limit_burst if rate_limit_enabled else None
                ),
            ),
        )

    @app.get(
        "/v1/auth/me",
        response_model=CurrentPrincipalResponse,
        tags=["Приложение"],
        summary="Получить текущую identity и разрешения",
        responses=_error_responses(401, 403, 503),
    )
    def auth_me(
        principal: Principal = Depends(authenticate),
    ) -> CurrentPrincipalResponse:
        """Возвращает только проверенные claims, а не содержимое JWT или API key."""
        return CurrentPrincipalResponse(
            subject=principal.subject,
            roles=principal.roles,
            permissions=sorted(
                permission.value for permission in auth_manager.permissions(principal)
            ),
            auth_method=principal.auth_method,
        )

    @app.post(
        "/v1/chat",
        response_model=ChatResponse,
        tags=["Диалог"],
        summary="Отправить запрос агенту",
        description=(
            "Выполняет один ход агента. В зависимости от запроса LLM использует "
            "RAG, инженерные tools и память. Ответ содержит trace, citations и "
            "retrieval diagnostics."
        ),
        response_description="Итоговый ответ агента и диагностика выполнения.",
        responses=_error_responses(401, 413, 422, 500, 503),
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def chat(request: Request, payload: ChatRequest) -> ChatResponse:
        """Обрабатывает запросы чата, гарантируя валидацию, инспекцию и подсчёт метрик, возвращая структурированный ответ с результатом и метаданными."""
        _validate_message_size(payload.message, config)
        message = inspect_request(request, payload)
        result, duration_ms = request.app.state.runtime.ask(
            user_id=payload.user_id,
            session_id=payload.session_id,
            message=message,
        )
        answer, guardrail_action, review_id = inspect_answer(
            request,
            prompt=message,
            answer=result.answer,
            user_id=payload.user_id,
            session_id=payload.session_id,
        )
        result = result.model_copy(
            update={
                "answer": answer,
                "citations": _sanitize_citations(result.citations),
            }
        )
        retrieval_status = result.retrieval.status if result.retrieval else "not_used"
        retrieval_counter.labels(retrieval_status).inc()
        return ChatResponse(
            **result.model_dump(mode="python"),
            request_id=request.state.request_id,
            duration_ms=duration_ms,
            guardrail_action=guardrail_action,
            review_id=review_id,
        )

    @app.post(
        "/v1/multi-agent/chat",
        response_model=MultiAgentChatResponse,
        tags=["Мультиагентная система"],
        summary="Выполнить запрос через supervisor-граф",
        description=(
            "Декомпозирует запрос, делегирует подзадачи профильным агентам, "
            "проверяет отчёты критиком и возвращает итог с lifecycle и usage."
        ),
        responses=_error_responses(401, 413, 422, 500, 503),
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def multi_agent_chat(
        request: Request,
        payload: ChatRequest,
    ) -> MultiAgentChatResponse:
        """Обрабатывает мультиагентные чат-запросы с валидацией и инспекцией, обеспечивая учёт статуса выполнения и возврат расширенного ответа с метриками."""
        _validate_message_size(payload.message, config)
        message = inspect_request(request, payload)
        result, duration_ms = request.app.state.runtime.ask_multi(
            user_id=payload.user_id,
            session_id=payload.session_id,
            message=message,
        )
        result = sanitize_run_result(result, guardrail_pipeline)
        answer, guardrail_action, review_id = inspect_answer(
            request,
            prompt=message,
            answer=result.response.answer,
            user_id=payload.user_id,
            session_id=payload.session_id,
        )
        result.response = result.response.model_copy(
            update={
                "answer": answer,
                "citations": _sanitize_citations(result.response.citations),
            }
        )
        multi_agent_counter.labels(
            "degraded" if result.response.degraded else "completed"
        ).inc()
        return MultiAgentChatResponse(
            **result.response.model_dump(mode="python"),
            request_id=request.state.request_id,
            duration_ms=duration_ms,
            run_dir=public_run_reference(result.run_dir),
            guardrail_action=guardrail_action,
            review_id=review_id,
        )

    @app.post(
        "/v1/multi-agent/compare",
        response_model=MultiAgentCompareResponse,
        tags=["Мультиагентная система"],
        summary="Сравнить single-agent и multi-agent",
        description=(
            "Выполняет один запрос в обоих режимах при общей модели и возвращает "
            "качество, latency, tokens, tool calls и настраиваемую стоимость."
        ),
        responses=_error_responses(401, 413, 422, 500, 503),
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def compare_agents(
        request: Request,
        payload: MultiAgentCompareRequest,
    ) -> MultiAgentCompareResponse:
        """Выполняет сравнение агентов по заданным параметрам с гарантией валидации и инспекции, возвращая отчёт с результатами и временем выполнения."""
        _validate_message_size(payload.message, config)
        message = inspect_request(request, payload)
        report, duration_ms = request.app.state.runtime.compare_multi(
            user_id=payload.user_id,
            session_id=payload.session_id,
            message=message,
            expected_terms=payload.expected_terms,
            expected_tools=payload.expected_tools,
            require_citations=payload.require_citations,
        )
        report = sanitize_comparison_report(report, guardrail_pipeline)
        report = report.model_copy(
            update={"run_dir": public_run_reference(report.run_dir)}
        )
        return MultiAgentCompareResponse(
            **report.model_dump(mode="python"),
            request_id=request.state.request_id,
            duration_ms=duration_ms,
        )

    @app.get(
        "/v1/multi-agent/runs/{run_id}",
        response_model=dict[str, object],
        tags=["Мультиагентная система"],
        summary="Получить сохранённый результат запуска",
        responses=_error_responses(401, 500, 503),
        dependencies=[Depends(require_permission(Permission.RUN_READ))],
    )
    def get_multi_agent_run(request: Request, run_id: str) -> dict[str, object]:
        """Возвращает сохранённые данные мультиагентного запуска по идентификатору, гарантируя ошибку 404 при отсутствии записи."""
        try:
            payload = request.app.state.runtime.load_multi_run(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if payload is None:
            raise HTTPException(status_code=404, detail="Multi-agent запуск не найден")
        owner = payload.get("user_id")
        if not isinstance(owner, str):
            raise HTTPException(
                status_code=500, detail="Артефакт запуска не содержит owner"
            )
        auth_manager.enforce_user_scope(request.state.principal, owner)
        return payload

    @app.post(
        "/v1/orchestration/jobs",
        response_model=JobSubmission,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Оркестрация"],
        summary="Поставить задание в оркестратор",
        description=(
            "Создаёт воспроизводимое задание с выбранным паттерном. В inline "
            "режиме оно выполняется до возврата ответа; в Celery-режиме попадает "
            "в приоритетную RabbitMQ-очередь."
        ),
        responses=_error_responses(401, 413, 422, 429, 500, 503),
        dependencies=[Depends(require_permission(Permission.ORCHESTRATION_WRITE))],
    )
    def submit_orchestration_job(
        request: Request,
        payload: OrchestrationJobRequest,
    ) -> JobSubmission:
        """Принимает и валидирует задание оркестрации, гарантирует обработку ошибок переполнения очереди и учитывает метрики по статусу и паттерну задания."""
        _validate_message_size(payload.message, config)
        message = inspect_request(request, payload)
        service = require_orchestration(request)
        try:
            submission = service.submit(
                payload.model_copy(update={"message": message}).to_job()
            )
        except QueueCapacityError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=str(exc),
            ) from exc
        orchestration_counter.labels(
            submission.record.job.pattern.value,
            submission.record.status.value,
            str(submission.deduplicated).lower(),
        ).inc()
        return submission

    @app.get(
        "/v1/orchestration/jobs/{job_id}",
        response_model=JobRecord,
        tags=["Оркестрация"],
        summary="Получить состояние задания",
        responses=_error_responses(401, 404, 500, 503),
        dependencies=[Depends(require_permission(Permission.ORCHESTRATION_READ))],
    )
    def get_orchestration_job(request: Request, job_id: str) -> JobRecord:
        """Возвращает запись оркестрационного задания по идентификатору с гарантией ошибки 404 при отсутствии, обеспечивая надёжный доступ к данным."""
        try:
            record = require_orchestration(request).get(job_id)
            auth_manager.enforce_user_scope(request.state.principal, record.job.user_id)
            return record
        except JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get(
        "/v1/orchestration/jobs/{job_id}/events",
        response_model=list[JobEvent],
        tags=["Оркестрация"],
        summary="Получить журнал событий задания",
        responses=_error_responses(401, 404, 500, 503),
        dependencies=[Depends(require_permission(Permission.ORCHESTRATION_READ))],
    )
    def get_orchestration_events(request: Request, job_id: str) -> list[JobEvent]:
        """Возвращает список событий оркестрационного задания с гарантией ошибки 404 при отсутствии задания, обеспечивая целостность истории событий."""
        try:
            service = require_orchestration(request)
            record = service.get(job_id)
            auth_manager.enforce_user_scope(request.state.principal, record.job.user_id)
            return service.events(job_id)
        except JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete(
        "/v1/orchestration/jobs/{job_id}",
        response_model=JobRecord,
        tags=["Оркестрация"],
        summary="Отменить незавершённое задание",
        responses=_error_responses(401, 404, 500, 503),
        dependencies=[Depends(require_permission(Permission.ORCHESTRATION_WRITE))],
    )
    def cancel_orchestration_job(request: Request, job_id: str) -> JobRecord:
        """Гарантирует корректное завершение или отмену оркестрационной задачи с явной ошибкой 404 при отсутствии указанной задачи."""
        try:
            service = require_orchestration(request)
            record = service.get(job_id)
            auth_manager.enforce_user_scope(request.state.principal, record.job.user_id)
            return service.cancel(job_id)
        except JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get(
        "/v1/orchestration/queues/status",
        response_model=QueueStatus,
        tags=["Оркестрация"],
        summary="Проверить очередь и workers",
        responses=_error_responses(401, 503),
        dependencies=[Depends(require_permission(Permission.ORCHESTRATION_READ))],
    )
    def orchestration_queue_status(request: Request) -> QueueStatus:
        """Обеспечивает вызывающему коду актуальное состояние очереди оркестрации для мониторинга и диагностики."""
        return require_orchestration(request).status()

    @app.post(
        "/v1/chat/stream",
        tags=["Диалог"],
        summary="Отправить запрос и получить SSE-события",
        description=(
            "Возвращает событие `started`, затем `result` с полным ChatResponse. "
            "Это поток этапов выполнения, а не token-by-token streaming LLM."
        ),
        responses={
            200: {
                "description": "Поток Server-Sent Events.",
                "content": {
                    "text/event-stream": {
                        "example": (
                            "event: started\n"
                            'data: {"request_id":"..."}\n\n'
                            "event: result\n"
                            'data: {"answer":"...","request_id":"..."}\n\n'
                        )
                    }
                },
                "headers": {"X-Request-ID": REQUEST_ID_HEADER},
            },
            **_error_responses(401, 413, 422, 500, 503),
        },
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def chat_stream(request: Request, payload: ChatRequest) -> StreamingResponse:
        """Принимает ход один раз и передаёт started, затем целый результат без token streaming."""
        _validate_message_size(payload.message, config)
        message = inspect_request(request, payload)

        request_id = request.state.request_id
        turn = None
        is_new = True
        if payload.message_id is not None:
            if not config.web.enabled:
                raise HTTPException(503, "Архив web-диалогов отключён.")
            turn, is_new = chat_store.begin_turn(
                user_id=payload.user_id,
                session_id=payload.session_id,
                message_id=str(payload.message_id),
                message=message,
                request_id=request_id,
            )
            if not is_new and turn.status == "pending":
                raise HTTPException(
                    409, "Запрос уже принят. Проверьте сохранённую историю."
                )

        def events():
            """Сохраняет публичный ответ до отправки result, чтобы обрыв соединения не терял историю."""
            stream_started = perf_counter()
            stream_status = "200"
            try:
                yield _sse(
                    "started", {"request_id": turn.request_id if turn else request_id}
                )
                if turn is not None and not is_new:
                    if turn.response is not None:
                        yield _sse("result", turn.response)
                    else:
                        yield _sse(
                            "error",
                            {
                                "request_id": turn.request_id,
                                "code": "previous_request_failed",
                                "message": "Предыдущий запрос не завершился успешно.",
                            },
                        )
                    return
                result, duration_ms = request.app.state.runtime.ask(
                    user_id=payload.user_id,
                    session_id=payload.session_id,
                    message=message,
                )
                answer, guardrail_action, review_id = inspect_answer(
                    request,
                    prompt=message,
                    answer=result.answer,
                    user_id=payload.user_id,
                    session_id=payload.session_id,
                )
                result = result.model_copy(
                    update={
                        "answer": answer,
                        "citations": _sanitize_citations(result.citations),
                    }
                )
                response = ChatResponse(
                    **result.model_dump(mode="python"),
                    request_id=request_id,
                    duration_ms=duration_ms,
                    guardrail_action=guardrail_action,
                    review_id=review_id,
                )
                # Архив хранит только публичный контракт. Удержанный ответ не должен
                # раскрываться через trace или tool output до решения человека.
                response = ChatResponse.model_validate(
                    public_data(response.model_dump(mode="json"))
                )
                if guardrail_action in {"review", "block"}:
                    response = response.model_copy(update={"trace": None})
                if turn is not None:
                    chat_store.finish_turn(
                        payload.user_id,
                        str(payload.message_id),
                        response.model_dump(mode="json"),
                    )
                retrieval_status = (
                    result.retrieval.status if result.retrieval else "not_used"
                )
                retrieval_counter.labels(retrieval_status).inc()
                yield _sse("result", response.model_dump(mode="json"))
            except Exception:
                stream_status = "500"
                LOGGER.exception("Ошибка выполнения SSE-запроса %s", request_id)
                if turn is not None:
                    try:
                        chat_store.fail_turn(
                            payload.user_id,
                            str(payload.message_id),
                            "Не удалось выполнить запрос агента.",
                        )
                    except Exception:
                        LOGGER.exception(
                            "Не удалось сохранить ошибку хода %s", request_id
                        )
                yield _sse(
                    "error",
                    {
                        "request_id": request_id,
                        "code": "stream_execution_failed",
                        "message": "Не удалось выполнить запрос агента.",
                    },
                )
            finally:
                elapsed = perf_counter() - stream_started
                request_counter.labels("POST", "/v1/chat/stream", stream_status).inc()
                request_latency.labels("POST", "/v1/chat/stream").observe(elapsed)
                LOGGER.info(
                    "HTTP SSE request",
                    extra={
                        "event": "http_request",
                        "request_id": request_id,
                        "method": "POST",
                        "path": "/v1/chat/stream",
                        "status": stream_status,
                        "duration_ms": round(elapsed * 1000, 3),
                    },
                )

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get(
        "/v1/sessions",
        response_model=SessionListResponse,
        tags=["Сессии"],
        summary="Получить список сохранённых диалогов",
        description=(
            "Возвращает диалоги текущего user_id в порядке последней активности. "
            "Для следующей страницы передайте непрозрачный next_cursor."
        ),
        responses=_error_responses(400, 401, 422, 500, 503),
        dependencies=[Depends(require_permission(Permission.SESSION_READ))],
    )
    def list_sessions(
        request: Request,
        user_id: str = Query(
            min_length=1,
            max_length=128,
            pattern=r"^[\w.@+-]+$",
        ),
        limit: int = Query(default=20, ge=1, le=100),
        cursor: str | None = Query(default=None, max_length=1024),
    ) -> SessionListResponse:
        """Проверяет user scope и возвращает cursor-страницу диалогов."""
        auth_manager.enforce_user_scope(request.state.principal, user_id)
        try:
            return request.app.state.runtime.sessions(
                user_id=user_id,
                limit=limit,
                cursor=cursor,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get(
        "/v1/sessions/{session_id}",
        response_model=SessionResponse,
        tags=["Сессии"],
        summary="Получить состояние сессии",
        description=(
            "Возвращает доступные текущему user_id записи памяти и связанные "
            "инциденты. Чужие user-scoped данные не возвращаются."
        ),
        responses=_error_responses(401, 422, 500, 503),
        dependencies=[Depends(require_permission(Permission.SESSION_READ))],
    )
    def get_session(request: Request, session_id: str, user_id: str) -> SessionResponse:
        """Гарантирует возврат информации о сессии пользователя только при наличии прав доступа, предотвращая несанкционированное раскрытие данных."""
        auth_manager.enforce_user_scope(request.state.principal, user_id)
        return request.app.state.runtime.session(user_id=user_id, session_id=session_id)

    @app.delete(
        "/v1/sessions/{session_id}",
        response_model=DeleteSessionResponse,
        tags=["Сессии"],
        summary="Очистить сессию",
        description=(
            "Удаляет session-scoped память и AgentRunner из локального кэша. "
            "Глобальная долговременная память пользователя сохраняется."
        ),
        responses=_error_responses(401, 422, 500, 503),
        dependencies=[Depends(require_permission(Permission.SESSION_DELETE))],
    )
    def delete_session(
        request: Request,
        session_id: str,
        user_id: str,
    ) -> DeleteSessionResponse:
        """Гарантирует удаление пользовательской сессии с проверкой полномочий, предотвращая несанкционированное вмешательство."""
        auth_manager.enforce_user_scope(request.state.principal, user_id)
        return request.app.state.runtime.delete_session(
            user_id=user_id,
            session_id=session_id,
        )

    @app.get(
        "/v1/reviews",
        response_model=list[HumanReviewResponse],
        tags=["Безопасность"],
        summary="Получить очередь human review",
        responses=_error_responses(401, 403),
        dependencies=[Depends(require_permission(Permission.REVIEW_READ))],
    )
    def list_reviews(
        request: Request,
        review_status: str | None = None,
        limit: int = 100,
    ) -> list[HumanReviewResponse]:
        """Гарантирует возврат ограниченного списка заявок на ручную модерацию для последующей обработки или аудита."""
        records = request.app.state.runtime.review_store.list(
            status=review_status, limit=min(max(limit, 1), 500)
        )
        return [
            HumanReviewResponse.model_validate(record.model_dump(mode="python"))
            for record in records
        ]

    @app.post(
        "/v1/reviews/{review_id}/decision",
        response_model=HumanReviewResponse,
        tags=["Безопасность"],
        summary="Подтвердить или отклонить ответ",
        responses=_error_responses(401, 403, 404),
        dependencies=[Depends(require_permission(Permission.REVIEW_WRITE))],
    )
    def decide_review(
        request: Request,
        review_id: str,
        payload: HumanReviewDecisionRequest,
    ) -> HumanReviewResponse:
        """Гарантирует принятие решения по заявке на ручную модерацию с аудированием события и ошибкой 404 при невозможности обработки."""
        principal: Principal = request.state.principal
        record = request.app.state.runtime.review_store.decide(
            review_id,
            approved=payload.approved,
            reviewer_id=principal.subject,
            comment=payload.comment,
        )
        if record is None:
            raise HTTPException(
                status_code=404,
                detail="Pending review не найден или решение уже принято.",
            )
        review_counter.labels(record.status).inc()
        _audit_security(
            request,
            event_type="human_review",
            action=record.status,
            user_id=record.user_id,
            session_id=record.session_id,
            details={"review_id": record.id},
        )
        return HumanReviewResponse.model_validate(record.model_dump(mode="python"))

    @app.get(
        "/v1/security/audit",
        response_model=SecurityAuditResponse,
        tags=["Безопасность"],
        summary="Получить журнал решений безопасности",
        responses=_error_responses(401, 403),
        dependencies=[Depends(require_permission(Permission.AUDIT_READ))],
    )
    def security_audit(request: Request, limit: int = 100) -> SecurityAuditResponse:
        """Гарантирует возврат последних событий аудита безопасности для анализа действий пользователей и администраторов."""
        return SecurityAuditResponse(
            events=request.app.state.runtime.security_audit.list(
                limit=min(max(limit, 1), 500)
            )
        )

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["Состояние"],
        summary="Проверить liveness",
        description="Проверяет, что HTTP-процесс запущен.",
    )
    def health() -> HealthResponse:
        """Гарантирует быстрый ответ о работоспособности сервиса для систем мониторинга."""
        return HealthResponse(status="ok")

    @app.get(
        "/ready",
        response_model=HealthResponse,
        tags=["Состояние"],
        summary="Проверить readiness",
        description=(
            "Проверяет конфигурацию безопасности, LLM runtime, Qdrant collection, "
            "embedding provider и размерность vectors без платного LLM-запроса."
        ),
        responses=_error_responses(503),
    )
    def ready(request: Request) -> Response:
        """Гарантирует корректный статус готовности сервиса с подробностями для балансировщиков и автоматизации деплоя."""
        details = request.app.state.runtime.readiness()
        payload = HealthResponse(
            status="ready" if details["ready"] else "not_ready",
            details=details,
        )
        return JSONResponse(
            status_code=(
                status.HTTP_200_OK
                if details["ready"]
                else status.HTTP_503_SERVICE_UNAVAILABLE
            ),
            content=payload.model_dump(mode="json"),
        )

    @app.get(
        "/metrics",
        tags=["Состояние"],
        summary="Получить Prometheus metrics",
        description=(
            "Возвращает счётчики запросов, latency и статусы retrieval субъекту "
            "с разрешением metrics:read."
        ),
        responses={
            **_error_responses(401, 403, 503),
            200: {
                "description": "Метрики в Prometheus text exposition format.",
                "content": {
                    "text/plain": {
                        "example": 'support_agent_requests_total{status="200"} 1.0'
                    }
                },
            },
        },
        dependencies=[Depends(require_permission(Permission.METRICS_READ))],
    )
    def metrics(request: Request) -> Response:
        """Гарантирует предоставление актуальных метрик Prometheus для мониторинга состояния сервиса через HTTP."""
        review_store = getattr(request.app.state.runtime, "review_store", None)
        # Облегчённые runtime-адаптеры используются в тестах и интеграциях,
        # которым human review не нужен. Реальный SupportApplicationRuntime
        # всегда предоставляет store и публикует фактический backlog.
        review_backlog.set(
            review_store.count(status="pending") if review_store is not None else 0
        )
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    # SDK A2A добавляет Mount /{tenant}; все маршруты приложения должны
    # предшествовать этому catch-all, иначе /v1/auth и /v1/admin получат 404.
    install_browser_auth(app, config, accounts, authenticate, require_permission)
    install_resource_routes(
        app, config, operation_service, require_permission, authenticate
    )
    install_chat_routes(app, config, chat_store, require_permission)

    if config.multi_agent.enabled and config.multi_agent.protocols.a2a_enabled:
        configured_base_url = os.getenv("SUPPORT_PUBLIC_BASE_URL")
        public_host = (
            "127.0.0.1" if config.service.host == "0.0.0.0" else config.service.host
        )
        base_url = (
            configured_base_url.rstrip("/")
            if configured_base_url
            else config.service.public_base_url
            or f"http://{public_host}:{config.service.port}"
        )

        def a2a_ask(**kwargs):
            """Адаптирует A2A-вызов к результату `MultiAgentRuntime`."""
            result, _ = app.state.runtime.ask_multi(**kwargs)
            return result

        a2a_handler = install_a2a_routes(
            app,
            config,
            base_url=base_url,
            ask=a2a_ask,
            database=database,
        )

    return app


def _validate_message_size(message: str, config: AgentAppConfig) -> None:
    """Проверяет размер входящего сообщения и прерывает обработку с ошибкой, если оно превышает допустимый лимит, защищая сервис от перегрузок."""
    if len(message) > config.service.request_max_chars:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                "Сообщение превышает service.request_max_chars: "
                f"actual={len(message)} limit={config.service.request_max_chars}"
            ),
        )


def _sanitize_citations(citations: list[Any]) -> list[Any]:
    """Удаляет локальные пути из источников цитат, чтобы исключить утечку чувствительной информации в HTTP-ответах."""
    return [
        citation.model_copy(
            update={
                "source": (
                    redact_local_paths(citation.source) if citation.source else None
                )
            }
        )
        for citation in citations
    ]


def _error_response(
    request: Request,
    status_code: int,
    error: str,
    message: str,
    *,
    headers: dict[str, str] | None = None,
    details: list[ApiValidationDetail] | None = None,
) -> JSONResponse:
    """Гарантирует стандартизированный и безопасный формат ошибок API с маскировкой секретов и трассировкой по request_id."""
    payload = ApiError(
        error=error,
        message=redact_secrets(message),
        request_id=getattr(request.state, "request_id", None),
        details=details or [],
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers=headers,
    )


def _sse(event: str, payload: dict[str, object]) -> str:
    """Формирует событие Server-Sent Events в формате, совместимом с браузерами и клиентами SSE."""
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
