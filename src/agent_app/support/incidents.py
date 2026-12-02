"""Хранилище инженерных инцидентов для инженерной поддержки."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from agent_app.database import DatabaseRuntime
from agent_app.support.security import redact_secrets

IncidentStatus = Literal["open", "in_progress", "resolved", "closed"]
IncidentPriority = Literal["low", "medium", "high", "critical"]
_UNSET = object()


def utc_now() -> datetime:
    """Возвращает текущее время в UTC с информацией о часовом поясе."""
    return datetime.now(timezone.utc)


class IncidentRecord(BaseModel):
    """Гарантирует целостность и валидацию данных инцидента для передачи между слоями поддержки."""

    id: str
    user_id: str
    session_id: str
    title: str
    description: str
    status: IncidentStatus = "open"
    priority: IncidentPriority = "medium"
    component: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class IncidentStore:
    """Отвечает за хранение и управление инцидентами, гарантируя создание, обновление и безопасный доступ с валидацией данных."""

    def __init__(self, path: Path, *, database: DatabaseRuntime | None = None):
        """Создаёт таблицу инцидентов в общем PostgreSQL или локальном SQLite."""
        self.path = path
        self._owns_database = database is None
        self.database = database or DatabaseRuntime(backend="sqlite")
        self._initialize()

    def close(self) -> None:
        """Закрывает самостоятельно созданный database runtime."""
        if self._owns_database:
            self.database.close()

    def create(
        self,
        *,
        user_id: str,
        session_id: str,
        title: str,
        description: str,
        priority: IncidentPriority = "medium",
        component: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> IncidentRecord:
        """Гарантирует атомарное создание инцидента с валидацией и защитой от утечки секретов, либо выбрасывает ValueError при ошибке."""
        now = utc_now()
        record = IncidentRecord(
            id=str(uuid4()),
            user_id=user_id,
            session_id=session_id,
            title=redact_secrets(title.strip()),
            description=redact_secrets(description.strip()),
            priority=priority,
            component=redact_secrets(component.strip()) if component else None,
            metadata=metadata or {},
            created_at=now,
            updated_at=now,
        )
        if not record.title or not record.description:
            raise ValueError("Для инцидента нужны непустые title и description")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO incidents (
                    id, user_id, session_id, title, description, status,
                    priority, component, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                self._values(record),
            )
        return record

    def get(self, incident_id: str, *, user_id: str) -> IncidentRecord | None:
        """Гарантирует возврат инцидента по идентификатору и пользователю или None, если запись не найдена."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM incidents WHERE id = ? AND user_id = ?",
                (incident_id, user_id),
            ).fetchone()
        return self._record(row) if row else None

    def update_status(
        self,
        incident_id: str,
        *,
        user_id: str,
        status: IncidentStatus,
    ) -> IncidentRecord | None:
        """Гарантирует обновление статуса инцидента пользователя или возвращает None, если запись не найдена."""
        now = utc_now()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE incidents SET status = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (status, now.isoformat(), incident_id, user_id),
            )
        if cursor.rowcount == 0:
            return None
        return self.get(incident_id, user_id=user_id)

    def update(
        self,
        incident_id: str,
        *,
        user_id: str,
        title: str | None | object = _UNSET,
        description: str | None | object = _UNSET,
        status: IncidentStatus | None | object = _UNSET,
        priority: IncidentPriority | None | object = _UNSET,
        component: str | None | object = _UNSET,
    ) -> IncidentRecord | None:
        """Изменяет только разрешённые поля инцидента с повторной санацией текста."""
        if all(
            value is _UNSET
            for value in (title, description, status, priority, component)
        ):
            raise ValueError("Передайте хотя бы одно изменяемое поле.")
        if any(value is None for value in (title, description, status, priority)):
            raise ValueError(
                "title, description, status и priority не могут быть null."
            )
        current = self.get(incident_id, user_id=user_id)
        if current is None:
            return None
        updated = current.model_copy(
            update={
                "title": redact_secrets(title.strip())
                if title is not _UNSET
                else current.title,
                "description": redact_secrets(description.strip())
                if description is not _UNSET
                else current.description,
                "status": status if status is not _UNSET else current.status,
                "priority": priority if priority is not _UNSET else current.priority,
                "component": redact_secrets(component.strip())
                if isinstance(component, str)
                else None
                if component is None
                else current.component,
                "updated_at": utc_now(),
            }
        )
        if not updated.title or not updated.description:
            raise ValueError("Для инцидента нужны непустые title и description")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE incidents SET title = ?, description = ?, status = ?, priority = ?,
                    component = ?, updated_at = ? WHERE id = ? AND user_id = ?
                """,
                (
                    updated.title,
                    updated.description,
                    updated.status,
                    updated.priority,
                    updated.component,
                    updated.updated_at.isoformat(),
                    incident_id,
                    user_id,
                ),
            )
        return updated if cursor.rowcount else None

    def delete(self, incident_id: str, *, user_id: str) -> bool:
        """Удаляет инцидент только при совпадении владельца."""
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM incidents WHERE id = ? AND user_id = ?",
                (incident_id, user_id),
            )
        return cursor.rowcount > 0

    def list(
        self,
        *,
        user_id: str,
        session_id: str | None = None,
        status: IncidentStatus | None = None,
        limit: int = 20,
    ) -> list[IncidentRecord]:
        """Гарантирует получение списка инцидентов пользователя с фильтрацией по сессии, статусу и лимиту."""
        conditions = ["user_id = ?"]
        values: list[object] = [user_id]
        if session_id is not None:
            conditions.append("session_id = ?")
            values.append(session_id)
        if status is not None:
            conditions.append("status = ?")
            values.append(status)
        values.append(limit)
        query = (
            "SELECT * FROM incidents WHERE "
            + " AND ".join(conditions)
            + " ORDER BY updated_at DESC LIMIT ?"
        )
        with self._connect() as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._record(row) for row in rows]

    def _initialize(self) -> None:
        """Гарантирует наличие таблицы и индексов для хранения инцидентов без потери существующих данных."""
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    component TEXT,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_incidents_user ON incidents(user_id)"
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_incidents_user_session
                ON incidents(user_id, session_id)
                """
            )

    def _connect(self):
        """Открывает транзакцию через общий слой persistence."""
        return self.database.connection(self.path)

    @staticmethod
    def _values(record: IncidentRecord) -> tuple[object, ...]:
        """Гарантирует сериализацию инцидента в кортеж для корректной записи в базу данных."""
        return (
            record.id,
            record.user_id,
            record.session_id,
            record.title,
            record.description,
            record.status,
            record.priority,
            record.component,
            json.dumps(record.metadata, ensure_ascii=False),
            record.created_at.isoformat(),
            record.updated_at.isoformat(),
        )

    @staticmethod
    def _record(row: Mapping[str, Any]) -> IncidentRecord:
        """Гарантирует преобразование строки из БД в инвариантный IncidentRecord для корректной работы подсистемы поддержки."""
        return IncidentRecord(
            id=row["id"],
            user_id=row["user_id"],
            session_id=row["session_id"],
            title=row["title"],
            description=row["description"],
            status=row["status"],
            priority=row["priority"],
            component=row["component"],
            metadata=json.loads(row["metadata_json"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
