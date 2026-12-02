"""Authorization response не должен попадать в access logs даже при настроенном Uvicorn."""

import logging
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_app.config import ObservabilityConfig
from agent_app.observability.logging import AuthQueryFilter
from agent_app.observability.telemetry import instrument_fastapi


def test_oidc_query_is_removed_before_access_log_formatting():
    """Удаляет code/state, сохраняет диагностические метод, путь и HTTP-статус."""
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "test",
        1,
        '%s - "%s %s HTTP/%s" %s',
        (
            "127.0.0.1",
            "GET",
            "/v1/auth/oidc/callback?code=private&state=private",
            "1.1",
            303,
        ),
        None,
    )
    assert AuthQueryFilter().filter(record)
    assert "private" not in record.getMessage()
    assert "/v1/auth/oidc/callback" in record.getMessage()
    assert record.args[-1] == 303


def test_oidc_authorization_parameters_are_not_exported_to_tracing():
    """Реальный ASGI-autotracing не экспортирует callback URL с code/state, но трассирует API."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    app = FastAPI()

    @app.get("/v1/auth/oidc/callback")
    def callback():
        """Возвращает безопасный ответ без отображения секретного query."""
        return {"received": True}

    @app.get("/public")
    def public():
        """Контрольный маршрут подтверждает, что наблюдаемость не отключена целиком."""
        return {"ready": True}

    original = FastAPIInstrumentor.instrument_app

    def instrument_local(application, **options):
        """Направляет spans только в память теста, не меняя глобальный provider и OTLP."""
        original(application, tracer_provider=provider, **options)

    try:
        with (
            patch(
                "agent_app.observability.telemetry.configure_telemetry",
                return_value=True,
            ),
            patch.object(
                FastAPIInstrumentor, "instrument_app", side_effect=instrument_local
            ),
        ):
            instrument_fastapi(
                app, ObservabilityConfig(enabled=True, instrument_http_clients=False)
            )
        with TestClient(app) as client:
            assert (
                client.get(
                    "/v1/auth/oidc/callback?code=private-code&state=private-state"
                ).status_code
                == 200
            )
            assert client.get("/public").status_code == 200
        spans = exporter.get_finished_spans()
        assert any(span.name == "GET /public" for span in spans)
        assert not any("/v1/auth/oidc/" in span.name for span in spans)
        assert "private-code" not in str([dict(span.attributes) for span in spans])
        assert "private-state" not in str([dict(span.attributes) for span in spans])
    finally:
        FastAPIInstrumentor.uninstrument_app(app)
        provider.shutdown()
