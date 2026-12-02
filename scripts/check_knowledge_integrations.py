"""Проверяет web-RAG на реальном worker; платные этапы включаются явным флагом."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
from uuid import uuid4

from dotenv import load_dotenv
import httpx2
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

ROOT = Path(__file__).resolve().parents[1]


def checked(response: httpx2.Response, status: int = 200) -> httpx2.Response:
    """Не раскрывает cookie, ключи или содержимое ответа при ошибке проверки."""
    if response.status_code != status:
        raise RuntimeError(
            f"{response.request.url.path}: HTTP {response.status_code}, ожидался {status}."
        )
    return response


def fixtures(directory: Path) -> None:
    """Создаёт четыре маленьких документа библиотечным PDF writer, без скачивания корпуса."""
    (directory / "guide.txt").write_text(
        "Инженер проверяет доступность портала через GET /health. При ошибке 503 он фиксирует инцидент, время и компонент.\n\n"
        "Восстановление подтверждают повторным контрольным запросом и записью результата в заявке.",
        encoding="utf-8",
    )
    (directory / "guide.html").write_text(
        "<html><body><nav>Меню</nav><h1>Проверка портала инженером</h1>"
        "<p>Проверить доступность и зафиксировать инцидент в корпоративном портале.</p>"
        "<ul><li>Проверить DNS и результат GET /health.</li></ul><pre>GET /health</pre></body></html>",
        encoding="utf-8",
    )
    (directory / "guide.csv").write_text(
        "компонент;проверка;действие\nпортал;HTTP 503;создать инцидент и проверить DNS\n"
        "портал;HTTP 200;подтвердить восстановление и закрыть инцидент\n",
        encoding="utf-8",
    )
    writer = PdfWriter()
    page = writer.add_blank_page(width=500, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {NameObject("/F1"): writer._add_object(font)}
            )
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 10 Tf 30 130 Td "
        b"(The engineer verifies portal availability with a health request.) Tj 0 -16 Td "
        b"(An incident includes the timestamp, component and observed error.) Tj 0 -16 Td "
        b"(After a configuration change the engineer repeats the request) Tj 0 -16 Td "
        b"(and records the successful recovery before closing the incident.) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    with (directory / "guide.pdf").open("wb") as output:
        writer.write(output)


def remove_test_vectors(embedding_run_ids: list[str]) -> None:
    """Удаляет только точки проверочных embedding-запусков, не меняя остальную коллекцию."""
    if not embedding_run_ids:
        return
    code = f"""
import os
from agent_app.config import load_agent_config
from qdrant_client import models
from rag_prep.vector_store_stages.client import qdrant_client_context
config = load_agent_config(os.environ['SUPPORT_AGENT_CONFIG'])
with qdrant_client_context(config.rag.vector_store) as client:
    client.delete(collection_name=config.rag.vector_store.collection_name,
        points_selector=models.FilterSelector(filter=models.Filter(must=[
            models.FieldCondition(key='metadata.embedding_run_id', match=models.MatchAny(any={embedding_run_ids!r}))
        ])), wait=True)
