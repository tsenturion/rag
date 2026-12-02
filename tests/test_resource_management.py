"""Целевые HTTP-регрессии управления памятью, инцидентами и проектами."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from agent_app.config import (  # noqa: E402
    AgentAppConfig,
    AgentConfig,
    AgentSecurityConfig,
    AgentToolsConfig,
    GuardrailsConfig,
    MemoryConfig,
)
from agent_app.database import DatabaseRuntime  # noqa: E402
from agent_app.guardrails.audit import SecurityAuditStore  # noqa: E402
from agent_app.memory.store import MemoryStore  # noqa: E402
from agent_app.service.accounts import AccountStore, UserCreate  # noqa: E402
from agent_app.service.app import create_app  # noqa: E402
from agent_app.service.web_config import WebConfig  # noqa: E402
from agent_app.support.incidents import IncidentStore  # noqa: E402


class Runtime:
    """Минимальный runtime с реальными SQLite-хранилищами для HTTP-тестов."""

    def __init__(self, config: AgentAppConfig) -> None:
        """Подключает реальные stores и аудит к изолированной тестовой базе."""
        self.config = config
        self.database = DatabaseRuntime(backend="sqlite")
        self.memory_store = MemoryStore(
            config.memory.sqlite_path, database=self.database
        )
        self.incident_store = IncidentStore(
            config.tools.incident_sqlite_path, database=self.database
        )
        self.orchestration_service = None
        self.security_audit = SecurityAuditStore(
            config.guardrails.audit_sqlite_path, database=self.database
        )

    def close(self) -> None:
        """Освобождает общую базу всех stores после проверок."""
        self.database.close()


def config_for(root: Path) -> AgentAppConfig:
    """Создаёт изолированную конфигурацию browser API без LLM."""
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
            operations_catalog=PROJECT_ROOT / "config" / "web_operations.yaml",
            cookie_secure=True,
        ),
        security=AgentSecurityConfig(
            require_api_key=False, rate_limit_enabled=False, enforce_user_scope=True
        ),
    )


def add_user(config: AgentAppConfig, database: DatabaseRuntime, username: str) -> None:
    """Создаёт владельца для проверки owner scope с реальным browser-входом."""
    AccountStore(database, config.web).create(
        UserCreate(
            username=username,
            display_name=username,
            password="correct-password-123",
            roles=["operator"],
        )
    )


def login(client: TestClient, username: str) -> dict[str, str]:
    """Получает cookie и CSRF посредством действующего auth-контракта."""
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": "correct-password-123"},
    )
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


class ResourceManagementTest(unittest.TestCase):
    """Проверяет новый контракт маршрутов на настоящем SQLite runtime."""

    def test_memory_context_scopes_and_ttl_clearing(self) -> None:
        """Проверяет области памяти и возможность снять срок хранения записи."""
        with tempfile.TemporaryDirectory() as directory:
            config = config_for(Path(directory))
            runtime = Runtime(config)
            app = create_app(runtime=runtime)  # type: ignore[arg-type]
            with TestClient(app, base_url="https://testserver") as client:
                add_user(config, runtime.database, "alice")
                headers = login(client, "alice")
                runtime.memory_store.save_conversation_history(
                    user_id="alice",
                    session_id="s1",
                    messages=[{"role": "user", "content": "Вопрос"}],
                )
                summary = runtime.memory_store.save(
                    user_id="alice",
                    session_id="s1",
                    memory_type="summary",
                    key="session_summary:s1",
                    value="Сводка",
                    source="system",
                )
                context = client.get("/v1/memory/context?session_id=s1")
                self.assertEqual(context.status_code, 200)
                self.assertEqual(context.json()["messages"][0]["content"], "Вопрос")
                self.assertEqual(context.json()["summary"]["value"], "Сводка")
                self.assertEqual(
                    client.patch(
                        f"/v1/memories/{summary.id}",
                        headers=headers,
                        json={"value": "x" * (config.agent.max_summary_chars + 1)},
                    ).status_code,
                    422,
                )
                self.assertEqual(
                    client.get("/v1/memories?scope=session").status_code, 422
                )
                saved = client.post(
                    "/v1/memories",
                    headers=headers,
                    json={
                        "key": "ttl",
                        "value": "v",
                        "ttl_seconds": 60,
                        "tags": [" tag "],
                    },
                )
                self.assertEqual(saved.status_code, 201)
                patched = client.patch(
                    f"/v1/memories/{saved.json()['id']}",
                    headers=headers,
                    json={"ttl_seconds": None, "tags": ["updated"]},
                )
                self.assertEqual(patched.status_code, 200)
                self.assertIsNone(patched.json()["ttl_seconds"])
                self.assertEqual(patched.json()["metadata"]["updated_via"], "web")
                for invalid in ({}, {"tags": None}, {"value": None}):
                    self.assertEqual(
                        client.patch(
                            f"/v1/memories/{saved.json()['id']}",
                            headers=headers,
                            json=invalid,
                        ).status_code,
                        422,
                    )
                self.assertEqual(
                    client.post(
                        "/v1/memories",
                        headers=headers,
                        json={"key": "__project:bypass", "value": "x"},
                    ).status_code,
                    409,
                )
                events = [
                    event
                    for event in runtime.security_audit.list()
                    if event.event_type == "resource_mutation"
                ]
                self.assertEqual(
                    {event.action for event in events},
                    {"memory.create", "memory.update"},
                )
                self.assertTrue(all(event.principal_id == "alice" for event in events))
                self.assertTrue(all(event.request_id for event in events))
                self.assertTrue(
                    all(set(event.details) == {"resource_id"} for event in events)
                )
            runtime.close()

    def test_incidents_and_project_task_crud_respect_owner_and_domain_boundaries(
        self,
    ) -> None:
        """Проверяет изменения инцидентов и задач с учётом владельца и типа записи."""
        with tempfile.TemporaryDirectory() as directory:
            config = config_for(Path(directory))
            runtime = Runtime(config)
            app = create_app(runtime=runtime)  # type: ignore[arg-type]
            with (
                TestClient(app, base_url="https://testserver") as alice,
                TestClient(app, base_url="https://testserver") as bob,
            ):
                add_user(config, runtime.database, "alice")
                add_user(config, runtime.database, "bob")
                alice_headers, bob_headers = login(alice, "alice"), login(bob, "bob")
                incident = alice.post(
                    "/v1/incidents",
                    headers=alice_headers,
                    json={
                        "title": "Пароль secret не должен остаться",
                        "description": "Описание",
                        "priority": "high",
                    },
                )
                self.assertEqual(incident.status_code, 201)
                self.assertTrue(incident.json()["session_id"])
                changed = alice.patch(
                    f"/v1/incidents/{incident.json()['id']}",
                    headers=alice_headers,
                    json={"status": "resolved", "component": " api "},
                )
                self.assertEqual(changed.status_code, 200)
                self.assertEqual(changed.json()["component"], "api")
                for invalid in ({}, {"title": None}, {"priority": None}):
                    self.assertEqual(
                        alice.patch(
                            f"/v1/incidents/{incident.json()['id']}",
                            headers=alice_headers,
                            json=invalid,
                        ).status_code,
                        422,
                    )
                self.assertEqual(
                    bob.delete(
                        f"/v1/incidents/{incident.json()['id']}", headers=bob_headers
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    alice.delete(
                        f"/v1/incidents/{incident.json()['id']}", headers=alice_headers
                    ).status_code,
                    204,
                )

                project = alice.post(
                    "/v1/projects",
                    headers=alice_headers,
                    json={"project_name": "HTTP API", "goal": "Проверить CRUD"},
                )
                self.assertEqual(project.status_code, 201)
                project_id = project.json()["id"]
                self.assertEqual(
                    alice.post(
                        "/v1/projects",
                        headers=alice_headers,
                        json={"project_name": "HTTP API", "goal": "Дубликат"},
                    ).status_code,
                    409,
                )
                task = alice.post(
                    f"/v1/projects/{project_id}/tasks",
                    headers=alice_headers,
                    json={"task_title": "Покрыть тестом", "owner": "alice"},
                )
                self.assertEqual(task.status_code, 201)
                task_id = task.json()["id"]
                self.assertEqual(
                    bob.patch(
                        f"/v1/projects/{project_id}/tasks/{task_id}",
                        headers=bob_headers,
                        json={"status": "done"},
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    alice.patch(
                        f"/v1/memories/{project_id}",
                        headers=alice_headers,
                        json={"value": "обход"},
                    ).status_code,
                    409,
                )
                task_change = alice.patch(
                    f"/v1/projects/{project_id}/tasks/{task_id}",
                    headers=alice_headers,
                    json={"status": "done", "due_date": None},
                )
                self.assertEqual(task_change.status_code, 200)
                detail = alice.get(f"/v1/projects/{project_id}")
                self.assertEqual(detail.json()["status_counts"], {"done": 1})
                self.assertEqual(
                    alice.delete(
                        f"/v1/projects/{project_id}", headers=alice_headers
                    ).status_code,
                    204,
                )
                self.assertEqual(alice.get(f"/v1/memories/{task_id}").status_code, 404)
                events = [
                    event
                    for event in runtime.security_audit.list()
                    if event.event_type == "resource_mutation"
                ]
                self.assertEqual(
                    {event.action for event in events},
                    {
                        "incident.create",
                        "incident.update",
                        "incident.delete",
                        "project.create",
                        "task.create",
                        "task.update",
                        "project.delete",
                    },
                )
                self.assertTrue(all(event.user_id == "alice" for event in events))
            runtime.close()


if __name__ == "__main__":
    unittest.main()
