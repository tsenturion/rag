"""Регрессии конкурентных доменных операций и TTL на SQLite и PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from threading import Barrier
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from agent_app.database import DatabaseRuntime
from agent_app.memory.store import (
    DomainConflictError,
    DomainParentNotFoundError,
    MemoryStore,
)
from agent_app.models import MemoryRecord, utc_now
from agent_app.support.projects import (
    CreateProjectInput,
    TaskInput,
    create_project,
    create_task,
)


@pytest.fixture(params=["sqlite", "postgresql"])
def store(request, tmp_path):
    """Изолирует PostgreSQL случайной схемой, а SQLite отдельным файлом теста."""
    namespace = "domain_test_" + uuid4().hex
    url = os.getenv("TEST_POSTGRES_URL")
    if request.param == "postgresql":
        if not url:
            pytest.skip("Задайте TEST_POSTGRES_URL для целевой PostgreSQL-проверки.")
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(namespace)))
        database = DatabaseRuntime(
            backend="postgresql",
            database_url=make_conninfo(url, options=f"-c search_path={namespace}"),
        )
    else:
        database = DatabaseRuntime(backend="sqlite")
    try:
        yield MemoryStore(tmp_path / "memory.sqlite", database=database)
    finally:
        database.close()
        if request.param == "postgresql":
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute(
                    sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(namespace))
                )


def test_concurrent_project_creation_is_not_an_upsert(store):
    """Один победитель сохраняет свою цель; остальные не перезаписывают проект."""
    barrier = Barrier(4)

    def create(index):
        """Одновременно отправляет один доменный ключ с разными целями."""
        barrier.wait()
        try:
            return create_project(
                store,
                user_id="alice",
                payload=CreateProjectInput(
                    project_name="Восстановление портала", goal=f"План инженера {index}"
                ),
            )
        except DomainConflictError:
            return None

    with ThreadPoolExecutor(max_workers=4) as executor:
        winners = [item for item in executor.map(create, range(4)) if item is not None]
    assert len(winners) == 1
    items, cursor = store.list_entity(user_id="alice", entity="project")
    assert cursor is None and len(items) == 1
    assert items[0].metadata["goal"] == winners[0].metadata["goal"]
    assert items[0].metadata["project_id"] == items[0].id


def test_task_creation_racing_cascade_does_not_leave_orphan(store):
    """Общее запирание родителя не допускает задачу после удаления проекта."""
    project = create_project(
        store,
        user_id="alice",
        payload=CreateProjectInput(
            project_name="Диагностика API", goal="Проверить доступность"
        ),
    )
    barrier = Barrier(2)

    def add_task():
        """Пытается вставить задачу одновременно с каскадным удалением."""
        barrier.wait()
        try:
            return create_task(
                store,
                user_id="alice",
                project=project,
                payload=TaskInput(task_title="Выполнить /health"),
            )
        except DomainParentNotFoundError:
            return None

    def remove_project():
        """Удаляет общий родительский объект в отдельной транзакции."""
        barrier.wait()
        return store.delete_project_with_tasks(user_id="alice", project_id=project.id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        addition, deletion = executor.submit(add_task), executor.submit(remove_project)
        addition.result()
        assert deletion.result()
    assert store.get(project.id, user_id="alice") is None
    assert (
        store.list_entity(user_id="alice", entity="task", parent_id=project.id)[0] == []
    )


def test_entity_pagination_and_counts_exclude_expired_before_limit(store):
    """Истёкшая первая строка не скрывает следующие страницы и не искажает counts."""
    project = create_project(
        store,
        user_id="alice",
        payload=CreateProjectInput(
            project_name="Проверка портала", goal="Проверить TTL"
        ),
    )
    now = utc_now()
    for index, status in enumerate(("blocked", "done", "todo")):
        record = MemoryRecord(
            id=str(UUID(int=index + 1)),
            user_id="alice",
            memory_type="task",
            key=f"task-test-{index}",
            value="Проверить контрольный запрос",
            source="user",
            ttl_seconds=3600 if index else 1,
            updated_at=now if index else now - timedelta(hours=1),
            metadata={"entity": "task", "project_id": project.id, "status": status},
        )
        store.insert_domain_record(record, parent_project_id=project.id)
    first, cursor = store.list_entity(
        user_id="alice", entity="task", parent_id=project.id, limit=1
    )
    assert len(first) == 1 and first[0].metadata["status"] == "done"
    assert cursor == first[0].id
    second, next_cursor = store.list_entity(
        user_id="alice", entity="task", parent_id=project.id, cursor=cursor, limit=1
    )
    assert second[0].metadata["status"] == "todo" and next_cursor is None
    assert store.count_entity_statuses(
        user_id="alice", entity="task", parent_id=project.id
    ) == {"done": 1, "todo": 1}
    memories, memory_cursor = store.list_page(
        user_id="alice", memory_type="task", scope="global", limit=1
    )
    assert len(memories) == 1 and memories[0].metadata["status"] == "done"
    assert memory_cursor == memories[0].id


def test_foreign_parent_cannot_receive_a_task(store):
    """Прямая доменная функция проверяет владельца, а не только HTTP-маршрут."""
    project = create_project(
        store,
        user_id="alice",
        payload=CreateProjectInput(project_name="Инцидент Alice", goal="Проверить ACL"),
    )
    with pytest.raises(DomainParentNotFoundError):
        create_task(
            store,
            user_id="bob",
            project=project,
            payload=TaskInput(task_title="Чужая задача"),
        )
    assert store.list_entity(user_id="bob", entity="task")[0] == []
