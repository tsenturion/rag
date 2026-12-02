"""Проверяет память, инциденты и проекты в Docker/API и браузере без LLM-вызовов."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
from uuid import uuid4

from dotenv import load_dotenv
import httpx2

ROOT = Path(__file__).resolve().parents[1]


def checked(response: httpx2.Response, status: int = 200) -> httpx2.Response:
    """Сообщает только HTTP-статус и путь, не записывая cookie или приватный ответ."""
    if response.status_code != status:
        raise RuntimeError(
            f"{response.request.url.path}: HTTP {response.status_code}, ожидался {status}."
        )
    return response


def seed_context(username: str, session_id: str, service: str) -> None:
    """Создаёт проверочный буфер и summary существующими сервисами внутри контейнера."""
    code = f"""
import os
from agent_app.config import load_agent_config
from agent_app.database import DatabaseRuntime
from agent_app.memory.store import MemoryStore
from agent_app.memory.summary import SummaryMemory
config = load_agent_config(os.environ['SUPPORT_AGENT_CONFIG'])
database = DatabaseRuntime.from_config(config.persistence)
store = MemoryStore(config.memory.sqlite_path, database=database)
store.save_conversation_history(user_id={username!r}, session_id={session_id!r}, messages=[
    {{'role': 'user', 'content': 'Портал заявок недоступен после обновления.'}},
    {{'role': 'assistant', 'content': 'Начнём с проверки DNS и ответа /health.'}},
])
SummaryMemory(store, user_id={username!r}, session_id={session_id!r}, max_chars=config.agent.max_summary_chars).save('Первичная проверка портала: DNS и /health; изменение обнаружено после обновления.')
database.close()
"""
    subprocess.run(
        ["docker", "compose", "exec", "-T", service, "python", "-c", code],
        cwd=ROOT,
        check=True,
    )


def verify(base_url: str, browser_url: str, docker_service: str) -> dict:
    """Изолирует проверку временными аккаунтами и отзывает доступ после завершения."""
    key = os.getenv("SUPPORT_SERVICE_API_KEY")
    if not key:
        raise ValueError("Задайте SUPPORT_SERVICE_API_KEY в .env.")
    suffix, password = uuid4().hex[:12], secrets.token_urlsafe(32)
    names: list[str] = []
    username, viewer, bob = (
        f"resource-check-{kind}-{suffix}" for kind in ("engineer", "viewer", "other")
    )
    session_id = "resource-context-" + suffix
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "passed": False,
        "checks": [],
    }
    with (
        httpx2.Client(
            base_url=base_url, headers={"X-API-Key": key}, trust_env=False, timeout=20
        ) as admin,
        httpx2.Client(base_url=base_url, trust_env=False, timeout=20) as owner,
        httpx2.Client(base_url=base_url, trust_env=False, timeout=20) as other,
    ):
        try:
            checked(admin.get("/ready"))
            for name, roles in (
                (username, ["engineer"]),
                (viewer, ["viewer"]),
                (bob, ["engineer"]),
            ):
                checked(
                    admin.post(
                        "/v1/admin/users",
                        json={
                            "username": name,
                            "display_name": "Проверка ресурсов",
                            "password": password,
                            "roles": roles,
                        },
                    ),
                    201,
                )
                names.append(name)
            for client, name in ((owner, username), (other, bob)):
                login = checked(
                    client.post(
                        "/v1/auth/login", json={"username": name, "password": password}
                    )
                ).json()
                client.headers["X-CSRF-Token"] = login["csrf_token"]
            record = checked(
                owner.post(
                    "/v1/memories",
                    json={
                        "key": "engineering_channel",
                        "value": "Обращения принимаются через корпоративный портал.",
                        "ttl_seconds": 3600,
                    },
                ),
                201,
            ).json()
            checked(other.get(f"/v1/memories/{record['id']}"), 404)
            checked(
                other.patch(
                    f"/v1/memories/{record['id']}", json={"value": "Чужое изменение"}
                ),
                404,
            )
            changed = checked(
                owner.patch(f"/v1/memories/{record['id']}", json={"ttl_seconds": None})
            ).json()
            assert changed["ttl_seconds"] is None
            checked(owner.delete(f"/v1/memories/{record['id']}"), 204)
            project = checked(
                owner.post(
                    "/v1/projects",
                    json={
                        "project_name": "Контроль доступа к порталу",
                        "goal": "Проверить разграничение операций проекта.",
                    },
                ),
                201,
            ).json()
            task = checked(
                owner.post(
                    f"/v1/projects/{project['id']}/tasks",
                    json={"task_title": "Проверить доступ владельца"},
                ),
                201,
            ).json()
            checked(other.get(f"/v1/projects/{project['id']}"), 404)
            checked(
                other.delete(f"/v1/projects/{project['id']}/tasks/{task['id']}"), 404
            )
            checked(owner.delete(f"/v1/memories/{project['id']}"), 409)
            checked(owner.delete(f"/v1/projects/{project['id']}"), 204)
            checked(owner.get(f"/v1/memories/{task['id']}"), 404)
            seed_context(username, session_id, docker_service)
            context = checked(
                owner.get("/v1/memory/context", params={"session_id": session_id})
            ).json()
            assert (
                len(context["messages"]) == 2
                and context["summary"]["source"] == "system"
            )
            foreign_context = checked(
                other.get("/v1/memory/context", params={"session_id": session_id})
            ).json()
            assert (
                not foreign_context["messages"] and foreign_context["summary"] is None
            )
            report["checks"].extend(
                [
                    "owner_scope_and_domain_boundaries",
                    "ttl_null_and_atomic_project_delete",
                    "persisted_buffer_summary_without_llm",
                ]
            )
            subprocess.run(
                [
                    "node",
                    "node_modules/@playwright/test/cli.js",
                    "test",
                    "tests/e2e/resources-live.spec.ts",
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
                    WEB_E2E_RESOURCE_USERNAME=username,
                    WEB_E2E_RESOURCE_PASSWORD=password,
                    WEB_E2E_RESOURCE_VIEWER=viewer,
                    WEB_E2E_RESOURCE_SESSION=session_id,
                ),
            )
            report["checks"].append("browser_crud_reload_readonly_desktop_mobile")
            report["passed"] = True
            return report
        finally:
            # Очистка относится только к ресурсам уникального проверочного владельца.
            if username in names:
                owner.delete(f"/v1/sessions/{session_id}", params={"user_id": username})
                for item in owner.get("/v1/projects").json().get("items", []):
                    owner.delete(f"/v1/projects/{item['id']}")
                for item in owner.get("/v1/incidents").json().get("items", []):
                    owner.delete(f"/v1/incidents/{item['id']}")
                for item in owner.get("/v1/memories").json().get("items", []):
                    owner.delete(f"/v1/memories/{item['id']}")
            for name in names:
                checked(admin.patch(f"/v1/admin/users/{name}", json={"active": False}))


def main() -> None:
    """Запускает только ресурсный сценарий и сохраняет безопасный краткий отчёт."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser-url", default="http://127.0.0.1:5173")
    parser.add_argument("--docker-service", default="support-agent")
    parser.add_argument(
        "--report", type=Path, default=ROOT / "data/agent/resources-report.json"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", override=False)
    report = {"passed": False}
    try:
        report = verify(args.base_url, args.browser_url, args.docker_service)
    except Exception as exc:
        report = {"passed": False, "error_type": type(exc).__name__}
        raise
    finally:
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
