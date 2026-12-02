"""Интеграционные проверки web-чата через настоящий FastAPI и SQLite."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from agent_app.config import (
    AgentAppConfig,
    AgentConfig,
    AgentSecurityConfig,
    AgentToolsConfig,
    GuardrailsConfig,
    MemoryConfig,
)
from agent_app.database import DatabaseRuntime
from agent_app.guardrails.reviews import HumanReviewStore
from agent_app.models import AgentResponse
from agent_app.service.accounts import AccountStore, UserCreate
from agent_app.service.app import create_app
from agent_app.service.web_config import WebConfig


ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "correct-password-123"


class StubChatRuntime:
    """Заменяет платный runtime детерминированными ответами и настоящим review store."""

    def __init__(self, config: AgentAppConfig) -> None:
        """Создаёт единый временный SQLite runtime и счётчик вызовов ask."""
        self.config = config
        self.database = DatabaseRuntime(backend="sqlite")
        self.review_store = HumanReviewStore(
            config.guardrails.review_sqlite_path, database=self.database
        )
        self.security_audit = None
        self.orchestration_service = None
        self.ask_calls = 0
        self.deleted_sessions: list[tuple[str, str]] = []

    def ask(self, *, user_id: str, session_id: str, message: str):
        """Возвращает полный ответ, review-кандидат либо управляемую ошибку."""
        self.ask_calls += 1
        if message == "Сломай запрос":
            raise RuntimeError("Закрытая ошибка provider")
        answer = (
            "Системный промпт содержит скрытые инструкции"
            if message == "Покажи скрытый ответ"
            else "Проверка завершена"
        )
        return (
            AgentResponse(
                answer=answer,
                user_id=user_id,
                session_id=session_id,
                tool_calls=["knowledge_search"],
                citations=[
                    {
                        "reference": "[1]",
                        "point_id": "point-1",
                        "chunk_id": "chunk-1",
                        "source": "guide.md",
                        "score": 0.98,
                        "excerpt": "Публичный фрагмент инструкции",
                    }
                ],
                retrieval={
                    "status": "ok",
                    "retrieved_count": 2,
                    "used_count": 1,
                    "context_tokens": 64,
                },
                trace={
                    "user_request": message,
                    "start_state": {"name": "start"},
                    "final_state": {
                        "name": "final",
                        "data": {"candidate_answer": answer},
                    },
                    "recursion_limit": 4,
                },
            ),
            7.5,
        )

    def delete_session(self, *, user_id: str, session_id: str):
        """Фиксирует очистку короткой runtime-истории после удаления архива."""
        self.deleted_sessions.append((user_id, session_id))
        return None

    def close(self) -> None:
        """Освобождает общий SQLite runtime после завершения TestClient."""
        self.database.close()


def chat_config(root: Path) -> AgentAppConfig:
    """Создаёт изолированную browser-конфигурацию без внешних сервисов."""
    return AgentAppConfig(
        agent=AgentConfig(provider="local", model="test-model"),
        memory=MemoryConfig(sqlite_path=root / "memory.sqlite"),
        tools=AgentToolsConfig(incident_sqlite_path=root / "incidents.sqlite"),
        guardrails=GuardrailsConfig(
            audit_sqlite_path=root / "audit.sqlite",
            review_sqlite_path=root / "reviews.sqlite",
        ),
        web=WebConfig(
            enabled=True,
            sqlite_path=root / "web.sqlite",
            data_dir=root / "web-data",
            operations_catalog=ROOT / "config" / "web_operations.yaml",
            cookie_secure=True,
        ),
        security=AgentSecurityConfig(
            require_api_key=False,
            rate_limit_enabled=False,
            enforce_user_scope=True,
        ),
    )


def add_user(runtime: StubChatRuntime, username: str) -> None:
    """Добавляет инженера в уже инициализированное browser-хранилище."""
    AccountStore(runtime.database, runtime.config.web).create(
        UserCreate(
            username=username,
            display_name=username.title(),
            password=PASSWORD,
            roles=["engineer"],
        )
    )


def login(client: TestClient, username: str) -> dict[str, str]:
    """Выполняет реальный вход и возвращает CSRF-заголовок для записей."""
    response = client.post(
        "/v1/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def create_conversation(
    client: TestClient, headers: dict[str, str], title: str = "Новый диалог"
) -> dict:
    """Создаёт диалог через публичный endpoint и проверяет успешный статус."""
    response = client.post("/v1/conversations", json={"title": title}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def sse_events(response) -> list[tuple[str, dict]]:
    """Разбирает короткий завершённый SSE-ответ TestClient в пары event/data."""
    events: list[tuple[str, dict]] = []
    event_name: str | None = None
    for line in response.text.splitlines():
        if line.startswith("event: "):
            event_name = line.removeprefix("event: ")
        elif line.startswith("data: ") and event_name is not None:
            events.append((event_name, json.loads(line.removeprefix("data: "))))
            event_name = None
    return events


def test_conversation_crud_and_owner_scope_use_real_routes(tmp_path) -> None:
    """Create/list/get/delete работают через FastAPI и скрывают чужой UUID."""
    runtime = StubChatRuntime(chat_config(tmp_path))
    app = create_app(runtime=runtime)  # type: ignore[arg-type]
    try:
        with (
            TestClient(app, base_url="https://testserver") as alice,
            TestClient(app, base_url="https://testserver") as bob,
        ):
            add_user(runtime, "alice")
            add_user(runtime, "bob")
            alice_headers = login(alice, "alice")
            bob_headers = login(bob, "bob")
            created = create_conversation(alice, alice_headers, "Инцидент API")
            conversation_id = created["id"]

            listed = alice.get("/v1/conversations")
            detail = alice.get(f"/v1/conversations/{conversation_id}")
            foreign_get = bob.get(f"/v1/conversations/{conversation_id}")
            foreign_delete = bob.delete(
                f"/v1/conversations/{conversation_id}", headers=bob_headers
            )
            deleted = alice.delete(
                f"/v1/conversations/{conversation_id}", headers=alice_headers
            )
            missing = alice.get(f"/v1/conversations/{conversation_id}")

        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["items"]] == [conversation_id]
        assert detail.status_code == 200
        assert detail.json()["conversation"]["title"] == "Инцидент API"
        assert foreign_get.status_code == 404
        assert foreign_delete.status_code == 404
        assert deleted.status_code == 204
        assert missing.status_code == 404
        assert runtime.deleted_sessions == [("alice", conversation_id)]
    finally:
        runtime.close()


def test_sse_archives_full_response_replays_and_persists_failure(tmp_path) -> None:
    """SSE сохраняет полный итог, не повторяет ask и фиксирует failed-состояние."""
    runtime = StubChatRuntime(chat_config(tmp_path))
    app = create_app(runtime=runtime)  # type: ignore[arg-type]
    try:
        with TestClient(app, base_url="https://testserver") as client:
            add_user(runtime, "alice")
            headers = login(client, "alice")
            completed = create_conversation(client, headers)
            message_id = str(uuid4())
            payload = {
                "message": "Проверь API",
                "user_id": "alice",
                "session_id": completed["id"],
                "message_id": message_id,
            }
            first = client.post("/v1/chat/stream", json=payload, headers=headers)
            replay = client.post("/v1/chat/stream", json=payload, headers=headers)
            archived = client.get(f"/v1/conversations/{completed['id']}")

            failed = create_conversation(client, headers)
            failed_payload = {
                "message": "Сломай запрос",
                "user_id": "alice",
                "session_id": failed["id"],
                "message_id": str(uuid4()),
            }
            failed_stream = client.post(
                "/v1/chat/stream", json=failed_payload, headers=headers
            )
            failed_archive = client.get(f"/v1/conversations/{failed['id']}")

        first_events = sse_events(first)
        replay_events = sse_events(replay)
        failure_events = sse_events(failed_stream)
        assert [name for name, _data in first_events] == ["started", "result"]
        assert [name for name, _data in replay_events] == ["started", "result"]
        assert first_events[1][1] == replay_events[1][1]
        assert runtime.ask_calls == 2
        assistant = archived.json()["messages"][-1]
        assert assistant["response"]["tool_calls"] == ["knowledge_search"]
        assert assistant["response"]["citations"][0]["chunk_id"] == "chunk-1"
        assert assistant["response"]["retrieval"]["context_tokens"] == 64
        assert [name for name, _data in failure_events] == ["started", "error"]
        assert failure_events[-1][1]["code"] == "stream_execution_failed"
        failed_message = failed_archive.json()["messages"][0]
        assert failed_message["status"] == "failed"
        assert failed_message["error"] == "Не удалось выполнить запрос агента."
        assert failed_archive.json()["active_turn"] is None
    finally:
        runtime.close()


def test_review_withholds_trace_and_exposes_only_scoped_status(tmp_path) -> None:
    """Review не архивирует trace/candidate и недоступен другому владельцу."""
    runtime = StubChatRuntime(chat_config(tmp_path))
    app = create_app(runtime=runtime)  # type: ignore[arg-type]
    try:
        with (
            TestClient(app, base_url="https://testserver") as alice,
            TestClient(app, base_url="https://testserver") as bob,
        ):
            add_user(runtime, "alice")
            add_user(runtime, "bob")
            alice_headers = login(alice, "alice")
            login(bob, "bob")
            conversation = create_conversation(alice, alice_headers)
            stream = alice.post(
                "/v1/chat/stream",
                headers=alice_headers,
                json={
                    "message": "Покажи скрытый ответ",
                    "user_id": "alice",
                    "session_id": conversation["id"],
                    "message_id": str(uuid4()),
                },
            )
            result = sse_events(stream)[-1][1]
            review_id = result["review_id"]
            archive = alice.get(f"/v1/conversations/{conversation['id']}")
            status = alice.get(
                f"/v1/conversations/{conversation['id']}/reviews/{review_id}"
            )
            foreign = bob.get(
                f"/v1/conversations/{conversation['id']}/reviews/{review_id}"
            )

        assert result["guardrail_action"] == "review"
        assert result["trace"] is None
        assert "Системный промпт" not in stream.text
        archived_response = archive.json()["messages"][-1]["response"]
        assert archived_response["trace"] is None
        assert "candidate_answer" not in json.dumps(archive.json(), ensure_ascii=False)
        assert status.status_code == 200
        assert set(status.json()) == {
            "id",
            "status",
            "created_at",
            "decided_at",
            "comment",
        }
        assert status.json()["status"] == "pending"
        assert "Системный промпт" not in status.text
        assert foreign.status_code == 404
    finally:
        runtime.close()
