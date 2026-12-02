# Frontend: карта сценариев и контракт экранов

## Назначение и границы этапов

Документ фиксирует карту сценариев и реализованные контракты этапов 1–9 для
инженерного web-клиента. Источник истины для HTTP-моделей и разрешений — OpenAPI
работающего backend, а не вручную описанные TypeScript-типы.

Важно различать готовность слоёв:

- **Backend реализован:** браузерная сессия и RBAC, пользовательские ресурсы,
  источники знаний, очередь длительных операций, артефакты, preview и журналы.
- **Frontend этапа 2 реализован как scaffold:** вход, общий layout, навигация по
  feature flags и permissions, read-only списки с loading/empty/error состояниями.
- **Frontend этапа 3:** общие формы и таблицы, панели, диалоги, уведомления,
  безопасный просмотр Markdown/кода, темы и клавиатурная навигация. В списках
  реализованы фильтры загруженной страницы и просмотр уже полученных полей.
- **Frontend этапа 4:** локальный и OIDC-вход, собственные сессии и смена пароля,
  формы управления пользователями и отзыв доступа.
- **Frontend этапа 5:** общий typed API-клиент, ошибки/deadline, очистка identity и контроллер операций.
- **Frontend этапа 6:** создание/список/удаление диалогов, полный SQL-архив,
  отправка через started/result SSE, Markdown/код, источники, tools, review и диагностика.
- **Frontend этапа 7:** память с scope/TTL/происхождением, сохранённые buffer/summary,
  CRUD инцидентов, проектов и задач, карточки, серверные фильтры и пагинация.
- **Frontend этапа 8:** загрузки PDF/TXT/HTML/CSV, фоновые RAG-операции с журналами,
  документы/чанки/проверки, диагностика профиля/коллекции и тестовый поиск.
- **Frontend этапа 9:** фоновые задачи агентов, план, подзадачи, модели, критик,
  граф по событиям, временная шкала и сравнение single-agent и multi-agent.
- **Следующие этапы frontend:** review-решения,
  evaluation/fine-tuning, dashboards и observability. Эти возможности ниже
  являются контрактом развития, а не заявлением о готовом UI.

Референсы дизайна будут применены к семантическим токенам и общим компонентам.
Архитектура и доступность текущей основы описаны в
[frontend_foundation.md](frontend_foundation.md).

## Пользователи и цели

| Роль | Основная цель | Типичный путь |
| --- | --- | --- |
| `engineer` | Получить подтверждённый источниками ответ, вести свой инцидент, память и проект | Вход → диалог → источники/ответ → инцидент → проект или запуск агентов |
| `operator` | Подготовить корпус, запустить управляемую обработку или оценку, проверить результат | Вход → источники → операция → журнал → артефакт → evaluation/fine-tuning |
| `admin` | Управлять доступом и контролировать состояние установки | Вход → пользователи → интеграции → observability → проблемный ресурс |
| `viewer` | Просматривать разрешённые ресурсы и состояние без изменений | Вход → доступный список → будущая карточка детали |

Серверный RBAC остаётся обязательным даже для скрытого пункта меню. Базовая матрица:

| Возможность | viewer | engineer | operator | admin |
| --- | --- | --- | --- | --- |
| Диалог, `chat:write` | — | да | да | да |
| Сессии, запуски, оркестрация — чтение | да | да | да | да |
| Память и инциденты — изменение | — | да | да | да |
| Источники знаний — изменение | — | — | да | да |
| Операции — запуск и отмена | — | — | да | да |
| Проверка ответов — чтение и решение | — | — | да | да |
| Метрики | да | — | да | да |
| Пользователи и аудит | — | — | — | да |

`engineer`, `operator` и `viewer` видят только owner-scoped данные. Наличие права в
клиенте не разрешает подменять `user_id`; backend повторно проверяет scope. Роль
`service` предназначена для API/worker, но не назначается браузерным аккаунтам.

## Карта основного сценария

