"""Доменные операции проектов и задач поверх транзакционного MemoryStore."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent_app.memory.policy import (
    normalize_key,
    validate_memory_key,
    validate_memory_value,
)
from agent_app.memory.store import DomainParentNotFoundError, MemoryStore
from agent_app.models import MemoryRecord, MemorySource, utc_now

TaskStatus = Literal["todo", "in_progress", "blocked", "done"]


def _text(value: str) -> str:
    """Очищает обязательный текст DTO и отвергает строку из пробелов."""
    value = value.strip()
    if not value:
        raise ValueError("Поле не может быть пустым.")
    return value


class CreateProjectInput(BaseModel):
    """Внешние данные нового проекта без системных идентификаторов и владельца."""

    model_config = ConfigDict(extra="forbid")
    project_name: str = Field(min_length=1, max_length=300)
    goal: str = Field(min_length=1, max_length=12000)
    deadline: str | None = Field(default=None, max_length=200)
    _clean_name = field_validator("project_name")(_text)
    _clean_goal = field_validator("goal")(_text)


class UpdateProjectInput(BaseModel):
    """Разрешает менять только цель и срок, но не имя проекта."""

    model_config = ConfigDict(extra="forbid")
    goal: str | None = Field(default=None, min_length=1, max_length=12000)
    deadline: str | None = Field(default=None, max_length=200)

    @field_validator("goal")
    @classmethod
    def require_goal_when_sent(cls, value: str | None) -> str:
        """Различает отсутствие цели в PATCH и попытку стереть её через null."""
        if value is None:
            raise ValueError("goal не может быть null.")
        return _text(value)


class TaskInput(BaseModel):
    """Данные новой задачи с неизменяемым названием и валидным статусом."""

    model_config = ConfigDict(extra="forbid")
    task_title: str = Field(min_length=1, max_length=300)
    status: TaskStatus = "todo"
    due_date: str | None = Field(default=None, max_length=200)
    owner: str | None = Field(default=None, max_length=200)
    _clean_title = field_validator("task_title")(_text)


class UpdateTaskInput(BaseModel):
    """Изменяемые поля задачи; null допустим только для срока и ответственного."""

    model_config = ConfigDict(extra="forbid")
    status: TaskStatus | None = None
    due_date: str | None = Field(default=None, max_length=200)
    owner: str | None = Field(default=None, max_length=200)

    @field_validator("status")
    @classmethod
    def require_status_when_sent(cls, value: TaskStatus | None) -> TaskStatus:
        """Не позволяет удалить обязательный статус при частичном обновлении."""
        if value is None:
            raise ValueError("status не может быть null.")
        return value


def create_project(
    store: MemoryStore,
    *,
    user_id: str,
    payload: CreateProjectInput,
    source: MemorySource = "user",
) -> MemoryRecord:
    """Строго вставляет проект с UUID, записанным в metadata до commit."""
    now, project_id = utc_now(), str(uuid4())
    record = MemoryRecord(
        id=project_id,
        user_id=user_id,
        memory_type="note",
        key=normalize_key(validate_memory_key(f"project:{payload.project_name}")),
        value=validate_memory_value(
            _project_value(payload.project_name, payload.goal, payload.deadline)
        ),
        tags=["project"],
        importance=5,
        source=source,
        created_at=now,
        updated_at=now,
        metadata={
            "entity": "project",
            "project_id": project_id,
            "project_name": payload.project_name,
            "goal": payload.goal,
            "deadline": payload.deadline,
            "original_source": source,
            "updated_via": "tool" if source == "tool" else "web",
            "last_modified_by": user_id,
        },
    )
    return store.insert_domain_record(record)


def create_task(
    store: MemoryStore,
    *,
    user_id: str,
    project: MemoryRecord,
    payload: TaskInput,
    source: MemorySource = "user",
) -> MemoryRecord:
    """Строго вставляет задачу, блокируя строку родительского проекта до commit."""
    project_name = str(
        project.metadata.get("project_name") or project.key.removeprefix("project:")
    )
    now = utc_now()
    record = MemoryRecord(
        id=str(uuid4()),
        user_id=user_id,
        memory_type="task",
        key=normalize_key(
            validate_memory_key(f"task:{project.id}:{payload.task_title}")
        ),
        value=validate_memory_value(
            _task_value(
                project_name,
                payload.task_title,
                payload.status,
                payload.due_date,
                payload.owner,
            )
        ),
        tags=["project_task", _slug(project_name), payload.status],
        importance=4,
        source=source,
        created_at=now,
        updated_at=now,
        metadata={
            "entity": "task",
            "project_id": project.id,
            "project_name": project_name,
            "task_title": payload.task_title,
            "status": payload.status,
            "due_date": payload.due_date,
            "owner": payload.owner,
            "original_source": source,
            "updated_via": "tool" if source == "tool" else "web",
            "last_modified_by": user_id,
        },
    )
    return store.insert_domain_record(record, parent_project_id=project.id)


def update_project(
    store: MemoryStore,
    *,
    user_id: str,
    project: MemoryRecord,
    payload: UpdateProjectInput,
    updated_via: str = "web",
) -> MemoryRecord:
    """Обновляет непустую цель или nullable срок без изменения имени проекта."""
    _require_patch(payload)
    metadata = dict(project.metadata)
    metadata.update(payload.model_dump(exclude_unset=True))
    metadata.setdefault("original_source", project.source)
    metadata.update({"updated_via": updated_via, "last_modified_by": user_id})
    name = str(metadata.get("project_name") or project.key.removeprefix("project:"))
    return store.update(
        project.id,
        user_id=user_id,
        value=_project_value(name, str(metadata["goal"]), metadata.get("deadline")),
        metadata=metadata,
    )


def update_task(
    store: MemoryStore,
    *,
    user_id: str,
    task: MemoryRecord,
    payload: UpdateTaskInput,
    updated_via: str = "web",
) -> MemoryRecord:
    """Обновляет валидный статус, срок или владельца существующей задачи."""
    _require_patch(payload)
    metadata = dict(task.metadata)
    metadata.update(payload.model_dump(exclude_unset=True))
    metadata.setdefault("original_source", task.source)
    metadata.update({"updated_via": updated_via, "last_modified_by": user_id})
    project_name = _project_name(store, user_id, str(metadata["project_id"]))
    return store.update(
        task.id,
        user_id=user_id,
        value=_task_value(
            project_name,
            str(metadata["task_title"]),
            str(metadata["status"]),
            metadata.get("due_date"),
            metadata.get("owner"),
        ),
        metadata=metadata,
    )


def _require_patch(payload: BaseModel) -> None:
    """Отклоняет пустой PATCH до обращения к хранилищу и аудиту."""
    if not payload.model_fields_set:
        raise ValueError("Передайте хотя бы одно изменяемое поле.")


def _project_name(store: MemoryStore, user_id: str, project_id: str) -> str:
    """Получает имя актуального родителя и не продолжает при его удалении."""
    project = store.get(project_id, user_id=user_id)
    if project is None or project.metadata.get("entity") != "project":
        raise DomainParentNotFoundError("Проект не найден.")
    return str(
        project.metadata.get("project_name") or project.key.removeprefix("project:")
    )


def _project_value(name: str, goal: str, deadline: str | None) -> str:
    """Собирает человекочитаемое представление проекта для MemoryRecord."""
    return "; ".join(
        part
        for part in (
            f"Проект: {name}",
            f"Цель: {goal}",
            f"Срок: {deadline}" if deadline else None,
        )
        if part
    )


def _task_value(
    project: str, title: str, status: str, due_date: str | None, owner: str | None
) -> str:
    """Собирает человекочитаемое представление задачи без технических полей."""
    return "; ".join(
        part
        for part in (
            f"Проект: {project}",
            f"Задача: {title}",
            f"Статус: {status}",
            f"Срок: {due_date}" if due_date else None,
            f"Ответственный: {owner}" if owner else None,
        )
        if part
    )


def _slug(value: str) -> str:
    """Возвращает стабильную метку проекта для поиска и группировки задач."""
    return value.strip().lower().replace(" ", "_")
