"""Типизированные результаты и история фоновых мультиагентных запусков."""

from __future__ import annotations

import json
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from agent_app.multi_agent.exporting import MultiAgentExporter
from agent_app.multi_agent.models import MultiAgentComparisonReport, MultiAgentResponse
from agent_app.service.auth import Permission
from agent_app.service.operation_store import OperationRecord, OperationRequest
from agent_app.service.operations import OperationService, public_data


class AgentOperationResult(BaseModel):
    """Взаимоисключающие результаты двух агентских типов операции."""

    kind: Literal["multi-agent", "agent-compare"]
    result: MultiAgentResponse | None = None
    comparison: MultiAgentComparisonReport | None = None


class MultiAgentHistoryPage(BaseModel):
    """Страница сохранённых ответов с курсором по идентификатору запуска."""

    items: list[MultiAgentResponse]
    next_cursor: str | None = None


def install_agent_operation_routes(
    app, config, service: OperationService, require_permission
):
    """Подключает чтение фоновых результатов с отдельными проверками владельца и прав."""

    def enabled() -> None:
        """Не публикует историю и артефакты при отключённом постоянном web runtime."""
        if not config.web.enabled:
            raise HTTPException(503, "Web API отключён.")

    router = APIRouter(prefix="/v1", dependencies=[Depends(enabled)])

    def owner(request: Request) -> str:
        """Привязывает чтение истории к удостоверенному субъекту запроса."""
        return request.state.principal.subject

    @router.post(
        "/agent-operations",
        response_model=OperationRecord,
        status_code=202,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def submit_agent_operation(
        payload: OperationRequest, request: Request
    ) -> OperationRecord:
        """Ставит только зарегистрированный агентский профиль от имени вызывающего."""
        profile = service.catalog().get(payload.profile)
        if profile is None:
            raise HTTPException(422, "Неизвестный профиль операции.")
        if profile.kind not in {"multi-agent", "agent-compare"}:
            raise HTTPException(403, "Этот профиль недоступен через агентский маршрут.")
        try:
            return service.submit(owner(request), payload)
        except ValueError:
            raise HTTPException(
                422, "Параметры не соответствуют конфигурации операции."
            ) from None

    @router.delete(
        "/agent-operations/{operation_id}",
        response_model=OperationRecord,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.CHAT))],
    )
    def cancel_agent_operation(operation_id: str, request: Request) -> OperationRecord:
        """Отменяет только собственный агентский запуск без права на RAG/train операции."""
        record = service.store.get(operation_id, owner(request))
        kind = service.store.definition(record.id)["profile"]["kind"]
        if kind not in {"multi-agent", "agent-compare"}:
            raise HTTPException(404, "Агентская операция не найдена.")
        return service.store.cancel(record.id, record.user_id)

    def load_agent_result(operation_id: str, request: Request) -> AgentOperationResult:
        """Проверяет UUID, владельца, финальное состояние и тип сохранённого JSON."""
        try:
            if str(UUID(operation_id)) != operation_id:
                raise ValueError
        except ValueError:
            raise HTTPException(404, "Операция не найдена.") from None
        record = service.store.get(operation_id, owner(request))
        if record.status not in {"completed", "failed"}:
            raise HTTPException(409, "Результат операции пока недоступен.")
        kind = service.store.definition(record.id)["profile"]["kind"]
        if kind not in {"multi-agent", "agent-compare"}:
            raise HTTPException(404, "Агентский результат не найден.")
        root = (service.job_dir(operation_id) / "artifacts").resolve()
        path = (root / "agent-result.json").resolve()
        if root not in path.parents or not path.is_file() or path.is_symlink():
            raise HTTPException(404, "Агентский результат не найден.")
        try:
            result = AgentOperationResult.model_validate(
                public_data(json.loads(path.read_text(encoding="utf-8")))
            )
        except (ValueError, OSError):
            raise HTTPException(409, "Агентский результат повреждён.") from None
        if result.kind != kind or (result.result is None) == (
            result.comparison is None
        ):
            raise HTTPException(409, "Агентский результат повреждён.")
        if result.result is not None and result.result.user_id != record.user_id:
            raise HTTPException(409, "Агентский результат повреждён.")
        return result

    @router.get(
        "/operations/{operation_id}/agent-result",
        response_model=AgentOperationResult,
        tags=["Операции"],
        dependencies=[Depends(require_permission(Permission.OPERATION_READ))],
    )
    def agent_result(operation_id: str, request: Request) -> AgentOperationResult:
        """Возвращает и частичный результат failed-запуска, но не выполняемого задания."""
        return load_agent_result(operation_id, request)

    def saved_runs(user_id: str) -> list[MultiAgentResponse]:
        """Объединяет CLI-историю и результаты web-очереди без чужих ответов."""
        records: dict[str, MultiAgentResponse] = {}
        root = config.multi_agent.output_dir
        exporter = MultiAgentExporter(root)
        if root.is_dir():
            for directory in root.iterdir():
                if not directory.is_dir() or directory.is_symlink():
                    continue
                try:
                    data = exporter.load_result(directory.name)
                    if data and data.get("user_id") == user_id:
                        response = MultiAgentResponse.model_validate(public_data(data))
                        records[response.run_id] = response
                except (ValueError, OSError):
                    continue
        with service.store.database.connection(service.store.path) as conn:
            rows = conn.execute(
                "SELECT id FROM web_operations WHERE user_id = ? AND status IN ('completed', 'failed') ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        for row in rows:
            root = (service.job_dir(row["id"]) / "artifacts").resolve()
            path = root / "agent-result.json"
            if (
                not path.is_file()
                or path.is_symlink()
                or root not in path.resolve().parents
            ):
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if payload.get("kind") == "multi-agent":
                    response = MultiAgentResponse.model_validate(
                        public_data(payload["result"])
                    )
                    if response.user_id == user_id:
                        records[response.run_id] = response
            except (ValueError, KeyError, TypeError, OSError):
                continue
        return sorted(records.values(), key=lambda item: item.run_id)

    @router.get(
        "/multi-agent/history",
        response_model=MultiAgentHistoryPage,
        tags=["Мультиагентная система"],
        dependencies=[Depends(require_permission(Permission.RUN_READ))],
    )
    def history(
        request: Request, cursor: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> MultiAgentHistoryPage:
        """Листает сохранённые ответы пользователя по стабильному UUID-курсору."""
        page = [item for item in saved_runs(owner(request)) if item.run_id > cursor][
            : limit + 1
        ]
        return MultiAgentHistoryPage(
            items=page[:limit],
            next_cursor=page[limit - 1].run_id if len(page) > limit else None,
        )

    @router.get(
        "/multi-agent/history/{run_id}",
        response_model=MultiAgentResponse,
        tags=["Мультиагентная система"],
        dependencies=[Depends(require_permission(Permission.RUN_READ))],
    )
    def history_item(run_id: str, request: Request) -> MultiAgentResponse:
        """Читает один UUID-запуск без раскрытия чужого результата или пути файла."""
        try:
            if str(UUID(run_id)) != run_id:
                raise ValueError
        except ValueError:
            raise HTTPException(404, "Запуск не найден.") from None
        for item in saved_runs(owner(request)):
            if item.run_id == run_id:
                return item
        raise HTTPException(404, "Запуск не найден.")

    app.include_router(router)