```mermaid
flowchart LR
    Login["Вход"] --> Bootstrap["Конфигурация и identity"]
    Bootstrap --> Conversations["Диалоги"]
    Conversations --> Sources["Источники"]
    Conversations --> Incidents["Инциденты"]
    Conversations --> Runs["Запуски агентов"]
    Incidents --> Memory["Память"]
    Memory --> Projects["Проекты и задачи"]
    Sources --> Operations["Операции"]
    Operations --> Evaluation["Оценка"]
    Operations --> Tuning["Fine-tuning"]
    Runs --> Reviews["Проверка ответов"]
    Bootstrap --> Users["Пользователи"]
    Bootstrap --> Integrations["Интеграции"]
    Bootstrap --> Observability["Наблюдаемость"]
```

## Общий shell и доступ

1. Клиент публично получает `GET /v1/app/config`: provider/model, feature flags,
   доступные способы аутентификации и безопасные лимиты без секретов и путей.
2. Если `browser_session_enabled=true`, клиент восстанавливает cookie через
   `GET /v1/auth/session`, хранит выданный CSRF только в памяти вкладки и получает
   проверенные роли/permissions через `GET /v1/auth/me`.
3. Неавторизованный пользователь перенаправляется на `/login?next=...`; `next`
   принимается только из известного списка маршрутов.
4. Sidebar строится по пересечению feature flags и permissions. Запрещённый маршрут
   ведёт на `/unavailable?reason=forbidden`, неизвестный — на страницу 404.
5. Pinia хранит только состояние приложения и сессии: bootstrap, principal,
   display name и CSRF. TanStack Vue Query хранит серверные ресурсы, отвечает за
   cache key, отмену запроса, stale/refetch и последующую invalidation после мутаций.

Cookie содержит случайный токен, а не identity. На сервере хранится только его hash;
пароли длиной не менее 12 символов хешируются Argon2id. Cookie имеет `HttpOnly`,
`SameSite=Lax`, host-only scope и фиксированный TTL. `Secure=false` допустим только
для loopback HTTP. За HTTPS обязательно задать `SUPPORT_COOKIE_SECURE=true`.
Изменяющие cookie-запросы требуют `X-CSRF-Token`; login дополнительно проверяет Origin
и `Sec-Fetch-Site`. Existing API key/JWT authentication продолжает поддерживаться
для API-клиентов. Серверные ключи, JWT secret и ключи провайдеров запрещено помещать
в `VITE_*`; frontend bundle не должен содержать секреты.

## Контракт экранов

### Диалоги

- **Маршрут:** `/conversations` и `/conversations/:conversationId`.
- **Цель:** инженер находит свой диалог, затем продолжает его или проверяет историю,
  ответ, citations, retrieval diagnostics и связанные review/incident.
- **Данные:** `GET/POST /v1/conversations`, `GET/DELETE /v1/conversations/{id}`,
  собственный review и `POST /v1/chat/stream` с UUID `message_id`.
  Архив отдельный от сокращаемой памяти LLM; `/v1/sessions` остаётся диагностикой контекста.
- **Реализованные действия:** новый/продолжить диалог, сообщение, обновление истории,
  пагинация, прекратить ожидание без обещания отмены, citations, tools и удаление.
  Создание инцидента из ответа и multi-agent composer относятся к последующим экранам.
- **Права:** `session:read`, для сообщения `chat:write`, для удаления
  `session:delete`; owner scope обязателен.
- **Ошибки:** завершение сессии, rate limit, недоступная LLM/RAG, ошибка SSE,
  неподтверждённый ответ и запрос на human review показываются раздельно.

### Источники и база знаний

- **Маршрут:** `/knowledge`; карточки восстанавливаются через `?source=<id>` или `?operation=<id>`.
- **Цель:** оператор видит входной корпус, инженер проверяет происхождение ответа.
- **Данные:** `GET /v1/knowledge/sources`; имя, размер, SHA-256, время создания.
  Загрузка: `POST /v1/knowledge/sources`; скачивание/удаление: `GET`, `DELETE
  /v1/knowledge/sources/{source_id}`; тест retrieval — `POST /v1/knowledge/search`.
