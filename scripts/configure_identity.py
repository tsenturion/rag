"""Готовит локальный OIDC-демо профиль и случайные credentials, не печатая секреты."""

from __future__ import annotations

import argparse
from pathlib import Path
import secrets

from dotenv import dotenv_values, set_key
import httpx2

ROOT = Path(__file__).resolve().parents[1]


def sync_demo_profile(values: dict, client: httpx2.Client) -> bool:
    """Дополняет только отсутствующие поля демо-инженера в уже импортированном realm."""
    username = values.get("KEYCLOAK_DEMO_USERNAME") or "engineer.demo"
    admin_password = values.get("KEYCLOAK_ADMIN_PASSWORD")
    if not admin_password:
        raise ValueError("Задайте KEYCLOAK_ADMIN_PASSWORD в .env.")
    token_response = client.post(
        "/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": values.get("KEYCLOAK_ADMIN_USER") or "identity-admin",
            "password": admin_password,
        },
    )
    token_response.raise_for_status()
    headers = {"Authorization": "Bearer " + token_response.json()["access_token"]}
    users_response = client.get(
        "/admin/realms/rag/users",
        params={"username": username, "exact": "true"},
        headers=headers,
    )
    users_response.raise_for_status()
    users = users_response.json()
    if not isinstance(users, list) or len(users) != 1:
        raise ValueError("Не найден однозначный демо-инженер в realm rag.")
    path = "/admin/realms/rag/users/" + users[0]["id"]
    profile_response = client.get(path, headers=headers)
    profile_response.raise_for_status()
    profile = profile_response.json()
    defaults = {
        "firstName": "Инженер",
        "lastName": "Демо",
        "email": "engineer.demo@example.invalid",
    }
    missing = {key: value for key, value in defaults.items() if not profile.get(key)}
    if not missing:
        return False
    # VERIFY_PROFILE остаётся включённым: дополняем реальную demo-запись,
    # не меняя пароль, роли, уже заполненные поля и required actions.
    response = client.put(path, headers=headers, json={**profile, **missing})
    response.raise_for_status()
    return True


def main() -> int:
    """Обновляет только параметры локального Keycloak; LLM и остальные credentials сохраняются."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["docker", "host"], default="docker")
    parser.add_argument("--enable", action="store_true")
    parser.add_argument(
        "--sync-profile",
        action="store_true",
        help="Дополнить локальный демо-профиль через admin API.",
    )
    args = parser.parse_args()
    path = ROOT / ".env"
    if not path.is_file():
        parser.error(
            "Сначала создайте .env по .env.example и настройте выбранный backend."
        )
    values = dotenv_values(path)
    if args.sync_profile:
        try:
            with httpx2.Client(
                base_url="http://127.0.0.1:8090", trust_env=False, timeout=15
            ) as client:
                changed = sync_demo_profile(values, client)
        except (httpx2.HTTPError, ValueError, KeyError):
            print(
                "Не удалось дополнить демо-профиль. Проверьте Keycloak и admin credentials в .env."
            )
            return 1
        print("Демо-профиль дополнен." if changed else "Демо-профиль уже заполнен.")
        return 0
    for name in (
        "KEYCLOAK_ADMIN_PASSWORD",
        "KEYCLOAK_DEMO_PASSWORD",
        "SUPPORT_OIDC_CLIENT_SECRET",
    ):
        if not values.get(name) or str(values[name]).startswith("replace-"):
            set_key(path, name, secrets.token_urlsafe(32), quote_mode="always")
    parameters = {
        "KEYCLOAK_ADMIN_USER": values.get("KEYCLOAK_ADMIN_USER") or "identity-admin",
        "KEYCLOAK_DEMO_USERNAME": values.get("KEYCLOAK_DEMO_USERNAME")
        or "engineer.demo",
        "SUPPORT_OIDC_ENABLED": "true" if args.enable else "false",
        "SUPPORT_OIDC_ISSUER": "http://127.0.0.1:8090/realms/rag",
        "SUPPORT_OIDC_CLIENT_ID": "rag-support",
        "SUPPORT_OIDC_CALLBACK_URL": "http://127.0.0.1:8000/v1/auth/oidc/callback",
        "SUPPORT_OIDC_FRONTEND_URL": "http://127.0.0.1:5173",
        "SUPPORT_OIDC_SERVER_URL": "http://identity-provider:8080/realms/rag"
        if args.backend == "docker"
        else "",
        "SUPPORT_OIDC_ALLOW_HTTP_DEVELOPMENT": "true",
        "SUPPORT_OIDC_LABEL": "Войти через Keycloak",
        "SUPPORT_OIDC_ROLE_MAPPING": '{"support-engineer":["engineer"]}',
        "SUPPORT_COOKIE_SECURE": "false",
        "SUPPORT_LOCAL_LOGIN_ENABLED": "true",
    }
    for name, value in parameters.items():
        set_key(path, name, value, quote_mode="always")
    print(
        "Локальные параметры OIDC подготовлены в .env. Секреты в вывод не передаются."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
