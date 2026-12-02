"""Проверяет реальный browser login/RBAC/отзыв в работающем API без LLM-вызовов."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
from uuid import uuid4

from dotenv import load_dotenv
import httpx2

ROOT = Path(__file__).resolve().parents[1]


def expect(response: httpx2.Response, status: int = 200) -> httpx2.Response:
    """Выводит только path/status, исключая credentials и содержимое приватных ответов."""
    if response.status_code != status:
        raise RuntimeError(
            f"{response.request.url.path}: ожидался {status}, получен {response.status_code}"
        )
    return response


def verify(
    base_url: str, browser_url: str | None, oidc: bool, report: dict
) -> dict:
    """Создаёт временные engineer-аккаунты и блокирует их после проверки всех устройств."""
    key = os.getenv("SUPPORT_SERVICE_API_KEY")
    if not key:
        raise ValueError("Задайте SUPPORT_SERVICE_API_KEY для проверки.")
    names: list[str] = []
    password = secrets.token_urlsafe(32)
    with httpx2.Client(
        base_url=base_url, headers={"X-API-Key": key}, trust_env=False, timeout=20
    ) as admin:
        try:
            for suffix in ("alice", "bob"):
                username = "access-" + suffix + "-" + uuid4().hex[:12]
                expect(
                    admin.post(
                        "/v1/admin/users",
                        json={
                            "username": username,
                            "display_name": "Проверка доступа",
                            "password": password,
                            "roles": ["engineer"],
                        },
                    ),
                    201,
                )
                names.append(username)
            with (
                httpx2.Client(base_url=base_url, trust_env=False, timeout=20) as alice,
                httpx2.Client(base_url=base_url, trust_env=False, timeout=20) as bob,
                httpx2.Client(base_url=base_url, trust_env=False, timeout=20) as second,
            ):
                first = expect(
                    alice.post(
                        "/v1/auth/login",
                        json={"username": names[0], "password": password},
                    )
                ).json()
                assert "id_token" not in first and "access_token" not in first
                alice.headers["X-CSRF-Token"] = first["csrf_token"]
                expect(alice.get("/v1/admin/users"), 403)
                expect(
                    alice.post(
                        "/v1/auth/logout", headers={"X-CSRF-Token": "incorrect"}
                    ),
                    403,
                )
                own = expect(alice.get("/v1/auth/sessions")).json()[0]["id"]
                other = expect(
                    bob.post(
                        "/v1/auth/login",
                        json={"username": names[1], "password": password},
                    )
                ).json()
                bob.headers["X-CSRF-Token"] = other["csrf_token"]
                expect(bob.delete(f"/v1/auth/sessions/{own}"), 404)
                expect(alice.get("/v1/auth/session"))
                report["checks"].append("cookie_csrf_rbac_owner")
                expect(
                    second.post(
                        "/v1/auth/login",
                        json={"username": names[0], "password": password},
                    )
                )
                expect(
                    alice.post(
                        "/v1/auth/password",
                        json={
                            "current_password": "incorrect",
                            "new_password": password + "changed",
                        },
                    ),
                    400,
                )
                expect(
                    alice.post(
                        "/v1/auth/password",
                        json={
                            "current_password": password,
                            "new_password": password + "changed",
                        },
                    ),
                    204,
                )
                expect(second.get("/v1/auth/session"), 401)
                expect(alice.get("/v1/auth/session"), 401)
                password += "changed"
                report["checks"].append("password_and_all_session_revocation")
            if browser_url:
                subprocess.run(
                    [
                        "node",
                        "node_modules/@playwright/test/cli.js",
                        "test",
                        "--grep",
                        "live access",
                        "--workers",
                        "1",
                    ],
                    cwd=ROOT / "frontend",
                    check=True,
                    env=dict(
                        os.environ,
                        WEB_E2E_URL=browser_url,
                        WEB_E2E_USERNAME=names[0],
                        WEB_E2E_PASSWORD=password,
                    ),
                )
                report["checks"].append("real_browser_account_desktop_mobile")
            if oidc:
                if not browser_url:
                    raise ValueError("Для OIDC-проверки задайте --browser-url.")
                username = os.getenv("KEYCLOAK_DEMO_USERNAME")
                password = os.getenv("KEYCLOAK_DEMO_PASSWORD")
                if not username or not password:
                    raise ValueError(
                        "Для OIDC-проверки задайте KEYCLOAK_DEMO_USERNAME и "
                        "KEYCLOAK_DEMO_PASSWORD."
                    )
                subprocess.run(
                    [
                        "node",
                        "node_modules/@playwright/test/cli.js",
                        "test",
                        "--grep",
                        "live OIDC",
                        "--project",
                        "desktop",
                        "--project",
                        "mobile",
                        "--workers",
                        "1",
                        "--trace",
                        "off",
                    ],
                    cwd=ROOT / "frontend",
                    check=True,
                    env=dict(
                        os.environ,
                        WEB_E2E_URL=browser_url,
                        WEB_E2E_OIDC_ORIGIN="http://127.0.0.1:8090",
                        WEB_E2E_OIDC_USERNAME=username,
                        WEB_E2E_OIDC_PASSWORD=password,
                    ),
                )
                report["checks"].append("real_browser_oidc_desktop_mobile")
            report["passed"] = True
            return report
        finally:
            for username in names:
                expect(
                    admin.patch(f"/v1/admin/users/{username}", json={"active": False})
                )


def main() -> int:
    """Принимает адреса API/Vite; токены провайдеров и платные запросы не используются."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser-url")
    parser.add_argument(
        "--oidc",
        action="store_true",
        help="Дополнительно проверить вход через локальный Keycloak.",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "data/agent/browser-access-report.json"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    report = {"passed": False, "checks": []}
    try:
        verify(args.base_url, args.browser_url, args.oidc, report)
        exit_code = 0
    except Exception as error:
        report["error_type"] = type(error).__name__
        exit_code = 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