- **Реализованные действия:** загрузить PDF/TXT/HTML/CSV, скачать, удалить, выбрать
  входы и явно запустить prepare/chunk/embed/index; просмотреть журналы, документы,
  чанки, manifest и проверки. Тестовый поиск возвращает source_id только своего файла.
  `/v1/knowledge/status` читает текущую коллекцию без расчёта embeddings.
  Лимит размера берётся из backend; HTML-preview не исполняется, сканы требуют OCR.
- **Оплата и совместимость:** запуск/поиск требует явного действия; открытие страницы
  и смена LLM не создают задач. Индекс принимает только совместимый upstream.
  Коллекция общая, входы и артефакты приватные; удаление файла не удаляет её точки.
- **Права:** чтение `knowledge:read`; загрузка/удаление `knowledge:write`; поиск
  дополнительно требует `chat:write`; задания — `operation:read/write`.
- **Ошибки:** неподдерживаемое имя/формат, неверный PDF header, 413, нарушение hash,
  удаление источника активной операции, отсутствие embedding provider.

### Инциденты

- **Маршрут:** `/incidents`; карточка восстанавливается через `?id=<incidentId>`.
- **Цель:** инженер связывает проблему с диалогом и проводит её по статусам.
- **Данные:** список и карточка `GET /v1/incidents[/{id}]`; title, description,
  priority, component, status, session и timestamps.
- **Реализованные действия:** создать, изменить название/описание/приоритет/компонент
  и статус, удалить с подтверждением; серверный фильтр статуса и cursor-пагинация.
  Используются `POST /v1/incidents`, `PATCH/DELETE /v1/incidents/{id}`.
- **Права:** `incident:read`/`incident:write`, только данные текущего владельца.
- **Ошибки:** 404 не раскрывает чужой ID, 422 фиксирует неверный переход/ввод.

### Запуски агентов и оркестрация

- **Маршруты:** `/runs?operation=<id>` для задания, `/runs?run=<id>` для сохранённого
  результата; `/orchestration` остаётся отдельным экраном очереди оркестратора.
- **Цель:** инженер видит план, роли, состояние, citations, usage, стоимость и ошибки
  multi-agent run; оператор контролирует broker job и очередь.
- **Данные:** typed `GET /v1/multi-agent/history[/{run_id}]`, очередь `/v1/operations`,
  журнал и `/v1/operations/{id}/agent-result`; `/v1/agent-operations` для запуска и отмены.
- **Реализовано:** явный профиль и подтверждённый запрос, фоновые single/multi-сравнения,
  план/подзадачи/критик, citations, фактические LLM-вызовы, граф Vue Flow и временная шкала.
  Пока результат не сохранён, показываются только статус и журнал, без фиктивного графа.
- **Воспроизводимость:** один ключ на запуск, ручной retry неизвестного submit, reload
  только читает результат; частичная ошибка не выдаётся за успех. Сравнение не является
  безопасным dry-run tools и может выполнять внешние действия дважды.
- **Права:** `run:read`, `operation:read`, `chat:write` для новых агентских задач;
  `orchestration:read/write` для broker-заданий; owner scope. Viewer не запускает LLM.
- **Ошибки:** feature disabled/503, недоступный broker, timeout/dead letter,
  незавершённый или не принадлежащий пользователю run.

### Проверка ответов

- **Маршрут этапа 2:** `/reviews`; **будущий:** `/reviews/:reviewId`.
- **Цель:** оператор разбирает ответы, остановленные guardrails, и фиксирует решение.
- **Данные:** `GET /v1/reviews`, существующий endpoint решения review; prompt/answer,
  reason, status, session и безопасная диагностика.
- **Действия этапов 3+:** фильтровать pending, открыть контекст и citations,
  approve/reject с обязательным подтверждением.
- **Права:** `review:read`/`review:write`; engineer и viewer раздел не получают.
- **Ошибки:** уже обработанный review — конфликт, отсутствующий — 404, изменение
  состояния другим оператором требует refetch.