"""
    subprocess.run(
        ["docker", "compose", "exec", "-T", "support-agent", "python", "-c", code],
        cwd=ROOT,
        check=True,
    )


def verify(args) -> dict:
    """Изолирует браузерные проверки аккаунтами и отзывает доступ после завершения."""
    key = os.getenv("SUPPORT_SERVICE_API_KEY")
    if not key:
        raise ValueError("Задайте SUPPORT_SERVICE_API_KEY в .env.")
    suffix, password = uuid4().hex[:12], secrets.token_urlsafe(32)
    username, viewer = f"knowledge-check-{suffix}", f"knowledge-viewer-{suffix}"
    created = []
    report = {"passed": False, "with_api": args.with_api, "checks": []}
    with (
        httpx2.Client(
            base_url=args.base_url,
            headers={"X-API-Key": key},
            trust_env=False,
            timeout=30,
        ) as admin,
        httpx2.Client(base_url=args.base_url, trust_env=False, timeout=30) as owner,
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
                    raise RuntimeError("HTTP-сервис не перешёл в состояние ready.")
                time.sleep(2)
            for name, role in ((username, "operator"), (viewer, "viewer")):
                checked(
                    admin.post(
                        "/v1/admin/users",
                        json={
                            "username": name,
                            "display_name": "Проверка базы знаний",
                            "password": password,
                            "roles": [role],
                        },
                    ),
                    201,
                )
                created.append(name)
            session = checked(
                owner.post(
                    "/v1/auth/login", json={"username": username, "password": password}
                )
            ).json()
            owner.headers["X-CSRF-Token"] = session["csrf_token"]
            # Heartbeat проверяется отдельно от /ready: HTTP может быть готов, а нужного worker ещё нет.
            deadline = time.monotonic() + 60
            while True:
                profiles = checked(owner.get("/v1/operations/profiles")).json()
                expected = {
                    "prepare",
                    "chunk-openai",
                    *(["embed-openai", "index-openai"] if args.with_api else []),
                }
                if expected <= {
                    item["id"] for item in profiles if item["worker_ready"]
                }:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("Worker не объявил необходимые RAG-профили.")
                time.sleep(2)
            with tempfile.TemporaryDirectory(
                prefix="rag-knowledge-check-"
            ) as temporary:
                fixtures(Path(temporary))
                subprocess.run(
                    [
                        "node",
                        "node_modules/@playwright/test/cli.js",
                        "test",
                        "tests/e2e/knowledge-live.spec.ts",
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
                        WEB_E2E_KNOWLEDGE_USERNAME=username,
                        WEB_E2E_KNOWLEDGE_PASSWORD=password,
                        WEB_E2E_KNOWLEDGE_VIEWER=viewer,
                        WEB_E2E_KNOWLEDGE_FIXTURES=temporary.replace("\\", "/"),
                        WEB_E2E_KNOWLEDGE_WITH_API="1" if args.with_api else "0",
                    ),
                )
            report["checks"] = [
                "upload_pdf_txt_html_csv",
                "prepare_chunk_worker_postgresql",
                "artifacts_logs_reload_desktop_mobile",
                "viewer_readonly",
            ]
            if args.with_api:
                report["checks"].append("real_embedding_index_search_source_link")
            report["passed"] = True
            return report
        finally:
            if username in created and "X-CSRF-Token" in owner.headers:
                operations = checked(
                    owner.get("/v1/operations", params={"limit": 200})
                ).json()["items"]
                runs = []
                for operation in operations:
                    if operation["status"] in {"queued", "running", "cancel_requested"}:
                        owner.delete(f"/v1/operations/{operation['id']}")
                    if (
                        operation["profile"] == "embed-openai"
                        and operation["status"] == "completed"
                    ):
                        artifacts = checked(
                            owner.get(f"/v1/operations/{operation['id']}/artifacts")
                        ).json()
                        manifest = next(
                            (
                                item
                                for item in artifacts
                                if item["name"] == "manifest.json"
                            ),
                            None,
                        )
                        if manifest:
                            data = checked(
                                owner.get(
                                    f"/v1/operations/{operation['id']}/preview/{manifest['id']}"
                                )
                            ).json()["data"]
                            runs.append(data["run_id"])
                remove_test_vectors(runs)
                for source in checked(
                    owner.get("/v1/knowledge/sources", params={"limit": 200})
                ).json():
                    owner.delete(f"/v1/knowledge/sources/{source['id']}")
            for name in created:
                checked(admin.patch(f"/v1/admin/users/{name}", json={"active": False}))


def main() -> None:
    """Флаг API не включается неявно; отчёт не содержит документов и credentials."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser-url", default="http://127.0.0.1:5173")
    parser.add_argument(
        "--with-api",
        action="store_true",
        help="Также рассчитать OpenAI embeddings, индексировать и выполнить поиск.",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "data/agent/knowledge-report.json"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", override=False)
    report = {"passed": False}
    try:
        report = verify(args)
    except Exception as error:
        report = {"passed": False, "error_type": type(error).__name__}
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
