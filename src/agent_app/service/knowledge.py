"""Публичные контракты и безопасная диагностика базы знаний."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field

from agent_app.rag.models import RagCitation, RagRetrievalResult
from agent_app.service.operations import OperationService, SourceRecord

LOGGER = logging.getLogger(__name__)


class KnowledgeEmbedding(BaseModel):
    """Открытые параметры модели, определяющие совместимость поиска."""

    provider: str
    model: str
    dimensions: int | None
    normalize: bool


class KnowledgeCollection(BaseModel):
    """Фактические параметры существующей коллекции Qdrant."""

    name: str
    vector_size: int | None
    distance: str | None
    points_count: int | None


class KnowledgeStatus(BaseModel):
    """Состояние RAG без запуска модели или открытия нового клиента."""

    enabled: bool
    ready: bool
    compatible: bool | None
    embedding: KnowledgeEmbedding | None
    collection: KnowledgeCollection | None
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class KnowledgeCitation(RagCitation):
    """Цитата с идентификатором только принадлежащей пользователю загрузки."""

    source_id: str | None = None


class KnowledgeSearchResult(RagRetrievalResult):
    """Результат поиска с проверенными ссылками на загруженные источники."""

    citations: list[KnowledgeCitation] = Field(default_factory=list)


class ArtifactPreview(BaseModel):
    """Ограниченная страница JSONL либо небольшой JSON-артефакт."""

    items: list[dict[str, Any]] | None = None
    data: Any | None = None
    next_offset: int | None = None


class OperationLog(BaseModel):
    """Обезличенный фрагмент журнала и байтовый курсор."""

    text: str
    next_offset: int


def knowledge_status(runtime) -> KnowledgeStatus:
    """Проверяет живую коллекцию без создания embedder и повторного соединения."""
    embedding = runtime.embedding_config
    vector_store = runtime.vector_store_config
    enabled = runtime.config.enabled
    readiness = runtime.readiness()
    public_embedding = (
        KnowledgeEmbedding(
            provider=embedding.provider,
            model=Path(embedding.model).name
            if embedding.provider == "local"
            else embedding.model,
            dimensions=embedding.dimensions,
            normalize=embedding.normalize,
        )
        if embedding is not None
        else None
    )
    warnings: list[str] = []
    collection = None
    compatible = None
    error = None
    if enabled and runtime.client is None:
        warnings.append("Клиент векторного хранилища не подключён.")
    if enabled and runtime.client is not None and vector_store is not None:
        try:
            info = runtime.client.get_collection(vector_store.collection_name)
            vectors = info.config.params.vectors
            if isinstance(vectors, dict):
                vectors = next(iter(vectors.values())) if len(vectors) == 1 else None
            size = getattr(vectors, "size", None)
            distance = getattr(vectors, "distance", None)
            distance_name = getattr(distance, "value", distance)
            collection = KnowledgeCollection(
                name=vector_store.collection_name,
                vector_size=size,
                distance=str(distance_name) if distance_name is not None else None,
                points_count=getattr(info, "points_count", None),
            )
            compatible = (
                size == vector_store.vector_size
                and distance_name == vector_store.distance
            )
            if embedding is not None and embedding.dimensions is not None:
                compatible = compatible and embedding.dimensions == size
            if not compatible:
                warnings.append(
                    "Параметры коллекции не соответствуют конфигурации поиска."
                )
            if collection.points_count == 0:
                warnings.append("Коллекция пока не содержит документов.")
            records, _ = runtime.client.scroll(
                collection_name=vector_store.collection_name,
                limit=1,
                with_payload=True,
                with_vectors=False,
            )
            if records and embedding is not None:
                payload = records[0].payload or {}
                metadata = payload.get("metadata") or {}
                if not isinstance(metadata, dict):
                    metadata = {}
                provider = payload.get("embedding_provider") or metadata.get(
                    "embedding_provider"
                )
                model = payload.get("embedding_model") or metadata.get(
                    "embedding_model"
                )
                if provider and provider != embedding.provider:
                    compatible = False
                if model and not runtime._embedding_models_match(
                    str(model), embedding.model, provider=embedding.provider
                ):
                    compatible = False
                if compatible is False and not warnings:
                    warnings.append(
                        "Модель коллекции не соответствует конфигурации поиска."
                    )
        except Exception:
            LOGGER.warning("Не удалось прочитать состояние коллекции базы знаний")
            error = "Не удалось прочитать состояние коллекции."
            compatible = None
    if readiness.error:
        error = "Поиск в базе знаний недоступен."
    return KnowledgeStatus(
        enabled=enabled,
        ready=enabled
        and readiness.ready
        and compatible is True
        and collection is not None
        and collection.points_count != 0,
        compatible=compatible,
        embedding=public_embedding,
        collection=collection,
        warnings=warnings,
        error=error,
    )


def source_id_for_citation(
    source: str | None, owner: str, service: OperationService
) -> str | None:
    """Сопоставляет UUID-имя из prepare только с записью владельца."""
    if not source:
        return None
    path = Path(source.replace("\\", "/"))
    filename = path.name
    try:
        source_id = str(UUID(Path(filename).stem))
    except ValueError:
        return None
    parts = path.parts
    if len(parts) < 4 or parts[-2] != "inputs" or parts[-4] != "operations":
        return None
    try:
        operation_id = str(UUID(parts[-3]))
        record = service.store.get(operation_id, owner)
    except (ValueError, HTTPException):
        return None
    expected_path = service.job_dir(operation_id) / "inputs" / filename
    if (
        source_id not in record.request.source_ids
        or path.resolve() != expected_path.resolve()
    ):
        return None
    with service.store.database.connection(service.store.path) as conn:
        row = conn.execute(
            "SELECT id FROM web_sources WHERE id = ? AND user_id = ?",
            (source_id, owner),
        ).fetchone()
    return source_id if row is not None else None


def source_metadata(
    source_id: str, owner: str, service: OperationService
) -> SourceRecord | None:
    """Читает карточку источника без загрузки тела и проверки hash файла."""
    with service.store.database.connection(service.store.path) as conn:
        row = conn.execute(
            "SELECT * FROM web_sources WHERE id = ? AND user_id = ?",
            (source_id, owner),
        ).fetchone()
    return SourceRecord.model_validate(dict(row)) if row is not None else None