### Память и проекты

- **Маршруты:** `/memory`, `/projects`; карточка проекта — `?id=<projectId>`.
- **Цель:** инженер проверяет долговременный контекст и ведёт проекты/задачи между
  диалогами.
- **Данные:** `GET /v1/memories` с cursor/scope/session/type,
  `GET /v1/memory/context?session_id=...`, `GET /v1/projects[/{id}]`;
  source/metadata, buffer/summary, даты/TTL и постраничные задачи со счётчиками статусов.
- **Реализованные действия:** создать, изменить, удалить память и summary; создать
  проект/задачу, изменить цель/срок проекта и статус/срок/ответственного задачи,
  удалить задачу или проект с каскадным удалением. Задачи создаются через
  `/v1/projects/{project_id}/tasks`, изменяются через
  `/v1/projects/{project_id}/tasks/{task_id}`. Названия после создания неизменяемы.
- **Контекст:** сохранённый buffer ограничен памятью модели и отличается от полного
  архива чата. Чтение не запускает LLM; summary ограничен bootstrap-параметром.
- **Права:** `memory:read`/`memory:write`; owner scope и серверная secret policy.
- **Ошибки:** истёкшая/чужая запись выглядит как 404; секрет, null обязательного поля
  или неверный TTL — 422; повторный проект/задача и обход доменного API — 409.
  Изменения аудируются без содержимого; reset identity закрывает формы и отбрасывает
  поздние ответы. TTL начинается от последнего изменения, а не чтения.

### Операции

- **Маршрут этапа 2:** `/operations`; **будущий:** `/operations/:operationId`.
- **Цель:** оператор запускает только зарегистрированную backend-операцию и наблюдает
  её до результата независимо от вкладки и перезапуска API.
- **Данные:** `GET /v1/operations/profiles`, `GET/POST /v1/operations`,
  `GET/DELETE /v1/operations/{id}`, `/artifacts`, `/preview/{artifact_id}`, `/logs`.
  Состояния: `queued`, `running`, `cancel_requested`, `cancelled`, `completed`,
  `failed`, `interrupted`.
- **Действия этапов 3+:** выбрать профиль, только разрешённые параметры и подходящие
  source/upstream/baseline, отправить idempotency key, отменить, читать журнал с
  offset, preview JSON/JSONL и скачать artifact.
- **Права:** `operation:read`/`operation:write`; обычный пользователь не читает
  чужую операцию. UI не принимает shell command или путь к config.
- **Ошибки:** worker не готов — 503, очередь полна — 429 с `Retry-After`, повторный
  ключ с иным payload — 409, неверная цепочка этапов/параметр — 422.

Операция сохраняется в БД, а worker запускает subprocess из фиксированного списка CLI.
Каталог `config/web_operations.yaml`/Docker override регистрируется backend: браузер
передаёт только profile ID, числовые/булевы разрешённые параметры и непрозрачные ID.
Произвольные shell-команды и config paths не принимаются. Отмена running job сначала
становится `cancel_requested`, затем worker завершает дерево процесса. Execution logs
удаляются через 30 дней; результаты экспериментов сохраняются отдельно.

#### Замороженный контракт операций

При постановке backend загружает доверенный профиль, применяет только разрешённые
параметры, валидирует итоговую конфигурацию штатной Pydantic-моделью и сохраняет в БД
snapshot профиля, конфигурации и suite. Worker выполняет этот snapshot: изменение YAML
после постановки не меняет команду или параметры уже созданной операции.

