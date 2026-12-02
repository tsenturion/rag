"""Структурированное журналирование для наблюдаемости агентного сервиса."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from datetime import datetime, timezone

from agent_app.support.security import redact_secrets


class RetainedFileHandler(logging.Handler):
    """Пишет отдельный JSONL на процесс и день, удаляя журналы старше 30 суток."""

    def __init__(self, directory: Path):
        """Разделение по PID исключает конфликт ротации нескольких Uvicorn workers."""
        super().__init__()
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.last_cleanup = 0.0

    def emit(self, record: logging.LogRecord) -> None:
        """Проверяет TTL при записи; JSON-формат всегда маскирует секреты."""
        try:
            now = time.time()
            if now - self.last_cleanup > 3600:
                for path in self.directory.glob("service-*.jsonl"):
                    if (
                        not path.is_symlink()
                        and path.stat().st_mtime < now - 30 * 86400
                    ):
                        path.unlink(missing_ok=True)
                self.last_cleanup = now
            day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            path = self.directory / f"service-{day}-{os.getpid()}.jsonl"
            with path.open("a", encoding="utf-8") as stream:
                stream.write(JsonLogFormatter().format(record) + "\n")
        except OSError:
            self.handleError(record)


class AuthQueryFilter(logging.Filter):
    """Удаляет authorization code/state из access logs до любого форматирования."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Uvicorn передаёт URL третьим аргументом; остальные сообщения не меняются."""
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            path = record.args[2]
            if isinstance(path, str) and "/auth/oidc/" in path:
                record.args = (
                    *record.args[:2],
                    path.split("?", 1)[0],
                    *record.args[3:],
                )
        return True


class JsonLogFormatter(logging.Formatter):
    """Гарантирует структурированный JSON-лог с метаданными и защитой секретов для интеграции с системами мониторинга."""

    def format(self, record: logging.LogRecord) -> str:
        """Гарантирует формирование структурированного JSON-лога с метаданными, трассировкой и защитой секретов для наблюдаемости."""
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        for name in (
            "event",
            "request_id",
            "user_id",
            "session_id",
            "conversation_id",
            "message_id",
            "turn_id",
            "run_id",
            "job_id",
            "method",
            "path",
            "status",
            "duration_ms",
        ):
            value = getattr(record, name, None)
            if value is not None:
                payload[name] = value
        try:
            from opentelemetry import trace

            context = trace.get_current_span().get_span_context()
            if context.is_valid:
                payload["trace_id"] = format(context.trace_id, "032x")
                payload["span_id"] = format(context.span_id, "016x")
        except ImportError:
            pass
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_service_logging(level: str, *, json_format: bool) -> None:
    """Гарантирует настройку формата и уровня логирования для всего сервиса с поддержкой структурированных и человекочитаемых логов."""
    root = logging.getLogger()
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, AuthQueryFilter) for item in access.filters):
        access.addFilter(AuthQueryFilter())
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    if not any(isinstance(handler, RetainedFileHandler) for handler in root.handlers):
        root.addHandler(
            RetainedFileHandler(Path(os.getenv("SUPPORT_LOG_DIR", "data/logs")))
        )
    formatter: logging.Formatter
    if json_format:
        formatter = JsonLogFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s - %(message)s"
        )
    for handler in root.handlers:
        handler.setFormatter(formatter)
