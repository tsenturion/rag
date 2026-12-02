"""HTTP-доступ к пользовательским ресурсам и постоянным операциям frontend."""

from __future__ import annotations

import json
import logging
from typing import Any, Generic, TypeVar
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent_app.guardrails.models import SecurityAuditEvent
from agent_app.memory.store import DomainConflictError, DomainParentNotFoundError
from agent_app.memory.policy import normalize_key
from agent_app.models import ConversationMessage, MemoryRecord, MemoryType
from agent_app.orchestration.models import JobRecord
from agent_app.multi_agent.exporting import MultiAgentExporter
from agent_app.service.auth import AuthManager, Permission
from agent_app.service.operation_store import (
    OperationPage,
    OperationRecord,
    OperationRequest,
)
from agent_app.service.operations import (
    ArtifactRecord,
    OperationService,
    PublicProfile,
    SourceRecord,
    public_text,
    public_data,
)
from agent_app.service.knowledge import (
    ArtifactPreview,
    KnowledgeCitation,
    KnowledgeSearchResult,
    KnowledgeStatus,
    OperationLog,
    knowledge_status,
    source_id_for_citation,
    source_metadata,
)
from agent_app.support.incidents import IncidentPriority, IncidentRecord, IncidentStatus
from agent_app.support.projects import (
    CreateProjectInput,
    TaskInput,
    UpdateProjectInput,
    UpdateTaskInput,
    create_project as save_project,
    create_task as save_task,
    update_project as change_project,
    update_task as change_task,
)

LOGGER = logging.getLogger(__name__)
T = TypeVar("T")


class ResourcePage(BaseModel, Generic[T]):
    """Страница ресурсов с непрозрачным указателем следующей выборки."""

    items: list[T]
    next_cursor: str | None = None


class MemoryInput(BaseModel):
    """Сохраняет происхождение и область памяти без возможности сменить владельца."""

    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=12000)
    memory_type: MemoryType = "fact"
    session_id: str | None = Field(default=None, max_length=128)
    tags: list[str] = Field(default_factory=list, max_length=30)
    importance: int = Field(default=3, ge=1, le=5)
    ttl_seconds: int | None = Field(default=None, ge=1, le=31536000)

    @field_validator("session_id")
    @classmethod
    def validate_session(cls, value: str | None) -> str | None:
        """Пустая строка не создаёт невидимую область памяти отдельной сессии."""
        if value is not None and not value.strip():
            raise ValueError("Идентификатор сессии не может быть пустым.")
        return value

    @field_validator("key", "value")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        """Проверяет содержимое после удаления пробелов, а не только исходную длину."""
        value = value.strip()
        if not value:
            raise ValueError("Поле не может быть пустым.")
        return value

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        """Ограничивает размер каждого тега и исключает пустые элементы."""
        tags = [tag.strip() for tag in value]
        if any(not tag or len(tag) > 100 for tag in tags):
            raise ValueError(
                "Теги должны быть непустыми строками длиной до 100 символов."
            )
        return tags


class MemoryUpdate(BaseModel):
    """Редактирование не позволяет менять scope или обходить policy памяти."""

    model_config = ConfigDict(extra="forbid")
    value: str | None = Field(default=None, min_length=1, max_length=12000)
    tags: list[str] | None = Field(default=None, max_length=30)
    importance: int | None = Field(default=None, ge=1, le=5)
    ttl_seconds: int | None = Field(default=None, ge=1, le=31536000)

    @field_validator("value", "importance")
    @classmethod
    def reject_null_required_updates(cls, value: object) -> object:
        """Не позволяет превратить обязательное поле памяти в неявный no-op."""
        if value is None:
            raise ValueError("Поле не может быть null.")
        return value

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        """Пустой список удаляет теги; null не подменяет отсутствие поля в PATCH."""
        if value is None:
            raise ValueError("Для удаления тегов передайте пустой список.")
        tags = [tag.strip() for tag in value]
        if any(not tag or len(tag) > 100 for tag in tags):
            raise ValueError(
                "Теги должны быть непустыми строками длиной до 100 символов."
            )
        return tags


class IncidentInput(BaseModel):
    """Инцидент привязан к текущему пользователю и выбранному диалогу."""

    model_config = ConfigDict(extra="forbid")
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=12000)
    priority: IncidentPriority = "medium"
    component: str | None = Field(default=None, max_length=200)