| Профили | Вид | Разрешённые параметры |
| --- | --- | --- |
| `prepare` | `prepare` | нет |
| `chunk-openai`, `chunk-local` | `chunk` | `chunking.chunk_size`, `chunking.chunk_overlap`, `chunking.max_chunk_tokens` |
| `embed-openai`, `embed-local` | `embed` | `embedding.batch_size`, `embedding.normalize` |
| `index-openai`, `index-local` | `index` | нет |
| `evaluate-openai`, `evaluate-gigachat` | `evaluation` | `evaluation.repeats` |
| `evaluate-local` | `evaluation` | нет |
| `scenarios-openai` | `scenarios` | нет |
| `tuning-inspect`, `tuning-validate`, `tuning-baseline`, `tuning-evaluate`, `tuning-compare` | соответствующий `tuning-*` | нет |
| `tuning-train` | `tuning-train` | `training.learning_rate`, `training.num_train_epochs`, `training.per_device_train_batch_size`, `training.max_steps`, `peft.r`, `peft.lora_alpha`, `peft.lora_dropout` |

Это полный публичный allowlist текущего каталога. Внутренний backend allowlist также
знает `chunking.min_chunk_tokens` и `embedding.max_batch_tokens`, но браузер не может
изменять их, пока конкретный профиль явно не опубликует эти поля. Тип, минимум,
максимум и текущее значение каждого опубликованного поля приходят в
`parameter_schema` ответа `GET /v1/operations/profiles`; UI не фиксирует диапазоны
самостоятельно. Docker-каталог наследует тот же allowlist и меняет только выбранные
пути к Docker-конфигам для index/evaluation/scenarios.

Цепочки входов закрыты: `prepare → chunk → embed → index`;
`tuning-train → tuning-evaluate`, затем `tuning-baseline` и `tuning-evaluate` подаются
в `tuning-compare`. `source_ids` разрешены только для `prepare`. Все upstream и
baseline должны принадлежать текущему пользователю и иметь статус `completed`.

Web-индексация всегда инкрементальная: worker принудительно устанавливает
`recreate_collection=false` и `prune_stale_points=false`. Оператор публикует результат
в общую коллекцию базы знаний, поэтому UI обязан явно показывать целевую коллекцию и
не представлять index как изолированный preview пользователя.

Ограничения по умолчанию и границы серверной конфигурации:

| Ограничение | По умолчанию | Допустимая конфигурация |
| --- | ---: | ---: |
| Размер одного source | 20 МиБ | 1 КиБ–100 МиБ |
| Wall timeout операции | 3600 с | 10–86400 с |
| Активные операции в общей очереди | 100 | 1–10000 |
| Lease worker | 60 с | 15–300 с |
| TTL браузерной сессии | 8 часов | 300–2592000 с |
| Source IDs в запросе | 100 | фиксировано API-схемой |
| Параметры в запросе | 20 | фиксировано API-схемой |
| Idempotency key | 8–128 символов | фиксировано API-схемой |

Журнал одного subprocess записывается максимум до 20 МБ и очищается через 30 дней.
Очередь при переполнении возвращает `429` и `Retry-After: 10`; неготовый профиль
возвращает `503`. Capability определяется свежим heartbeat и установленными модулями,
а не одним наличием записи в каталоге.

### Evaluation и fine-tuning

- **Будущие маршруты:** `/evaluation`, `/evaluation/:operationId`, `/fine-tuning`,
  `/fine-tuning/:operationId`. Отдельных страниц этапа 2 пока нет.
- **Цель:** оператор сравнивает качество сценариев и baseline/adapter; тяжёлое
  обучение запускает осознанно с видимыми входами, стоимостью и hardware readiness.
- **Данные/API:** это специализированные представления тех же operation profiles:
  `evaluation`, `scenarios`, `tuning-inspect`, `tuning-validate`, `tuning-baseline`,
  `tuning-train`, `tuning-evaluate`, `tuning-compare`.
- **Действия этапов 3+:** запуск suite, выбор upstream/baseline, просмотр метрик и
  сравнения, скачивание отчёта/adapter. Перед train требуется явное подтверждение.
- **Права и ошибки:** `operation:read`/`operation:write`; отсутствие тяжёлых
  зависимостей означает `worker_ready=false`, а не обещание запуска. Большие модели
  автоматически не скачиваются: пользователь устанавливает их вручную отдельным
  PowerShell-сценарием.

### Учётная запись и пользователи

