"""Подготовка демо-профиля не ослабляет проверки Keycloak и не перезаписывает данные."""

import importlib.util
import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx2
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/configure_identity.py"
SPEC = importlib.util.spec_from_file_location("identity_setup_script", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Не удалось загрузить скрипт настройки identity provider.")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


@pytest.mark.parametrize("email", [None, "existing@example.invalid"])
def test_demo_profile_fills_missing_email_and_preserves_existing_fields(email):
    """Заполненный профиль не обновляется; незаполненный сохраняет имя, attributes и required actions."""
    updates = []
    profile = {
        "id": "demo-user-id",
        "username": "engineer.demo",
        "firstName": "Пётр",
        "lastName": "Инженер",
        "email": email,
        "emailVerified": False,
        "attributes": {"department": ["support"]},
        "requiredActions": ["CONFIGURE_TOTP"],
    }

    def handle(request):
        """Проверяет настоящий порядок admin API и перехватывает только тестовое обновление."""
        if request.url.path == "/realms/master/protocol/openid-connect/token":
            fields = parse_qs(request.content.decode())
            assert fields["username"] == ["identity-admin"]
            assert fields["client_id"] == ["admin-cli"]
            return httpx2.Response(200, json={"access_token": "test-access-token"})
        assert request.headers["Authorization"] == "Bearer test-access-token"
        if request.url.path == "/admin/realms/rag/users":
            assert request.url.params["exact"] == "true"
            assert request.url.params["username"] == "engineer.demo"
            return httpx2.Response(200, json=[{"id": profile["id"]}])
        assert request.url.path == "/admin/realms/rag/users/demo-user-id"
        if request.method == "GET":
            return httpx2.Response(200, json=profile)
        assert request.method == "PUT"
        updates.append(json.loads(request.content))
        return httpx2.Response(204)

    with httpx2.Client(
        base_url="http://127.0.0.1:8090", transport=httpx2.MockTransport(handle)
    ) as client:
        changed = MODULE.sync_demo_profile(
            {"KEYCLOAK_ADMIN_PASSWORD": "test-admin-password"}, client
        )
    assert changed == (email is None)
    if email is None:
        assert updates == [{**profile, "email": "engineer.demo@example.invalid"}]
    else:
        assert updates == []
