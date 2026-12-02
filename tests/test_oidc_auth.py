"""Целевые регрессии OIDC Code Flow через реальные маршруты и SQLite."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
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
    load_agent_config,
)
from agent_app.database import DatabaseRuntime  # noqa: E402
from agent_app.memory.store import MemoryStore  # noqa: E402
from agent_app.service.accounts import AccountStore, UserCreate, UserUpdate  # noqa: E402
from agent_app.service.app import create_app  # noqa: E402
from agent_app.service.oidc import OIDCService  # noqa: E402
from agent_app.service.web_config import OIDCConfig, WebConfig  # noqa: E402
from agent_app.support.incidents import IncidentStore  # noqa: E402


ISSUER = "https://issuer.example.test/realm"
CALLBACK = "https://app.example.test/v1/auth/oidc/callback"
FRONTEND = "https://frontend.example.test"


class WebRuntime:
    """Даёт приложению реальные изолированные persistent stores без LLM runtime."""

    def __init__(self, config: AgentAppConfig) -> None:
        """Создаёт SQLite runtime, используемый HTTP-маршрутами."""
        self.config = config
        self.database = DatabaseRuntime(backend="sqlite")
        self.memory_store = MemoryStore(
            config.memory.sqlite_path, database=self.database
        )
        self.incident_store = IncidentStore(
            config.tools.incident_sqlite_path, database=self.database
        )

    def close(self) -> None:
        """Закрывает соединения с временной SQLite базой."""
        self.database.close()


class OIDCProvider:
    """Имитирует discovery, token и JWKS, не допуская сетевых запросов в тесте."""

    def __init__(self, *, foreign_endpoint: bool = False) -> None:
        """Генерирует одноразовый RSA ключ для проверки реальной подписи JWT."""
        self.private_key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048
        )
        self.nonce = ""
        self.roles = ["operator"]
        self.subject = "employee-42"
        self.claim_changes: dict[str, object] = {}
        endpoint_root = "https://foreign.example.test" if foreign_endpoint else ISSUER
        self.document = {
            "issuer": ISSUER,
            "authorization_endpoint": endpoint_root + "/authorize",
            "token_endpoint": endpoint_root + "/token",
            "jwks_uri": endpoint_root + "/jwks",
        }
        public_jwk = json.loads(
            jwt.algorithms.RSAAlgorithm.to_jwk(self.private_key.public_key())
        )
        public_jwk.update({"kid": "test-key", "use": "sig", "alg": "RS256"})
        self.jwks = {"keys": [public_jwk]}
        self.requests: list[httpx2.Request] = []

    def token(self) -> str:
        """Подписывает удостоверение личности с изменяемыми утверждениями для негативных случаев."""
        now = int(time.time())
        claims: dict[str, object] = {
            "iss": ISSUER,
            "sub": self.subject,
            "aud": "web-client",
            "exp": now + 300,
            "iat": now,
            "nonce": self.nonce,
            "email": "alice@example.test",
            "name": "Alice OIDC",
            "realm_access": {"roles": self.roles},
        }
        claims.update(self.claim_changes)
        algorithm = str(claims.pop("_algorithm", "RS256"))
        if algorithm == "HS256":
            return jwt.encode(
                claims,
                "test-hmac-key-with-more-than-32-characters",
                algorithm=algorithm,
                headers={"kid": "test-key"},
            )
        return jwt.encode(
            claims, self.private_key, algorithm=algorithm, headers={"kid": "test-key"}
        )

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        """Возвращает только ожидаемые ответы провайдера и сохраняет запросы для проверок."""
        self.requests.append(request)
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx2.Response(200, json=self.document)
        if request.url.path.endswith("/jwks"):
            return httpx2.Response(200, json=self.jwks)
        if request.url.path.endswith("/token"):
            return httpx2.Response(
                200, json={"id_token": self.token(), "access_token": "private"}
            )
        return httpx2.Response(404, json={})

    def client(self) -> httpx2.Client:
        """Подключает фиктивный транспорт к клиенту, которым управляет приложение."""
        return httpx2.Client(transport=httpx2.MockTransport(self.handle))


def oidc_config(root: Path, *, token_auth_method: str = "none") -> AgentAppConfig:
    """Собирает изолированную web-конфигурацию с включённым OIDC."""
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
            oidc=OIDCConfig(
                enabled=True,
                issuer=ISSUER,
                client_id="web-client",
                callback_url=CALLBACK,
                frontend_url=FRONTEND,
                token_auth_method=token_auth_method,  # type: ignore[arg-type]
                role_mapping={"operator": ["operator"], "viewer": ["viewer"]},
            ),
        ),
        security=AgentSecurityConfig(require_api_key=False, rate_limit_enabled=False),
        service=AgentServiceConfig(),
    )


class OIDCAuthTest(unittest.TestCase):
    """Проверяет границы доверия OIDC до выдачи локальной browser session."""

    def test_secure_environment_override_precedes_provider_validation(self) -> None:
        """Безопасная env-настройка Secure применяется до валидации составного YAML."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.yaml"
            path.write_text(
                "agent:\n  provider: local\n  model: schema-only\nweb:\n  enabled: true\n  cookie_secure: false\n  oidc:\n    enabled: true\n    issuer: https://identity.example.org\n    client_id: client\n    callback_url: https://app.example.org/v1/auth/oidc/callback\n    frontend_url: https://app.example.org\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "SUPPORT_COOKIE_SECURE": "true",
                    "SUPPORT_OIDC_ENABLED": "true",
                    "SUPPORT_OIDC_ALLOW_HTTP_DEVELOPMENT": "false",
                },
            ):
                config = load_agent_config(path)
            self.assertTrue(config.web.cookie_secure)
            self.assertTrue(config.web.oidc.enabled)

    def run_flow(
        self, provider: OIDCProvider, *, next_path: str = "/conversations"
    ) -> tuple[TestClient, WebRuntime, object]:
        """Запускает приложение и начинает flow, возвращая контекст для callback-проверки."""
        temporary_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_dir.cleanup)
        config = oidc_config(Path(temporary_dir.name))
        runtime = WebRuntime(config)
        self.addCleanup(runtime.close)
        app = create_app(runtime=runtime)  # type: ignore[arg-type]
        client = TestClient(app, base_url="https://app.example.test")
        client.__enter__()
        self.addCleanup(lambda: client.__exit__(None, None, None))
        patcher = patch.object(OIDCService, "_client", side_effect=provider.client)
        patcher.start()
        self.addCleanup(patcher.stop)
        start = client.get(
            "/v1/auth/oidc/start", params={"next": next_path}, follow_redirects=False
        )
        return client, runtime, start

    def callback(self, client: TestClient, start) -> object:
        """Возвращает выданное состояние вместе с кодом авторизации в приложение."""
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        return client.get(
            "/v1/auth/oidc/callback",
            params={"state": state, "code": "temporary-code"},
            follow_redirects=False,
        )

    def test_successful_public_flow_uses_server_only_pkce_and_no_provider_jwt(
        self,
    ) -> None:
        """Public client получает сессию, а verifier и provider JWT не попадают в браузер."""
        provider = OIDCProvider()
        client, _, start = self.run_flow(provider)
        self.assertEqual(start.status_code, 303)
        query = parse_qs(urlsplit(start.headers["location"]).query)
        provider.nonce = query["nonce"][0]
        self.assertNotIn("code_verifier", query)
        self.assertIn("code_challenge", query)

        callback = self.callback(client, start)
        self.assertEqual(callback.status_code, 303)
        self.assertEqual(callback.headers["location"], FRONTEND + "/conversations")
        session = client.get("/v1/auth/session")
        self.assertEqual(session.status_code, 200)
        self.assertEqual(session.json()["user"]["auth_source"], "oidc")
        self.assertNotIn("id_token", session.text)
        self.assertNotIn("access_token", session.text)
        token_request = next(
            item for item in provider.requests if item.url.path.endswith("/token")
        )
        self.assertIn(b"code_verifier=", token_request.content)

    def test_client_secret_post_is_sent_only_to_token_endpoint(self) -> None:
        """Confidential client добавляет secret к token request, но не к redirect URL."""
        provider = OIDCProvider()
        with patch.dict("os.environ", {"OIDC_TEST_SECRET": "server-secret"}):
            temporary_dir = tempfile.TemporaryDirectory()
            self.addCleanup(temporary_dir.cleanup)
            config = oidc_config(
                Path(temporary_dir.name), token_auth_method="client_secret_post"
            )
            config.web.oidc.client_secret_env = "OIDC_TEST_SECRET"
            runtime = WebRuntime(config)
            self.addCleanup(runtime.close)
            app = create_app(runtime=runtime)  # type: ignore[arg-type]
            with patch.object(OIDCService, "_client", side_effect=provider.client):
                with TestClient(app, base_url="https://app.example.test") as client:
                    start = client.get("/v1/auth/oidc/start", follow_redirects=False)
                    provider.nonce = parse_qs(
                        urlsplit(start.headers["location"]).query
                    )["nonce"][0]
                    self.assertNotIn("server-secret", start.headers["location"])
                    self.assertEqual(self.callback(client, start).status_code, 303)
        token_request = next(
            item for item in provider.requests if item.url.path.endswith("/token")
        )
        self.assertIn(b"client_secret=server-secret", token_request.content)

    def test_rejects_nonce_audience_issuer_and_algorithm_tampering(self) -> None:
        """Все критичные claims и алгоритм отклоняются до создания локальной сессии."""
        cases = (
            ("nonce", {"nonce": "wrong"}),
            ("audience", {"aud": "other-client"}),
            ("issuer", {"iss": "https://other.example.test"}),
            ("algorithm", {"_algorithm": "HS256"}),
        )
        for name, changes in cases:
            with self.subTest(name=name):
                provider = OIDCProvider()
                client, _, start = self.run_flow(provider)
                provider.nonce = parse_qs(urlsplit(start.headers["location"]).query)[
                    "nonce"
                ][0]
                provider.claim_changes = changes
                response = self.callback(client, start)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(
                    response.headers["location"], FRONTEND + "/login?auth_error=failed"
                )
                self.assertEqual(client.get("/v1/auth/session").status_code, 401)

    def test_rejects_reused_state_and_wrong_browser_binding(self) -> None:
        """State одноразовый и не работает без исходной binding-cookie браузера."""
        provider = OIDCProvider()
        client, _, start = self.run_flow(provider)
        provider.nonce = parse_qs(urlsplit(start.headers["location"]).query)["nonce"][0]
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        without_binding = TestClient(client.app, base_url="https://app.example.test")
        without_binding.__enter__()
        self.addCleanup(lambda: without_binding.__exit__(None, None, None))
        rejected = without_binding.get(
            "/v1/auth/oidc/callback",
            params={"state": state, "code": "temporary-code"},
            follow_redirects=False,
        )
        self.assertEqual(
            rejected.headers["location"], FRONTEND + "/login?auth_error=failed"
        )
        accepted = self.callback(client, start)
        self.assertEqual(accepted.status_code, 303)
        reused = self.callback(client, start)
        self.assertEqual(
            reused.headers["location"], FRONTEND + "/login?auth_error=failed"
        )

    def test_rejects_unsafe_return_path_without_provider_request(self) -> None:
        """Внешний next не запускает discovery и не формирует open redirect."""
        provider = OIDCProvider()
        temporary_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_dir.cleanup)
        config = oidc_config(Path(temporary_dir.name))
        runtime = WebRuntime(config)
        self.addCleanup(runtime.close)
        app = create_app(runtime=runtime)  # type: ignore[arg-type]
        with patch.object(OIDCService, "_client", side_effect=provider.client):
            with TestClient(app, base_url="https://app.example.test") as client:
                response = client.get(
                    "/v1/auth/oidc/start", params={"next": "//evil.example"}
                )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(provider.requests, [])

    def test_rejects_discovery_endpoint_from_foreign_origin(self) -> None:
        """Discovery с token endpoint другого origin не получает запрос с credential."""
        provider = OIDCProvider(foreign_endpoint=True)
        client, _, response = self.run_flow(provider)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(
            response.headers["location"], FRONTEND + "/login?auth_error=unavailable"
        )
        self.assertFalse(
            any(item.url.path.endswith("/token") for item in provider.requests)
        )

    def test_oidc_identity_does_not_link_local_email_and_keeps_existing_roles(
        self,
    ) -> None:
        """OIDC subject создаёт отдельный аккаунт, а последующие claims не перезаписывают роли."""
        provider = OIDCProvider()
        client, runtime, start = self.run_flow(provider)
        accounts = AccountStore(runtime.database, runtime.config.web)
        accounts.create(
            UserCreate(
                username="alice@example.test",
                display_name="Alice",
                password="correct-password-123",
                roles=["admin"],
            )
        )
        provider.nonce = parse_qs(urlsplit(start.headers["location"]).query)["nonce"][0]
        self.assertEqual(self.callback(client, start).status_code, 303)
        oidc_user = client.get("/v1/auth/session").json()["user"]
        self.assertNotEqual(oidc_user["username"], "alice@example.test")
        self.assertEqual(oidc_user["roles"], ["operator"])
        accounts.update(oidc_user["username"], UserUpdate(roles=["engineer"]))
        client.cookies.clear()
        second = client.get("/v1/auth/oidc/start", follow_redirects=False)
        provider.nonce = parse_qs(urlsplit(second.headers["location"]).query)["nonce"][
            0
        ]
        provider.roles = ["viewer"]
        self.assertEqual(self.callback(client, second).status_code, 303)
        self.assertEqual(
            client.get("/v1/auth/session").json()["user"]["roles"], ["engineer"]
        )


if __name__ == "__main__":
    unittest.main()
