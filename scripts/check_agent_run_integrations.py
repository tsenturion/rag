"""Проверяет фоновые агенты, сравнение и браузер на реальных API без пересчёта корпуса."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx2
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def checked(response: httpx2.Response, status: int = 200) -> httpx2.Response:
    """Сообщает только endpoint и статус, не раскрывая prompt, credentials или ответ."""
    if response.status_code != status:
        raise RuntimeError(
            f"{response.request.url.path}: HTTP {response.status_code}, ожидался {status}"
        )
    return response


def wait_operation(client: httpx2.Client, operation_id: str) -> dict:
    """Ограничивает ожидание и отличает принятую задачу от успешно выполненной."""
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        record = checked(client.get(f"/v1/operations/{operation_id}")).json()
        if record["status"] in {"completed", "failed", "cancelled", "interrupted"}:
            if record["status"] != "completed":
                raise RuntimeError(
                    f"Задание {operation_id}: {record['status']}; подробности в execution.log"
                )
            return record
        time.sleep(2)
    client.delete(f"/v1/operations/{operation_id}")
    raise RuntimeError(f"Истекло ожидание задания {operation_id}")


def verify(args) -> dict:
    """Проверяет реальную очередь одним пользователем и IDOR другим; доступ отзывает в finally."""
    key = os.getenv("SUPPORT_SERVICE_API_KEY")
    if not key:
        raise ValueError("Задайте SUPPORT_SERVICE_API_KEY в .env")
    suffix, password = uuid4().hex[:12], secrets.token_urlsafe(32)
    names = [f"runs-check-{suffix}", f"runs-viewer-{suffix}", f"runs-other-{suffix}"]
    if args.reuse_owner:
        names[0] = args.reuse_owner
    created = []
    with (
        httpx2.Client(
            base_url=args.base_url,
            headers={"X-API-Key": key},
            trust_env=False,
            timeout=30,
        ) as admin,
        httpx2.Client(base_url=args.base_url, trust_env=False, timeout=30) as owner,
        httpx2.Client(base_url=args.base_url, trust_env=False, timeout=30) as other,
    ):
        try:
            deadline = time.monotonic() + 90
            while True:
                try:
                    if admin.get("/ready").status_code == 200:
                        break
                except httpx2.TransportError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("Сервис не перешёл в ready")
                time.sleep(2)
            for name, role in zip(
                names, ["operator", "viewer", "operator"], strict=True
            ):
                if name == args.reuse_owner:
                    checked(
                        admin.patch(
                            f"/v1/admin/users/{name}",
                            json={
                                "active": True,
                                "password": password,
                                "roles": ["engineer"],
                            },
                        )
                    )
                else:
                    checked(
                        admin.post(
                            "/v1/admin/users",
                            json={
                                "username": name,
                                "display_name": "Проверка запусков",
                                "password": password,
                                "roles": [role],
                            },
                        ),
                        201,
                    )
                created.append(name)
            for client, name in [(owner, names[0]), (other, names[2])]:
                session = checked(
                    client.post(
                        "/v1/auth/login", json={"username": name, "password": password}
                    )
                ).json()
                client.headers["X-CSRF-Token"] = session["csrf_token"]
            deadline = time.monotonic() + 60
            profiles = {
                f"multi-agent-{args.provider}",
                f"agent-compare-{args.provider}",
            }
            while True:
                ready = {
                    item["id"]
                    for item in checked(owner.get("/v1/operations/profiles")).json()
                    if item["worker_ready"]
                }
                if profiles <= ready:
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError("Нет готового worker для агентских профилей")
                time.sleep(2)
            operations = []
            for profile in [
                f"multi-agent-{args.provider}",
                f"agent-compare-{args.provider}",
            ]:
                payload = {
                    "profile": profile,
                    "idempotency_key": str(uuid4()),
                    "message": "По базе знаний перечисли обязательные поля заявки инженера и действия, если данных недостаточно. Ничего не изменяй, приложи источники.",
                }
                existing_id = (
                    args.reuse_operation
                    if profile.startswith("multi-agent-")
                    else args.reuse_comparison
                )
                if existing_id:
                    accepted = checked(
                        owner.get(f"/v1/operations/{existing_id}")
                    ).json()
                else:
                    accepted = checked(
                        owner.post("/v1/agent-operations", json=payload), 202
                    ).json()
                    repeated = checked(
                        owner.post("/v1/agent-operations", json=payload), 202
                    ).json()
                    assert accepted["id"] == repeated["id"]
                operations.append(accepted["id"])
                print(f"Проверяется {profile}: {accepted['id']}", flush=True)
                checked(other.get(f"/v1/operations/{accepted['id']}"), 404)
                wait_operation(owner, accepted["id"])
                result = checked(
                    owner.get(f"/v1/operations/{accepted['id']}/agent-result")
                ).json()
                checked(other.get(f"/v1/operations/{accepted['id']}/agent-result"), 404)
                response = result.get("result")
                if response:
                    assert (
                        response["tasks"]
                        and response["lifecycle"]
                        and response["llm_calls"]
                    )
                    assert response["citations"], "Запуск не приложил источники"
                    checked(
                        other.get(f"/v1/multi-agent/history/{response['run_id']}"), 404
                    )
                else:
                    case = result["comparison"]["cases"][0]
                    assert case["single"]["citations"] and case["multi"]["citations"], (
                        "Сравнение не приложило источники обоих режимов"
                    )
                    assert case["multi"]["llm_calls"]
            subprocess.run(
                [
                    "node",
                    "node_modules/@playwright/test/cli.js",
                    "test",
                    "tests/e2e/runs-live.spec.ts",
                    "--workers",
                    "1",
                    "--trace",
                    "off",
                ],
                cwd=ROOT / "frontend",
                check=True,
                env=dict(
                    os.environ,
                    WEB_E2E_URL=args.browser_url,
                    WEB_E2E_RUNS_USERNAME=names[0],
                    WEB_E2E_RUNS_PROVIDER=args.provider,
                    WEB_E2E_RUNS_PASSWORD=password,
                    WEB_E2E_RUNS_VIEWER=names[1],
                    WEB_E2E_RUNS_OPERATION=operations[0],
                    WEB_E2E_RUNS_COMPARISON=operations[1],
                ),
            )
            return {
                "passed": True,
                "provider": args.provider,
                "reused": bool(args.reuse_owner),
                "checks": [
                    *(
                        ["reused_saved_artifacts"]
                        if args.reuse_owner
                        else ["worker_real_api", "idempotency"]
                    ),
                    "owner_isolation",
                    "real_citations_usage",
                    "graph_timeline_desktop_mobile",
                    "reload",
                    "readonly_viewer",
                ],
                "operation_ids": operations,
            }
        finally:
            if names[0] in created and "X-CSRF-Token" in owner.headers:
                for item in checked(
                    owner.get("/v1/operations", params={"limit": 200})
                ).json()["items"]:
                    if item["status"] in {"queued", "running", "cancel_requested"}:
                        owner.delete(f"/v1/agent-operations/{item['id']}")
            for name in created:
                checked(admin.patch(f"/v1/admin/users/{name}", json={"active": False}))


def main() -> None:
    """Платные проверки разрешаются флагом; модели и embeddings корпуса не скачиваются."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--with-api",
        action="store_true",
        help="Разрешить платные вызовы LLM и query embeddings",
    )
    parser.add_argument("--provider", choices=["openai", "gigachat"], required=True)
    parser.add_argument(
        "--reuse-owner", help="Временный runs-check аккаунт предыдущей проверки"
    )
    parser.add_argument("--reuse-operation", help="Уже завершённое задание multi-agent")
    parser.add_argument("--reuse-comparison", help="Уже завершённое сравнение")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser-url", default="http://127.0.0.1:5173")
    parser.add_argument(
        "--report", type=Path, default=ROOT / "data/agent/runs-report.json"
    )
    args = parser.parse_args()
    reuse = [args.reuse_owner, args.reuse_operation, args.reuse_comparison]
    if any(reuse) and (
        not all(reuse)
        or not re.fullmatch(r"runs-check-[a-f0-9]{12}", args.reuse_owner or "")
    ):
        parser.error("Для повтора задайте временный runs-check аккаунт и оба ID")
    if not args.with_api and not all(reuse):
        parser.error("Для реальной проверки явно передайте --with-api")
    load_dotenv(ROOT / ".env", override=False)
    report = {"passed": False}
    try:
        report = verify(args)
    except Exception as exc:
        report["error_type"] = type(exc).__name__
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
