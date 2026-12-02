"""Постоянный SQL-архив диалогов для пользовательского интерфейса."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent_app.database import DatabaseRuntime
from agent_app.service.operations import public_data, public_text
from agent_app.service.schemas import ChatResponse
from agent_app.service.web_config import WebConfig


LOGGER = logging.getLogger(__name__)
DEFAULT_TITLE = "Новый диалог"


def _now() -> str:
    """Возвращает единообразную UTC-метку ISO 8601 для SQL-записей архива."""
    return datetime.now(timezone.utc).isoformat()


class _StrictModel(BaseModel):
    """Запрещает неописанные поля и неявное приведение типов в публичных DTO."""

    model_config = ConfigDict(extra="forbid", strict=True)


class ConversationCreate(_StrictModel):
    """Параметры создания нового диалога текущего пользователя."""

    title: str = Field(
        default=DEFAULT_TITLE,
        min_length=1,
        max_length=200,
        description="Название диалога в пользовательском архиве.",
    )

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        """Удаляет внешние пробелы и закрытые данные до сохранения."""
        value = public_text(value).strip()
        if not value:
            raise ValueError("Название диалога не может быть пустым.")
        return value


class ConversationSummary(_StrictModel):
    """Краткая запись диалога для навигации по архиву."""

    id: UUID = Field(description="Идентификатор диалога и session_id агента.")
    user_id: str = Field(description="Владелец диалога.")
    title: str = Field(description="Название диалога.")
    created_at: str = Field(description="Время создания в формате ISO 8601.")
    updated_at: str = Field(
        description="Время последнего изменения в формате ISO 8601."
    )
    message_count: int = Field(ge=0, description="Число сообщений в архиве.")
    preview: str = Field(description="Краткий фрагмент последнего сообщения.")


class ConversationPage(_StrictModel):
    """Страница диалогов с указателем более старой страницы."""

    items: list[ConversationSummary] = Field(description="Диалоги текущей страницы.")
    next_cursor: str | None = Field(
        default=None, description="Указатель следующей страницы диалогов."
    )


class ChatMessage(_StrictModel):
    """Сохранённое пользовательское или итоговое сообщение ассистента."""

    id: UUID = Field(description="Идентификатор сообщения.")
    turn_id: UUID = Field(description="Идентификатор связанного хода диалога.")
    role: Literal["user", "assistant"] = Field(description="Автор сообщения.")
    content: str = Field(description="Очищенный публичный текст сообщения.")
    created_at: str = Field(description="Время создания в формате ISO 8601.")
    status: Literal["pending", "completed", "failed"] = Field(
        description="Состояние обработки хода."
    )
    response: ChatResponse | None = Field(
        default=None, description="Полный публичный итог ответа ассистента."
    )
    error: str | None = Field(
        default=None, description="Безопасное описание ошибки обработки."
    )


class ConversationDetail(_StrictModel):
    """Диалог и страница его сообщений в хронологическом порядке."""

    conversation: ConversationSummary = Field(description="Сводка выбранного диалога.")
    messages: list[ChatMessage] = Field(
        description="Сообщения в прямом порядке времени."
    )
    next_cursor: str | None = Field(
        default=None, description="Указатель страницы более старых сообщений."
    )
    active_turn: str | None = Field(
        default=None, description="UUID незавершённого пользовательского сообщения."
    )


class ConversationReviewStatus(_StrictModel):
    """Безопасный статус ручной проверки без текста исходного ответа."""

    id: UUID = Field(description="Идентификатор ручной проверки.")
    status: Literal["pending", "approved", "rejected"] = Field(
        description="Текущее решение по проверке."
    )
    created_at: str = Field(description="Время создания проверки в формате ISO 8601.")
    decided_at: str | None = Field(
        default=None, description="Время принятия решения в формате ISO 8601."
    )
    comment: str | None = Field(
        default=None, description="Публичный комментарий проверяющего."
    )


class ChatTurnRecord(_StrictModel):
    """Состояние идемпотентного пользовательского хода."""

    message_id: UUID = Field(description="Идентификатор пользовательского сообщения.")
    session_id: UUID = Field(description="Идентификатор диалога.")
    status: Literal["pending", "completed", "failed"] = Field(
        description="Состояние обработки хода."
    )
    response: dict | None = Field(
        default=None, description="Полный публичный итог завершённого хода."
    )
    error: str | None = Field(
        default=None, description="Безопасное описание ошибки обработки."
    )
    request_id: str = Field(description="Корреляционный идентификатор запроса.")


class ChatStore:
    """Хранит полный UI-архив отдельно от ограниченной истории LLM."""

    def __init__(self, database: DatabaseRuntime, config: WebConfig):
        """Связывает архив с общим runtime БД и web-путём локального SQLite."""
        self.database = database
        self.path = config.sqlite_path

    def initialize(self) -> None:
        """Создаёт родительскую таблицу до таблицы сообщений."""
        with self.database.connection(self.path) as conn:
            if self.database.is_postgresql:
                conn.execute("SELECT pg_advisory_xact_lock(?)", (6384211,))
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS web_conversations (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS web_conversations_owner "
                "ON web_conversations(user_id, updated_at, id)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS web_chat_messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES web_conversations(id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    response_json TEXT,
                    error TEXT,
                    request_id TEXT NOT NULL,
                    review_id TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS web_chat_messages_conversation "
                "ON web_chat_messages(conversation_id, created_at, id)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS web_chat_messages_turn_role "
                "ON web_chat_messages(conversation_id, turn_id, role)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS web_chat_messages_review "
                "ON web_chat_messages(conversation_id, review_id)"
            )

    def create(self, owner: str, title: str = DEFAULT_TITLE) -> ConversationSummary:
        """Создаёт пустой диалог с UUID, одновременно используемым как session_id."""
        clean_title = ConversationCreate(title=title).title
        conversation_id, now = str(uuid4()), _now()
        with self.database.connection(self.path) as conn:
            conn.execute(
                "INSERT INTO web_conversations VALUES (?, ?, ?, ?, ?)",
                (conversation_id, owner, clean_title, now, now),
            )
        LOGGER.info(
            "Создан диалог",
            extra={"conversation_id": conversation_id, "user_id": owner},
        )
        return self._summary(owner, conversation_id)

    def list(
        self, owner: str, limit: int = 50, cursor: str | None = None
    ) -> ConversationPage:
        """Возвращает устойчивую страницу диалогов только текущего владельца."""
        limit = self._limit(limit)
        args: list[object] = [owner]
        where = "WHERE c.user_id = ?"
        if cursor is not None:
            previous = self._summary(owner, cursor)
            where += " AND (c.updated_at < ? OR (c.updated_at = ? AND c.id < ?))"
            args.extend([previous.updated_at, previous.updated_at, str(previous.id)])
        args.append(limit + 1)
        with self.database.connection(self.path) as conn:
            rows = conn.execute(
                self._summary_sql(where)
                + " ORDER BY c.updated_at DESC, c.id DESC LIMIT ?",
                args,
            ).fetchall()
        items = [self._summary_row(row) for row in rows[:limit]]
        return ConversationPage(
            items=items,
            next_cursor=str(items[-1].id) if len(rows) > limit else None,
        )

    def detail(
        self,
        owner: str,
        id: str | UUID,
        limit: int = 100,
        cursor: str | UUID | None = None,
    ) -> ConversationDetail:
        """Возвращает последние сообщения либо страницу перед заданным сообщением."""
        conversation_id = str(id)
        summary = self._summary(owner, conversation_id)
        limit = self._limit(limit)
        args: list[object] = [conversation_id]
        where = "WHERE conversation_id = ?"
        if cursor is not None:
            cursor_row = self._message_cursor(owner, conversation_id, str(cursor))
            where += " AND (created_at < ? OR (created_at = ? AND id < ?))"
            args.extend(
                [cursor_row["created_at"], cursor_row["created_at"], cursor_row["id"]]
            )
        args.append(limit + 1)
        with self.database.connection(self.path) as conn:
            rows = conn.execute(
                f"SELECT * FROM web_chat_messages {where} "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                args,
            ).fetchall()
            pending = conn.execute(
                "SELECT turn_id FROM web_chat_messages "
                "WHERE conversation_id = ? AND role = 'user' AND status = 'pending' "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
        selected = rows[:limit]
        messages = [self._message(row) for row in reversed(selected)]
        return ConversationDetail(
            conversation=summary,
            messages=messages,
            next_cursor=str(messages[0].id) if len(rows) > limit else None,
            active_turn=str(pending["turn_id"]) if pending is not None else None,
        )

    def delete(self, owner: str, id: str | UUID) -> None:
        """Удаляет архив после owner-проверки и блокировки нового pending-хода."""
        conversation_id = str(id)
        with self.database.connection(self.path) as conn:
            self._lock_conversation(conn, owner, conversation_id)
            pending = conn.execute(
                "SELECT 1 FROM web_chat_messages "
                "WHERE conversation_id = ? AND status = 'pending' LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if pending is not None:
                raise HTTPException(409, "Нельзя удалить диалог с активным запросом.")
            conn.execute(
                "DELETE FROM web_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, owner),
            )
        LOGGER.info(
            "Удалён диалог",
            extra={"conversation_id": conversation_id, "user_id": owner},
        )

    def begin_turn(
        self,
        *,
        user_id: str,
        session_id: str | UUID,
        message_id: str | UUID,
        message: str,
        request_id: str,
    ) -> tuple[ChatTurnRecord, bool]:
        """Атомарно сохраняет pending-запрос либо возвращает его точный повтор."""
        conversation_id, client_message_id = str(session_id), str(message_id)
        content = public_text(message)
        with self.database.connection(self.path) as conn:
            self._lock_conversation(conn, user_id, conversation_id)
            existing = conn.execute(
                "SELECT m.*, c.user_id AS owner_id FROM web_chat_messages m "
                "JOIN web_conversations c ON c.id = m.conversation_id WHERE m.id = ?",
                (client_message_id,),
            ).fetchone()
            if existing is not None:
                if existing["owner_id"] != user_id:
                    raise HTTPException(404, "Сообщение не найдено.")
                if (
                    existing["conversation_id"] != conversation_id
                    or existing["role"] != "user"
                    or existing["content"] != content
                ):
                    raise HTTPException(
                        409,
                        "Идентификатор сообщения уже использован с другими параметрами.",
                    )
                return self._turn_record(conn, existing), False
            pending = conn.execute(
                "SELECT 1 FROM web_chat_messages "
                "WHERE conversation_id = ? AND role = 'user' AND status = 'pending' LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if pending is not None:
                raise HTTPException(409, "В диалоге уже выполняется запрос.")
            turn_id, now = client_message_id, _now()
            automatic_title = self._automatic_title(content)
            conn.execute(
                "UPDATE web_conversations SET title = ? "
                "WHERE id = ? AND title = ? AND NOT EXISTS ("
                "SELECT 1 FROM web_chat_messages WHERE conversation_id = ? AND role = 'user')",
                (automatic_title, conversation_id, DEFAULT_TITLE, conversation_id),
            )
            conn.execute(
                "INSERT INTO web_chat_messages "
                "(id, conversation_id, turn_id, role, content, created_at, status, "
                "response_json, error, request_id, review_id) "
                "VALUES (?, ?, ?, 'user', ?, ?, 'pending', NULL, NULL, ?, NULL)",
                (client_message_id, conversation_id, turn_id, content, now, request_id),
            )
            conn.execute(
                "UPDATE web_conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            row = conn.execute(
                "SELECT * FROM web_chat_messages WHERE id = ?", (client_message_id,)
            ).fetchone()
            record = self._turn_record(conn, row)
        LOGGER.info(
            "Начат ход диалога",
            extra={
                "conversation_id": conversation_id,
                "message_id": client_message_id,
                "turn_id": turn_id,
            },
        )
        return record, True

    def finish_turn(
        self, user_id: str, message_id: str | UUID, response: dict
    ) -> ChatTurnRecord:
        """Один раз сохраняет полный публичный ответ и сообщение ассистента."""
        clean_response = public_data(response)
        validated = ChatResponse.model_validate(clean_response)
        clean_response = public_data(validated.model_dump(mode="json"))
        response_json = json.dumps(clean_response, ensure_ascii=False)
        with self.database.connection(self.path) as conn:
            user_row = self._owned_user_message(conn, user_id, str(message_id))
            if (
                validated.user_id != user_id
                or validated.session_id != user_row["conversation_id"]
                or validated.request_id != user_row["request_id"]
            ):
                raise HTTPException(
                    409, "Ответ не соответствует начатому ходу диалога."
                )
            if user_row["status"] != "pending":
                return self._turn_record(conn, user_row)
            now, assistant_id = _now(), str(uuid4())
            updated = conn.execute(
                "UPDATE web_chat_messages SET status = 'completed', error = NULL "
                "WHERE id = ? AND status = 'pending'",
                (str(message_id),),
            )
            if updated.rowcount:
                conn.execute(
                    "INSERT INTO web_chat_messages "
                    "(id, conversation_id, turn_id, role, content, created_at, status, "
                    "response_json, error, request_id, review_id) "
                    "VALUES (?, ?, ?, 'assistant', ?, ?, 'completed', ?, NULL, ?, ?)",
                    (
                        assistant_id,
                        user_row["conversation_id"],
                        user_row["turn_id"],
                        public_text(validated.answer),
                        now,
                        response_json,
                        user_row["request_id"],
                        validated.review_id,
                    ),
                )
                conn.execute(
                    "UPDATE web_conversations SET updated_at = ? WHERE id = ?",
                    (now, user_row["conversation_id"]),
                )
            refreshed = conn.execute(
                "SELECT * FROM web_chat_messages WHERE id = ?", (str(message_id),)
            ).fetchone()
            record = self._turn_record(conn, refreshed)
        LOGGER.info(
            "Завершён ход диалога",
            extra={
                "conversation_id": str(record.session_id),
                "message_id": str(record.message_id),
            },
        )
        return record

    def has_review(
        self, owner: str, conversation_id: str | UUID, review_id: str | UUID
    ) -> bool:
        """Точечно проверяет связь review с ответом в диалоге заданного владельца."""
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                "SELECT 1 FROM web_chat_messages m JOIN web_conversations c "
                "ON c.id = m.conversation_id "
                "WHERE c.user_id = ? AND c.id = ? AND m.role = 'assistant' "
                "AND m.review_id = ? LIMIT 1",
                (owner, str(conversation_id), str(review_id)),
            ).fetchone()
        return row is not None

    def fail_turn(
        self,
        user_id: str,
        message_id: str | UUID,
        error: str = "Не удалось выполнить запрос.",
    ) -> ChatTurnRecord:
        """Помечает только незавершённый ход безопасным текстом ошибки."""
        with self.database.connection(self.path) as conn:
            row = self._owned_user_message(conn, user_id, str(message_id))
            if row["status"] == "pending":
                now = _now()
                conn.execute(
                    "UPDATE web_chat_messages SET status = 'failed', error = ? "
                    "WHERE id = ? AND status = 'pending'",
                    (public_text(error), str(message_id)),
                )
                conn.execute(
                    "UPDATE web_conversations SET updated_at = ? WHERE id = ?",
                    (now, row["conversation_id"]),
                )
                row = conn.execute(
                    "SELECT * FROM web_chat_messages WHERE id = ?", (str(message_id),)
                ).fetchone()
            return self._turn_record(conn, row)

    def _lock_conversation(self, conn, owner: str, conversation_id: str) -> None:
        """Сериализует изменение диалога и скрывает чужой UUID ответом 404."""
        if self.database.is_postgresql:
            row = conn.execute(
                "SELECT id FROM web_conversations WHERE id = ? AND user_id = ? FOR UPDATE",
                (conversation_id, owner),
            ).fetchone()
        else:
            cursor = conn.execute(
                "UPDATE web_conversations SET updated_at = updated_at WHERE id = ? AND user_id = ?",
                (conversation_id, owner),
            )
            row = cursor if cursor.rowcount else None
        if row is None:
            raise HTTPException(404, "Диалог не найден.")

    def _owned_user_message(self, conn, owner: str, message_id: str):
        """Возвращает пользовательское сообщение только внутри owner scope."""
        row = conn.execute(
            "SELECT m.* FROM web_chat_messages m JOIN web_conversations c "
            "ON c.id = m.conversation_id WHERE m.id = ? AND m.role = 'user' AND c.user_id = ?",
            (message_id, owner),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Сообщение не найдено.")
        return row

    def _turn_record(self, conn, user_row) -> ChatTurnRecord:
        """Собирает состояние хода и полный ответ из связанного сообщения ассистента."""
        assistant = conn.execute(
            "SELECT response_json FROM web_chat_messages "
            "WHERE conversation_id = ? AND turn_id = ? AND role = 'assistant'",
            (user_row["conversation_id"], user_row["turn_id"]),
        ).fetchone()
        response = (
            json.loads(assistant["response_json"])
            if assistant is not None and assistant["response_json"]
            else None
        )
        return ChatTurnRecord(
            message_id=UUID(user_row["id"]),
            session_id=UUID(user_row["conversation_id"]),
            status=user_row["status"],
            response=response,
            error=user_row["error"],
            request_id=user_row["request_id"],
        )

    def _summary(self, owner: str, conversation_id: str) -> ConversationSummary:
        """Возвращает сводку owner-scoped диалога или одинаковый безопасный 404."""
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                self._summary_sql("WHERE c.id = ? AND c.user_id = ?"),
                (conversation_id, owner),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Диалог не найден.")
        return self._summary_row(row)

    @staticmethod
    def _summary_sql(where: str) -> str:
        """Формирует общий SELECT сводки с числом сообщений и последним preview."""
        return (
            "SELECT c.*, COUNT(m.id) AS message_count, COALESCE((SELECT content "
            "FROM web_chat_messages latest WHERE latest.conversation_id = c.id "
            "ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1), '') AS preview "
            "FROM web_conversations c LEFT JOIN web_chat_messages m ON m.conversation_id = c.id "
            f"{where} GROUP BY c.id, c.user_id, c.title, c.created_at, c.updated_at"
        )

    @staticmethod
    def _summary_row(row) -> ConversationSummary:
        """Преобразует SQL-строку сводки в строгий публичный DTO."""
        return ConversationSummary(
            id=UUID(row["id"]),
            user_id=row["user_id"],
            title=public_text(row["title"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=int(row["message_count"]),
            preview=" ".join(public_text(row["preview"]).split())[:240],
        )

    def _message_cursor(self, owner: str, conversation_id: str, message_id: str):
        """Проверяет принадлежность курсора диалогу и возвращает его порядок."""
        with self.database.connection(self.path) as conn:
            row = conn.execute(
                "SELECT m.id, m.created_at FROM web_chat_messages m "
                "JOIN web_conversations c ON c.id = m.conversation_id "
                "WHERE m.id = ? AND m.conversation_id = ? AND c.user_id = ?",
                (message_id, conversation_id, owner),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Сообщение не найдено.")
        return row

    @staticmethod
    def _message(row) -> ChatMessage:
        """Преобразует архивную строку в очищенное сообщение публичного API."""
        response = json.loads(row["response_json"]) if row["response_json"] else None
        return ChatMessage(
            id=UUID(row["id"]),
            turn_id=UUID(row["turn_id"]),
            role=row["role"],
            content=public_text(row["content"]),
            created_at=row["created_at"],
            status=row["status"],
            response=ChatResponse.model_validate(public_data(response))
            if response
            else None,
            error=public_text(row["error"]) if row["error"] else None,
        )

    @staticmethod
    def _limit(limit: int) -> int:
        """Ограничивает размер одной SQL-страницы безопасным диапазоном."""
        if limit < 1 or limit > 100:
            raise HTTPException(422, "limit должен быть от 1 до 100.")
        return limit

    @staticmethod
    def _automatic_title(message: str) -> str:
        """Строит короткий заголовок из первой очищенной пользовательской фразы."""
        return " ".join(message.split())[:100] or DEFAULT_TITLE
