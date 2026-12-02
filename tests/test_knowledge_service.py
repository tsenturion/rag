"""Целевые проверки публичного контракта базы знаний."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agent_app.database import DatabaseRuntime
from agent_app.rag.models import RagCitation, RagReadiness, RagRetrievalResult
from agent_app.service.app import create_app
from agent_app.service.knowledge import knowledge_status, source_id_for_citation
from agent_app.service.operation_store import OperationRequest, OperationStore
from agent_app.service.operations import OperationService
from agent_app.service.web_config import WebConfig
from test_resource_management import Runtime, add_user, config_for, login

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def service(tmp_path):
    """Изолирует очередь и источники в SQLite без вызова CLI."""
    database = DatabaseRuntime(backend="sqlite")
    config = WebConfig(
        sqlite_path=tmp_path / "web.sqlite",
        data_dir=tmp_path / "web",
        operations_catalog=ROOT / "config/web_operations.yaml",
    )
    store = OperationStore(database, config)
    store.initialize()
    result = OperationService(store)
    store.heartbeat("worker", list(result.catalog()))
    yield result
    database.close()


def submit(service, profile, upstream_id=None):
    """Создаёт запуск с отдельным ключом идемпотентности."""
    return service.submit(
        "alice",
        OperationRequest(
            profile=profile,
            idempotency_key=str(uuid4()),
            upstream_id=upstream_id,
        ),
    )


def complete(service, record):
    """Завершает фиктивный запуск, не выполняя затратный этап."""
    token = str(uuid4())
    assert service.store.claim(token, [record.profile]).id == record.id
    service.store.finish(record.id, token, status="completed", exit_code=0)
    return service.store.get(record.id, "alice")


def test_status_reads_existing_client_without_embedding_calls():
    """Диагностика не запускает embedder и не открывает новый Qdrant client."""

    class Client:
        """Возвращает сведения об уже заполненной тестовой коллекции без записи."""

        def get_collection(self, name):
            """Подтверждает выбор коллекции и возвращает её размерность и число точек."""
            assert name == "collection"
            return SimpleNamespace(
                config=SimpleNamespace(
                    params=SimpleNamespace(
                        vectors=SimpleNamespace(size=3, distance="Cosine")
                    )
                ),
                points_count=2,
            )

        def scroll(self, **kwargs):
            """Отдаёт одну точку с метаданными, по которым сверяется embedding-профиль."""
            return [
                SimpleNamespace(
                    payload={"embedding_provider": "openai", "embedding_model": "model"}
                )
            ], None

    runtime = SimpleNamespace(
        config=SimpleNamespace(enabled=True),
        embedding_config=SimpleNamespace(
            provider="openai", model="model", dimensions=3, normalize=False
        ),
        vector_store_config=SimpleNamespace(
            collection_name="collection", vector_size=3, distance="Cosine"
        ),
        client=Client(),
        readiness=lambda: RagReadiness(enabled=True, ready=True),
        _embedding_models_match=lambda actual, expected, provider: actual == expected,
    )
    status = knowledge_status(runtime)
    assert status.ready and status.compatible is True
    assert status.collection.points_count == 2
    runtime.embedding_config.model = "other"
    assert knowledge_status(runtime).compatible is False


def test_profiles_publish_only_safe_metadata(service):
    """Профили не раскрывают локальный путь модели или служебный конфиг."""
    profiles = {profile.id: profile for profile in service.public_profiles()}
    assert profiles["prepare"].embedding_model is None
    assert profiles["embed-openai"].embedding_provider == "openai"
    assert profiles["embed-openai"].vector_size == 1536
    assert profiles["index-openai"].collection_name == "rag_chunks_openai"
    assert profiles["index-openai"].embedding_model == "text-embedding-3-small"
    assert "/" not in profiles["embed-local"].embedding_model


def test_prepare_availability_respects_parser_backend(service, monkeypatch):
    """Лёгкий parser не требует unstructured, остальные зависимости обязательны."""
    import agent_app.service.operations as operations

    backend = SimpleNamespace(value="lightweight")
    load_config = service._load_config

    def config_for_profile(profile):
        """Подменяет только парсер; остальным операциям оставляет настоящие настройки."""
        if profile.kind == "prepare":
            return SimpleNamespace(parser=SimpleNamespace(backend=backend.value))
        return load_config(profile)

    monkeypatch.setattr(
        service,
        "_load_config",
        config_for_profile,
    )
    monkeypatch.setattr(
        operations.importlib.util,
        "find_spec",
        lambda name: None if name == "unstructured" else object(),
    )
    assert "prepare" in service.available_profiles()
    backend.value = "unstructured"
    assert "prepare" not in service.available_profiles()


def test_rejects_incompatible_embed_and_index_before_queue(service):
    """Неверная цепочка останавливается до записи следующего задания."""
    prepared = complete(service, submit(service, "prepare"))
    chunked = complete(service, submit(service, "chunk-openai", prepared.id))
    with pytest.raises(HTTPException) as wrong_provider:
        submit(service, "embed-local", chunked.id)
    assert wrong_provider.value.status_code == 422
    embedded = complete(service, submit(service, "embed-openai", chunked.id))
    with pytest.raises(HTTPException) as wrong_dimension:
        submit(service, "index-local", embedded.id)
    assert wrong_dimension.value.status_code == 422
    assert submit(service, "index-openai", embedded.id).id


def test_source_reference_requires_owner_and_prepare_input(service):
    """Цитата из общей коллекции не выдаёт чужой или случайный ID загрузки."""
    source = service.add_source("alice", "guide.txt", b"content")
    other = service.add_source("bob", "other.txt", b"content")
    prepared = service.submit(
        "alice",
        OperationRequest(
            profile="prepare", idempotency_key=str(uuid4()), source_ids=[source.id]
        ),
    )
    own_path = str(service.job_dir(prepared.id) / "inputs" / f"{source.id}.txt")
    foreign_path = str(service.job_dir(prepared.id) / "inputs" / f"{other.id}.txt")
    assert source_id_for_citation(own_path, "alice", service) == source.id
    assert source_id_for_citation(own_path, "bob", service) is None
    assert source_id_for_citation(foreign_path, "alice", service) is None
    assert source_id_for_citation(f"/shared/{source.id}.txt", "alice", service) is None


def test_http_metadata_audit_and_manifest_preview(tmp_path):
    """Метаданные проверяют владельца, а manifest-preview скрывает config."""
    config = config_for(tmp_path)
    runtime = Runtime(config)
    app = create_app(runtime=runtime)
    with TestClient(app, base_url="https://testserver") as client:
        runtime.rag_runtime = SimpleNamespace(
            config=SimpleNamespace(enabled=False),
            embedding_config=None,
            vector_store_config=None,
            client=None,
            readiness=lambda: RagReadiness(enabled=False, ready=True),
        )
        add_user(config, runtime.database, "alice")
        add_user(config, runtime.database, "bob")
        alice = login(client, "alice")
        uploaded = client.post(
            "/v1/knowledge/sources?filename=guide.txt",
            headers=alice,
            content=b"document",
        )
        assert uploaded.status_code == 201, uploaded.text
        source_id = uploaded.json()["id"]
        assert client.get("/v1/knowledge/status").json() == {
            "enabled": False,
            "ready": False,
            "compatible": None,
            "embedding": None,
            "collection": None,
            "warnings": [],
            "error": None,
        }
        assert (
            client.get(f"/v1/knowledge/sources/{source_id}/metadata").json()["id"]
            == source_id
        )
        login(client, "bob")
        assert (
            client.get(f"/v1/knowledge/sources/{source_id}/metadata").status_code == 404
        )
        alice = login(client, "alice")
        store = OperationStore(runtime.database, config.web)
        operation = store.submit(
            "alice",
            OperationRequest(
                profile="prepare", idempotency_key=str(uuid4()), source_ids=[source_id]
            ),
        )
        service = OperationService(store)
        source_path = str(service.job_dir(operation.id) / "inputs" / f"{source_id}.txt")
        runtime.rag_runtime.retrieve = lambda query, top_k: RagRetrievalResult(
            query=query,
            citations=[
                RagCitation(
                    reference="[1]",
                    point_id="point",
                    chunk_id="chunk",
                    source=source_path,
                    score=0.9,
                    excerpt="Фрагмент",
                )
            ],
        )
        search = client.post(
            "/v1/knowledge/search", headers=alice, json={"query": "пример"}
        )
        assert search.status_code == 200, search.text
        assert search.json()["citations"][0]["source_id"] == source_id
        artifact_dir = service.job_dir(operation.id) / "artifacts"
        artifact_dir.mkdir(parents=True)
        (artifact_dir / "manifest.json").write_text(
            '{"config":{"api_key":"secret"},"count":1}', encoding="utf-8"
        )
        artifact_id = service.artifacts(operation.id)[0].id
        preview = client.get(f"/v1/operations/{operation.id}/preview/{artifact_id}")
        assert preview.status_code == 200, preview.text
        assert preview.json()["data"] == {"count": 1}
        store.cancel(operation.id, "alice")
        assert (
            client.delete(
                f"/v1/knowledge/sources/{source_id}", headers=alice
            ).status_code
            == 204
        )
        actions = {event.action for event in runtime.security_audit.list()}
        assert {"knowledge.source.create", "knowledge.source.delete"} <= actions
    runtime.close()
