"""Проверяет реальный web-чат в Docker/API и браузере с одним платным запросом LLM."""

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


def verify(base_url: str, browser_url: str) -> dict:
    """Создаёт временного engineer, проверяет браузерный сценарий и отзывает аккаунт."""
    key = os.getenv("SUPPORT_SERVICE_API_KEY")
    if not key:
        raise ValueError("Задайте SUPPORT_SERVICE_API_KEY в .env.")
    username = "chat-check-" + uuid4().hex[:12]
    password = secrets.token_urlsafe(32)
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "passed": False,
        "checks": [],
    }
    created = False
    with httpx2.Client(
        base_url=base_url,
        headers={"X-API-Key": key},
        trust_env=False,
        timeout=20,
    ) as admin:
        try:
            response = admin.post(
                "/v1/admin/users",
                json={
                    "username": username,
                    "display_name": "Проверка чата",
                    "password": password,
                    "roles": ["engineer"],
                },
            )
            if response.status_code != 201:
                raise RuntimeError(f"Создание аккаунта: HTTP {response.status_code}.")
            created = True
            subprocess.run(
                [
                    "node",
                    "node_modules/@playwright/test/cli.js",
                    "test",
                    "tests/e2e/chat-live.spec.ts",
                    "--project",
                    "desktop",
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
                    WEB_E2E_CHAT_USERNAME=username,
                    WEB_E2E_CHAT_PASSWORD=password,
                ),
            )
            report["checks"] = [
                "browser_login_and_chat",
                "real_llm_tools_and_rag",
                "persisted_history_and_idempotent_replay",
                "desktop_mobile_layout_and_delete",
            ]
            report["passed"] = True
            return report
        finally:
            if created:
                response = admin.patch(
                    f"/v1/admin/users/{username}", json={"active": False}
                )
                if response.status_code != 200:
                    raise RuntimeError(f"Отзыв аккаунта: HTTP {response.status_code}.")


def main() -> None:
    """Запускает только сценарий чата и сохраняет краткий отчёт без паролей и токенов."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser-url", default="http://127.0.0.1:5173")
    parser.add_argument(
        "--report", type=Path, default=ROOT / "data/agent/chat-report.json"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", override=False)
    try:
        report = verify(args.base_url, args.browser_url)
    except Exception as exc:
        # Внешние ответы могут содержать приватные данные: сохраняем только тип сбоя.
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
