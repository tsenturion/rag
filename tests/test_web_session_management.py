"""Целевые регрессии управления локальными браузерными сессиями."""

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
    AgentServiceConfig,
    AgentToolsConfig,
    MemoryConfig,
)
from agent_app.database import DatabaseRuntime  # noqa: E402
from agent_app.memory.store import MemoryStore  # noqa: E402
from agent_app.service.accounts import AccountStore, UserCreate, digest  # noqa: E402
from agent_app.service.app import create_app  # noqa: E402
from agent_app.service.web_config import WebConfig  # noqa: E402
from agent_app.support.incidents import IncidentStore  # noqa: E402


class WebRuntime:
    """Предоставляет маршрутам настоящие временные SQLite-хранилища."""

    def __init__(self, config: AgentAppConfig) -> None:
        """Создаёт общий database runtime для application stores."""
        self.config = config
        self.database = DatabaseRuntime(backend="sqlite")
        self.memory_store = MemoryStore(
            config.memory.sqlite_path, database=self.database
        )
        self.incident_store = IncidentStore(
            config.tools.incident_sqlite_path, database=self.database
        )

    def close(self) -> None:
        """Закрывает SQLite runtime после теста."""
        self.database.close()


def web_config(
    root: Path, *, idle_seconds: int = 60, max_sessions: int = 10
) -> AgentAppConfig:
    """Собирает минимальную конфигурацию локального browser login."""
    return AgentAppConfig(
        agent=AgentConfig(provider="local", model="test-model"),
        memory=MemoryConfig(sqlite_path=root / "memory.sqlite"),
        tools=AgentToolsConfig(incident_sqlite_path=root / "incidents.sqlite"),
        web=WebConfig(
            enabled=True,
            sqlite_path=root / "web.sqlite",
            data_dir=root / "web-data",
            operations_catalog=root / "operations.yaml",
            cookie_secure=True,
            session_idle_seconds=idle_seconds,
            max_sessions_per_user=max_sessions,
        ),
        security=AgentSecurityConfig(require_api_key=False, rate_limit_enabled=False),
        service=AgentServiceConfig(),
    )