class IncidentUpdate(BaseModel):
    """Ограничивает переход известными статусами инженерного инцидента."""

    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, min_length=1, max_length=12000)
    status: IncidentStatus | None = None
    priority: IncidentPriority | None = None
    component: str | None = Field(default=None, max_length=200)

    @field_validator("title", "description", "status", "priority")
    @classmethod
    def reject_null_fields(cls, value: object) -> object:
        """Не позволяет обязательным полям стать null через частичное обновление."""
        if value is None:
            raise ValueError("Поле не может быть null.")
        return value


class MemoryContext(BaseModel):
    """Сохранённый контекст диалога без запуска модели или runner."""

    session_id: str
    messages: list[ConversationMessage]
    summary: MemoryRecord | None = None
    updated_at: str | None = None
    max_history_messages: int


class ProjectDetail(BaseModel):
    """Карточка проекта с постраничными задачами и агрегированными статусами."""

    project: MemoryRecord
    tasks: ResourcePage[MemoryRecord]
    status_counts: dict[str, int]


class SearchInput(BaseModel):
    """Тестовый retrieval использует тот же embedding-профиль, что активный RAG."""

    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


class BrowserError(BaseModel):
    """Телеметрия принимает классификацию ошибки, но не текст диалога или токены."""

    model_config = ConfigDict(extra="forbid")
    category: str = Field(pattern=r"^[a-z_]{1,40}$")
    route: str = Field(pattern=r"^[a-z_-]{1,60}$")
    request_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")


