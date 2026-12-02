"""HTTP-маршруты пользовательского архива диалогов."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response

from agent_app.service.auth import Permission
from agent_app.service.chat_store import (
    ChatStore,
    ConversationCreate,
    ConversationDetail,
    ConversationPage,
    ConversationReviewStatus,
    ConversationSummary,
)
from agent_app.service.operations import public_text


def install_chat_routes(
    app: FastAPI, config, store: ChatStore, require_permission
) -> None:
    """Устанавливает owner-scoped маршруты архива до tenant catch-all."""

    def enabled() -> None:
        """Не публикует архив, когда постоянный web runtime отключён."""
        if not config.web.enabled:
            raise HTTPException(503, "Web API отключён.")

    router = APIRouter(
        prefix="/v1/conversations", tags=["Диалог"], dependencies=[Depends(enabled)]
    )

    @router.post(
        "",
        response_model=ConversationSummary,
        status_code=201,
        summary="Создать диалог",
    )
    def create_conversation(
        payload: ConversationCreate,
        request: Request,
        _=Depends(require_permission(Permission.CHAT)),
    ) -> ConversationSummary:
        """Создаёт пустой owner-scoped диалог с выбранным заголовком."""
        return store.create(request.state.principal.subject, payload.title)

    @router.get(
        "", response_model=ConversationPage, summary="Список собственных диалогов"
    )
    def list_conversations(
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        cursor: UUID | None = None,
        _=Depends(require_permission(Permission.SESSION_READ)),
    ) -> ConversationPage:
        """Возвращает страницу диалогов аутентифицированного владельца."""
        return store.list(
            request.state.principal.subject,
            limit=limit,
            cursor=str(cursor) if cursor else None,
        )

    @router.get(
        "/{conversation_id}",
        response_model=ConversationDetail,
        summary="История диалога",
    )
    def conversation_detail(
        conversation_id: UUID,
        request: Request,
        limit: int = Query(default=100, ge=1, le=100),
        cursor: UUID | None = None,
        _=Depends(require_permission(Permission.SESSION_READ)),
    ) -> ConversationDetail:
        """Возвращает последние либо более старые сообщения выбранного диалога."""
        return store.detail(
            request.state.principal.subject,
            conversation_id,
            limit=limit,
            cursor=cursor,
        )

    @router.delete(
        "/{conversation_id}", status_code=204, summary="Удалить диалог и его контекст"
    )
    def delete_conversation(
        conversation_id: UUID,
        request: Request,
        _=Depends(require_permission(Permission.SESSION_DELETE)),
    ) -> Response:
        """Удаляет архив и затем очищает короткую runtime-историю той же сессии."""
        owner = request.state.principal.subject
        store.delete(owner, conversation_id)
        runtime = getattr(request.app.state, "runtime", None)
        delete_session = getattr(runtime, "delete_session", None)
        if delete_session is not None:
            delete_session(user_id=owner, session_id=str(conversation_id))
        return Response(status_code=204)

    @router.get(
        "/{conversation_id}/reviews/{review_id}",
        response_model=ConversationReviewStatus,
        summary="Состояние проверки ответа своего диалога",
    )
    def conversation_review(
        conversation_id: UUID,
        review_id: UUID,
        request: Request,
        _=Depends(require_permission(Permission.SESSION_READ)),
    ) -> ConversationReviewStatus:
        """Возвращает только статус review, точечно связанного с owner-диалогом."""
        owner = request.state.principal.subject
        if not store.has_review(owner, conversation_id, review_id):
            raise HTTPException(404, "Проверка не найдена.")
        review_store = getattr(request.app.state.runtime, "review_store", None)
        if review_store is None:
            raise HTTPException(404, "Проверка не найдена.")
        review = review_store.get(
            str(review_id), user_id=owner, session_id=str(conversation_id)
        )
        if review is None:
            raise HTTPException(404, "Проверка не найдена.")
        return ConversationReviewStatus(
            id=UUID(review.id),
            status=review.status,
            created_at=review.created_at.isoformat(),
            decided_at=(
                review.updated_at.isoformat() if review.status != "pending" else None
            ),
            comment=public_text(review.comment) if review.comment else None,
        )

    app.include_router(router)