class WebSessionManagementTest(unittest.TestCase):
    """Проверяет owner scope, password revocation и ограничения времени/устройств."""

    def make_app(self, **config_values) -> tuple[WebRuntime, TestClient]:
        """Подготавливает runtime и HTTP client с гарантированной очисткой ресурсов."""
        temporary_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_dir.cleanup)
        runtime = WebRuntime(web_config(Path(temporary_dir.name), **config_values))
        self.addCleanup(runtime.close)
        client = TestClient(
            create_app(runtime=runtime), base_url="https://app.example.test"
        )  # type: ignore[arg-type]
        client.__enter__()
        self.addCleanup(lambda: client.__exit__(None, None, None))
        return runtime, client

    @staticmethod
    def add_user(
        runtime: WebRuntime, username: str, roles: list[str] | None = None
    ) -> None:
        """Добавляет локальную учётную запись через production AccountStore."""
        AccountStore(runtime.database, runtime.config.web).create(
            UserCreate(
                username=username,
                display_name=username,
                password="correct-password-123",
                roles=roles or ["engineer"],
            )
        )

    @staticmethod
    def login(
        client: TestClient, username: str, password: str = "correct-password-123"
    ) -> str:
        """Выполняет локальный вход и возвращает CSRF текущей сессии."""
        response = client.post(
            "/v1/auth/login", json={"username": username, "password": password}
        )
        assert response.status_code == 200, response.text
        return response.json()["csrf_token"]

    def test_owner_can_revoke_own_session_but_not_another_users_session(self) -> None:
        """Известный ID чужого устройства не даёт отозвать чужую browser session."""
        runtime, alice = self.make_app()
        self.add_user(runtime, "alice")
        self.add_user(runtime, "bob")
        alice_csrf = self.login(alice, "alice")
        bob = TestClient(alice.app, base_url="https://app.example.test")
        self.addCleanup(bob.close)
        self.login(bob, "bob")
        bob_session = bob.get("/v1/auth/sessions").json()[0]["id"]
        rejected = alice.delete(
            f"/v1/auth/sessions/{bob_session}", headers={"X-CSRF-Token": alice_csrf}
        )
        self.assertEqual(rejected.status_code, 404)
        self.assertEqual(bob.get("/v1/auth/session").status_code, 200)
        own_session = alice.get("/v1/auth/sessions").json()[0]["id"]
        self.assertEqual(
            alice.delete(
                f"/v1/auth/sessions/{own_session}", headers={"X-CSRF-Token": alice_csrf}
            ).status_code,
            204,
        )
        self.assertEqual(alice.get("/v1/auth/session").status_code, 401)

    def test_successful_users_do_not_exhaust_shared_ip_login_quota(self) -> None:
        """Проверенные входы разных пользователей за одним NAT не блокируют друг друга."""
        runtime, client = self.make_app()
        runtime.config.web.login_attempts = 1
        self.add_user(runtime, "alice")
        self.add_user(runtime, "bob")
        self.login(client, "alice")
        self.login(client, "bob")
        self.assertEqual(
            client.get("/v1/auth/session").json()["user"]["username"], "bob"
        )

    def test_password_change_rejects_wrong_password_and_revokes_all_sessions(
        self,
    ) -> None:
        """Старый пароль остаётся нужен, а корректная смена отзывает все устройства."""
        runtime, first = self.make_app()
        self.add_user(runtime, "alice")
        csrf = self.login(first, "alice")
        second = TestClient(first.app, base_url="https://app.example.test")
        self.addCleanup(second.close)
        self.login(second, "alice")
        wrong = first.post(
            "/v1/auth/password",
            headers={"X-CSRF-Token": csrf},
            json={
                "current_password": "wrong-password",
                "new_password": "new-password-123",
            },
        )
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(second.get("/v1/auth/session").status_code, 200)
        changed = first.post(
            "/v1/auth/password",
            headers={"X-CSRF-Token": csrf},
            json={
                "current_password": "correct-password-123",
                "new_password": "new-password-123",
            },
        )
        self.assertEqual(changed.status_code, 204)
        self.assertEqual(first.get("/v1/auth/session").status_code, 401)
        self.assertEqual(second.get("/v1/auth/session").status_code, 401)
        self.assertIsInstance(self.login(first, "alice", "new-password-123"), str)

    def test_last_active_admin_cannot_be_disabled(self) -> None:
        """API не даёт единственному активному администратору выключить свою учётную запись."""
        runtime, client = self.make_app()
        self.add_user(runtime, "admin", ["admin"])
        csrf = self.login(client, "admin")
        response = client.patch(
            "/v1/admin/users/admin",
            headers={"X-CSRF-Token": csrf},
            json={"active": False},
        )
        self.assertEqual(response.status_code, 409)
        self.assertTrue(client.get("/v1/auth/me").json()["roles"])

    def test_idle_expiry_and_session_limit_remove_only_old_sessions(self) -> None:
        """Просроченная по idle сессия отвергается, а лимит устройств сохраняет две новые."""
        runtime, first = self.make_app(idle_seconds=60, max_sessions=2)
        self.add_user(runtime, "alice")
        self.login(first, "alice")
        second = TestClient(first.app, base_url="https://app.example.test")
        third = TestClient(first.app, base_url="https://app.example.test")
        self.addCleanup(second.close)
        self.addCleanup(third.close)
        self.login(second, "alice")
        self.login(third, "alice")
        self.assertEqual(first.get("/v1/auth/session").status_code, 401)
        self.assertEqual(second.get("/v1/auth/session").status_code, 200)
        token = second.cookies.get(runtime.config.web.cookie_name)
        with runtime.database.connection(runtime.config.web.sqlite_path) as connection:
            connection.execute(
                "UPDATE web_session_details SET last_seen_at = 0 WHERE token_hash = ?",
                (digest(token),),
            )
        self.assertEqual(second.get("/v1/auth/session").status_code, 401)
        self.assertEqual(third.get("/v1/auth/session").status_code, 200)

    def test_browser_routes_work_before_a2a_tenant_mount(self) -> None:
        """Включённый A2A SDK не перехватывает auth/admin/resource маршруты приложения."""
        with tempfile.TemporaryDirectory() as directory:
            runtime = WebRuntime(web_config(Path(directory)))
            runtime.config.multi_agent.enabled = True
            runtime.config.multi_agent.protocols.a2a_enabled = True
            runtime.config.multi_agent.protocols.mcp_enabled = False
            runtime.config.multi_agent.protocols.a2a_task_store_path = (
                Path(directory) / "a2a.sqlite"
            )
            with TestClient(
                create_app(runtime=runtime), base_url="https://app.example.test"
            ) as client:
                self.add_user(runtime, "admin", ["admin"])
                csrf = self.login(client, "admin")
                self.assertEqual(client.get("/v1/auth/sessions").status_code, 200)
                self.assertEqual(client.get("/v1/admin/users").status_code, 200)
                self.assertEqual(client.get("/v1/memories").status_code, 200)
                created = client.post(
                    "/v1/admin/users",
                    headers={"X-CSRF-Token": csrf},
                    json={
                        "username": "new-user",
                        "display_name": "Новый пользователь",
                        "password": "test-password-123",
                    },
                )
                self.assertEqual(created.status_code, 201)
            runtime.close()


if __name__ == "__main__":
    unittest.main()
