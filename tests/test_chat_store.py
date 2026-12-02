"""Проверки постоянного UI-архива диалогов без вызовов внешних API."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from agent_app.database import DatabaseRuntime
from agent_app.guardrails.models import HumanReviewRecord
from agent_app.guardrails.reviews import HumanReviewStore
from agent_app.service.chat_routes import install_chat_routes
from agent_app.service.chat_store import ChatStore
from agent_app.service.web_config import WebConfig


@pytest.fixture
def chat_store(tmp_path):
    """Создаёт отдельный SQLite-архив для каждого теста."""
    database = DatabaseRuntime(backend="sqlite")
    config = WebConfig(sqlite_path=tmp_path / "web.sqlite")
    store = ChatStore(database, config)
    store.initialize()
    yield store
    database.close()


def response(owner: str, session_id: str, request_id: str, answer: str = "Готово"):
    """Формирует полный минимальный ChatResponse для завершения хода."""
    return {
        "answer": answer,
        "user_id": owner,
        "session_id": session_id,
        "tool_calls": ["knowledge_search"],
        "citations": [
            {
                "reference": "[1]",
                "point_id": "point-1",
                "chunk_id": "chunk-1",
                "source": "guide.md",
                "score": 0.95,
                "excerpt": "Публичный фрагмент",
            }
        ],
        "retrieval": {
            "status": "ok",
            "retrieved_count": 5,
            "used_count": 1,
            "context_tokens": 120,
        },
        "request_id": request_id,
        "duration_ms": 12.5,
        "guardrail_action": "allow",
        "review_id": None,
    }


def test_begin_turn_is_atomic_and_deduplicates_same_message(chat_store):
    """Одинаковый UUID создаёт один ход, а второй prompt получает конфликт."""
    conversation = chat_store.create("alice", "Инцидент")
    message_id = uuid4()

    def duplicate(_index):
        """Повторяет одну и ту же заявку из разных потоков с неизменным идентификатором сообщения."""
        return chat_store.begin_turn(
            user_id="alice",
            session_id=conversation.id,
            message_id=message_id,
            message="Проверь API",
            request_id="request-1",
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(duplicate, range(8)))
    assert {str(record.message_id) for record, _created in results} == {str(message_id)}
    assert sum(created for _record, created in results) == 1
    assert chat_store.detail("alice", conversation.id).active_turn == str(message_id)

    with pytest.raises(HTTPException) as conflict:
        chat_store.begin_turn(
            user_id="alice",
            session_id=conversation.id,
            message_id=uuid4(),
            message="Другой одновременный запрос",
            request_id="request-2",
        )
    assert conflict.value.status_code == 409

    with pytest.raises(HTTPException) as changed_duplicate:
        chat_store.begin_turn(
            user_id="alice",
            session_id=conversation.id,
            message_id=message_id,
            message="Изменённый запрос",
            request_id="request-1",
        )
    assert changed_duplicate.value.status_code == 409

    race_conversation = chat_store.create("alice", "Гонка")

    def competing(index):
        """Пытается начать отдельный ход в общем диалоге и возвращает код исхода."""
        try:
            _record, created = chat_store.begin_turn(
                user_id="alice",
                session_id=race_conversation.id,
                message_id=uuid4(),
                message=f"Запрос {index}",
                request_id=f"race-{index}",
            )
            return 201 if created else 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(competing, range(2)))
    assert sorted(statuses) == [201, 409]


def test_finish_retains_full_response_once_and_does_not_create_llm_history(
    chat_store, tmp_path
):
    """UI-архив сохраняет полный ответ, не создавая и не расширяя LLM buffer."""
    conversation = chat_store.create("alice")
    message_id, request_id = uuid4(), "request-full"
    chat_store.begin_turn(
        user_id="alice",
        session_id=conversation.id,
        message_id=message_id,
        message="Нужен полный результат",
        request_id=request_id,
    )
    payload = response(
        "alice",
        str(conversation.id),
        request_id,
        answer="Результат C:\\Users\\user\\secret.txt token=private",
    )
    first = chat_store.finish_turn("alice", message_id, payload)
    second = chat_store.finish_turn("alice", message_id, payload)

    assert first == second
    assert first.response is not None
    assert first.response["tool_calls"] == ["knowledge_search"]
    assert first.response["citations"][0]["chunk_id"] == "chunk-1"
    assert "C:\\Users\\user" not in first.response["answer"]
    detail = chat_store.detail("alice", conversation.id)
    assert [message.role for message in detail.messages] == ["user", "assistant"]
    assert detail.messages[-1].response is not None
    assert detail.messages[-1].response.retrieval.context_tokens == 120
    assert not (tmp_path / "memory.sqlite").exists()


def test_owner_scope_delete_guard_and_pagination(chat_store):
    """Курсоры изолированы владельцем, сообщения идут по возрастанию времени."""
    conversations = [
        chat_store.create("alice", f"Диалог {index}") for index in range(3)
    ]
    foreign = chat_store.create("bob", "Чужой")
    page = chat_store.list("alice", limit=2)
    assert len(page.items) == 2
    assert page.next_cursor is not None
    older = chat_store.list("alice", limit=2, cursor=page.next_cursor)
    assert len(older.items) == 1
    assert {item.id for item in page.items + older.items} == {
        item.id for item in conversations
    }

    with pytest.raises(HTTPException) as hidden:
        chat_store.detail("alice", foreign.id)
    assert hidden.value.status_code == 404
    with pytest.raises(HTTPException) as foreign_cursor:
        chat_store.list("alice", cursor=str(foreign.id))
    assert foreign_cursor.value.status_code == 404

    target = conversations[0]
    pending_id = uuid4()
    chat_store.begin_turn(
        user_id="alice",
        session_id=target.id,
        message_id=pending_id,
        message="Активный запрос",
        request_id="request-pending",
    )
    with pytest.raises(HTTPException) as active:
        chat_store.delete("alice", target.id)
    assert active.value.status_code == 409
    chat_store.fail_turn("alice", pending_id)
    chat_store.delete("alice", target.id)
    with pytest.raises(HTTPException) as deleted:
        chat_store.detail("alice", target.id)
    assert deleted.value.status_code == 404


def test_message_cursor_returns_older_messages_in_ascending_order(chat_store):
    """Страница detail содержит последние записи и позволяет читать более старые."""
    conversation = chat_store.create("alice")
    for index in range(3):
        message_id = uuid4()
        request_id = f"request-{index}"
        chat_store.begin_turn(
            user_id="alice",
            session_id=conversation.id,
            message_id=message_id,
            message=f"Вопрос {index}",
            request_id=request_id,
        )
        chat_store.finish_turn(
            "alice",
            message_id,
            response("alice", str(conversation.id), request_id, f"Ответ {index}"),
        )

    latest = chat_store.detail("alice", conversation.id, limit=3)
    assert [item.content for item in latest.messages] == [
        "Ответ 1",
        "Вопрос 2",
        "Ответ 2",
    ]
    assert latest.next_cursor is not None
    older = chat_store.detail(
        "alice", conversation.id, limit=3, cursor=latest.next_cursor
    )
    assert [item.content for item in older.messages] == [
        "Вопрос 0",
        "Ответ 0",
        "Вопрос 1",
    ]


def test_first_message_sets_only_default_title_and_foreign_message_id_is_hidden(
    chat_store,
):
    """Первый prompt даёт короткий заголовок, а чужой UUID не раскрывается конфликтом."""
    automatic = chat_store.create("alice")
    phrase = "  Проверь   состояние API " + "после обновления " * 10
    chat_store.begin_turn(
        user_id="alice",
        session_id=automatic.id,
        message_id=uuid4(),
        message=phrase,
        request_id="automatic-title",
    )
    title = chat_store.detail("alice", automatic.id).conversation.title
    assert title == " ".join(phrase.split())[:100]
    assert len(title) <= 100

    custom = chat_store.create("alice", "Заданный заголовок")
    chat_store.begin_turn(
        user_id="alice",
        session_id=custom.id,
        message_id=uuid4(),
        message="Этот текст не должен стать заголовком",
        request_id="custom-title",
    )
    assert (
        chat_store.detail("alice", custom.id).conversation.title == "Заданный заголовок"
    )

    bob = chat_store.create("bob")
    foreign_message_id = uuid4()
    chat_store.begin_turn(
        user_id="bob",
        session_id=bob.id,
        message_id=foreign_message_id,
        message="Закрытый запрос",
        request_id="bob-request",
    )
    alice = chat_store.create("alice")
    with pytest.raises(HTTPException) as hidden:
        chat_store.begin_turn(
            user_id="alice",
            session_id=alice.id,
            message_id=foreign_message_id,
            message="Закрытый запрос",
            request_id="alice-request",
        )
    assert hidden.value.status_code == 404


def test_review_status_is_scoped_and_does_not_expose_candidate(chat_store, tmp_path):
    """Review endpoint использует точечные owner-запросы и возвращает только статус."""
    conversation = chat_store.create("alice")
    message_id, request_id, review_id = uuid4(), "review-request", uuid4()
    chat_store.begin_turn(
        user_id="alice",
        session_id=conversation.id,
        message_id=message_id,
        message="Проверь ответ",
        request_id=request_id,
    )
    payload = response("alice", str(conversation.id), request_id)
    payload["review_id"] = str(review_id)
    chat_store.finish_turn("alice", message_id, payload)
    assert chat_store.has_review("alice", conversation.id, review_id)
    assert not chat_store.has_review("bob", conversation.id, review_id)

    review_store = HumanReviewStore(tmp_path / "reviews.sqlite")
    review_store.create(
        HumanReviewRecord(
            id=str(review_id),
            user_id="alice",
            session_id=str(conversation.id),
            prompt="Приватный запрос",
            answer="Приватный candidate answer",
            reason="policy",
        )
    )
    assert (
        review_store.get(
            str(review_id), user_id="alice", session_id=str(conversation.id)
        )
        is not None
    )
    assert (
        review_store.get(str(review_id), user_id="bob", session_id=str(conversation.id))
        is None
    )

    app = FastAPI()
    app.state.runtime = SimpleNamespace(review_store=review_store)
    config = SimpleNamespace(web=SimpleNamespace(enabled=True))

    def require_permission(_permission):
        """Имитирует авторизацию и задаёт владельца из тестового заголовка."""

        def dependency(request: Request):
            """Назначает владельца запроса по заголовку, по умолчанию от имени Алисы."""
            request.state.principal = SimpleNamespace(
                subject=request.headers.get("X-Test-User", "alice")
            )

        return dependency

    install_chat_routes(app, config, chat_store, require_permission)

    def forbidden_scan(*_args, **_kwargs):
        """Проваливает тест, если маршрут запрашивает общий список проверок или их количество."""
        raise AssertionError("Глобальное сканирование review запрещено")

    review_store.count = forbidden_scan  # type: ignore[method-assign]
    review_store.list = forbidden_scan  # type: ignore[method-assign]
    with TestClient(app) as client:
        loaded = client.get(f"/v1/conversations/{conversation.id}/reviews/{review_id}")
        assert loaded.status_code == 200
        assert loaded.json()["status"] == "pending"
        assert loaded.json()["decided_at"] is None
        assert set(loaded.json()) == {
            "id",
            "status",
            "created_at",
            "decided_at",
            "comment",
        }
        assert "Приватный" not in loaded.text
        denied = client.get(
            f"/v1/conversations/{conversation.id}/reviews/{review_id}",
            headers={"X-Test-User": "bob"},
        )
        assert denied.status_code == 404
    review_store.close()