- **Маршрут этапа 2:** `/users`; **будущий:** `/users/:username`.
- **Цель:** admin создаёт аккаунт, назначает `viewer/engineer/operator/admin`,
  блокирует доступ или сбрасывает пароль.
- **Данные/API:** `GET/POST /v1/admin/users`, `PATCH /v1/admin/users/{username}`;
  username, display name, roles, active. Hash и session tokens не возвращаются.
- **Реализовано:** собственный профиль `/account`, список и отзыв сессий,
  смена локального пароля, создание пользователей, изменение имени/ролей, active и пароля. Изменение отзывает
  активные сессии; UI требует подтверждение потенциальной блокировки.
- **Права:** собственный профиль/сессии — `session:read`; управление пользователями —
  только `admin:write`. Нельзя снять у себя admin или заблокировать себя.
- **Ошибки:** занятое имя/самоблокировка — 409, пароль короче 12 или роль `service` —
  422, неизвестный пользователь — 404.

### Интеграции

- **Маршрут этапа 2:** `/integrations`; **будущий:** `/integrations/:integrationId`.
- **Цель:** инженер/оператор понимает, какие LLM, tools, MCP и role profiles
  настроены сервером.
- **Данные:** `GET /v1/integrations` возвращает безопасный каталог без credentials и
  credential-bearing URL: provider/model, enabled tools, MCP name/transport, roles.
- **Действия этапов 3+:** только диагностика доступности и переход к документации;
  редактирование секретов и произвольных endpoints из браузера не планируется.
- **Права:** authenticated endpoint; текущая навигация дополнительно требует
  `chat:write`. Ошибки подключения должны показывать компонент без секрета.

### Наблюдаемость

- **Будущие маршруты:** `/observability`, `/observability/requests/:requestId`.
  Страницы этапа 2 нет.
- **Цель:** admin/operator связывает UI error с backend log/trace, viewer может
  читать метрики согласно текущему RBAC.
- **Данные/API:** `/health`, `/ready`, защищённый `/metrics`, `GET /v1/audit` для
  admin, ссылки на Grafana/Prometheus/Jaeger задаются deployment, а не Vite-secret.
  Клиент может отправить только категорию, route и request ID в
  `POST /v1/telemetry/browser`, без текста диалога и токенов.
- **Действия этапов 3+:** readiness компонентов, метрики, поиск по request ID,
  переход во внешний dashboard. Логи приложения и операций хранятся не более 30 дней.
- **Права:** `metrics:read`, `audit:read` только admin, browser telemetry —
  `chat:write`. Ошибка observability не должна ломать рабочие сценарии.

## Общие состояния и ошибки

Каждый экран обязан иметь skeleton/loading, empty, stale/refetch, forbidden,
unavailable и retry состояния без сдвига layout. Пользователь видит безопасное
сообщение и `X-Request-ID`, но не traceback, SQL, локальный путь или provider secret.

| HTTP | Поведение UI |
| --- | --- |
| 401 | Очистить principal/CSRF, отменить и очистить query cache, открыть login |
| 403 | Показать «Нет доступа»; не повторять запрос автоматически |
| 404 | Показать «Не найдено или недоступно», не раскрывая owner mismatch |
| 409 | Сообщить об изменившемся состоянии и предложить refetch |
| 413 | Показать лимит/предложить скачивание вместо preview |
| 422 | Привязать безопасные validation details к полям формы |
| 429 | Заблокировать повтор до `Retry-After` |
| 500 | Показать request ID для диагностики |
| 503 | Показать недоступный component/feature и возможность повторить |

## Интерфейсная основа

Назначение компонентов по группам:

- `src/app`: router, sidebar shell, единая проверка feature/permission, токены и адаптивные стили;
- `src/features/auth`: bootstrap, login/logout, восстановление cookie и CSRF в Pinia;
- `src/features/resources`: типизированные Vue Query loaders и таблица списков с обновлением, загрузкой, пустым результатом и ошибками;
- `src/shared/api`: `openapi-fetch`, единая безопасная ошибка и сгенерированная schema;
- `src/shared/lib`: QueryClient, Markdown, уведомления, оформление и безопасная диагностика;
- `src/shared/ui`: общие поля, таблицы, панели, диалоги и просмотр текста;
- `src/pages`: route-компоненты и формы входа поверх общей основы.