def install_resource_routes(
    app: FastAPI, config, service: OperationService, require_permission, authenticate
) -> None:
    """Добавляет маршруты поверх существующих store и tool-функций, сохраняя RBAC."""

    def enabled() -> None:
        """Web-ресурсы доступны только при включённом persistent web runtime."""
        if not config.web.enabled:
            raise HTTPException(503, "Web API отключён.")

    router = APIRouter(prefix="/v1", dependencies=[Depends(enabled)])

    def owner(request: Request, user_id: str | None = None) -> str:
        """Администратор может явно выбрать user_id; остальные работают со своим."""
        principal = request.state.principal
        user_id = user_id or principal.subject
        AuthManager(config.security).enforce_user_scope(principal, user_id)
        return user_id

    def operation(request: Request, operation_id: str) -> OperationRecord:
        """Оператор не получает чужие результаты только из-за права запуска операций."""
        principal = request.state.principal
        return service.store.get(
            operation_id,
            None
            if "admin" in principal.roles or "service" in principal.roles
            else principal.subject,
        )

    def audit_mutation(request: Request, *, action: str, resource_id: str) -> None:
        """Фиксирует успешное изменение без передачи значений памяти или запросов."""
        audit_store = getattr(request.app.state.runtime, "security_audit", None)
        if audit_store is None:
            LOGGER.info(
                "Успешное изменение ресурса: action=%s resource_id=%s request_id=%s",
                action,
                resource_id,
                getattr(request.state, "request_id", None),
            )
            return
        principal = request.state.principal
        audit_store.append(
            SecurityAuditEvent(
                event_type="resource_mutation",
                action=action,
                principal_id=principal.subject,
                role=principal.roles[0] if principal.roles else None,
                user_id=owner(request),
                request_id=getattr(request.state, "request_id", None),
                details={"resource_id": resource_id},
            )
        )

    @router.get(
        "/memories",
        response_model=ResourcePage[MemoryRecord],
        tags=["Память"],
        dependencies=[Depends(require_permission(Permission.MEMORY_READ))],
    )
    def memories(
        request: Request,
        user_id: str | None = None,
        cursor: str = "",
        limit: int = Query(50, ge=1, le=200),
        session_id: str | None = Query(default=None, min_length=1, max_length=128),
        scope: str = Query("all", pattern="^(all|global|session)$"),
        memory_type: MemoryType | None = None,
    ) -> ResourcePage[MemoryRecord]:
        """Пагинация выполняется по идентификатору; истёкшая память исключается store-политикой."""
        store = request.app.state.runtime.memory_store
        if scope == "session" and session_id is None:
            raise HTTPException(422, "Для scope=session нужен session_id.")
        records, next_cursor = store.list_page(
            user_id=owner(request, user_id),
            cursor=cursor,
            limit=limit,
            scope=scope,
            session_id=session_id,
            memory_type=memory_type,
        )
        return ResourcePage(items=records, next_cursor=next_cursor)

    @router.post(
        "/memories",
        response_model=MemoryRecord,
        status_code=201,
        tags=["Память"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def save_memory(payload: MemoryInput, request: Request) -> MemoryRecord:
        """Отклоняет секреты перед сохранением факта или предпочтения пользователя."""
        try:
            if normalize_key(payload.key).startswith(
                ("project:", "task:", "session_summary:")
            ):
                raise HTTPException(409, "Ключ зарезервирован для доменного API.")
            record = request.app.state.runtime.memory_store.save(
                user_id=owner(request), source="user", **payload.model_dump()
            )
            audit_mutation(request, action="memory.create", resource_id=record.id)
            return record
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc

    @router.get(
        "/memories/{memory_id}",
        response_model=MemoryRecord,
        tags=["Память"],
        dependencies=[Depends(require_permission(Permission.MEMORY_READ))],
    )
    def memory_detail(memory_id: str, request: Request) -> MemoryRecord:
        """Карточка памяти доступна владельцу; чужая и истёкшая запись дают одинаковый 404."""
        record = request.app.state.runtime.memory_store.get(
            memory_id, user_id=owner(request)
        )
        if record is None:
            raise HTTPException(404, "Память не найдена.")
        return record

    @router.get(
        "/memory/context",
        response_model=MemoryContext,
        tags=["Память"],
        dependencies=[
            Depends(require_permission(Permission.MEMORY_READ)),
            Depends(require_permission(Permission.SESSION_READ)),
        ],
    )
    def memory_context(
        request: Request, session_id: str = Query(min_length=1, max_length=128)
    ) -> MemoryContext:
        """Читает сохранённую историю и сводку без обращения к LLM."""
        store = request.app.state.runtime.memory_store
        user_id = owner(request)
        session = store.get_conversation_session(user_id=user_id, session_id=session_id)
        summary = store.find_by_key(
            user_id=user_id,
            key=f"session_summary:{session_id}",
            memory_type="summary",
            session_id=session_id,
        )
        return MemoryContext(
            session_id=session_id,
            messages=session.messages if session else [],
            summary=summary,
            updated_at=session.updated_at.isoformat() if session else None,
            max_history_messages=config.agent.max_history_messages,
        )

    @router.patch(
        "/memories/{memory_id}",
        response_model=MemoryRecord,
        tags=["Память"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def update_memory(
        memory_id: str, payload: MemoryUpdate, request: Request
    ) -> MemoryRecord:
        """Изменяет только запись проверенного владельца."""
        if not payload.model_fields_set:
            raise HTTPException(422, "Передайте хотя бы одно изменяемое поле.")
        store = request.app.state.runtime.memory_store
        if not payload.model_fields_set:
            raise HTTPException(422, "Передайте хотя бы одно изменяемое поле.")
        current = store.get(memory_id, user_id=owner(request))
        if current is None:
            raise HTTPException(404, "Память не найдена.")
        if current.metadata.get("entity") in {"project", "task"}:
            raise HTTPException(409, "Доменные записи изменяются через API проектов.")
        if (
            current.memory_type == "summary"
            and "value" in payload.model_fields_set
            and len(payload.value or "") > config.agent.max_summary_chars
        ):
            raise HTTPException(422, "Сводка превышает допустимый размер.")
        try:
            changes = payload.model_dump(exclude_unset=True)
            metadata = dict(current.metadata)
            metadata.setdefault("original_source", current.source)
            metadata.update({"updated_via": "web", "last_modified_by": owner(request)})
            changes["metadata"] = metadata
            record = store.update(memory_id, user_id=owner(request), **changes)
            audit_mutation(request, action="memory.update", resource_id=record.id)
            return record
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc

    @router.delete(
        "/memories/{memory_id}",
        status_code=204,
        tags=["Память"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def delete_memory(memory_id: str, request: Request) -> None:
        """Чужой UUID не позволяет удалить запись другого пользователя."""
        store = request.app.state.runtime.memory_store
        current = store.get(memory_id, user_id=owner(request))
        if current is not None and current.metadata.get("entity") in {
            "project",
            "task",
        }:
            raise HTTPException(409, "Доменные записи удаляются через API проектов.")
        if not store.delete(memory_id, user_id=owner(request)):
            raise HTTPException(404, "Память не найдена.")
        audit_mutation(request, action="memory.delete", resource_id=memory_id)

    @router.get(
        "/incidents",
        response_model=ResourcePage[IncidentRecord],
        tags=["Инциденты"],
        dependencies=[Depends(require_permission(Permission.INCIDENT_READ))],
    )
    def incidents(
        request: Request,
        cursor: str = "",
        limit: int = Query(50, ge=1, le=200),
        incident_status: IncidentStatus | None = None,
    ) -> ResourcePage[IncidentRecord]:
        """Возвращает стабильную страницу инцидентов текущего инженера."""
        store = request.app.state.runtime.incident_store
        sql, args = (
            "SELECT * FROM incidents WHERE user_id = ? AND id > ?",
            [owner(request), cursor],
        )
        if incident_status:
            sql += " AND status = ?"
            args.append(incident_status)
        with store.database.connection(store.path) as conn:
            rows = conn.execute(
                sql + " ORDER BY id LIMIT ?", [*args, limit + 1]
            ).fetchall()
        records = [store.get(row["id"], user_id=owner(request)) for row in rows[:limit]]
        return ResourcePage(
            items=records,
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    @router.get(
        "/incidents/{incident_id}",
        response_model=IncidentRecord,
        tags=["Инциденты"],
        dependencies=[Depends(require_permission(Permission.INCIDENT_READ))],
    )
    def incident(incident_id: str, request: Request) -> IncidentRecord:
        """Карточка инцидента проверяет владельца на сервере."""
        record = request.app.state.runtime.incident_store.get(
            incident_id, user_id=owner(request)
        )
        if record is None:
            raise HTTPException(404, "Инцидент не найден.")
        return record

    @router.post(
        "/incidents",
        response_model=IncidentRecord,
        status_code=201,
        tags=["Инциденты"],
        dependencies=[Depends(require_permission(Permission.INCIDENT_WRITE))],
    )
    def create_incident(payload: IncidentInput, request: Request) -> IncidentRecord:
        """Создаёт инцидент тем же доменным сервисом, что инженерный tool."""
        try:
            record = request.app.state.runtime.incident_store.create(
                user_id=owner(request),
                session_id=payload.session_id or str(uuid4()),
                **payload.model_dump(exclude={"session_id"}),
            )
            audit_mutation(request, action="incident.create", resource_id=record.id)
            return record
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc

    @router.patch(
        "/incidents/{incident_id}",
        response_model=IncidentRecord,
        tags=["Инциденты"],
        dependencies=[Depends(require_permission(Permission.INCIDENT_WRITE))],
    )
    def update_incident(
        incident_id: str, payload: IncidentUpdate, request: Request
    ) -> IncidentRecord:
        """Не создаёт отсутствующую запись при ошибке идентификатора."""
        if not payload.model_fields_set:
            raise HTTPException(422, "Передайте хотя бы одно изменяемое поле.")
        try:
            record = request.app.state.runtime.incident_store.update(
                incident_id,
                user_id=owner(request),
                **payload.model_dump(exclude_unset=True),
            )
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc
        if record is None:
            raise HTTPException(404, "Инцидент не найден.")
        audit_mutation(request, action="incident.update", resource_id=record.id)
        return record

    @router.delete(
        "/incidents/{incident_id}",
        status_code=204,
        tags=["Инциденты"],
        dependencies=[Depends(require_permission(Permission.INCIDENT_WRITE))],
    )
    def delete_incident(incident_id: str, request: Request) -> None:
        """Удаляет инцидент владельца и фиксирует успешную операцию в аудите."""
        if not request.app.state.runtime.incident_store.delete(
            incident_id, user_id=owner(request)
        ):
            raise HTTPException(404, "Инцидент не найден.")
        audit_mutation(request, action="incident.delete", resource_id=incident_id)

    def project_record(request: Request, project_id: str) -> MemoryRecord:
        """Возвращает только актуальный проект владельца, не принимая задачу за проект."""
        record = request.app.state.runtime.memory_store.get(
            project_id, user_id=owner(request)
        )
        if record is None or record.metadata.get("entity") != "project":
            raise HTTPException(404, "Проект не найден.")
        return record

    def task_record(request: Request, project_id: str, task_id: str) -> MemoryRecord:
        """Проверяет одновременно владельца, тип записи и принадлежность задаче проекта."""
        record = request.app.state.runtime.memory_store.get(
            task_id, user_id=owner(request)
        )
        if (
            record is None
            or record.metadata.get("entity") != "task"
            or record.metadata.get("project_id") != project_id
        ):
            raise HTTPException(404, "Задача не найдена.")
        return record

    @router.post(
        "/projects",
        response_model=MemoryRecord,
        status_code=201,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def create_project(payload: CreateProjectInput, request: Request) -> MemoryRecord:
        """Создаёт проект с неизменяемым названием."""
        try:
            record = save_project(
                request.app.state.runtime.memory_store,
                user_id=owner(request),
                payload=payload,
            )
        except DomainConflictError as exc:
            raise HTTPException(409, public_text(str(exc))) from exc
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc
        audit_mutation(request, action="project.create", resource_id=record.id)
        return record

    @router.post(
        "/projects/{project_id}/tasks",
        response_model=MemoryRecord,
        status_code=201,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def create_task(
        project_id: str, payload: TaskInput, request: Request
    ) -> MemoryRecord:
        """Создаёт задачу в существующем проекте владельца."""
        project = project_record(request, project_id)
        try:
            record = save_task(
                request.app.state.runtime.memory_store,
                user_id=owner(request),
                project=project,
                payload=payload,
            )
        except DomainConflictError as exc:
            raise HTTPException(409, public_text(str(exc))) from exc
        except DomainParentNotFoundError as exc:
            raise HTTPException(404, "Проект не найден.") from exc
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc
        audit_mutation(request, action="task.create", resource_id=record.id)
        return record

    @router.patch(
        "/projects/{project_id}",
        response_model=MemoryRecord,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def update_project(
        project_id: str, payload: UpdateProjectInput, request: Request
    ) -> MemoryRecord:
        """Изменяет цель или срок существующего проекта."""
        project = project_record(request, project_id)
        try:
            record = change_project(
                request.app.state.runtime.memory_store,
                user_id=owner(request),
                project=project,
                payload=payload,
            )
        except KeyError as exc:
            raise HTTPException(404, "Проект не найден.") from exc
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc
        audit_mutation(request, action="project.update", resource_id=record.id)
        return record

    @router.delete(
        "/projects/{project_id}",
        status_code=204,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def delete_project(project_id: str, request: Request) -> None:
        """Атомарно удаляет проект и все его задачи одного владельца."""
        project_record(request, project_id)
        if not request.app.state.runtime.memory_store.delete_project_with_tasks(
            user_id=owner(request), project_id=project_id
        ):
            raise HTTPException(404, "Проект не найден.")
        audit_mutation(request, action="project.delete", resource_id=project_id)

    @router.patch(
        "/projects/{project_id}/tasks/{task_id}",
        response_model=MemoryRecord,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def update_task(
        project_id: str, task_id: str, payload: UpdateTaskInput, request: Request
    ) -> MemoryRecord:
        """Изменяет статус, срок или ответственного только у задачи этого проекта."""
        project_record(request, project_id)
        task = task_record(request, project_id, task_id)
        try:
            record = change_task(
                request.app.state.runtime.memory_store,
                user_id=owner(request),
                task=task,
                payload=payload,
            )
        except (KeyError, DomainParentNotFoundError) as exc:
            raise HTTPException(404, "Проект не найден.") from exc
        except ValueError as exc:
            raise HTTPException(422, public_text(str(exc))) from exc
        audit_mutation(request, action="task.update", resource_id=record.id)
        return record

    @router.delete(
        "/projects/{project_id}/tasks/{task_id}",
        status_code=204,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_WRITE))],
    )
    def delete_task(project_id: str, task_id: str, request: Request) -> None:
        """Удаляет только задачу, принадлежащую указанному проекту владельца."""
        project_record(request, project_id)
        task_record(request, project_id, task_id)
        request.app.state.runtime.memory_store.delete(task_id, user_id=owner(request))
        audit_mutation(request, action="task.delete", resource_id=task_id)

    @router.get(
        "/projects",
        response_model=ResourcePage[MemoryRecord],
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_READ))],
    )
    def projects(
        request: Request, cursor: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> ResourcePage[MemoryRecord]:
        """Возвращает только записи проектов, исключая задачи и обычную память."""
        items, next_cursor = request.app.state.runtime.memory_store.list_entity(
            user_id=owner(request), entity="project", cursor=cursor, limit=limit
        )
        return ResourcePage(items=items, next_cursor=next_cursor)

    @router.get(
        "/projects/{project_id}",
        response_model=ProjectDetail,
        tags=["Проекты"],
        dependencies=[Depends(require_permission(Permission.MEMORY_READ))],
    )
    def project_detail(
        project_id: str,
        request: Request,
        cursor: str = "",
        limit: int = Query(50, ge=1, le=200),
    ) -> ProjectDetail:
        """Возвращает проект, страницу его задач и количество задач по статусам."""
        project = project_record(request, project_id)
        store = request.app.state.runtime.memory_store
        tasks, next_cursor = store.list_entity(
            user_id=owner(request),
            entity="task",
            parent_id=project_id,
            cursor=cursor,
            limit=limit,
        )
        counts = store.count_entity_statuses(
            user_id=owner(request), entity="task", parent_id=project_id
        )
        return ProjectDetail(
            project=project,
            tasks=ResourcePage(items=tasks, next_cursor=next_cursor),
            status_counts=counts,
        )

    @router.get(
        "/multi-agent/runs",
        response_model=ResourcePage[dict[str, Any]],
        tags=["Мультиагентная система"],
        dependencies=[Depends(require_permission(Permission.RUN_READ))],
    )
    def runs(
        request: Request, cursor: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> ResourcePage[dict[str, Any]]:
        """Находит сохранённые запуски после перезапуска API с фильтрацией владельца."""
        exporter = MultiAgentExporter(config.multi_agent.output_dir)
        records = []
        for directory in sorted(config.multi_agent.output_dir.glob("*")):
            if directory.name <= cursor or not directory.is_dir():
                continue
            try:
                data = exporter.load_result(directory.name)
            except (ValueError, OSError):
                continue
            if data and data.get("user_id") == owner(request):
                records.append(public_data(data))
                if len(records) > limit:
                    break
        return ResourcePage(
            items=records[:limit],
            next_cursor=records[limit - 1]["run_id"] if len(records) > limit else None,
        )

    @router.get(
        "/operations/profiles",
        response_model=list[PublicProfile],
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def profiles() -> list[PublicProfile]:
        """Возвращает зарегистрированные действия и реальную готовность worker."""
        return service.public_profiles()

    @router.get(
        "/orchestration/jobs",
        response_model=ResourcePage[JobRecord],
        tags=["Оркестрация"],
        dependencies=[Depends(require_permission(Permission.ORCHESTRATION_READ))],
    )
    def jobs(
        request: Request, cursor: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> ResourcePage[JobRecord]:
        """Отображает также задания, поставленные через CLI, с текущими broker-статусами."""
        orchestration = request.app.state.runtime.orchestration_service
        if orchestration is None:
            raise HTTPException(503, "Оркестрация отключена.")
        records = orchestration.store.list_for_user(
            owner(request), after=cursor, limit=limit + 1
        )
        return ResourcePage(
            items=records[:limit],
            next_cursor=records[limit - 1].job.id if len(records) > limit else None,
        )

    @router.get(
        "/operations",
        response_model=OperationPage,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def operations(
        request: Request,
        cursor: str | None = None,
        limit: int = Query(50, ge=1, le=200),
        operation_status: str | None = None,
    ) -> OperationPage:
        """Список операций сохраняется независимо от вкладки браузера."""
        return service.store.list(
            owner(request), limit=limit, cursor=cursor, status=operation_status
        )

    @router.post(
        "/operations",
        response_model=OperationRecord,
        status_code=202,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_WRITE))],
    )
    def submit(payload: OperationRequest, request: Request) -> OperationRecord:
        """Создаёт ровно одну операцию для пары владелец/ключ идемпотентности."""
        profile = service.catalog().get(payload.profile)
        if profile is not None and profile.kind in {"multi-agent", "agent-compare"}:
            AuthManager(config.security).authorize(
                request.state.principal, Permission.CHAT
            )
        try:
            return service.submit(owner(request), payload)
        except ValueError:
            raise HTTPException(
                422, "Параметры не соответствуют конфигурации операции."
            ) from None

    @router.get(
        "/operations/{operation_id}",
        response_model=OperationRecord,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def get_operation(operation_id: str, request: Request) -> OperationRecord:
        """Состояние читается из БД, а не из памяти HTTP worker."""
        return operation(request, operation_id)

    @router.delete(
        "/operations/{operation_id}",
        response_model=OperationRecord,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_WRITE))],
    )
    def cancel(operation_id: str, request: Request) -> OperationRecord:
        """Отмена отмечается в БД и обрабатывается владельцем процесса."""
        record = operation(request, operation_id)
        return service.store.cancel(operation_id, record.user_id)

    @router.get(
        "/operations/{operation_id}/artifacts",
        response_model=list[ArtifactRecord],
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def artifacts(operation_id: str, request: Request) -> list[ArtifactRecord]:
        """Список опубликованных результатов доступен только владельцу запуска."""
        operation(request, operation_id)
        return service.artifacts(operation_id)

    @router.get(
        "/operations/{operation_id}/artifacts/{artifact_id}",
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def download_artifact(operation_id: str, artifact_id: str, request: Request):
        """Артефакт отдаётся как скачивание, а HTML не исполняется на origin приложения."""
        operation(request, operation_id)
        path = service.artifact(operation_id, artifact_id)
        if path.name == "manifest.json":
            # Machine-readable файлы корпуса остаются побайтно исходными. Только
            # диагностический manifest выдаётся без серверных настроек и DSN.
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.pop("config", None)
            return JSONResponse(
                data,
                headers={
                    "Content-Disposition": 'attachment; filename="manifest.json"',
                    "X-Content-Type-Options": "nosniff",
                },
            )
        return FileResponse(
            path,
            filename=path.name,
            media_type="application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @router.get(
        "/operations/{operation_id}/preview/{artifact_id}",
        response_model=ArtifactPreview,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def preview_artifact(
        operation_id: str,
        artifact_id: str,
        request: Request,
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=200),
    ) -> ArtifactPreview:
        """JSONL читается построчно, поэтому просмотр embedding-корпуса не загружает его целиком."""
        operation(request, operation_id)
        path = service.artifact(operation_id, artifact_id)
        if path.suffix == ".jsonl":
            import itertools

            with path.open(encoding="utf-8") as stream:
                rows = [
                    public_data(json.loads(line))
                    for line in itertools.islice(stream, offset, offset + limit + 1)
                ]
            return ArtifactPreview(
                items=rows[:limit],
                next_offset=offset + limit if len(rows) > limit else None,
            )
        if path.suffix == ".json" and path.stat().st_size <= 2_000_000:
            data = json.loads(path.read_text(encoding="utf-8"))
            if path.name == "manifest.json" and isinstance(data, dict):
                data.pop("config", None)
            return ArtifactPreview(data=public_data(data))
        raise HTTPException(413, "Для этого файла используйте скачивание.")

    @router.get(
        "/operations/{operation_id}/logs",
        response_model=OperationLog,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def logs(
        operation_id: str, request: Request, offset: int = Query(0, ge=0)
    ) -> OperationLog:
        """Отдаёт ограниченный блок сохранённого журнала с курсором в байтах."""
        operation(request, operation_id)
        path = service.job_dir(operation_id) / "execution.log"
        if not path.exists():
            return OperationLog(text="", next_offset=offset)
        with path.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(65536)
            next_offset = stream.tell()
        return OperationLog(
            text=public_text(data.decode("utf-8", errors="replace")),
            next_offset=next_offset,
        )

    @router.get(
        "/knowledge/status",
        response_model=KnowledgeStatus,
        tags=["База знаний"],
        dependencies=[Depends(require_permission(Permission.KNOWLEDGE_READ))],
    )
    def status(request: Request) -> KnowledgeStatus:
        """Диагностирует текущий RAG без запуска embedding или нового подключения."""
        return knowledge_status(request.app.state.runtime.rag_runtime)

    @router.get(
        "/knowledge/sources",
        response_model=list[SourceRecord],
        tags=["База знаний"],
        dependencies=[Depends(require_permission(Permission.KNOWLEDGE_READ))],
    )
    def sources(
        request: Request, after: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> list[SourceRecord]:
        """Возвращает только исходники текущего пользователя."""
        return service.sources(owner(request), after=after, limit=limit)

    @router.post(
        "/knowledge/sources",
        response_model=SourceRecord,
        status_code=201,
        tags=["База знаний"],
        dependencies=[Depends(require_permission(Permission.KNOWLEDGE_WRITE))],
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                },
            }
        },
    )
    async def upload(
        request: Request, filename: str = Query(min_length=1, max_length=160)
    ) -> SourceRecord:
        """Лимит проверяется при чтении потока, включая запрос без Content-Length."""
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > config.web.upload_max_bytes:
                raise HTTPException(413, "Файл превышает лимит загрузки.")
            chunks.append(chunk)
        record = service.add_source(owner(request), filename, b"".join(chunks))
        audit_mutation(request, action="knowledge.source.create", resource_id=record.id)
        return record

    @router.get(
        "/knowledge/sources/{source_id}/metadata",
        response_model=SourceRecord,
        tags=["База знаний"],
        dependencies=[Depends(require_permission(Permission.KNOWLEDGE_READ))],
    )
    def get_source_metadata(source_id: str, request: Request) -> SourceRecord:
        """Возвращает карточку только принадлежащего пользователю источника."""
        record = source_metadata(source_id, owner(request), service)
        if record is None:
            raise HTTPException(404, "Источник не найден.")
        return record

    @router.get(
        "/knowledge/sources/{source_id}",
        tags=["База знаний"],
        dependencies=[Depends(require_permission(Permission.KNOWLEDGE_READ))],
    )
    def download_source(source_id: str, request: Request):
        """Проверяет hash источника перед скачиванием."""
        record, path = service.source(source_id, owner(request))
        return FileResponse(
            path,
            filename=record.name,
            media_type="application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @router.delete(
        "/knowledge/sources/{source_id}",
        status_code=204,
        tags=["База знаний"],
        dependencies=[Depends(require_permission(Permission.KNOWLEDGE_WRITE))],
    )
    def delete_source(source_id: str, request: Request) -> None:
        """Не удаляет исходник, пока worker использует его для подготовки корпуса."""
        service.delete_source(source_id, owner(request))
        audit_mutation(request, action="knowledge.source.delete", resource_id=source_id)

    @router.post(
        "/knowledge/search",
        response_model=KnowledgeSearchResult,
        tags=["База знаний"],
        dependencies=[
            Depends(require_permission(Permission.KNOWLEDGE_READ)),
            Depends(require_permission(Permission.CHAT)),
        ],
    )
    def search(payload: SearchInput, request: Request) -> KnowledgeSearchResult:
        """Поиск вызывает только configured embedding-провайдер и проходит лимит платных запросов."""
        result = request.app.state.runtime.rag_runtime.retrieve(
            payload.query, top_k=payload.top_k
        )
        citations = [
            KnowledgeCitation.model_validate(
                {
                    **citation.model_dump(mode="json"),
                    "source_id": source_id_for_citation(
                        citation.source, owner(request), service
                    ),
                }
            )
            for citation in result.citations
        ]
        return KnowledgeSearchResult.model_validate(
            public_data(result.model_dump(mode="json", exclude={"citations"}))
            | {
                "citations": [
                    public_data(item.model_dump(mode="json")) for item in citations
                ]
            }
        )

    @router.get(
        "/integrations", tags=["Приложение"], dependencies=[Depends(authenticate)]
    )
    def integrations() -> dict[str, Any]:
        """Возвращает безопасный каталог подключений без адресов с credentials."""
        return {
            "llm": {"provider": config.agent.provider, "model": config.agent.model},
            "tools": config.tools.enabled,
            "mcp": [
                {"name": server.name, "transport": server.transport}
                for server in config.tools.mcp_servers
            ],
            "roles": config.multi_agent.role_llm_profiles,
            "configuration_mode": "server_profiles",
        }

    @router.post(
        "/telemetry/browser",
        status_code=204,
        tags=["Состояние"],
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def browser_error(payload: BrowserError) -> None:
        """Сохраняет диагностический код и связь с запросом без произвольного текста клиента."""
        LOGGER.warning(
            "Ошибка web-клиента: %s, страница %s",
            payload.category,
            payload.route,
            extra={"event": "browser_error", "request_id": payload.request_id},
        )

    app.include_router(router)
    from agent_app.service.agent_operations import install_agent_operation_routes

    install_agent_operation_routes(app, config, service, require_permission)