Требуется Node.js 24 (`frontend/.node-version`) и TypeScript 5.9: эта связка закреплена
из-за peer-контракта OpenAPI toolchain. Из корня репозитория перейдите в `frontend`:

```powershell
Set-Location frontend
npm ci
npm run api:generate
npm run api:check
npm run check
npm run build
```

`npm run dev` запускается отдельно и занимает терминал до `Ctrl+C`; backend-команды
после `Set-Location ..` выполняются во втором терминале.

`npm run api:generate` запускает backend OpenAPI export через безопасный
`config/web_contract.yaml`, не поднимает lifespan/БД/LLM и обновляет
`src/shared/api/schema.d.ts`. После изменений backend-контракта генерация должна
предшествовать `npm run check`. `npm run dev` слушает loopback и проксирует `/v1`,
`/health`, `/ready` на `API_PROXY_TARGET`; `VITE_API_BASE_URL` остаётся публичным URL.

Общий клиент этапа 5 включает deadline, безопасные повторы `GET/HEAD`, `request_id`,
локализованные ошибки 401/403/422/429/503 и отмену устаревших запросов при смене identity.
Операции используют постоянную backend-очередь и один ключ идемпотентности на
подтверждённый запуск; неопределённый submit повторяется только вручную с тем же ключом.
`useOperation.watch` восстанавливает наблюдение после reload без новой платной работы.
Политика и назначение файлов описаны в README, подраздел **Общий API-клиент и операции**.

## Backend и worker

Создать первого администратора на host; пароль вводится скрыто через `getpass`:

```powershell
rag-web --config config/support_agent_openai.yaml create-user admin `
  --name "Администратор" `
  --role admin
```

Запустить worker операций:

```powershell
rag-web --config config/support_agent_openai.yaml worker
```

Docker worker использует профиль `web-operations`, общую с API PostgreSQL БД и
разделяемые volumes `web_data`/`logs_data`:

```powershell
docker compose --profile web-operations build support-agent web-worker
docker compose --profile web-operations up -d --no-build --force-recreate support-agent web-worker
docker compose --profile web-operations logs -f web-worker
```

Docker API и `web-worker` должны использовать одну PostgreSQL и одинаковые volumes:
в snapshot сохраняются пути, доступные внутри контейнера. Для полного prepare/chunk
на host запускайте host worker вместе с API на host-профиле и с тем же корнем путей.
Одной общей PostgreSQL недостаточно для смешивания host worker и Docker API, поскольку
пути snapshot в этих средах различаются.

Heartbeat публикует только реально доступные profiles. Образ `rag-knowledge-worker`
собирается через `Dockerfile.knowledge-worker` поверх актуального API и содержит
зависимости подготовки и чанкинга. Профиль `prepare` использует
`config/web_preparation.yaml`: лёгкий разбор TXT/HTML/CSV и PDF с текстовым слоем
без OCR и скачивания моделей. Сканы PDF требуют отдельного OCR-процесса.

Heartbeat подтверждает наличие зависимостей, но не гарантирует доступ к API,
ключам и локальным моделям: они проверяются при выполнении. Локальные модели нужно
предварительно разместить в `data/models`; worker не скачивает их автоматически.
Для host worker установите `requirements.txt`. Профиль без необходимых компонентов
показывается с `worker_ready=false` и не запускается через UI.

Проверка реальной интеграции уже поднятых API и SQL worker без LLM:

```powershell
python scripts/check_web_integrations.py --base-url http://127.0.0.1:8000
```

Параметр `--browser-url http://127.0.0.1:5173` дополнительно запускает Playwright
live smoke. Скрипт проверяет login/cookie/CSRF, ресурсы, idempotency, настоящий
`tuning-inspect`, журнал и отзыв сессии; временные аккаунты деактивируются.
