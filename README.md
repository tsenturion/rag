# Пайплайн подготовки данных для RAG

Подготовка данных для RAG без чанкинга, embeddings и vector DB.

Пайплайн делает только подготовительные этапы:

1. загрузка источников через LlamaIndex `SimpleDirectoryReader`;
2. парсинг `pdf`, `txt`, `html` через Unstructured и строковый парсинг `csv` через структурированный CSV parser;
3. очистка текста regex-правилами;
4. нормализация Unicode/регистра и sentence statistics через spaCy;
5. дедупликация exact hash + near-duplicate MinHash LSH через datasketch;
6. структурирование в `text + metadata` и LlamaIndex `Document`;
7. экспорт в JSON и JSONL;
8. оркестрация через Prefect и логирование артефактов/метрик в MLflow.

Выходной формат подготовлен для следующих этапов RAG: чанкинга, embeddings и vector DB. Эти этапы здесь намеренно не реализованы, но metadata уже содержит lineage, hierarchy и quality signals, чтобы следующие процессы могли сохранять связь чанков с исходниками и элементами.

## Файлы раздела

| Файл                                   | Назначение                                                                                                                                |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `config/default.yaml`                  | Воспроизводимая конфигурация загрузки, парсинга, очистки, нормализации, дедупликации, структурирования и экспорта prepared documents.     |
| `src/rag_prep/__init__.py`             | Публичная граница Python-пакета `rag_prep`.                                                                                               |
| `src/rag_prep/cli.py`                  | CLI `rag-prep`; выбирает этап `prepare`, `chunk`, `embed` или `vector-store` и режим Prefect/direct.                                      |
| `src/rag_prep/config.py`               | Pydantic-схемы всех RAG-пайплайнов, загрузка YAML/.env и разрешение путей относительно проекта.                                           |
| `src/rag_prep/models.py`               | Контракты source, parsed element, prepared document, chunk, embedding и результаты стадий.                                                |
| `src/rag_prep/pipeline.py`             | ООП-оркестрация стадий без Prefect и общие функции расчёта итоговых метрик.                                                               |
| `src/rag_prep/flow.py`                 | Prefect flows/tasks для тех же стадий с воспроизводимыми run-параметрами.                                                                 |
| `src/rag_prep/tracking.py`             | MLflow run, параметры, метрики и регистрация экспортированных артефактов.                                                                 |
| `src/rag_prep/mlflow_uri.py`           | Приводит локальный MLflow URI к пути относительно корня проекта.                                                                          |
| `src/rag_prep/utils.py`                | Stable ID, SHA-256, UTC-время и общие атомарные операции с файлами.                                                                       |
| `pyproject.toml`                       | Описывает пакет, extras и консольные команды `rag-prep`, `rag-index`, `rag-agent`, `rag-support`, `llm-tune`, orchestration и evaluation. |
| `requirements.txt`                     | Полный стек разработки, подготовки данных, local models, fine-tuning и агентной инфраструктуры для глобального окружения.                 |
| `src/rag_prep/stages/__init__.py`      | Экспортирует stage-классы подготовительного пайплайна.                                                                                    |
| `src/rag_prep/stages/loading.py`       | Находит PDF/TXT/HTML/CSV через LlamaIndex, рассчитывает source hash и стабильный source identity.                                         |
| `src/rag_prep/stages/parsing.py`       | Парсит документы через Unstructured, а CSV — построчно с сохранением колонок и позиции.                                                   |
| `src/rag_prep/stages/cleaning.py`      | Удаляет boilerplate, управляющие символы, лишние пробелы и короткий мусор.                                                                |
| `src/rag_prep/stages/normalization.py` | Нормализует Unicode/регистр и пакетно считает предложения через spaCy.                                                                    |
| `src/rag_prep/stages/deduplication.py` | Удаляет exact- и near-дубли через SHA-256 и datasketch MinHash LSH.                                                                       |
| `src/rag_prep/stages/structuring.py`   | Собирает section-aware документы, lineage, hierarchy, statistics и quality signals.                                                       |
| `src/rag_prep/stages/exporting.py`     | Транзакционно сохраняет согласованный набор JSON, JSONL и manifest.                                                                       |
| `tests/test_preparation_pipeline.py`   | Проверяет подготовку, обработку ошибок парсинга и базовые контракты стадий.                                                               |
| `tests/test_stable_source_ids.py`      | Проверяет независимость stable IDs от абсолютного расположения проекта.                                                                   |
| `tests/test_artifact_transaction.py`   | Проверяет откат всего набора экспортируемых файлов при незавершённой записи.                                                              |
| `tests/test_mlflow_tracking_uri.py`    | Проверяет воспроизводимое разрешение MLflow URI из разных рабочих каталогов.                                                              |

## Архитектура RAG-конвейера

```mermaid
flowchart LR
    subgraph Offline["Офлайн-подготовка и индексация"]
        Sources["PDF / TXT / HTML / CSV"] --> Prepare["Загрузка, парсинг, очистка и структурирование"]
        Prepare --> Documents["Prepared documents и lineage"]
        Documents --> Chunking["Section-aware chunking"]
        Chunking --> Chunks["Chunks и metadata"]
        Chunks --> Embedding["Выбранная embedding-модель"]
        Embedding --> Vectors["Vectors и metadata"]
        Vectors --> Indexing["Валидация и индексация"]
        Indexing --> Qdrant[("Qdrant collection")]
    end

    subgraph Online["Онлайн-обработка запроса"]
        User["Пользователь"] --> Service["Support API"]
        Service --> Agent["LangGraph agent"]
        Agent --> QueryEmbedding["Query embedding"]
        QueryEmbedding --> Qdrant
        Qdrant --> Context["Релевантные chunks и citations"]
        Context --> Agent
        Agent --> Answer["Проверяемый ответ"]
    end
```

Офлайн-этапы не запускаются из support-сервиса. Во время запроса рассчитывается только query embedding, совместимый с уже созданной коллекцией.

## Установка

Проект рассчитан на установку в текущий глобальный Python, без создания отдельного окружения. Команды нужно выполнять из корня проекта.

Обновить зависимости:

```powershell
python -m pip install --upgrade -r requirements.txt
```

Установить локальный пакет в editable-режиме, чтобы команда `rag-prep` была доступна после изменения исходников:

```powershell
python -m pip install -e . --no-deps
```

Флаг `--no-deps` уместен, если зависимости уже установлены через `requirements.txt`. Если проект переносится на новую машину, сначала ставится `requirements.txt`, затем локальный пакет.

Метаданные локального пакета разделяют зависимости по назначению: базовая установка содержит сервис агента, LLM, RAG и протоколы, extra `data-preparation` содержит парсинг и подготовку данных, `fine-tuning` - зависимости обучения, а `full` объединяет оба набора. Поэтому вместо `requirements.txt` допустима установка `python -m pip install -e ".[full]"`; основной сценарий этого репозитория с глобальным окружением по-прежнему использует две команды выше и точные версии из `requirements.txt`.

При первой установке создать рабочий `.env` из примера:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Команда нужна только пока `.env` ещё не существует. После копирования замените placeholders ключами выбранных providers и задайте `SUPPORT_AGENT_CONFIG` и `VECTOR_STORE_CONFIG` для Docker-сценария. Рабочий `.env` содержит секреты, уже исключён из Git и не должен публиковаться; `.env.example` хранит только безопасный шаблон.

Проверить целостность глобального окружения:

```powershell
python -m pip check
```

На Windows для Unstructured дополнительно установлен `python-magic-bin`, чтобы `unstructured.partition.auto` корректно определял типы файлов. Для OCR-режимов PDF могут понадобиться системные Tesseract и Poppler, но для текстовых PDF достаточно `parser.strategy: fast`.
Команда `rag-prep` перед запуском Prefect добавляет `localhost`, `127.0.0.1` и `::1` в `NO_PROXY`, чтобы локальный временный сервер Prefect не ломался из-за системных proxy-настроек. Для локальных CLI-запусков также отключается Prefect EventsWorker: это не мешает оркестрации, но не даёт процессу зависать на websocket-событиях временного сервера. Внешние API, включая OpenAI, при этом не отключаются от системного proxy. Импорт `rag_prep.flow` сам по себе переменные окружения не меняет.
С FastAPI/Starlette 1.x используется Prefect `3.7.8` или новее: более ранний
`3.7.0` несовместим с актуальным router API временного Prefect server. Ограничение
зафиксировано в `requirements.txt` и `pyproject.toml`.

## Быстрый запуск

Зависимости и локальный пакет уже установлены в глобальный Python. Запуск из корня проекта:

```powershell
rag-prep --config config/default.yaml
```

Прямой запуск без Prefect, но с теми же классами этапов:

```powershell
rag-prep --config config/default.yaml --no-prefect
```

Результаты пишутся в `data/prepared/`:

- `documents.json`
- `documents.jsonl`
- `manifest.json`

При запуске на host MLflow использует локальную SQLite БД `mlruns/mlflow.db` относительно корня проекта, определённого по YAML-конфигу. Артефакты новых экспериментов сохраняются рядом с БД в `mlruns/artifacts/`. Если после переноса проекта эксперимент всё ещё ссылается на прежний локальный каталог, запись прерывается с сообщением о необходимости переноса артефактов и обновления путей. Docker-процессы получают `MLFLOW_TRACKING_URI` из Compose, используют общий PostgreSQL и сохраняют файловые артефакты в volume `mlruns_data`.
В `manifest.json` сохраняются параметры запуска, числовые счётчики и диагностический блок `parse_failures` для файлов, которые не удалось разобрать при `parser.fail_on_error: false`.
JSON, JSONL и manifest сначала полностью формируются во временной директории, а затем публикуются как согласованный набор под directory lock. Перед первой заменой создаются durable write-ahead journal и резервные копии, после последней замены фиксируется состояние `committed`. При обычной ошибке набор откатывается сразу; после аварийного завершения следующий экспорт или downstream-проверка по manifest восстанавливает весь старый набор либо принимает весь новый, поэтому смешанное состояние не используется.

Посмотреть запуски, параметры, метрики и артефакты в MLflow UI можно из корня проекта:

```powershell
mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db --host 127.0.0.1 --port 5000 --workers 1
```

Интерфейс будет доступен на `http://127.0.0.1:5000`. Команда запускает долгоживущий локальный сервер MLflow и работает до `Ctrl+C`; открывать интерфейс нужно в браузере, а следующие команды выполнять во втором терминале.

## Официальная документация используемого стека

Этот справочник связывает внешние библиотеки, сервисы, модели и стандарты с их назначением в проекте. Зафиксированные совместимые версии нужно смотреть в `pyproject.toml` и `requirements.txt`: ссылки ниже ведут на актуальную официальную документацию и не заменяют ограничения версий репозитория. Стандартные модули Python перечислены только там, где они образуют отдельный архитектурный компонент, например SQLite.

### Подготовка данных и чанкинг

| Инструмент или аспект                     | Назначение в проекте                                                | Документация                                                                                                                                                                                                                                              |
| ----------------------------------------- | ------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Python                                    | Среда выполнения всех CLI, пайплайнов, сервисов и тестов            | [Python 3](https://docs.python.org/3/)                                                                                                                                                                                                                    |
| `llama-index`, `llama-index-readers-file` | Загрузка файлов, представление документов и sentence-aware chunking | [LlamaIndex](https://docs.llamaindex.ai/en/stable/), [SimpleDirectoryReader](https://docs.llamaindex.ai/en/stable/module_guides/loading/simpledirectoryreader/), [node parsers](https://docs.llamaindex.ai/en/stable/module_guides/loading/node_parsers/) |
| `unstructured`, `unstructured-inference`  | Парсинг PDF, TXT, HTML и CSV в структурные элементы                 | [partitioning](https://docs.unstructured.io/open-source/core-functionality/partitioning), [поддерживаемые форматы](https://docs.unstructured.io/open-source/introduction/supported-file-types)                                                            |
| `beautifulsoup4`, `lxml`                  | Разбор HTML и удаление повторяющегося web boilerplate               | [Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/), [lxml](https://lxml.de/)                                                                                                                                                        |
| `pandas`                                  | Чтение и нормализация табличных CSV-данных                          | [pandas](https://pandas.pydata.org/docs/)                                                                                                                                                                                                                 |
| `python-magic-bin`                        | Определение MIME-типа файлов в Windows                              | [python-magic](https://github.com/ahupp/python-magic)                                                                                                                                                                                                     |
| `spaCy`                                   | Пакетная нормализация и подсчёт предложений                         | [processing pipelines](https://spacy.io/usage/processing-pipelines/)                                                                                                                                                                                      |
| `datasketch`                              | Exact- и near-duplicate дедупликация через MinHash LSH              | [MinHash LSH](https://ekzhu.com/datasketch/lsh.html), [API](https://ekzhu.com/datasketch/documentation.html)                                                                                                                                              |
| `pydantic`                                | Контракты конфигураций, метаданных и артефактов между этапами       | [models](https://docs.pydantic.dev/latest/concepts/models/), [settings and validation](https://docs.pydantic.dev/latest/)                                                                                                                                 |
| `PyYAML`, `python-dotenv`                 | Воспроизводимые YAML-конфигурации и загрузка секретов из `.env`     | [PyYAML](https://pyyaml.org/wiki/PyYAMLDocumentation), [python-dotenv](https://saurabh-kumar.com/python-dotenv/)                                                                                                                                          |
| `prefect`                                 | Оркестрация воспроизводимых offline-пайплайнов                      | [flows](https://docs.prefect.io/v3/concepts/flows), [tasks](https://docs.prefect.io/v3/concepts/tasks)                                                                                                                                                    |
| `mlflow`                                  | Параметры, метрики, артефакты и сравнение запусков                  | [MLflow Tracking](https://mlflow.org/docs/latest/ml/tracking/), [Tracking API](https://mlflow.org/docs/latest/ml/tracking/tracking-api/)                                                                                                                  |
| `tiktoken`                                | Точный подсчёт токенов для OpenAI-совместимого чанкинга             | [tiktoken](https://github.com/openai/tiktoken)                                                                                                                                                                                                            |

### Embeddings и векторное хранилище

| Инструмент или аспект            | Назначение в проекте                                          | Документация                                                                                                                                                                                                                                                                              |
| -------------------------------- | ------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `openai`, `langchain-openai`     | OpenAI chat и embeddings, включая `text-embedding-3-small`    | [OpenAI Python SDK](https://github.com/openai/openai-python), [embedding models](https://developers.openai.com/api/docs/models/embedding), [LangChain OpenAI](https://docs.langchain.com/oss/python/integrations/providers/openai)                                                        |
| `gigachat`, `langchain-gigachat` | GigaChat chat, OAuth, tool calling и опциональные embeddings  | [GigaChat Python SDK](https://developers.sber.ru/docs/ru/gigachain/tools/python/gigachat), [REST API](https://developers.sber.ru/docs/ru/gigachat/api/reference/rest/gigachat-api), [langchain-gigachat](https://github.com/ai-forever/langchain-gigachat)                                |
| GigaChat embeddings              | Выбор embedding-модели и учёт её фактической размерности      | [руководство по embeddings](https://developers.sber.ru/docs/ru/gigachat/guides/embeddings), [`POST /embeddings`](https://developers.sber.ru/docs/ru/gigachat/api/reference/rest/post-embeddings), [EmbeddingsGigaR](https://developers.sber.ru/docs/ru/gigachat/models/embeddings-giga-r) |
| `huggingface-hub`                | Загрузка локальных моделей и работа с `HF_TOKEN`              | [download files](https://huggingface.co/docs/huggingface_hub/guides/download), [authentication](https://huggingface.co/docs/huggingface_hub/package_reference/authentication)                                                                                                             |
| `transformers`                   | Локальная генерация и расчёт embeddings                       | [Transformers](https://huggingface.co/docs/transformers/), [text generation](https://huggingface.co/docs/transformers/main/en/llm_tutorial)                                                                                                                                               |
| `intfloat/multilingual-e5-small` | Многоязычная локальная embedding-модель                       | [model card](https://huggingface.co/intfloat/multilingual-e5-small)                                                                                                                                                                                                                       |
| `numpy`                          | Проверка размерности, нормы и конечности embedding-векторов   | [NumPy](https://numpy.org/doc/stable/)                                                                                                                                                                                                                                                    |
| `tenacity`                       | Ограниченные retry-политики внешних embedding- и LLM-запросов | [Tenacity](https://tenacity.readthedocs.io/en/latest/)                                                                                                                                                                                                                                    |
| `qdrant-client`, Qdrant          | Embedded/server vector store, индексация и similarity search  | [Qdrant](https://qdrant.tech/documentation/), [Python client](https://python-client.qdrant.tech/), [local mode](https://github.com/qdrant/qdrant-client#local-mode)                                                                                                                       |
| `portalocker`                    | Межпроцессная блокировка embedded Qdrant                      | [Portalocker](https://portalocker.readthedocs.io/en/latest/)                                                                                                                                                                                                                              |

### Агенты, память, tools и протоколы

| Инструмент или аспект                      | Назначение в проекте                                          | Документация                                                                                                                                                                                                                                                  |
| ------------------------------------------ | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `langchain-core`                           | Сообщения, tools и унифицированные интерфейсы LLM             | [LangChain overview](https://docs.langchain.com/oss/python/langchain/overview), [tools](https://docs.langchain.com/oss/python/langchain/tools)                                                                                                                |
| `langgraph`, checkpoint SQLite/PostgreSQL  | Граф состояний, переходы, loop guard и checkpoint persistence | [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview), [persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [PostgreSQL saver](https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres), [SQLite saver](https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-sqlite) |
| PostgreSQL, `psycopg`                      | Общее production-хранилище памяти, истории, incidents, audit, reviews, A2A и checkpoints | [PostgreSQL](https://www.postgresql.org/docs/current/), [Psycopg](https://www.psycopg.org/psycopg3/docs/), [connection pool](https://www.psycopg.org/psycopg3/docs/api/pool.html) |
| SQLite                                     | Локальное хранилище тех же состояний без отдельного сервера   | [`sqlite3`](https://docs.python.org/3/library/sqlite3.html), [SQLite](https://www.sqlite.org/docs.html)                                                                                                                                                       |
| `httpx2`                                   | Синхронные и асинхронные обращения к внешним HTTP API         | [HTTPX2](https://httpx2.pydantic.dev/), [репозиторий](https://github.com/pydantic/httpx2)                                                                                                                                                                     |
| OpenWeatherMap                             | Реальный weather tool                                         | [Current Weather API](https://openweathermap.org/current), [API keys](https://openweathermap.org/appid)                                                                                                                                                       |
| Банк России                                | Официальная конвертация стоимости иностранных API в RUB       | [ежедневные курсы](https://www.cbr.ru/currency_base/daily/), [веб-сервис курсов](https://www.cbr.ru/development/DWS/), [`XML_daily.asp`](https://www.cbr.ru/scripts/XML_daily.asp)                                                                            |
| MCP и `mcp` SDK                            | Локальные и внешние MCP-серверы, discovery и вызов tools      | [MCP specification](https://modelcontextprotocol.io/specification/), [Python SDK](https://github.com/modelcontextprotocol/python-sdk)                                                                                                                         |
| A2A и `a2a-sdk`                            | Межагентный протокол, Agent Card и обмен задачами             | [A2A specification](https://a2a-protocol.org/latest/specification/), [Python SDK](https://github.com/a2aproject/a2a-python)                                                                                                                                   |
| ACP                                        | Исторический протокол, развитие которого продолжается в A2A   | [ACP repository](https://github.com/i-am-bee/acp), [объединение ACP и A2A](https://developers.googleblog.com/en/google-cloud-donates-a2a-to-linux-foundation/)                                                                                                |
| Файловые tools                             | Контролируемые операции внутри разрешённого workspace         | [`pathlib`](https://docs.python.org/3/library/pathlib.html), [`shutil`](https://docs.python.org/3/library/shutil.html)                                                                                                                                        |
| Code runner                                | Изолированный сервис выполнения ограниченного Python-кода     | [`ast`](https://docs.python.org/3/library/ast.html), [Python security considerations](https://docs.python.org/3/library/security_warnings.html)                                                                                                               |

### HTTP API, интерфейсы и контейнеризация

| Инструмент или аспект             | Назначение в проекте                                         | Документация                                                                                                                                                                    |
| --------------------------------- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `fastapi`, `starlette`, `uvicorn` | Support API, middleware, lifecycle и ASGI-сервер             | [FastAPI](https://fastapi.tiangolo.com/), [Starlette](https://www.starlette.io/), [Uvicorn](https://www.uvicorn.org/)                                                           |
| `sse-starlette`                   | Потоковые ответы `/v1/chat/stream` по Server-Sent Events     | [sse-starlette](https://github.com/sysid/sse-starlette), [SSE standard](https://html.spec.whatwg.org/multipage/server-sent-events.html)                                         |
| OpenAPI, Swagger UI, ReDoc        | Контракт API и интерактивная документация `/docs` и `/redoc` | [OpenAPI](https://spec.openapis.org/oas/latest.html), [Swagger UI](https://swagger.io/tools/swagger-ui/), [ReDoc](https://redocly.com/docs/redoc/)                              |
| Postman                           | Импорт OpenAPI, environment variables и ручная проверка API  | [Postman](https://learning.postman.com/docs/getting-started/overview/), [environments](https://learning.postman.com/docs/sending-requests/variables/managing-environments/)     |
| Vite                              | Dev/preview server Vue-клиента и proxy к API                 | [Vite](https://vite.dev/guide/), [server options](https://vite.dev/config/server-options.html)                                                                                 |
| Vue, Pinia, Vue Router            | Scaffold web-интерфейса, состояние входа и маршрутизация     | [Vue](https://vuejs.org/guide/introduction.html), [Pinia](https://pinia.vuejs.org/), [Vue Router](https://router.vuejs.org/)                                                   |
| Tailwind CSS                      | Слой оформления web-интерфейса                               | [Tailwind CSS](https://tailwindcss.com/docs/installation/using-vite)                                                                                                          |
| `openapi-typescript`              | Генерация TypeScript-типов из backend-контракта              | [openapi-typescript](https://openapi-ts.dev/introduction)                                                                                                                     |
| `PyJWT` и RBAC                    | JWT-аутентификация, роли и разграничение доступа             | [PyJWT](https://pyjwt.readthedocs.io/en/stable/), [JWT RFC 7519](https://www.rfc-editor.org/rfc/rfc7519), [NIST RBAC](https://csrc.nist.gov/projects/role-based-access-control) |
| Docker, Docker Compose            | Воспроизводимый образ, сервисы и локальный deploy            | [Dockerfile](https://docs.docker.com/reference/dockerfile/), [Docker Compose](https://docs.docker.com/compose/)                                                                 |

### Fine-tuning и локальные модели

| Инструмент или аспект        | Назначение в проекте                                    | Документация                                                                                                                                         |
| ---------------------------- | ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `torch` и Intel XPU          | Локальное обучение и inference на Intel Arc             | [PyTorch](https://docs.pytorch.org/docs/stable/), [getting started on Intel GPU](https://docs.pytorch.org/docs/stable/notes/get_start_xpu.html)      |
| `transformers`               | Загрузка causal LM, tokenizer, generation и Trainer API | [Transformers](https://huggingface.co/docs/transformers/), [Trainer](https://huggingface.co/docs/transformers/main_classes/trainer)                  |
| `accelerate`                 | Выбор устройства и переносимость training loop          | [Accelerate](https://huggingface.co/docs/accelerate/)                                                                                                |
| `datasets`                   | Загрузка и подготовка train/eval-наборов                | [Datasets](https://huggingface.co/docs/datasets/)                                                                                                    |
| `peft`                       | Parameter-efficient adapters и LoRA                     | [PEFT](https://huggingface.co/docs/peft/), [LoRA guide](https://huggingface.co/docs/peft/main/conceptual_guides/lora)                                |
| `trl`                        | Supervised fine-tuning через `SFTTrainer`               | [SFTTrainer](https://huggingface.co/docs/trl/sft_trainer)                                                                                            |
| `Qwen/Qwen2.5-1.5B-Instruct` | Локальная instruction-модель и база для PEFT            | [model card](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), [Qwen tool use](https://qwen.readthedocs.io/en/latest/framework/function_call.html) |
| LoRA и QLoRA                 | Методы и компромиссы parameter-efficient fine-tuning    | [LoRA paper](https://arxiv.org/abs/2106.09685), [QLoRA paper](https://arxiv.org/abs/2305.14314)                                                      |

### Оркестрация и инфраструктура

| Инструмент или аспект       | Назначение в проекте                                            | Документация                                                                                                                                                              |
| --------------------------- | --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `celery`                    | Приоритетные очереди, retry, rate limits и worker orchestration | [Celery](https://docs.celeryq.dev/en/stable/), [configuration](https://docs.celeryq.dev/en/stable/userguide/configuration.html)                                           |
| RabbitMQ                    | AMQP broker и приоритетные task queues                          | [RabbitMQ](https://www.rabbitmq.com/docs), [consumer acknowledgements](https://www.rabbitmq.com/docs/confirms), [priority queues](https://www.rabbitmq.com/docs/priority) |
| `redis`                     | Result backend, события и распределённое состояние              | [Redis](https://redis.io/docs/latest/), [redis-py](https://redis.readthedocs.io/en/stable/)                                                                               |
| `flower`                    | Мониторинг Celery workers, очередей и нагрузки                  | [Flower](https://flower.readthedocs.io/en/latest/)                                                                                                                        |
| `camunda-orchestration-sdk` | Job worker и связь BPMN-процесса с агентным шагом               | [Camunda Python SDK](https://docs.camunda.io/docs/apis-tools/python-sdk/), [job workers](https://docs.camunda.io/docs/components/concepts/job-workers/)                   |
| BPMN                        | Детерминированная часть гибридной оркестрации                   | [BPMN 2.0.2](https://www.omg.org/spec/BPMN/2.0.2/)                                                                                                                        |

### Качество, безопасность и наблюдаемость

| Инструмент или аспект                                                                                                  | Назначение в проекте                                               | Документация                                                                                                                                                                                                                |
| ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `opentelemetry-api`, `opentelemetry-sdk`                                                                               | API трассировки, sampling, span processing и ресурсы сервиса       | [OpenTelemetry Python](https://opentelemetry.io/docs/languages/python/), [Python API](https://opentelemetry-python.readthedocs.io/en/latest/api/trace.html)                                                                 |
| `opentelemetry-exporter-otlp-proto-http`                                                                               | Экспорт span по OTLP/HTTP                                          | [OTLP exporter](https://opentelemetry-python.readthedocs.io/en/latest/exporter/otlp/otlp.html), [OTLP specification](https://opentelemetry.io/docs/specs/otlp/)                                                             |
| `opentelemetry-instrumentation-fastapi`, `opentelemetry-instrumentation-httpx`, `opentelemetry-instrumentation-celery` | Автоматические spans для API, внешних HTTP-вызовов и фоновых задач | [OpenTelemetry Python instrumentation](https://opentelemetry-python-contrib.readthedocs.io/en/latest/)                                                                                                                      |
| OpenTelemetry Collector                                                                                                | Приём и маршрутизация телеметрии                                   | [Collector](https://opentelemetry.io/docs/collector/), [configuration](https://opentelemetry.io/docs/collector/configuration/)                                                                                              |
| `prometheus-client`, Prometheus                                                                                        | Метрики приложения и правила алертов                               | [Python client](https://prometheus.github.io/client_python/), [Prometheus](https://prometheus.io/docs/introduction/overview/), [alerting rules](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) |
| Alertmanager                                                                                                           | Группировка и доставка алертов                                     | [Alertmanager](https://prometheus.io/docs/alerting/latest/alertmanager/)                                                                                                                                                    |
| Jaeger                                                                                                                 | Просмотр распределённых трейсов                                    | [Jaeger](https://www.jaegertracing.io/docs/latest/)                                                                                                                                                                         |
| Grafana                                                                                                                | Дашборды метрик и эксплуатационная визуализация                    | [Grafana](https://grafana.com/docs/grafana/latest/)                                                                                                                                                                         |
| Prompt injection guardrails                                                                                            | Фильтрация входа, защита system-инструкций и tool boundary         | [OWASP LLM Prompt Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)                                                                                    |
| `pytest`, `hypothesis`                                                                                                 | Unit-, regression-, property-based и simulation tests              | [pytest](https://docs.pytest.org/en/stable/), [Hypothesis](https://hypothesis.readthedocs.io/en/latest/)                                                                                                                    |
| Ruff                                                                                                                   | Linting и единое форматирование Python-кода                        | [Ruff](https://docs.astral.sh/ruff/)                                                                                                                                                                                        |
| GitHub Actions                                                                                                         | Обычные проверки, Docker smoke test и opt-in API smoke             | [GitHub Actions](https://docs.github.com/en/actions), [encrypted secrets](https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions)                                   |
| Trustabl                                                                                                               | Статический анализ надёжности LangChain/MCP/OpenAI agent runtime    | [Trustabl Action](https://github.com/trustabl/trustabl-action), [Trustabl scanner](https://github.com/trustabl/trustabl)                                                                                                  |
| Dependabot                                                                                                             | Контроль обновлений Python- и GitHub Actions-зависимостей          | [Dependabot](https://docs.github.com/en/code-security/dependabot)                                                                                                                                                           |
| GHCR и SBOM                                                                                                            | Публикация контейнера и attestations состава образа                | [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry), [Docker attestations](https://docs.docker.com/build/metadata/attestations/)   |

## Консольные команды проекта

После `pip install -e .` проект устанавливает следующие команды. Batch-команды
завершаются после формирования результата, а server/worker-команды занимают текущий
терминал до остановки через `Ctrl+C`.

| Команда                    | Назначение                                                                                     | Тип запуска         |
| -------------------------- | ---------------------------------------------------------------------------------------------- | ------------------- |
| `rag-prep`                 | Подготовка документов, chunking, расчёт embeddings и полный vector-store stage                 | Batch pipeline      |
| `rag-index`                | Загрузка уже рассчитанных embeddings в Qdrant без их повторного расчёта                        | Batch indexing      |
| `rag-agent`                | Один запрос агенту, сценарии, multi-agent режим, MCP и управление orchestration-заданиями       | CLI-клиент          |
| `rag-support`              | HTTP API агента с LLM, RAG, tools, memory, Swagger и протоколами                               | Долгоживущий API    |
| `rag-support-openapi`      | Экспорт фактической OpenAPI-схемы для frontend-клиента без запуска LLM                         | Batch export        |
| `rag-web`                  | Создание web-пользователей, запуск worker операций и проверка его heartbeat                    | CLI/worker          |
| `llm-tune`                 | Проверка окружения, LoRA/QLoRA fine-tuning, evaluation и локальная генерация                   | Batch/обучение      |
| `rag-code-runner`          | Отдельный изолированный HTTP-сервис выполнения разрешённого Python-кода                        | Долгоживущий API    |
| `rag-orchestration-worker` | Celery worker для распределённого выполнения заданий из RabbitMQ                              | Долгоживущий worker |
| `rag-camunda`              | Deploy, запуск, диагностика и worker гибридного BPMN-процесса Camunda                          | CLI/worker          |
| `rag-eval`                 | Регрессионная оценка single- или multi-agent режима по фиксированному набору кейсов             | Batch evaluation    |
| `rag-db`                   | Проверка PostgreSQL и однократная миграция локального SQLite-состояния                           | Batch migration     |

Docker Compose запускает `rag-support`, code runner и необходимые workers внутри
контейнеров. После deploy HTTP API доступен через порт `8000`; консольный
`rag-agent` при этом остаётся отдельным host-клиентом или инструментом локальной
диагностики.

### rag-prep

Форма команды:

```powershell
rag-prep <этап> --config <yaml> [--no-prefect]
```

Доступные этапы:

| Команда        | Что делает                                                    | Что не делает                |
| -------------- | ------------------------------------------------------------- | ---------------------------- |
| `prepare`      | Загружает, парсит, очищает и структурирует исходные документы | Не создаёт чанки и vectors   |
| `chunk`        | Делит prepared documents на чанки                             | Не вызывает embedding API    |
| `embed`        | Рассчитывает embeddings для готовых чанков                    | Не создаёт Qdrant collection |
| `vector-store` | Загружает готовые embeddings в Qdrant и проверяет поиск       | Не пересчитывает embeddings  |

Полная последовательность для OpenAI embeddings:

```powershell
rag-prep prepare --config config/default.yaml --no-prefect
rag-prep chunk --config config/chunking_openai.yaml --no-prefect
rag-prep embed --config config/embeddings_openai.yaml --no-prefect
rag-prep vector-store --config config/vector_store_openai.yaml --no-prefect
```

Для локального E5 меняются только три provider-specific конфига:

```powershell
rag-prep prepare --config config/default.yaml --no-prefect
rag-prep chunk --config config/chunking_local.yaml --no-prefect
rag-prep embed --config config/embeddings_local.yaml --no-prefect
rag-prep vector-store --config config/vector_store_local.yaml --no-prefect
```

Для GigaChat embeddings используются `chunking_gigachat.yaml`, `embeddings_gigachat.yaml` и `vector_store_gigachat.yaml`. Расчёт OpenAI или GigaChat embeddings вызывает соответствующий внешний API; повторно запускать `embed` при наличии актуального JSONL не нужно.

Без `--no-prefect` тот же этап оркестрируется Prefect. С `--no-prefect` выполняются те же stage-классы напрямую, что удобнее для локальной отладки. Команды `chunk`, `embed` и `vector-store` требуют явный `--config`; `prepare` использует `config/default.yaml`, если путь не передан.

Справка:

```powershell
rag-prep --help
rag-prep embed --help
```

### rag-index

Форма команды:

```powershell
rag-index --config <vector-store.yaml>
```

`rag-index` читает готовый `embeddings.jsonl`, создаёт или обновляет выбранную Qdrant collection, валидирует количество и размерность vectors, выполняет smoke similarity search и сохраняет те же отчёты vector-store stage. Он не запускает подготовку, чанкинг, расчёт embeddings, Prefect или MLflow.

Для embedded Qdrant на Windows host:

```powershell
rag-index --config config/vector_store_openai.yaml
rag-index --config config/vector_store_local.yaml
```

Это лёгкая альтернатива `rag-prep vector-store --config ... --no-prefect` для уже подготовленных embeddings. Docker-конфиги содержат hostname `qdrant`, доступный только внутри Compose-сети, поэтому `config/vector_store_docker_*.yaml` запускаются через сервис `indexer`, а не командой `rag-index` непосредственно на Windows host:

```powershell
docker compose --profile indexing run --rm indexer
```

Справка:

```powershell
rag-index --help
```

### rag-db

`rag-db` обслуживает реляционное состояние агента и не вызывает LLM, embeddings или
внешние tools. Команда `status` проверяет соединение и показывает число записей в
памяти, истории, incidents, security audit, human review и A2A tasks:

```powershell
rag-db --config config/multi_agent_docker_openai_observability.yaml status
```

Docker-конфиги выбирают `persistence.backend: postgresql` и читают DSN только из
`AGENT_DATABASE_URL`; host-конфиги явно используют SQLite. Для однократного переноса
существующих локальных данных сначала запустите PostgreSQL, остановите процессы,
которые могут менять состояние, затем выполните миграцию:

```powershell
docker compose up -d postgres
docker compose stop support-agent orchestration-worker camunda-worker
rag-db --config config/multi_agent_docker_openai_observability.yaml migrate-sqlite
rag-db --config config/multi_agent_docker_openai_observability.yaml status
docker compose --profile orchestration --profile bpmn up -d support-agent orchestration-worker camunda-worker
```

Миграция переносит LangGraph checkpoints и все прикладные таблицы, использует upsert
и поэтому допускает повторный запуск. Ключ `--skip-checkpoints` нужен только когда
историю графа переносить не требуется. Перед миграцией сохраните резервную копию
SQLite-файлов из `data/agent/` и `data/multi_agent/`; не меняйте source и target
параллельно во время копирования.

Справка:

```powershell
rag-db --help
rag-db --config config/multi_agent_docker_openai_observability.yaml migrate-sqlite --help
```

### rag-agent

Форма одиночного запроса:

```powershell
rag-agent `
  --config config/support_agent_openai.yaml `
  --message "Как обработать заявку на сброс пароля?" `
  --user-id engineer-1 `
  --session-id incident-42 `
  --json
```

`rag-agent` создаёт тот же `AgentRunner`, который используется HTTP-сервисом, но
выполняет выбранную операцию непосредственно в консоли. Команда поддерживает:

- обычный запрос через `--message` и multi-agent запуск через `--multi-agent`;
- один сценарий `--run-scenario` или весь набор `--run-scenarios`;
- сравнение single-agent и multi-agent через `--compare-agents`;
- просмотр памяти и истории, симуляцию A2A/ACP и вызов внешних MCP tools;
- постановку и сопровождение распределённых заданий через `--enqueue`,
  `--job-status`, `--job-events`, `--cancel-job` и `--queue-status`.

Для операций, которые вызывают LLM или внешние tools, нужны соответствующие ключи
из `.env`. Для работы с очередью должны быть запущены RabbitMQ, Redis и
orchestration worker. Полный список взаимоисключающих режимов и параметров:

```powershell
rag-agent --help
```

### rag-support

Форма команды:

```powershell
rag-support --config <support-agent.yaml> [--host HOST] [--port PORT]
```

Команда запускает Uvicorn/FastAPI в текущем терминале и работает до `Ctrl+C`. После сообщения `Uvicorn running on ...` терминал занят сервером ожидаемо: это HTTP-сервис, а не интерактивный консольный чат. Swagger или Postman открываются отдельно, а `Invoke-RestMethod` и другие команды выполняются во втором окне PowerShell. Сервис подключает LLM, tools, memory и online RAG, но не запускает `prepare`, `chunk`, `embed` или индексацию. Поэтому перед стартом должна существовать Qdrant collection, соответствующая `rag_profile` выбранного support-конфига.

Пример host-запуска с OpenAI:

```powershell
rag-support --config config/support_agent_openai.yaml
```

Вместо аргумента путь можно записать в `.env` в корне проекта или экспортировать в окружение:

```dotenv
SUPPORT_AGENT_CONFIG=config/support_agent_gigachat_local_embeddings.yaml
```

При запуске из корня проекта достаточно:

```powershell
rag-support
```

Эквивалентный вариант через переменную текущего PowerShell:

```powershell
$env:SUPPORT_AGENT_CONFIG = "config/support_agent_gigachat_local_embeddings.yaml"
rag-support
```

Явный `--config` имеет приоритет над значением из `.env` или окружения.

`--host` и `--port` переопределяют только адрес прослушивания из YAML:

```powershell
rag-support --config config/support_agent_openai.yaml --host 0.0.0.0 --port 8080
```

Host-сервис и Docker-контейнер нельзя одновременно привязать к одному host-порту. Если Docker уже публикует `8000`, используйте только контейнер, остановите его через `docker compose stop support-agent` либо запустите локальный сервер на другом порту:

```powershell
rag-support --config config/support_agent_openai.yaml --port 8001
```

В последнем случае base URL, Swagger и API меняются на `http://127.0.0.1:8001`, `http://127.0.0.1:8001/docs` и `http://127.0.0.1:8001/v1/chat` соответственно.

После запуска доступны `/health`, `/ready`, `/docs`, `/redoc`, `/openapi.json`, `/metrics` и API `/v1/*`. Host-presets с отключённой аутентификацией не требуют `X-API-Key`. В Docker-presets `/metrics` и API `/v1/*` защищены через `SUPPORT_SERVICE_API_KEY`, тогда как health/readiness и документация остаются публичными.

Справка:

```powershell
rag-support --help
```

### Остальные CLI

Проверить XPU/CUDA, модель и параметры fine-tuning без запуска обучения:

```powershell
llm-tune --config config/fine_tuning.yaml inspect-env
```

Команды `validate-data`, `baseline`, `train`, `evaluate`, `compare` и `generate`
описаны в разделе fine-tuning. `train` является единственной из них, которая
изменяет веса LoRA adapter.

Экспортировать OpenAPI для типизации Vite-клиента без запуска сервера и без вызова
LLM:

```powershell
rag-support-openapi `
  --config config/support_agent_openai.yaml `
  --output data/openapi/support-api.json
```

Запустить code runner непосредственно на host. Ключ `CODE_RUNNER_API_KEY` читается
из `.env`, а сервер работает в текущем терминале до `Ctrl+C`:

```powershell
rag-code-runner --host 127.0.0.1 --port 8010
```

Запустить Celery worker на host для отладки распределённой оркестрации:

```powershell
rag-orchestration-worker `
  --config config/multi_agent_docker_openai.yaml `
  --queues agent.high.quorum,agent.default.quorum,agent.low.quorum
```

Для этой команды broker/result backend/Redis URL в `.env` должны быть доступны с
host. В штатном Docker-контуре worker запускается через Compose, поэтому отдельная
host-команда не нужна.

Проверить Camunda REST API, BPMN-файл и deployment:

```powershell
rag-camunda --config config/multi_agent_docker_openai.yaml doctor
```

Та же команда предоставляет операции `deploy`, `start`, `status`, `approve` и
`worker`; им требуется запущенный профиль `bpmn`.

Запустить полный evaluation на реальной модели и существующей Qdrant collection:

```powershell
rag-eval `
  --config config/multi_agent_openai.yaml `
  --suite config/evaluation/engineering_support_cases.yaml
```

Evaluation возвращает exit code `1`, если не пройден quality gate. У каждой
команды есть безопасная справка, которая не запускает сервер, worker, обучение или
внешний API:

```powershell
llm-tune --help
rag-support-openapi --help
rag-code-runner --help
rag-orchestration-worker --help
rag-camunda --help
rag-eval --help
```

## Примеры входных данных

В `data/raw/` лежат русскоязычные примеры, похожие на реальные документы организации:

- `sample.txt` - регламент обработки заявок в ИТ-службе;
- `sample.html` - инструкция по передаче документов в электронный архив;
- `sample.csv` - табличный реестр этапов service desk, где каждая строка становится отдельным элементом, а в конце есть exact и near-дубли для проверки дедупликации;
- `sample.pdf` - памятка по подготовке комплекта документов к архивированию.

Эти файлы нужны для smoke-проверки пайплайна. Для своих данных можно заменить содержимое `data/raw/` или указать другой `paths.input_dir` в `config/default.yaml`.

## Формат результата

Каждая запись:

```json
{
  "text": "...",
  "metadata": {
    "id": "stable-document-id",
    "source": "absolute/path/to/file",
    "source_key": "relative/path/to/file",
    "section": "full_document",
    "file_name": "sample.txt",
    "file_type": "txt",
    "source_hash": "...",
    "text_hash": "...",
    "parent_ids": ["source-id"],
    "origin_element_ids": ["element-id-1", "element-id-2"],
    "lineage": {
      "source_id": "source-id",
      "source_key": "relative/path/to/file",
      "source_hash": "...",
      "origin_element_ids": ["element-id-1", "element-id-2"],
      "element_range": [0, 3],
      "pipeline_stage": "prepared_document"
    },
    "hierarchy": {
      "section_path": ["Раздел", "Подраздел"],
      "section_depth": 2,
      "document_order": 0
    },
    "element_start": 0,
    "element_end": 3,
    "element_types": ["NarrativeText", "Title"],
    "page_number": null,
    "char_count": 100,
    "word_count": 16,
    "sentence_count": 2,
    "pipeline_run_id": "...",
    "parsed_at": "...",
    "extra": {}
  }
}
```

`source` хранит фактический абсолютный путь для диагностики текущего запуска, а `source_key` - путь относительно входной директории. Stable IDs источника, элементов и документа строятся по SHA-256 содержимого и позиции элемента, поэтому перенос проекта, переименование или размещение того же файла в другом каталоге не меняет идентификаторы.

## Готовность к следующим этапам

Поля, которые нужны следующим этапам без реализации самих этапов:

- `metadata.id` - стабильный идентификатор подготовленного документа;
- `metadata.parent_ids` - родительские сущности, сейчас это идентификатор source;
- `metadata.origin_element_ids` - элементы парсинга, из которых собран документ;
- `metadata.lineage` - цепочка `source -> parsed elements -> prepared document`;
- `metadata.hierarchy.section_path` - путь секции для будущего document tree;
- `metadata.hierarchy.document_order` - порядок документа внутри исходника;
- `metadata.extra.quality` - диагностические scores для boilerplate/OCR garbage/menu leftovers.

Quality scoring не удаляет документы сам по себе. Он даёт сигнал будущим этапам чанкинга/retrieval, чтобы можно было фильтровать мусор, расследовать retrieval misses и объяснять происхождение ответа.

## Конфигурация

Основные параметры находятся в `config/default.yaml`:

- `paths.input_dir` и `paths.output_dir`;
- `loader.allowed_extensions`;
- `parser.strategy`: `fast`, `auto`, `hi_res`, `ocr_only`;
- `parser.fail_on_error`: `false` пропускает проблемный файл и пишет failure в manifest, `true` останавливает пайплайн;
- `cleaning.drop_patterns` для удаления boilerplate;
- `normalization.spacy_language`;
- `deduplication.threshold`, `num_perm`, `shingle_size`;
- `structuring.group_by_section`;
- `logging.mlflow_enabled`.

Относительные пути в `paths.*` считаются относительно корня проекта, если конфиг лежит в папке `config/`. Если конфиг расположен в другой папке, относительные пути считаются относительно папки этого YAML-файла.

Для OCR PDF на Windows могут дополнительно понадобиться системные Tesseract/Poppler. Для текстовых PDF используется `strategy: fast`.

## Композиция конфигураций

### Механизм загрузки

Композиция реализована не в YAML и не в CLI, а в `src/rag_prep/config_composition.py`:

| Файл                                 | Роль в композиции                                                                                                                                                                                                                                                                               |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/rag_prep/config_composition.py` | `load_composed_yaml()` рекурсивно раскрывает `extends`; `deep_merge()` объединяет словари; `apply_rag_profile()` проецирует единый RAG-профиль в схему `agent`, `chunking`, `embedding` или `vector_store`; валидатор проверяет совпадение `embedding.dimensions` и `vector_store.vector_size`. |
| `src/rag_prep/config.py`             | Загружает композицию для prepare/chunking/embeddings/vector-store, валидирует её профильными Pydantic-моделями и разрешает пути данных.                                                                                                                                                         |
| `src/agent_app/config.py`            | Использует тот же `load_composed_yaml()` и `apply_rag_profile(..., target="agent")` для single-agent, support-, multi-agent и orchestration presets; валидирует выбор SQLite/PostgreSQL.                                                                                                         |
| `src/agent_app/database.py`          | Создаёт короткие SQLite-транзакции для host-режима либо общий потокобезопасный `psycopg` connection pool для Docker/production.                                                                                                                                            |
| `tests/test_config_composition.py`   | Проверяет порядок наследования, замену списков/скаляров, рекурсивное слияние, циклы, отсутствующие файлы и несовместимую размерность.                                                                                                                                                           |

Таким образом, YAML-файлы только декларируют слои. Фактический алгоритм наследования и проверки контрактов сосредоточен в одном файле `config_composition.py`, а два config-loader-а преобразуют итоговый словарь в строго типизированные настройки своих подсистем.

### Канонические RAG-профили

Provider-specific параметры не копируются между пайплайнами. Канонические RAG-профили находятся в:

- `config/profiles/rag/openai.yaml`;
- `config/profiles/rag/local.yaml`;
- `config/profiles/rag/gigachat.yaml`.

LLM identity и provider-specific connection settings аналогично находятся в `config/profiles/agent/openai.yaml`, `config/profiles/agent/gigachat.yaml` и `config/profiles/agent/local.yaml`. Их используют и обычные `agent_*.yaml`, и support-presets.

Каждый профиль в одном месте связывает tokenizer, embedding provider/model/dimensions и Qdrant contract: `collection_name`, `vector_size`, `distance`, `local_storage_path`. Конфиги chunking, embeddings, vector-store и support-agent указывают только `rag_profile`, а loader проецирует профиль в нужную Pydantic-схему.

| Профиль                               | Что фиксирует                                                                                 |
| ------------------------------------- | --------------------------------------------------------------------------------------------- |
| `config/profiles/rag/openai.yaml`     | OpenAI tokenizer/embedding contract, размерность 1536 и Qdrant collection для OpenAI vectors. |
| `config/profiles/rag/local.yaml`      | Локальный multilingual E5 contract, размерность 384 и отдельную collection.                   |
| `config/profiles/rag/gigachat.yaml`   | GigaChat embedding contract и соответствующую ему размерность/collection.                     |
| `config/profiles/agent/openai.yaml`   | Chat provider и имя OpenAI-модели.                                                            |
| `config/profiles/agent/gigachat.yaml` | Chat provider, GigaChat-модель, OAuth scope и параметры SSL/profanity check.                  |
| `config/profiles/agent/local.yaml`    | Локальную Qwen, устройство, dtype, путь к adapter и offline-поведение.                        |

### Слои support-конфигурации

Support-presets собираются через `extends` из независимых слоёв `config/profiles/support/`: общая конфигурация, LLM, runtime RAG, state и deployment. Например:

```yaml
extends:
  - profiles/support/base.yaml
  - profiles/support/agent_gigachat.yaml
  - profiles/support/rag_runtime_local.yaml
  - profiles/support/state_gigachat_local.yaml
  - profiles/support/deployment_docker_local_embeddings.yaml

rag_profile: profiles/rag/local.yaml
```

Слои имеют разделённую ответственность:

| Файл или группа                                                   | Назначение                                                                                                                       |
| ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `config/profiles/support/base.yaml`                               | Общие tools, memory, security, service, evaluation, конвертация валют через ЦБ РФ и лимиты, не зависящие от provider/deployment. |
| `config/profiles/support/agent_openai.yaml`                       | Подключает OpenAI chat profile к support-конфигурации.                                                                           |
| `config/profiles/support/agent_gigachat.yaml`                     | Подключает GigaChat chat profile и его provider settings.                                                                        |
| `config/profiles/support/agent_local.yaml`                        | Подключает local Qwen profile, XPU/CPU settings и adapter path.                                                                  |
| `config/profiles/support/rag_runtime_openai.yaml`                 | Включает online RAG и лимиты контекста для OpenAI embedding contract.                                                            |
| `config/profiles/support/rag_runtime_local.yaml`                  | Включает online RAG и лимиты контекста для local E5 contract.                                                                    |
| `config/profiles/support/state_openai.yaml`                       | Изолирует OpenAI memory/checkpoint/output paths.                                                                                 |
| `config/profiles/support/state_gigachat_openai.yaml`              | Изолирует state комбинации GigaChat chat + OpenAI vectors.                                                                       |
| `config/profiles/support/state_gigachat_local.yaml`               | Изолирует state комбинации GigaChat chat + local vectors.                                                                        |
| `config/profiles/support/state_local.yaml`                        | Изолирует state local Qwen + local vectors.                                                                                      |
| `config/profiles/support/deployment_host.yaml`                    | Host URL, локальный SQLite, один API worker и embedded Qdrant.                                                                   |
| `config/profiles/support/deployment_docker.yaml`                  | PostgreSQL из `AGENT_DATABASE_URL`, Docker hostnames, Qdrant HTTP mode, обязательная API-аутентификация и общий Redis rate limit. |
| `config/profiles/support/deployment_docker_local_embeddings.yaml` | Дополняет Docker deployment путями локальной embedding-модели.                                                                   |
| `config/profiles/support/multi_agent.yaml`                        | Роли, allowlists и LangGraph limits.                                                                                             |
| `config/profiles/support/multi_agent_llm_mixed.yaml`              | Per-role routing между OpenAI, GigaChat и local Qwen.                                                                            |
| `config/profiles/support/multi_agent_docker_tools.yaml`           | Включает Compose-only инженерные tools, включая изолированный code runner.                                                       |
| `config/profiles/support/orchestration.yaml`                      | Общие patterns, retry, backpressure и provider concurrency limits.                                                               |
| `config/profiles/support/orchestration_docker.yaml`               | Переключает orchestration на Celery/RabbitMQ/Redis/Camunda endpoints.                                                            |
| `config/profiles/support/security_jwt.yaml`                       | Включает HMAC JWT, проверку issuer/audience, RBAC и изоляцию данных по `sub`.                                                    |
| `config/profiles/support/observability_docker.yaml`               | Наследует JWT-политику и задаёт OTLP endpoint, structured logging и Docker observability preset.                                 |

### Порядок слияния и разрешение путей

Родители применяются в указанном порядке, затем применяется текущий файл. Словари объединяются рекурсивно, списки и скаляры заменяются целиком. Ссылки `extends` разрешаются относительно YAML, в котором они объявлены; циклические ссылки и отсутствующие файлы останавливают загрузку. Пути данных после композиции по-прежнему разрешаются относительно корня проекта для конфигов из `config/`.

### Где менять параметры

Чтобы изменить модель или размерность во всех этапах, редактируйте соответствующий `profiles/rag/*.yaml`. Параметры конкретного запуска, например batch size, MLflow или `recreate_collection`, остаются в конфиге своего пайплайна.

Практическое правило:

- provider/model/vector contract меняется в `profiles/rag/*.yaml`;
- chat LLM меняется в `profiles/agent/*.yaml`;
- общая политика сервиса меняется в `profiles/support/base.yaml`;
- инфраструктурные адреса и режимы меняются в `deployment_*`, `orchestration_*` и `observability_*`;
- конкретный верхнеуровневый preset только выбирает нужные слои и задаёт исключения для своего запуска.

### Подключение другой LLM

LLM и embeddings выбираются независимо. Замена chat-модели не требует пересчёта
существующих vectors: LLM получает из RAG уже найденный текст. Новый индекс нужен только
при смене embedding-модели.

Для другой API-модели уже поддерживаемого provider-а создайте отдельный профиль рядом с
существующими `config/profiles/agent/*.yaml`, не меняя учебные профили. Например,
`config/profiles/agent/openai_custom.yaml`:

```yaml
agent:
  provider: openai
  model: <идентификатор-chat-модели-в-OpenAI-API>
```

Для GigaChat структура отличается только provider-specific полями:

```yaml
agent:
  provider: gigachat
  model: <идентификатор-доступной-GigaChat-модели>
  gigachat_auth_key_env: GIGACHAT_AUTH_KEY
  gigachat_scope: GIGACHAT_API_PERS
  gigachat_verify_ssl_certs: true
```

Затем создайте отдельный верхнеуровневый support-preset на основе нужной комбинации и
замените в `extends` слой `profiles/support/agent_*.yaml` своим профилем. Остальные слои
оставляют tools, memory, RAG и deployment неизменными:

```yaml
extends:
  - profiles/support/base.yaml
  - profiles/agent/openai_custom.yaml
  - profiles/support/rag_runtime_local.yaml
  - profiles/support/state_openai.yaml
  - profiles/support/deployment_host.yaml

rag_profile: profiles/rag/local.yaml
```

Для запуска укажите новый preset явно: `rag-support --config config/support_agent_custom.yaml`.
Ключ выбранного API хранится только в `.env`: `OPENAI_API_KEY` для OpenAI либо
`GIGACHAT_AUTH_KEY` для GigaChat. Имя модели должно быть доступно именно учётной записи,
которой принадлежит ключ. Те же `AgentConfig` можно назначать отдельным ролям через
`multi_agent.llm_profiles`, как показано в разделе «Отдельная LLM для каждой роли».

Локальный runtime принимает Hugging Face causal language model, совместимую с
`AutoTokenizer` и `AutoModelForCausalLM`. Для agent tools модель также должна иметь chat
template, корректно принимающий `tools`; без этого обычный диалог может работать, а tool
calling будет ненадёжным или недоступным. Скачивание любой модели выполняется одинаково:

```powershell
python scripts/download_hf_model.py `
  --model-id <organization/model> `
  --local-dir data/models/hf/<model-folder>
```

После скачивания создайте `config/profiles/agent/local_custom.yaml`:

```yaml
agent:
  provider: local
  model: data/models/hf/<model-folder>
  adapter_path: null
  local_device: auto
  local_dtype: auto
  local_files_only: true
  max_input_tokens: 4096
  trust_remote_code: false
  low_cpu_mem_usage: true
```

`local_device: auto` выбирает XPU, затем CUDA и затем CPU. `max_input_tokens`
ограничивается также контекстным окном модели с резервом под `max_new_tokens`.
`trust_remote_code` по умолчанию выключен; значение `true` включайте только после
проверки и фиксации revision кода репозитория модели. Если используется LoRA/PEFT
adapter, `adapter_path` должен относиться к той же базовой модели. Для большой модели
сначала проверьте один запрос без параллельных workers: каждый процесс загружает отдельную
копию весов.

Встроенная фабрика `src/agent_app/llm.py` реализует только providers `openai`, `gigachat`
и `local`. Подключение API другого производителя, даже с похожим HTTP-интерфейсом, не
является одной заменой `model`: нужно добавить тип provider-а в `AgentConfig`, отдельную
ветку клиента в `build_llm()`, получение секрета из окружения и тесты message/tool calling.

### Подключение другой embedding-модели

Embedding provider выбирается отдельным RAG-профилем. Для другой модели OpenAI или
GigaChat скопируйте ближайший `config/profiles/rag/*.yaml` в новый файл и измените весь
контракт одновременно:

```yaml
tokenizer_model: <tokenizer-или-tiktoken-encoding>

embedding:
  provider: openai
  model: <идентификатор-embedding-модели>
  dimensions: <фактическая-размерность-вектора>
  api_key_env: OPENAI_API_KEY
  max_input_tokens: <лимит-модели>
  normalize: false

vector_store:
  provider: qdrant
  collection_name: rag_chunks_<уникальное-имя>
  vector_size: <та-же-размерность>
  distance: Cosine
  local_storage_path: data/qdrant_storage_<уникальное-имя>
```

Для GigaChat укажите `provider: gigachat`, `api_key_env: GIGACHAT_AUTH_KEY` и сохраните
поля `gigachat_*` из исходного профиля. Известные модели GigaChat дополнительно проверяются
по встроенной таблице размерностей; для новой модели размерность всё равно должна быть
явно подтверждена документацией или пробным ответом provider-а.

Для другой локальной embedding-модели сначала скачайте её тем же скриптом, затем создайте
профиль с `provider: local`:

```yaml
tokenizer_model: cl100k_base

embedding:
  provider: local
  model: data/models/hf/<embedding-model-folder>
  dimensions: <размерность-output-модели>
  api_key_env: HF_TOKEN
  max_input_tokens: <лимит-модели>
  normalize: true
  local_device: auto
  local_dtype: auto
  local_files_only: true
  trust_remote_code: false
  pooling: mean
  passage_prefix: "<префикс-документа-или-пустая-строка>"
  query_prefix: "<префикс-запроса-или-пустая-строка>"

vector_store:
  provider: qdrant
  collection_name: rag_chunks_<уникальное-имя>
  vector_size: <та-же-размерность>
  distance: Cosine
  local_storage_path: data/qdrant_storage_<уникальное-имя>
```

Локальная модель должна загружаться через `AutoModel`, возвращать `last_hidden_state` и
быть совместимой с выбранным `mean` или `cls` pooling. Префиксы зависят от model card:
E5 использует разные `query:`/`passage:`, а для симметричных encoder-моделей они часто не
нужны. `HF_TOKEN` используется только для скачивания закрытых или rate-limited моделей;
при `local_files_only: true` расчёт vectors не обращается к Hub.

Для нового embedding-профиля скопируйте три тонких run-конфига
`chunking_<provider>.yaml`, `embeddings_<provider>.yaml` и
`vector_store_<provider>.yaml`, задайте в них новый `rag_profile` и отдельные каталоги
`data/chunks_*`, `data/embeddings_*`, `data/vector_store_*`. Затем выполните полный
downstream-порядок:

```powershell
rag-prep chunk --config config/chunking_<name>.yaml --no-prefect
rag-prep embed --config config/embeddings_<name>.yaml --no-prefect
rag-index --config config/vector_store_<name>.yaml
```

Нельзя загружать новые vectors в старую коллекцию даже при совпадении размерности:
разные embedding-модели создают разные векторные пространства. Перед запуском support
agent новый RAG-профиль должен использоваться и offline-конфигами, и support-preset;
loader проверит `embedding.model`, размерность и upstream hashes. API embeddings другого
производителя требуют нового stage в `src/rag_prep/embedding_stages/embedding.py`, нового
значения provider в `EmbeddingConfig` и реализации одинаковых методов batch/query;
произвольный HTTP endpoint автоматически не подменяется под OpenAI или GigaChat.

# Пайплайн чанкинга для RAG

Второй пайплайн делает только чанкинг подготовленных документов. Он не считает embeddings, не пишет vector DB и не запускает retrieval.

Вход берётся из результата первого пайплайна:

- `data/prepared/documents.jsonl` - структурированные документы `text + metadata`;
- lineage, hierarchy, source metadata и quality signals переносятся в каждый чанк.

Выход разделён по целевой embedding-модели: `data/chunks_openai/`, `data/chunks_local/` или `data/chunks_gigachat/`:

- `chunks.json`
- `chunks.jsonl`
- `manifest.json`

## Файлы раздела

| Файл                                         | Назначение                                                                                                                |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `config/chunking_openai.yaml`                | Читает prepared documents и создаёт чанки под tokenizer/embedding contract OpenAI.                                        |
| `config/chunking_local.yaml`                 | Настраивает чанкинг под локальный multilingual E5 и отдельный output directory.                                           |
| `config/chunking_gigachat.yaml`              | Настраивает чанкинг под выбранный GigaChat embedding contract.                                                            |
| `src/rag_prep/chunking_stages/__init__.py`   | Экспортирует стадии чанкинга.                                                                                             |
| `src/rag_prep/chunking_stages/loading.py`    | Загружает и валидирует `PreparedDocument` из JSONL предыдущего этапа.                                                     |
| `src/rag_prep/chunking_stages/splitting.py`  | Выполняет section-aware block packing, bounded overlap, oversized-block splitting, span tracking и chunk quality scoring. |
| `src/rag_prep/chunking_stages/validation.py` | Проверяет размер, позиции, offsets, section boundaries, lineage и готовность чанков к embeddings.                         |
| `src/rag_prep/chunking_stages/exporting.py`  | Сохраняет `chunks.json`, `chunks.jsonl` и manifest транзакционным набором.                                                |
| `src/rag_prep/models.py`                     | Содержит `Chunk`, `ChunkMetadata`, quality/lineage модели и результаты чанкинга.                                          |
| `src/rag_prep/config.py`                     | Содержит `ChunkingConfig`, paths, splitter strategy, `chunk_size`, `chunk_overlap` и validation policy.                   |
| `src/rag_prep/pipeline.py`                   | Реализует `RagChunkingPipeline` для прямого ООП-запуска.                                                                  |
| `src/rag_prep/flow.py`                       | Реализует Prefect flow и tasks чанкинга.                                                                                  |
| `src/rag_prep/cli.py`                        | Маршрутизирует `rag-prep chunk --config ...`.                                                                             |
| `tests/test_chunk_overlap.py`                | Проверяет фактический предел overlap, повторяющиеся spans и пограничные semantic blocks.                                  |

## Стек чанкинга

- LlamaIndex `SentenceSplitter` - основной семантически ориентированный splitter, который старается не резать текст внутри предложений;
- LlamaIndex `TokenTextSplitter` - альтернативная стратегия для строгого token-based режима;
- `tiktoken` - подсчёт токенов по явно выбранной модели или encoding;
- Pydantic - схема чанка и metadata;
- Prefect - воспроизводимая оркестрация;
- MLflow - параметры запуска, метрики размера чанков и артефакты экспорта.

## Логика чанкинга

Пайплайн не режет весь документ одной плоской строкой. Он работает в таком порядке:

1. читает `PreparedDocument` из первого пайплайна;
2. восстанавливает semantic blocks внутри секции по границам абзацев/элементов, которые были сохранены как `\n\n`;
3. упаковывает блоки в chunk до `chunk_size`;
4. применяет `chunk_overlap` только внутри текущей секции и не превышает заданный предел;
5. режет LlamaIndex splitter'ом только oversized-блок, который сам больше token budget;
6. считает chunk-level quality signals и сохраняет span metadata.

```mermaid
flowchart TB
    Document["Prepared document"] --> Sections["Иерархия секций"]
    Sections --> Blocks["Абзацы, таблицы, списки и code-like blocks"]
    Blocks --> SizeCheck{"Блок помещается в chunk_size?"}
    SizeCheck -- "Да" --> Packing["Упаковка целых semantic blocks"]
    SizeCheck -- "Нет" --> Splitter["LlamaIndex splitter только для oversized-блока"]
    Splitter --> Packing
    Packing --> Overlap["Overlap целыми блоками внутри секции"]
    Overlap --> Validation["Token limits, offsets, lineage и quality"]
    Validation --> Chunks["Готовые chunks.jsonl"]
```

Так чанки не пересекают границы prepared document/section, а table/list/code-like блоки и повторяющиеся абзацы получают стабильные `semantic_block_ids`. Overlap переносит только целые semantic blocks: если ближайший блок больше лимита, фактическое перекрытие будет меньше заданного значения или нулевым, но никогда не превысит `chunk_overlap`. Для обычных block-aware чанков offsets берутся из заранее посчитанных block spans, без глобального `text.find()` по всему документу. Если fallback splitter не сможет точно найти подстроку для oversized-блока, чанк получит `offset_strategy` с `estimated_*`, warning в логах и отдельный `estimated_offsets_count` в validation.

## Запуск чанкинга

Перед запуском чанкинга должен существовать файл `data/prepared/documents.jsonl`.

OpenAI-вариант через Prefect:

```powershell
rag-prep chunk --config config/chunking_openai.yaml
```

Прямой запуск без Prefect:

```powershell
rag-prep chunk --config config/chunking_openai.yaml --no-prefect
rag-prep chunk --config config/chunking_local.yaml --no-prefect
rag-prep chunk --config config/chunking_gigachat.yaml --no-prefect
```

Старые команды подготовки данных остаются рабочими:

```powershell
rag-prep prepare --config config/default.yaml
rag-prep prepare --config config/default.yaml --no-prefect
```

Legacy-форма тоже сохранена:

```powershell
rag-prep --config config/default.yaml
```

## Конфигурация чанкинга

Параметры запуска находятся в `config/chunking_openai.yaml`, `config/chunking_local.yaml` или `config/chunking_gigachat.yaml`. Поля tokenizer и будущей embedding-модели подставляются из указанного там `rag_profile`:

- `paths.input_jsonl` - JSONL из первого пайплайна;
- `paths.output_dir` - директория экспорта чанков;
- `chunking.strategy` - `sentence` или `token`;
- `chunking.chunk_size` - целевой размер чанка в токенах;
- `chunking.chunk_overlap` - максимальный overlap в токенах, должен быть меньше `chunk_size`; при сохранении целых semantic blocks фактическое перекрытие может быть меньше;
- `chunking.tokenizer_model` - модель или encoding `tiktoken` из RAG-профиля;
- `chunking.embedding_model` - модель будущих embeddings из того же профиля, записывается в metadata, сами embeddings не считаются;
- `chunking.preserve_section_boundaries` - не смешивать разные prepared documents/sections;
- `chunking.preserve_block_boundaries` - сначала упаковывать semantic blocks и резать только oversized-блоки;
- `chunking.max_chunk_tokens` - validation guardrail перед embeddings;
- `chunking.min_quality_score` - порог для диагностического счётчика low-quality chunks;
- `chunking.fail_on_validation_error` - останавливать пайплайн при пустых, слишком маленьких, слишком больших, low-quality чанках, estimated offsets или проблемах lineage.

Пустой входной корпус и нулевой результат чанкинга всегда считаются ошибкой независимо
от `fail_on_validation_error`: успешный manifest не может описывать отсутствующий RAG-корпус.
Неизвестные поля запрещены во всех вложенных секциях конфигурации, поэтому опечатка вроде
`chunk_szie` останавливает запуск до чтения данных.

## Формат Чанка

Каждая запись в `chunks.jsonl` готова к следующему embeddings-пайплайну:

```json
{
  "text": "...",
  "metadata": {
    "id": "stable-chunk-id",
    "document_id": "prepared-document-id",
    "source": "absolute/path/to/file",
    "section": "Раздел",
    "position": 0,
    "chunk_start_char": 0,
    "chunk_end_char": 430,
    "chunk_token_count": 128,
    "chunk_size": 220,
    "chunk_overlap": 40,
    "chunking_strategy": "sentence",
    "tokenizer_model": "text-embedding-3-small",
    "embedding_model": "text-embedding-3-small",
    "semantic_block_ids": ["semantic-block-id-1"],
    "semantic_block_start": 0,
    "semantic_block_end": 0,
    "offset_strategy": "semantic_block_span",
    "parent_ids": ["prepared-document-id"],
    "origin_element_ids": ["element-id-1"],
    "lineage": {
      "document_id": "prepared-document-id",
      "chunk_id": "stable-chunk-id",
      "chunk_position": 0,
      "semantic_block_ids": ["semantic-block-id-1"],
      "semantic_block_range": [0, 0],
      "pipeline_stage": "chunk"
    },
    "hierarchy": {
      "section_path": ["Раздел"],
      "document_order": 0,
      "chunk_position": 0,
      "semantic_block_count": 1,
      "semantic_block_range": [0, 0]
    },
    "source_hash": "...",
    "document_text_hash": "...",
    "text_hash": "...",
    "file_name": "sample.txt",
    "file_type": "txt",
    "quality": {
      "token_density": 0.37,
      "language_confidence": 0.99,
      "ocr_noise_score": 0.0,
      "structure_score": 0.82,
      "unique_token_ratio": 0.74,
      "semantic_block_count": 1,
      "is_low_quality_chunk": false
    },
    "chunked_at": "..."
  }
}
```

`position`, `chunk_start_char`, `chunk_end_char`, `semantic_block_ids`, `parent_ids`, `origin_element_ids`, `chunking_run_id` и `lineage` нужны для отладки retrieval misses, hallucinations и обратной трассировки ответа к исходному документу. `embedding_model` фиксируется заранее, чтобы следующий этап мог проверить совместимость чанков с выбранной моделью embeddings. Каждый downstream loader требует соседний `manifest.json`, сверяет SHA-256 входного JSONL и сохраняет upstream `run_id`/hash в новом manifest: перенос корректного набора разрешён, а подмена или смешение результатов разных запусков завершается до вычислений и индексации.

# Пайплайн embeddings для RAG

Третий пайплайн считает embeddings для готовых чанков. Он не создаёт vector DB, не индексирует данные и не запускает retrieval.

Вход:

- `data/chunks_openai/chunks.jsonl`, `data/chunks_local/chunks.jsonl` или `data/chunks_gigachat/chunks.jsonl` - чанки для выбранной embedding-модели.

Выход:

- `data/embeddings_openai/embeddings.json`
- `data/embeddings_openai/embeddings.jsonl`
- `data/embeddings_openai/manifest.json`

Для локального конфига `config/embeddings_local.yaml` результат пишется отдельно в `data/embeddings_local/`, чтобы не смешивать 1536-мерные OpenAI vectors и 384-мерные локальные vectors. GigaChat как chat-модель может работать поверх любого уже построенного vector store; пересчитывать embeddings только из-за смены LLM не нужно.

## Файлы раздела

| Файл                                          | Назначение                                                                                           |
| --------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `config/embeddings_openai.yaml`               | Batch/token/retry/export параметры расчёта `text-embedding-3-small`.                                 |
| `config/embeddings_local.yaml`                | Локальный E5, device/dtype/pooling/prefixes и offline model path.                                    |
| `config/embeddings_gigachat.yaml`             | GigaChat embedding model, OAuth/SSL, batch и размерность.                                            |
| `src/rag_prep/embedding_stages/__init__.py`   | Экспортирует embedding stage, validation и metrics API.                                              |
| `src/rag_prep/embedding_stages/loading.py`    | Загружает provider-specific `chunks.jsonl` и сохраняет исходный порядок.                             |
| `src/rag_prep/embedding_stages/embedding.py`  | Реализует OpenAI, локальный Transformers и GigaChat providers, batching, normalization и retry.      |
| `src/rag_prep/embedding_stages/validation.py` | Сверяет embeddings с исходными chunk IDs/text/identity metadata и проверяет vector contract.         |
| `src/rag_prep/embedding_stages/metrics.py`    | Единообразно считает counts, норму, token statistics и provider metrics для direct/Prefect режимов.  |
| `src/rag_prep/embedding_stages/exporting.py`  | Сохраняет embedding records и manifest для дальнейшей индексации.                                    |
| `src/rag_prep/models.py`                      | Содержит `EmbeddedChunk`, `EmbeddedChunkMetadata` и validation/export result models.                 |
| `src/rag_prep/config.py`                      | Содержит `EmbeddingConfig`, известные размерности GigaChat и provider-specific validators.           |
| `src/rag_prep/pipeline.py`                    | Реализует `RagEmbeddingPipeline` без Prefect.                                                        |
| `src/rag_prep/flow.py`                        | Реализует Prefect flow расчёта embeddings.                                                           |
| `src/rag_prep/cli.py`                         | Маршрутизирует `rag-prep embed --config ...`.                                                        |
| `scripts/download_hf_model.py`                | Унифицированно скачивает локальную embedding- или chat-модель по явным `--model-id` и `--local-dir`. |
| `tests/test_embedding_stage.py`               | Проверяет batching, provider dispatch, normalization и metadata без платных API.                     |
| `tests/test_embedding_validation.py`          | Проверяет соответствие результата исходным чанкам, IDs, тексту и размерности.                        |
| `tests/test_download_hf_model.py`             | Проверяет параметры безопасного воспроизводимого скачивания Hugging Face моделей.                    |

```mermaid
flowchart LR
    Chunks["Provider-specific chunks.jsonl"] --> Provider{"embedding.provider"}
    Provider -- "openai" --> OpenAI["text-embedding-3-small API"]
    Provider -- "local" --> E5["multilingual-e5-small на CPU/XPU"]
    Provider -- "gigachat" --> Giga["GigaChat Embeddings API"]
    OpenAI --> Batching["Batching и token budget"]
    E5 --> Batching
    Giga --> Batching
    Batching --> Validation["IDs, тексты, metadata, размерность и finite values"]
    Validation --> Export["embedding + metadata в JSON/JSONL"]
    Export --> VectorStore["Следующий vector-store pipeline"]
```

## Стек embeddings

- OpenAI Python SDK - вызов `client.embeddings.create` для `text-embedding-3-small`;
- `langchain-gigachat` - опциональный provider для GigaChat embeddings;
- `transformers` + `torch` - локальный расчёт embeddings для локального сценария;
- локальная embedding-модель `intfloat/multilingual-e5-small`, скачанная в `data/models/hf/multilingual-e5-small`;
- mean pooling по encoder hidden states для локальной модели;
- L2-нормализация vectors для локального cosine search;
- `tiktoken` - контроль token limits и token budget для OpenAI batch;
- `tenacity` - retry/backoff при временных ошибках OpenAI API;
- `numpy` - расчёт нормы и опциональная L2-нормализация vectors;
- Pydantic - строгие схемы `embedding + metadata`;
- Prefect - оркестрация;
- MLflow - параметры, метрики и артефакты запуска.

## Запуск embeddings

Способ расчёта embeddings выбирается конфигом и должен соответствовать модели, которую вы используете в сценарии:

- `config/embeddings_openai.yaml` - OpenAI-вариант: `text-embedding-3-small`, размерность `1536`, нужен `OPENAI_API_KEY`;
- `config/embeddings_local.yaml` - локальный вариант: `multilingual-e5-small`, размерность `384`, OpenAI API не вызывается;
- `config/embeddings_gigachat.yaml` - опциональный GigaChat-вариант: явно задана `Embeddings-2`, размерность `1024`, нужен `GIGACHAT_AUTH_KEY`.

В проекте нет provider-а embeddings по умолчанию: команды `rag-prep chunk`, `rag-prep embed`, `rag-prep vector-store` и `rag-agent` без `--config` завершатся ошибкой. Для `rag-support` путь задаётся через `--config` или `SUPPORT_AGENT_CONFIG`.

OpenAI-вариант:

```powershell
rag-prep embed --config config/embeddings_openai.yaml --no-prefect
```

Локальный вариант перед первым запуском требует скачать embedding-модель:

```powershell
python scripts/download_hf_model.py --model-id intfloat/multilingual-e5-small --local-dir data/models/hf/multilingual-e5-small --dry-run
```

После проверки скачать E5:

```powershell
python scripts/download_hf_model.py --model-id intfloat/multilingual-e5-small --local-dir data/models/hf/multilingual-e5-small
```

Если модель скачана вручную, положите файлы Hugging Face repo в эту же папку:

```text
data/models/hf/multilingual-e5-small
```

Внутри должны быть `config.json`, веса модели (`model.safetensors` или `pytorch_model.bin`) и tokenizer-файлы. После этого повторно скачивать модель не нужно: `config/embeddings_local.yaml` читает её локально через `local_files_only: true`.

Затем локальный расчёт:

```powershell
rag-prep embed --config config/embeddings_local.yaml --no-prefect
```

Перед запуском должен существовать соответствующий JSONL: `data/chunks_openai/chunks.jsonl`, `data/chunks_local/chunks.jsonl` или `data/chunks_gigachat/chunks.jsonl`.

Каждый embeddings-конфиг читает provider-specific набор чанков. Это фиксирует token budget и целевую embedding-модель ещё на этапе чанкинга; при расчёте фактическая модель и provider записываются в metadata embedding-записи.

Через Prefect используются те же конфиги без `--no-prefect`:

```powershell
rag-prep embed --config config/embeddings_openai.yaml
rag-prep embed --config config/embeddings_local.yaml
```

## Конфигурация embeddings

Параметры batch-запуска находятся в `config/embeddings_openai.yaml`, `config/embeddings_local.yaml` или `config/embeddings_gigachat.yaml`. Provider contract берётся из их `rag_profile`:

- `paths.input_jsonl` - входной JSONL с чанками;
- `paths.output_dir` - директория экспорта embeddings;
- `embedding.provider`, `embedding.model`, `embedding.dimensions` - единый контракт из `config/profiles/rag/*.yaml`;
- `embedding.batch_size` - количество чанков в одном batch;
- `embedding.max_batch_tokens` - общий token budget batch;
- `embedding.max_input_tokens` - лимит одного текста;
- `embedding.local_device` - `auto`, `xpu`, `cuda` или `cpu`;
- `embedding.local_dtype` - `auto`, `bf16`, `fp16` или `fp32`;
- `embedding.local_files_only` - не скачивать модель во время расчёта embeddings;
- `embedding.pooling` - стратегия получения одного vector из encoder output;
- `embedding.passage_prefix` и `query_prefix` - префиксы E5-семейства для документов и запросов;
- `embedding.max_retries` и `timeout_seconds` - сетевые guardrails для OpenAI-режима;
- `embedding.normalize` - L2-нормализация vectors;
- `embedding.clear_no_proxy_for_openai` - создаёт OpenAI HTTP-клиент при очищенном `NO_PROXY/no_proxy`, но не меняет эти переменные во время самого API-запроса; это оставляет Prefect доступ к localhost и не ломает маршрут до OpenAI API;
- `embedding.gigachat_scope` - OAuth scope GigaChat, по умолчанию `GIGACHAT_API_PERS`;
- `embedding.gigachat_base_url` - актуальный API endpoint `https://api.giga.chat/v1`;
- `embedding.gigachat_verify_ssl_certs` - проверка SSL-сертификатов для GigaChat SDK, в штатном профиле включена;
- `embedding.gigachat_chars_per_token` - оценка token budget для GigaChat batch без отдельного tokenizer API;
- `embedding.fail_on_validation_error` - останавливать пайплайн при ошибках validation.

## Формат записи embedding

Каждая строка в `embeddings.jsonl` готова к загрузке в vector store:

```json
{
  "text": "...",
  "embedding": [0.0123, -0.0456],
  "metadata": {
    "id": "chunk-id",
    "document_id": "prepared-document-id",
    "source": "absolute/path/to/file",
    "section": "Раздел",
    "position": 0,
    "chunk_token_count": 128,
    "embedding_provider": "openai",
    "embedding_model": "text-embedding-3-small",
    "embedding_dimensions": 1536,
    "embedding_vector_hash": "...",
    "embedding_norm": 1.02,
    "embedding_run_id": "...",
    "lineage": {},
    "hierarchy": {}
  }
}
```

Validation проверяет соответствие количества chunks и embeddings, множества chunk ids,
текста и identity metadata, фактическую и объявленную размерность vectors,
`embedding_provider`, `embedding_model`, `NaN/Infinity`, дубликаты chunk ids, наличие
базовой metadata и превышение token limit. `manifest.json` сохраняет config, counts,
diagnostics, SHA-256/размер каждого артефакта и ссылку на проверенный upstream manifest.
Загрузчик следующего этапа повторно вычисляет hash входного JSONL и останавливается при
подмене или смешении файлов разных запусков.

# Пайплайн vector store для RAG

Четвёртый пайплайн создаёт локальное векторное хранилище, загружает уже готовые embeddings и выполняет smoke-проверку similarity search. Embeddings здесь повторно не считаются.

Выбран **Qdrant**, потому что он даёт полноценную коллекцию с vectors + payload metadata, умеет filtering/search и при этом может работать локально без Docker через embedded storage.

Вход:

- `data/embeddings_openai/embeddings.jsonl` - результат OpenAI embeddings pipeline.

Выход:

- `data/vector_store_openai/manifest.json`
- `data/vector_store_openai/validation.json`
- `data/vector_store_openai/search_results.json`
- `data/qdrant_storage_openai/` - локальное embedded-хранилище Qdrant для OpenAI vectors.

Для локальных embeddings используется отдельный набор путей: `data/vector_store_local/` и `data/qdrant_storage_local/`. Для опциональных GigaChat embeddings используется `data/vector_store_gigachat/` и `data/qdrant_storage_gigachat/`.

Embedded local mode удобен для локальной разработки, но это режим одного процесса. Пайплайн берёт OS-lock на `.rag_prep.lock` внутри выбранного `vector_store.local_storage_path` и остановит второй локальный запуск с понятной ошибкой. Сам файл lock может остаться после аварийного завершения, но блокировка держится операционной системой и освобождается при завершении процесса. Для конкурентных запусков лучше поднять Qdrant server и переключить `vector_store.mode: http`.

## Файлы раздела

| Файл                                             | Назначение                                                                             |
| ------------------------------------------------ | -------------------------------------------------------------------------------------- |
| `config/vector_store_openai.yaml`                | Embedded Qdrant collection и отчёты для OpenAI vectors размерности 1536.               |
| `config/vector_store_local.yaml`                 | Отдельная embedded collection для локальных E5 vectors размерности 384.                |
| `config/vector_store_gigachat.yaml`              | Отдельная collection для GigaChat embedding contract.                                  |
| `config/vector_store_docker_openai.yaml`         | HTTP-подключение indexer-а к Qdrant server и OpenAI embedding input внутри Compose.    |
| `config/vector_store_docker_local.yaml`          | HTTP-подключение indexer-а к Qdrant server для локальных E5 vectors.                   |
| `src/rag_prep/vector_store_cli.py`               | CLI `rag-index`, который индексирует готовые embeddings без остальных offline-этапов.  |
| `src/rag_prep/vector_store_stages/__init__.py`   | Экспортирует стадии Qdrant pipeline.                                                   |
| `src/rag_prep/vector_store_stages/client.py`     | Создаёт embedded/HTTP Qdrant client и защищает local storage межпроцессным lock.       |
| `src/rag_prep/vector_store_stages/loading.py`    | Загружает `EmbeddedChunk` из JSONL.                                                    |
| `src/rag_prep/vector_store_stages/indexing.py`   | Проверяет vectors, создаёт/сверяет collection и выполняет детерминированный upsert.    |
| `src/rag_prep/vector_store_stages/validation.py` | Сверяет count delta, наличие vectors, payload и размерность collection/points.         |
| `src/rag_prep/vector_store_stages/search.py`     | Выполняет smoke similarity search и формирует hits с payload metadata.                 |
| `src/rag_prep/vector_store_stages/metrics.py`    | Агрегирует indexing/validation/search metrics, включая self-match diagnostics.         |
| `src/rag_prep/vector_store_stages/exporting.py`  | Сохраняет manifest, validation и search results.                                       |
| `src/rag_prep/config.py`                         | Содержит `VectorStoreConfig`, mode, distance, collection contract и validation policy. |
| `src/rag_prep/models.py`                         | Содержит модели indexing result, search query/hit/result и validation result.          |
| `src/rag_prep/pipeline.py`                       | Реализует прямой vector-store pipeline с одним клиентом на полный run.                 |
| `src/rag_prep/flow.py`                           | Реализует Prefect orchestration Qdrant stages.                                         |
| `tests/test_qdrant_pipeline.py`                  | Проверяет index/read/search, locks, count direction, sampling и vector validation.     |

## Стек vector store

- `qdrant-client` - создание коллекции, upsert vectors, similarity search;
- Qdrant local mode - локальное хранилище без отдельного сервера;
- Pydantic - схемы результатов indexing/validation/search;
- Prefect - оркестрация;
- MLflow - параметры, метрики и артефакты проверки.

## Запуск vector store

Перед запуском должен существовать JSONL выбранного provider-а, например `data/embeddings_openai/embeddings.jsonl`.

Для OpenAI embeddings используется отдельный provider-конфиг:

```powershell
rag-prep vector-store --config config/vector_store_openai.yaml --no-prefect
```

Для локальных embeddings используется отдельный конфиг:

```powershell
rag-prep vector-store --config config/vector_store_local.yaml --no-prefect
```

Для опциональных GigaChat embeddings используется отдельный конфиг:

```powershell
rag-prep vector-store --config config/vector_store_gigachat.yaml --no-prefect
```

Через Prefect используются те же конфиги без `--no-prefect`:

```powershell
rag-prep vector-store --config config/vector_store_openai.yaml
rag-prep vector-store --config config/vector_store_local.yaml
rag-prep vector-store --config config/vector_store_gigachat.yaml
```

## Конфигурация vector store

Параметры индексации находятся в `config/vector_store_openai.yaml`, `config/vector_store_local.yaml` и `config/vector_store_gigachat.yaml`. Контракт коллекции подставляется из `rag_profile`:

- `paths.input_jsonl` - готовые embeddings;
- `paths.output_dir` - директория отчётов;
- `vector_store.provider` - сейчас `qdrant`, задаётся RAG-профилем;
- `vector_store.mode` - `local` для embedded Qdrant или `http` для внешнего Qdrant server;
- `vector_store.collection_name`, `vector_store.vector_size`, `vector_store.distance`, `vector_store.local_storage_path` - единый vector contract из `config/profiles/rag/*.yaml`;
- `vector_store.recreate_collection` - пересоздавать коллекцию для воспроизводимого запуска; в кодовом дефолте это `false`, а в provider-конфигах учебного локального запуска явно стоит `true`;
- `vector_store.batch_size` - размер upsert batch;
- `vector_store.search_limit` - количество результатов на тестовый запрос;
- `vector_store.test_queries_count` - сколько готовых embeddings использовать как тестовые запросы;
- `vector_store.validation_sample_size` - сколько точек проверить через scroll;
- `vector_store.fail_on_validation_error` - останавливать пайплайн при некорректном индексе.

## Что загружается в Qdrant

Vector сохраняется как Qdrant vector, а payload содержит:

```json
{
  "text": "...",
  "chunk_id": "stable-chunk-id",
  "document_id": "prepared-document-id",
  "source": "absolute/path/to/file",
  "section": "Раздел",
  "position": 0,
  "file_name": "sample.txt",
  "file_type": "txt",
  "embedding_model": "text-embedding-3-small",
  "embedding_provider": "openai",
  "embedding_dimensions": 1536,
  "metadata": {}
}
```

Qdrant point id строится детерминированно как UUID5 от `collection_name + chunk_id`, потому что исходный `metadata.id` не обязан быть UUID. Оригинальный chunk id сохраняется в `payload.chunk_id` и `payload.metadata.id`. Перед upsert pipeline проверяет дубликаты chunk ids и сгенерированных point ids, чтобы случайный повтор не перезаписал точку молча.

## Проверки

Пайплайн проверяет:

- количество points в коллекции совпадает с количеством embeddings;
- направление расхождения counts сохраняется в `count_delta`, `extra_points_count` и `missing_points_count`;
- размерность коллекции и vectors соответствует `vector_size`;
- точки без возвращённого vector считаются отдельно в `missing_vector_count`, а не смешиваются с неправильной размерностью;
- несовпадение размерности коллекции и отдельных point vectors логируется раздельно через `collection_vector_size_mismatch_count` и `point_vector_size_mismatch_count`;
- distance metric соответствует конфигу;
- payload содержит `text`;
- payload содержит полную `metadata`;
- обязательные поля metadata присутствуют;
- ожидаемые point IDs извлекаются с vectors и сверяются с исходным embedding по каждой
  координате; совпадение только ID, payload и размерности не считается достаточным;
- similarity search возвращает результаты;
- для smoke-запросов ближайший результат обычно совпадает с исходным chunk.

`search_results.json` сохраняет тестовые запросы и найденные hits. Это не production retrieval, а базовая проверка корректности записи/чтения индекса перед следующим этапом RAG.

# Интеграция GigaChat

Проект поддерживает GigaChat как отдельный provider для chat-модели агента. Это не меняет уже построенный RAG-индекс: LLM, которая отвечает пользователю, и embedding-модель, которая строит vector store, являются разными компонентами.

Практический сценарий:

1. посчитать embeddings через `config/embeddings_openai.yaml` или `config/embeddings_local.yaml`;
2. загрузить их в Qdrant через `config/vector_store_openai.yaml` или `config/vector_store_local.yaml`;
3. использовать `config/agent_gigachat.yaml` как генеративную модель агента с tools и памятью.

Для работы нужен Authorization key в `.env`:

```dotenv
GIGACHAT_AUTH_KEY=...
GIGACHAT_CA_BUNDLE_FILE=data/certs/russian_trusted_root_ca_pem.crt
```

Ключ передаётся в GigaChat SDK как `credentials`, а SDK сам получает и обновляет access token через OAuth. В коде не нужно вручную вызывать `/api/v2/oauth`. API использует цепочку НУЦ Минцифры, которой нет в стандартном Python CA bundle. Публичный корневой сертификат из инструкции [GigaChat «Использование сертификатов Минцифры»](https://developers.sber.ru/docs/ru/gigachat/certificates) уже включён в репозиторий как `data/certs/russian_trusted_root_ca_pem.crt`; после clone скачивать его отдельно не требуется.

```powershell
$expectedFingerprint = "D26D2D0231B7C39F92CC738512BA54103519E4405D68B5BD703E9788CA8ECF31"
$actualFingerprint = (
  openssl x509 `
    -in data/certs/russian_trusted_root_ca_pem.crt `
    -noout `
    -fingerprint `
    -sha256
).Split("=")[1].Replace(":", "")

if ($actualFingerprint -ne $expectedFingerprint) {
  throw "SHA-256 fingerprint корневого сертификата GigaChat не совпадает"
}
```

Путь из `GIGACHAT_CA_BUNDLE_FILE` разрешается относительно корня проекта и передаётся
chat/embedding SDK как `ca_bundle_file`. Проверка TLS включена во всех GigaChat-профилях;
отключать её вместо установки CA bundle не следует. В Compose каталог `./data/certs`
подключается к API и LLM workers read-only как `/app/data/certs`. Git отслеживает только
этот публичный trust anchor; остальные файлы в `data/certs` остаются исключёнными.

## GigaChat для агента

Конфиг:

```text
config/agent_gigachat.yaml
```

Запуск одноразового запроса:

```powershell
rag-agent --config config/agent_gigachat.yaml --message "Сколько будет 128 * 47? Используй калькулятор."
```

Запуск сценариев MVP-агента:

```powershell
rag-agent --config config/agent_gigachat.yaml --run-scenarios --scenario-report data/agent/scenario_report_gigachat.json
```

В `config/agent_gigachat.yaml` основные параметры:

- `agent.provider: gigachat`;
- `agent.model: GigaChat-3-Ultra` - первая модель каскада;
- `agent.gigachat_model_priority` - порядок резервных моделей;
- `agent.gigachat_base_url: https://api.giga.chat/v1` - актуальный единый REST endpoint;
- `agent.gigachat_auth_key_env` - имя переменной с Authorization key;
- `agent.gigachat_scope` - scope для OAuth, по умолчанию `GIGACHAT_API_PERS`;
- `agent.gigachat_verify_ssl_certs: true` - обязательная проверка TLS-сертификатов SDK;
- `agent.max_new_tokens` - передаётся в GigaChat как `max_tokens`.

GigaChat вызывается по каскаду от наиболее сильной модели к более лёгкой:

1. [`GigaChat-3-Ultra`](https://developers.sber.ru/docs/ru/gigachat/models/gigachat-3-ultra);
2. [`GigaChat-2-Max`](https://developers.sber.ru/docs/ru/gigachat/models/gigachat-2-max);
3. [`GigaChat-2-Pro`](https://developers.sber.ru/docs/ru/gigachat/models/gigachat-2-pro);
4. [`GigaChat-2-Lite`](https://developers.sber.ru/docs/ru/gigachat/models/gigachat-2-lite).

В интерфейсе документации релиз Ultra может называться «Ultra 3.5», но API ID
остаётся `GigaChat-3-Ultra`. Для него используется
`POST https://api.giga.chat/v1/chat/completions`. Ultra доступна физическим лицам
в [freemium-режиме](https://developers.sber.ru/docs/ru/gigachat/tariffs/individual-tariffs);
если она недоступна конкретному ключу, исчерпала лимит или API временно вернул
ошибку доступности, приложение пробует следующую ступень.

Переход выполняется при `403`, `404`, `429`, временных `5xx` и model-related
`422`. Ошибки авторизации `401` и некорректные пользовательские запросы не
маскируются fallback-ом. После успешного перехода выбранная модель
переиспользуется до перезапуска процесса; `/ready` показывает фактические
`llm.provider` и `llm.model`, а также исходные `configured_provider` и
`configured_model`.

Каскад относится только к provider `gigachat` и не изменяет отдельную
конфигурацию или стратегию обновления моделей OpenAI. Ошибка OpenAI не запускает
GigaChat-каскад и не меняет provider.

LangGraph остаётся тем же: `agent -> tools -> agent`. `langchain-gigachat` поддерживает `bind_tools`, поэтому backend выполняет tools так же, как в OpenAI-варианте: модель выбирает tool call, `ToolNode` исполняет Python-функцию, затем результат возвращается модели.

## GigaChat и готовый vector store

GigaChat chat-модель не требует, чтобы vectors были посчитаны GigaChat embeddings-моделью. Для неё подходят уже подготовленные индексы:

- OpenAI embeddings: `1536` координат, `config/vector_store_openai.yaml`;
- локальные embeddings: `384` координаты, `config/vector_store_local.yaml`.

Размерность vector store важна только для этапа индексации и поиска. Chat-модель получает уже найденный текстовый контекст, поэтому она не зависит от того, были vectors размерности `1536`, `384` или другой.

## Опциональные GigaChat embeddings

Конфиг:

```text
config/embeddings_gigachat.yaml
```

Запуск:

```powershell
rag-prep embed --config config/embeddings_gigachat.yaml --no-prefect
```

Результат пишется отдельно:

```text
data/embeddings_gigachat/
```

Поддерживаемые размерности GigaChat embeddings нужно согласовывать с `embedding.dimensions` и `vector_store.vector_size`:

- `Embeddings` - `1024`;
- `Embeddings-2` - `1024`;
- `EmbeddingsGigaR` - `2560`;
- `Embeddings-3B-2025-09` - `2048`.

Если в `config/embeddings_gigachat.yaml` указана известная модель и неверная размерность, конфиг не загрузится. Это защищает от ситуации, когда embeddings уже посчитаны в одной размерности, а Qdrant-коллекция создана под другую.

После расчёта GigaChat embeddings используется отдельный Qdrant-конфиг:

```powershell
rag-prep vector-store --config config/vector_store_gigachat.yaml --no-prefect
```

Для `Embeddings-2` профиль `config/profiles/rag/gigachat.yaml` связывает `embedding.dimensions: 1024` и `vector_store.vector_size: 1024`. При смене GigaChat embedding-модели обе части контракта меняются в этом одном файле.

## Файлы раздела

| Файл                                                          | Назначение                                                                                                  |
| ------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `config/profiles/agent/gigachat.yaml`                         | Актуальный API endpoint и каскад chat-моделей `Ultra -> Max -> Pro -> Lite`.                                 |
| `config/profiles/rag/gigachat.yaml`                           | Endpoint и проверяемый GigaChat embedding/vector contract.                                                  |
| `config/agent_gigachat.yaml`                                  | Single-agent preset GigaChat с tools, memory и weather settings.                                            |
| `config/embeddings_gigachat.yaml`                             | Batch-запуск GigaChat embeddings.                                                                           |
| `config/vector_store_gigachat.yaml`                           | Embedded Qdrant-индекс под GigaChat vectors.                                                                |
| `config/support_agent_gigachat_openai_embeddings.yaml`        | Host support-agent: GigaChat LLM поверх OpenAI vector store.                                                |
| `config/support_agent_gigachat_local_embeddings.yaml`         | Host support-agent: GigaChat LLM поверх локального E5 vector store.                                         |
| `config/support_agent_docker_gigachat_openai_embeddings.yaml` | Та же комбинация в Docker/Qdrant server.                                                                    |
| `config/support_agent_docker_gigachat_local_embeddings.yaml`  | Docker-комбинация GigaChat + локальные E5 vectors.                                                          |
| `src/agent_app/llm.py`                                        | Создаёт GigaChat clients, переключает ступени каскада и сохраняет фактически выбранную модель.               |
| `src/rag_prep/embedding_stages/embedding.py`                  | Реализует `GigaChatEmbeddingStage` и передаёт настроенный endpoint в embedding API.                          |
| `src/rag_prep/gigachat_tls.py`                                | Разрешает `GIGACHAT_CA_BUNDLE_FILE` независимо от рабочего каталога процесса.                               |
| `src/rag_prep/config.py`                                      | Проверяет допустимые GigaChat embedding dimensions и параметры endpoint/TLS.                                |
| `.env.example`                                                | Показывает имена Authorization key и CA bundle, не содержит рабочего секрета.                               |

# Модуль агента с tools и памятью

Это модуль LangGraph-агента с tools и полноценной памятью.

## Файлы раздела

| Файл                                                                                | Назначение                                                                                  |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `config/agent_openai.yaml`, `config/agent_gigachat.yaml`, `config/agent_local.yaml` | Явные single-agent presets для трёх LLM providers.                                          |
| `src/agent_app/__init__.py`                                                         | Публичная граница пакета агентного приложения.                                              |
| `src/agent_app/config.py`                                                           | Pydantic-конфигурация LLM, memory, tools, RAG, service, security и orchestration.           |
| `src/agent_app/database.py`                                                         | Единый transaction API: SQLite для host-запуска и PostgreSQL pool для Docker/production.    |
| `src/agent_app/database_cli.py`                                                     | Проверяет PostgreSQL и переносит локальные прикладные таблицы и LangGraph checkpoints.      |
| `tests/test_database.py`                                                           | Проверяет выбор backend, SQL-адаптер, общий runtime, MLflow override и конкурентный save.   |
| `src/agent_app/models.py`                                                           | Общие модели memory, agent state/response, trace и tool result.                             |
| `src/agent_app/llm.py`                                                              | Фабрика OpenAI/GigaChat/local Qwen и parser локальных tool calls.                           |
| `src/agent_app/prompts.py`                                                          | System prompt и правила использования памяти/tools/RAG.                                     |
| `src/agent_app/graph.py`                                                            | LangGraph `agent -> tools -> agent`, trace, retry и loop guard.                             |
| `src/agent_app/cli.py`                                                              | CLI `rag-agent`, интерактивный режим, память, scenarios, protocols и orchestration actions. |
| `src/agent_app/cli_formatting.py`                                                   | Форматирует CLI-ответы и диагностические JSON-структуры.                                    |
| `src/agent_app/memory/__init__.py`                                                  | Экспортирует memory API.                                                                    |
| `src/agent_app/memory/short_term.py`                                                | Хранит bounded buffer полных диалоговых ходов текущего процесса.                            |
| `src/agent_app/memory/summary.py`                                                   | Сжимает старую историю и безопасно переживает ошибку summary LLM.                           |
| `src/agent_app/memory/store.py`                                                     | User/session-scoped long-term CRUD, search, TTL и access statistics в выбранной СУБД.       |
| `src/agent_app/memory/policy.py`                                                    | Определяет допустимые типы/важность/TTL и запрещает хранение секретов.                      |
| `src/agent_app/tools/__init__.py`                                                   | Экспортирует registry и базовые tools.                                                      |
| `src/agent_app/tools/registry.py`                                                   | Собирает только разрешённые конфигом tools и проверяет allowlist/disabled list.             |
| `src/agent_app/tools/calculator.py`                                                 | Безопасно вычисляет арифметические выражения без `eval`.                                    |
| `src/agent_app/tools/datetime_tool.py`                                              | Возвращает текущую дату/время.                                                              |
| `src/agent_app/tools/weather.py`                                                    | Вызывает OpenWeatherMap через `httpx2` и редактирует ключ в ошибках.                        |
| `src/agent_app/tools/travel.py`                                                     | Считает бюджет поездки и формирует список вещей.                                            |
| `src/agent_app/tools/project.py`                                                    | Реализует проект, задачи, статусы и сводку проектного состояния.                            |
| `src/agent_app/tools/memory_tools.py`                                               | Экспортирует user-scoped CRUD/search operations долговременной памяти.                      |
| `src/agent_app/tools/filesystem.py`                                                 | Ограничивает файловые операции разрешённым workspace и расширениями.                        |
| `src/agent_app/tools/code_runner.py`                                                | Клиент изолированного HTTP code-runner с timeout/output limits.                             |
| `src/agent_app/tools/support.py`                                                    | Инженерные RAG, log analysis, incident и checklist tools.                                   |
| `src/agent_app/tools/mcp_external.py`                                               | Подключает внешние MCP servers с allowlist, timeout и transport lifecycle.                  |
| `tests/test_tools.py`                                                               | Проверяет базовые tools и их registry.                                                      |
| `tests/test_memory_isolation.py`                                                    | Проверяет запрет межпользовательского доступа и session/global scopes.                      |
| `tests/test_summary_memory.py`                                                      | Проверяет целые диалоговые ходы и fallback при ошибке суммаризации.                         |
| `tests/test_agent_loop_guard.py`, `tests/test_agent_tool_retry.py`                  | Проверяют защиту от циклов и разрешённый retry временно упавшего tool.                      |
| `tests/test_filesystem_tools.py`, `tests/test_external_mcp.py`                      | Проверяют sandbox файлов и lifecycle внешних MCP tools.                                     |

## Что реализовано

- LangGraph workflow `agent -> tools -> agent` для OpenAI, GigaChat и локального Qwen backend;
- OpenAI chat-модель `gpt-5.4-nano` через явно выбранный `config/agent_openai.yaml`;
- GigaChat chat-модель через `config/agent_gigachat.yaml`;
- локальный backend `transformers` через `config/agent_local.yaml` для Qwen без OpenAI API;
- Qwen-style tool calling через chat template, XML-теги `<tool_call>` и parser в `AIMessage.tool_calls`;
- tools:
  - `calculator` для точных вычислений;
  - `current_datetime` для текущей даты и времени;
  - `get_weather` для OpenWeatherMap через `httpx2`;
  - `calculate_travel_budget` для расчёта бюджета поездки;
  - `advise_packing` для подбора вещей в поездку;
  - `create_project`, `create_task`, `update_task_status`, `list_project_tasks`, `summarize_project_state` для проектных сценариев;
  - `save_memory`;
  - `search_memory`;
  - `get_memory`;
  - `update_memory`;
  - `delete_memory`;
  - `list_memories`;
  - `clear_session_memory`;
- short-term buffer memory для текущей сессии;
- summary memory для сжатия длинного диалога;
- long-term memory в PostgreSQL для Docker/production или SQLite для локального запуска;
- сценарии MVP-агента в `config/agent_scenarios.yaml`;
- JSON-отчёт прохождения сценариев;
- CLI-команда `rag-agent`.

## Конфигурация агента

Параметры OpenAI-агента находятся в `config/agent_openai.yaml`; GigaChat и локальная модель используют отдельные provider-конфиги:

- `agent.provider` - `openai`, `gigachat` или `local`;
- `agent.model` - модель агента или путь к локальной модели;
- `agent.adapter_path` - необязательный путь к LoRA adapter для локального backend;
- `agent.temperature` - температура генерации;
- `agent.max_new_tokens` - лимит ответа локальной модели;
- `agent.gigachat_model_priority` - каскад `Ultra -> Max -> Pro -> Lite`;
- `agent.gigachat_base_url`, `gigachat_auth_key_env`, `gigachat_scope`, `gigachat_verify_ssl_certs` - endpoint, credentials и TLS-параметры GigaChat provider;
- `agent.max_history_messages` - максимальный размер short-term buffer; при переполнении история делится только на границе полного хода `user -> assistant`;
- `agent.max_summary_chars` - ограничение summary memory;
- `agent.tool_error_retries` - количество повторов identical tool call после ошибочного результата, по умолчанию `1`;
- `persistence.backend` - `postgresql` для общего production-state или `sqlite` для локального режима;
- `persistence.database_url_env` - имя переменной с PostgreSQL DSN, по умолчанию `AGENT_DATABASE_URL`;
- `persistence.pool_min_size`, `pool_max_size`, `connect_timeout_seconds` - границы и таймаут общего `psycopg` pool;
- `memory.sqlite_path` - путь локального SQLite-файла; при PostgreSQL backend таблица `memories` создаётся в общей БД;
- `memory.default_user_id` и `default_session_id`; global-записи с `session_id=null` и записи конкретных сессий хранятся в независимых scope;
- `weather.api_key_env` - имя переменной окружения с OpenWeatherMap API-ключом;
- `weather.default_city`;
- `weather.default_units`.

В `.env` должны быть:

```dotenv
OPENAI_API_KEY=...
OPENWEATHER_API_KEY=...
GIGACHAT_AUTH_KEY=...
HF_TOKEN=hf_...
```

Пример без секретов лежит в `.env.example`.

Tool `save_memory` создаёт global-запись пользователя с `session_id=null`, поэтому сохранённый факт, предпочтение или задача доступны через `search_memory` в следующих сессиях того же пользователя. Session-scoped записи используются для summary и внутреннего контекста конкретного диалога. Операция `clear_session_memory` удаляет только второй тип и намеренно сохраняет долговременные global-записи.

## Запуск агента

Одноразовый запрос:

```powershell
rag-agent --config config/agent_openai.yaml --message "Сколько будет 128 * 47?"
```

Локальный вызов Qwen без OpenAI API:

```powershell
rag-agent --config config/agent_local.yaml --message "Кратко объясни, зачем нужен LoRA adapter."
```

Локальный вызов Qwen с tool:

```powershell
rag-agent --config config/agent_local.yaml --message "Сколько будет 128 * 47? Используй калькулятор."
```

Вызов GigaChat с tool:

```powershell
rag-agent --config config/agent_gigachat.yaml --message "Сколько будет 128 * 47? Используй калькулятор."
```

В `config/agent_local.yaml` можно указать уже обученный adapter:

```yaml
agent:
  adapter_path: data/models/lora/<run_id>
```

Локальный backend использует `transformers.apply_chat_template(..., tools=...)`, парсит `<tool_call>{...}</tool_call>`, передаёт вызов в LangGraph `ToolNode`, а затем возвращает результат модели через `<tool_response>`. Для Qwen2.5-1.5B-Instruct это рабочий учебный режим, но он менее надёжен, чем OpenAI function calling или более крупные Qwen-модели: маленькая модель может ошибаться в выборе tool, аргументах или финальной формулировке.

Интерактивный режим:

```powershell
rag-agent --config config/agent_openai.yaml
```

Выбрать область пользователя и сессии:

```powershell
rag-agent --config config/agent_openai.yaml --user-id default --session-id lesson-1 --message "Запомни, что мой проект называется RAG Engineer Assistant"
```

Посмотреть память:

```powershell
rag-agent --config config/agent_openai.yaml --user-id default --list-memory
```

Очистить память текущей сессии:

```powershell
rag-agent --config config/agent_openai.yaml --user-id default --session-id default --clear-session-memory
```

# MVP-агент: сценарии и проверка поведения

MVP-слой показывает не просто одиночный ответ LLM, а воспроизводимое поведение агента:

1. сценарий задаёт цель, пользовательский запрос и ожидаемый результат;
2. `test_case_id` связывает сценарий и каждый шаг с конкретным тест-кейсом;
3. шаги сценария фиксируют цепочку действий;
4. поля `llm_role`, `tools_role` и `memory_role` объясняют роли компонентов;
5. `action_chain`, `decision_points` и `transition_rules` описывают сценарную логику;
6. agent trace показывает стартовое состояние, tool calls, tool results, изменения памяти и финальное состояние;
7. evaluator проверяет критерии прохождения;
8. результат сохраняется в JSON-отчёт.

## Файлы раздела

| Файл                                   | Назначение                                                                                   |
| -------------------------------------- | -------------------------------------------------------------------------------------------- |
| `config/agent_scenarios.yaml`          | Цели, типы, шаги, test-case IDs, ожидаемые tools/memory и критерии MVP-сценариев.            |
| `src/agent_app/scenarios/__init__.py`  | Экспортирует scenario loading/runner API.                                                    |
| `src/agent_app/scenarios/models.py`    | Pydantic-контракты suite, scenario, step, criteria, checks и итогового отчёта.               |
| `src/agent_app/scenarios/loading.py`   | Загружает и валидирует YAML suite.                                                           |
| `src/agent_app/scenarios/evaluator.py` | Детерминированно проверяет текст, tools, trace, memory и loop-guard критерии.                |
| `src/agent_app/scenarios/runner.py`    | Повторно использует LLM/RAG между сценариями, изолирует user/session и формирует результаты. |
| `src/agent_app/graph.py`               | Производит исполняемый trace состояний, tool calls/results и изменения памяти.               |
| `src/agent_app/cli.py`                 | Реализует `--run-scenario`, `--run-scenarios`, JSON-отчёт и корректный exit code.            |
| `tests/test_agent_cli.py`              | Проверяет CLI-маршрутизацию и коды завершения.                                               |
| `tests/test_empty_scenarios.py`        | Не позволяет пустому suite считаться успешно пройденным.                                     |
| `tests/test_scenario_model_reuse.py`   | Проверяет повторное использование одной локальной модели без XPU OOM.                        |
| `tests/test_agent_loop_guard.py`       | Проверяет отдельный ошибочный сценарий зацикливания.                                         |

Типы сценариев:

- `main` - основной рабочий сценарий;
- `alternative` - сценарий с неполными данными и допущениями;
- `error` - ошибочный сценарий, например попытка сохранить секрет;
- `recovery` - восстановление контекста из долговременной памяти;
- `tool_failure` - корректная обработка ошибки внешнего tool;
- `loop_guard` - проверка защиты от повторяющихся tool-вызовов.

Запустить все сценарии:

```powershell
rag-agent --config config/agent_openai.yaml --run-scenarios
```

Запустить один сценарий:

```powershell
rag-agent --config config/agent_openai.yaml --run-scenario project_manager
```

Сохранить отчёт в явный путь:

```powershell
rag-agent --config config/agent_openai.yaml --run-scenarios --scenario-report data/agent/scenario_report.json
```

Получить полный JSON в консоли:

```powershell
rag-agent --config config/agent_openai.yaml --run-scenario travel_planning --json
```

Проверить сценарий защиты от циклов:

```powershell
rag-agent --config config/agent_openai.yaml --run-scenario tool_loop_guard --scenario-report data/agent/scenario_report_loop_guard.json
```

В отчёте для каждого шага сохраняются:

- `test_case_id`;
- финальный ответ агента;
- вызванные tools;
- результаты tools;
- стартовое, промежуточные и финальное состояния;
- флаг `loop_guard_triggered`, если агент остановил повторяющийся tool loop;
- правила переходов и точки принятия решений;
- созданные, обновлённые и удалённые записи памяти;
- список checks с `passed=true/false`.

Сценарий считается пройденным, если прошли все step-level checks и scenario-level checks: ожидаемые tools были вызваны, запрещённые tools не использовались, нужные записи памяти появились, секреты не сохранились, а агент завершил ответ без зацикливания.

Команда возвращает exit code `0`, только если весь выбранный набор сценариев прошёл. При `failed` возвращается `1`, поэтому результат можно напрямую использовать в CI.

Связь сценариев с тест-кейсами:

- `TC-MVP-001` - основной сценарий планирования поездки;
- `TC-MVP-002` - альтернативный сценарий с неполными данными;
- `TC-MVP-003` - ошибочный сценарий с попыткой сохранить секрет;
- `TC-MVP-004` - основной сценарий project manager;
- `TC-MVP-005` - восстановление контекста из long-term memory;
- `TC-MVP-006` - fallback при ошибке внешнего weather tool;
- `TC-MVP-007` - защита от повторяющегося tool loop.

Отладка сценариев:

- если сценарий `failed`, сначала открыть `data/agent/scenario_report.json`;
- проверить failed checks внутри `step_results[].checks`;
- сверить `response.tool_calls` с `expected_tools` и `forbidden_tools`;
- посмотреть `response.trace.tool_results`, чтобы увидеть ошибку tool;
- посмотреть `response.trace.memory_created_ids`, `memory_updated_ids` и `memory_deleted_ids`;
- скорректировать либо критерии в `config/agent_scenarios.yaml`, либо поведение tools/graph в `src/agent_app/`.

Типовые сбои, которые уже покрыты кодом:

- попытка сохранить API-ключ останавливается secret guardrail до LLM/tools;
- ошибка weather API попадает в tool result и допускается только в сценарии `tool_failure`;
- `agent.recursion_limit` ограничивает переходы `agent -> tools -> agent`;
- после ошибочного tool result допускается не более `agent.tool_error_retries` повторов с теми же аргументами;
- после успешного результата или исчерпания retry loop guard останавливает identical tool call и закрывает отменённый вызов результатом `status=cancelled`;
- ошибка LLM-вызова summary memory не отменяет уже готовый ответ; short-term history обрезается до последних полных ходов;
- один LLM backend переиспользуется во всём наборе сценариев, поэтому локальная модель не загружается в XPU повторно для каждого кейса;
- `ScenarioRunner` ловит исключение шага и записывает failed check вместо аварийного обрыва всего запуска.

Deterministic проверка loop guard без реальных API-вызовов:

```powershell
python -m pytest -q
```

## Проверочные запросы

```text
Сколько будет 128 * 47?
```

```text
Какая сегодня дата?
```

```text
Какая погода в Екатеринбурге?
```

```text
Запомни, что мой проект называется RAG Engineer Assistant.
```

```text
Как называется мой проект?
```

```text
Что ты обо мне помнишь?
```

```text
Обнови название моего проекта на Engineer Support Agent.
```

```text
Забудь название моего проекта.
```

# LoRA/QLoRA/PEFT fine-tuning локальной LLM

Этот модуль готовит воспроизводимый fine-tuning локальной LLM через PEFT.

Основная модель для основного запуска:

- Hugging Face ID: `Qwen/Qwen2.5-1.5B-Instruct`;
- локальный путь после скачивания: `data/models/hf/Qwen2.5-1.5B-Instruct`;
- fallback для быстрых проверок: `Qwen/Qwen2.5-0.5B-Instruct`.

Для Intel(R) Arc(TM) 140T GPU 16GB базовый режим - `LoRA` через `torch.xpu`. QLoRA оставлен как опциональный режим, но не включён по умолчанию: 4-bit режимы через `bitsandbytes` исторически сильнее завязаны на CUDA, поэтому для Intel Arc надёжнее начинать с обычного LoRA, маленького batch size и gradient accumulation.

```mermaid
flowchart LR
    TrainData["Train JSONL"] --> Validation["Валидация и проверка пересечений"]
    EvalData["Eval JSONL"] --> Validation
    Validation --> Tokenization["Chat template, tokenization и prompt masking"]
    Base["Локальная Qwen base model"] --> Baseline["Baseline evaluation"]
    Base --> PEFT["LoRA или QLoRA adapter"]
    Tokenization --> Training["Transformers Trainer на XPU/CUDA/CPU"]
    PEFT --> Training
    Training --> Adapter["Сохранённый PEFT adapter"]
    Adapter --> Tuned["Tuned evaluation"]
    Baseline --> Comparison["Сравнение до и после"]
    Tuned --> Comparison
    Comparison --> Reports["JSON-отчёты, manifest и MLflow"]
```

## Выбор метода

Критерии выбора:

- размер модели: чем больше base model, тем сильнее давление на память GPU/CPU;
- доступная память: на Intel Arc 140T 16GB безопаснее начинать с 0.5B-1.5B модели;
- требования к качеству: большая модель обычно даёт лучший baseline, но медленнее обучается;
- скорость итераций: для учебных запусков важнее быстрый цикл `данные -> обучение -> отчёт`, чем максимальный размер модели.

LoRA:

- базовая модель загружается в обычной точности `bf16`/`fp16`/`fp32`;
- обучаются только adapter-веса;
- режим проще и надёжнее для Intel Arc/XPU;
- выбран по умолчанию.

QLoRA:

- базовая модель загружается в 4-bit quantized режиме;
- экономит память, но добавляет зависимость от 4-bit backend;
- полезен для более крупных моделей при ограниченной памяти;
- в этом проекте включается только явно через `peft.method: qlora` и заранее проверяет поддержку.

## Что реализовано

- отдельный пакет `src/llm_tuning/`;
- конфиг `config/fine_tuning.yaml`;
- русскоязычные train/eval JSONL-датасеты в `data/fine_tuning/`;
- проверка датасета и пересечения train/eval id;
- auto-device выбор `xpu` / `cuda` / `cpu`;
- загрузка tokenizer и causal LM через `transformers`;
- PEFT LoRA adapter через `peft`;
- QLoRA-ветка с явной проверкой доступности;
- supervised chat tokenization с masking prompt-токенов через `-100`;
- запуск fine-tuning через `Trainer`;
- baseline evaluation до обучения;
- evaluation после обучения;
- сравнение baseline/tuned отчётов;
- сохранение adapter-а, manifest и JSON-отчётов;
- MLflow-логирование параметров, метрик и артефактов;
- CLI-команда `llm-tune`.

## Файлы раздела

| Файл                                         | Назначение                                                                                              |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `config/fine_tuning.yaml`                    | Основной Qwen/LoRA preset: модель, PEFT, training arguments, datasets, checkpoints, reports и MLflow.   |
| `config/fine_tuning_smoke.yaml`              | Малый воспроизводимый preset для быстрой проверки pipeline.                                             |
| `data/fine_tuning/train.jsonl`               | Русскоязычные supervised chat-примеры обучения.                                                         |
| `data/fine_tuning/eval.jsonl`                | Непересекающиеся примеры baseline/tuned оценки.                                                         |
| `src/llm_tuning/__init__.py`                 | Публичная граница fine-tuning пакета.                                                                   |
| `src/llm_tuning/models.py`                   | Pydantic-модели датасета, environment report, generation, metrics, comparison и run artifacts.          |
| `src/llm_tuning/config.py`                   | Загружает YAML/.env, валидирует LoRA/QLoRA и разрешает local/fallback model paths относительно проекта. |
| `src/llm_tuning/dataset.py`                  | Читает JSONL, проверяет schema/IDs и отсутствие пересечения train/eval.                                 |
| `src/llm_tuning/device.py`                   | Выбирает XPU/CUDA/CPU, dtype и собирает диагностический environment report.                             |
| `src/llm_tuning/modeling.py`                 | Загружает tokenizer/base model, fallback model и подключает PEFT adapter/quantization.                  |
| `src/llm_tuning/tokenization.py`             | Применяет chat template, truncation и masking prompt tokens через `-100`.                               |
| `src/llm_tuning/training.py`                 | Создаёт Transformers `Trainer`, callbacks, checkpoints и запускает fine-tuning.                         |
| `src/llm_tuning/generation.py`               | Единообразно генерирует ответы base и adapter-моделей.                                                  |
| `src/llm_tuning/evaluation.py`               | Считает eval loss/perplexity и проверяемый pass rate на фиксированных примерах.                         |
| `src/llm_tuning/metrics.py`                  | Извлекает train/eval metrics и log history из Trainer output.                                           |
| `src/llm_tuning/comparison.py`               | Сравнивает baseline/tuned только по общим example IDs и отмечает improvements/regressions.              |
| `src/llm_tuning/exporting.py`                | Пишет run-scoped baseline/tuned/comparison/manifest без перезаписи прошлых запусков.                    |
| `src/llm_tuning/pipeline.py`                 | ООП-фасад validate/baseline/train/evaluate/compare и MLflow lifecycle.                                  |
| `src/llm_tuning/cli.py`                      | CLI `llm-tune` для inspect, validate, baseline, train, evaluate и compare.                              |
| `scripts/download_hf_model.py`               | Скачивает любую Qwen/E5 модель с `HF_TOKEN` по явным аргументам без hardcode.                           |
| `tests/test_fine_tuning_model_resolution.py` | Проверяет project-relative model/fallback paths из другого CWD.                                         |
| `tests/test_fine_tuning_reports.py`          | Проверяет run-scoped экспорт и сравнение совместимых наборов примеров.                                  |
| `tests/test_download_hf_model.py`            | Проверяет единый CLI скачивания и dry-run.                                                              |

## Установка зависимостей

Проект рассчитан на глобальное окружение Python без отдельного venv:

```powershell
python -m pip install --upgrade -r requirements.txt
python -m pip install -e . --no-deps
```

Проверить окружение:

```powershell
python -m pip check
```

Если `torch.xpu.is_available()` возвращает `False`, нужно проверить установленную сборку PyTorch для Intel GPU и драйвер Intel Arc. На CPU модуль тоже запускается, но обучение будет заметно медленнее.

Для Intel Arc нужна XPU-сборка PyTorch. По официальной документации PyTorch для Intel GPU, после установки драйвера Intel GPU stable wheel ставится так:

```powershell
python -m pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/xpu
```

Проверка XPU:

```powershell
python -c "import torch; print(torch.__version__); print(torch.xpu.is_available())"
```

Если вывод `False`, обучение пойдёт на CPU. Это не ошибка кода fine-tuning, а признак того, что в текущем глобальном Python установлена CPU-сборка PyTorch или не готов драйвер Intel GPU.

Если Hugging Face зависает на Xet/CAS-загрузке больших файлов, в конфиге можно оставить:

```yaml
model:
  hub_disable_xet: true
  hub_disable_symlink_warning: true
```

Это переводит загрузку в более предсказуемый режим для локального учебного запуска.

## Команды без запуска обучения

Проверить датасет и выбранное устройство:

```powershell
llm-tune --config config/fine_tuning.yaml validate-data
```

Проверить только окружение:

```powershell
llm-tune --config config/fine_tuning.yaml inspect-env
```

Эти команды не загружают модель для обучения и не запускают fine-tuning.

Для быстрой проверки всего кода без скачивания большой instruct-модели есть smoke-конфиг:

```powershell
llm-tune --config config/fine_tuning_smoke.yaml train
```

Он использует `sshleifer/tiny-gpt2`, делает 2 training steps, сохраняет LoRA adapter, baseline/tuned reports, comparison и MLflow run. Этот режим проверяет работоспособность pipeline, но не предназначен для оценки качества русскоязычной модели.

## Скачивание локальной модели

Перед обучением основной модели можно заранее скачать `Qwen/Qwen2.5-1.5B-Instruct`. Команды выполняются из корня проекта:

Перейдите в корень клонированного репозитория. Например:

```powershell
Set-Location <путь-к-корню-репозитория>
```

Проверить доступ к Hugging Face без скачивания весов:

```powershell
python scripts/download_hf_model.py --model-id Qwen/Qwen2.5-1.5B-Instruct --local-dir data/models/hf/Qwen2.5-1.5B-Instruct --dry-run
```

Скачать модель:

```powershell
python scripts/download_hf_model.py --model-id Qwen/Qwen2.5-1.5B-Instruct --local-dir data/models/hf/Qwen2.5-1.5B-Instruct
```

Скрипт не содержит модели или папки по умолчанию: `--model-id` и `--local-dir` обязательны для Qwen, E5 и любой другой Hugging Face модели. Он читает `HF_TOKEN` из `.env`, отключает Xet-загрузчик Hugging Face и сохраняет модель в указанную папку:

```text
data/models/hf/Qwen2.5-1.5B-Instruct
```

Если `Qwen/Qwen2.5-1.5B-Instruct` уже скачана вручную, структура такая же: файлы repo должны лежать в `data/models/hf/Qwen2.5-1.5B-Instruct`. Скрипт скачивания в этом случае запускать не нужно.

Основной `config/fine_tuning.yaml` уже настроен на локальную папку:

```yaml
model:
  model_id: data/models/hf/Qwen2.5-1.5B-Instruct
```

Локальные `model_id`, `tokenizer_id`, `fallback_model_id` и
`training.resume_from_checkpoint` разрешаются относительно корня проекта,
определённого по расположению YAML-конфига. Поэтому `llm-tune` можно запускать из
другого рабочего каталога, передав абсолютный путь к `config/fine_tuning.yaml`. Если
загрузка основной модели переключилась на fallback, tokenizer загружается из того же
фактического model ID: веса и словарь не могут незаметно относиться к разным моделям.

Если нужно брать модель напрямую с Hugging Face Hub, можно временно заменить это значение на:

```yaml
model:
  model_id: Qwen/Qwen2.5-1.5B-Instruct
```

## Локальный вызов модели

Проверить базовую локальную модель без OpenAI API:

```powershell
llm-tune --config config/fine_tuning.yaml generate --prompt "Кратко объясни, зачем нужен LoRA adapter." --max-new-tokens 80
```

Проверить ту же модель с обученным LoRA adapter:

```powershell
llm-tune --config config/fine_tuning.yaml generate --prompt "Кратко объясни, зачем нужен LoRA adapter." --adapter-path data/models/lora/<run_id> --max-new-tokens 80
```

Эта команда не запускает обучение. Она загружает локальную модель из `data/models/hf/Qwen2.5-1.5B-Instruct`, при необходимости подключает adapter и возвращает один JSON-ответ.

## Baseline, обучение и оценка

Снять baseline на базовой модели без обучения:

```powershell
llm-tune --config config/fine_tuning.yaml baseline
```

Запустить LoRA fine-tuning:

```powershell
llm-tune --config config/fine_tuning.yaml train
```

Команда `train` при текущем конфиге:

1. валидирует train/eval датасеты;
2. снимает baseline до обучения;
3. запускает LoRA fine-tuning;
4. сохраняет adapter в `data/models/lora/<run_id>/`;
5. оценивает adapter на том же eval-наборе;
6. сравнивает baseline и tuned-ответы;
7. пишет отчёты в `data/fine_tuning/reports/<run_id>/`, не перезаписывая результаты других запусков;
8. логирует параметры и метрики в MLflow.

Оценить уже обученный adapter отдельно:

```powershell
llm-tune --config config/fine_tuning.yaml evaluate --adapter-path data/models/lora/<run_id>
```

Сравнить два готовых отчёта:

```powershell
llm-tune --config config/fine_tuning.yaml compare --baseline-report data/fine_tuning/reports/<run_id>/baseline_report.json --tuned-report data/fine_tuning/reports/<run_id>/tuned_report.json
```

Оба пути для `compare` задаются явно. Метрики сравнения вычисляются только по общим `example_id`; отчёты без общих примеров отклоняются как несопоставимые.

## Ключевые параметры

- `model.model_id` - базовая локальная модель;
- `model.fallback_model_id` - резервная локальная или Hub-модель, которая используется, если основную модель невозможно загрузить; в отчётах сохраняется фактически загруженный `model_id`;
- `model.device` - `auto`, `xpu`, `cuda` или `cpu`;
- `model.dtype` - `auto`, `bf16`, `fp16` или `fp32`;
- `model.max_seq_length` - максимальная длина обучающего примера;
- `model.hub_disable_xet` - отключение Xet-загрузчика Hugging Face для более стабильного локального скачивания;
- `peft.method` - `lora` или `qlora`;
- `peft.r`, `lora_alpha`, `lora_dropout` - параметры LoRA;
- `peft.target_modules` - слои, куда вставляется adapter;
- `training.learning_rate` - learning rate;
- `training.per_device_train_batch_size` - batch size на устройство;
- `training.gradient_accumulation_steps` - накопление градиента;
- `training.num_train_epochs` - число эпох;
- `training.eval_strategy`, `save_strategy` - частота оценки и чекпоинтов.

Практический подход к настройке:

- если модель переобучается, уменьшить `learning_rate`, число эпох или увеличить dropout;
- если модель недообучается, увеличить число эпох, `r` или аккуратно поднять `learning_rate`;
- если не хватает памяти, уменьшить `per_device_train_batch_size`, `max_seq_length` или перейти на fallback-модель;
- если обучение нестабильно, снизить `learning_rate` и оставить `gradient_accumulation_steps` больше 1;
- каждую итерацию фиксировать в YAML-конфиге и MLflow, чтобы можно было сравнить runs.

## Метрики и выводы

В отчётах фиксируются:

- `train_loss`;
- `eval_loss`;
- `perplexity`;
- `pass_rate` по проверочным критериям;
- `log_history` с динамикой train/eval метрик;
- ответы baseline и tuned-модели;
- примеры, где качество улучшилось;
- примеры с регрессией;
- итоговый текстовый вывод.

Это позволяет сравнивать поведение модели до/после на одинаковых запросах, а не оценивать fine-tuning только по субъективному впечатлению.

# ИИ-агент поддержки инженера

Итоговый модуль объединяет существующие LLM, online RAG, Qdrant, tools и память в воспроизводимый FastAPI-сервис. Offline-пайплайны подготовки, chunking и document embeddings остаются отдельными: сервис читает уже построенную коллекцию и рассчитывает только один query embedding для каждого поискового запроса.

## Файлы раздела

| Файл                                                                        | Назначение                                                                                                                                                      |
| --------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/agent_app/service/__init__.py`                                         | Экспортирует фабрику FastAPI-приложения.                                                                                                                        |
| `src/agent_app/service/app.py`                                              | Создаёт routes, lifespan, Swagger/OpenAPI, health/readiness, metrics, auth, guardrails и API multi-agent/orchestration.                                         |
| `src/agent_app/service/runtime.py`                                          | Управляет session cache, shared RAG/LLM resources и жизненным циклом `AgentRunner`.                                                                             |
| `src/agent_app/service/schemas.py`                                          | Request/response модели chat, SSE, memory, incidents, reviews и orchestration API.                                                                              |
| `src/agent_app/service/pagination.py`                                       | Кодирует и проверяет непрозрачный cursor стабильной пагинации списка диалогов.                                                                                   |
| `src/agent_app/service/auth.py`                                             | API key/JWT authentication, role mapping, RBAC и user-scope enforcement.                                                                                        |
| `src/agent_app/service/rate_limit.py`                                       | Реализует user-scoped token bucket для прямых LLM/A2A/MCP-вызовов.                                                                                              |
| `src/agent_app/service/cli.py`                                              | CLI `rag-support`, выбор конфига и запуск Uvicorn.                                                                                                              |
| `src/agent_app/service/openapi_cli.py`                                      | CLI `rag-support-openapi`, атомарно экспортирующий реальную FastAPI-схему без запуска LLM.                                                                       |
| `src/agent_app/rag/__init__.py`                                             | Экспортирует online RAG API.                                                                                                                                    |
| `src/agent_app/rag/models.py`                                               | Модели citations, retrieval result и context item.                                                                                                              |
| `src/agent_app/rag/retriever.py`                                            | Считает query embedding и выполняет Qdrant search с provider-compatible vector size.                                                                            |
| `src/agent_app/rag/context.py`                                              | Упаковывает найденные фрагменты в ограниченный token budget и формирует citations.                                                                              |
| `src/agent_app/rag/runtime.py`                                              | Владеет embedding provider/Qdrant client и объединяет retrieval с context packing.                                                                              |
| `src/agent_app/support/__init__.py`                                         | Экспортирует support storage/security helpers.                                                                                                                  |
| `src/agent_app/support/incidents.py`                                        | User-scoped CRUD инженерных инцидентов в PostgreSQL или локальном SQLite.                                                                                        |
| `src/agent_app/support/security.py`                                         | Редактирует секреты и опасные значения в support data.                                                                                                          |
| `src/agent_app/tools/support.py`                                            | Knowledge-base search, runbook, log analysis, incident operations и diagnostic checklist tools.                                                                 |
| `src/code_runner/__init__.py`                                               | Публичная граница изолированного code-runner.                                                                                                                   |
| `src/code_runner/app.py`                                                    | Ограниченный FastAPI endpoint с предварительной AST-политикой, отдельным subprocess, timeout и OS resource limits.                                              |
| `src/code_runner/sandbox.py`                                                | Исполняет RestrictedPython bytecode с явным allowlist builtins и безопасными proxy модулей без транзитивных атрибутов.                                          |
| `src/code_runner/cli.py`                                                    | CLI `rag-code-runner` для запуска отдельного сервиса.                                                                                                           |
| `Dockerfile`                                                                | Собирает support-agent/indexer/orchestration worker image.                                                                                                      |
| `Dockerfile.code-runner`                                                    | Собирает минимальный непривилегированный read-only code-runner image.                                                                                           |
| `docker-compose.yaml`                                                       | Связывает support API, Qdrant, indexer, code runner и дополнительные orchestration/observability/BPMN profiles.                                                 |
| `scripts/rebuild_docker.ps1`                                                | Пересобирает единый Docker release, принудительно пересоздаёт сервисы, синхронизирует credentials RabbitMQ/Grafana с `.env` и сверяет image digest API/workers. |
| `requirements-service.txt`                                                  | Фиксирует совместимый минимальный набор зависимостей контейнерного сервиса.                                                                                     |
| `config/support_agent_openai.yaml`                                          | Host: OpenAI chat + OpenAI query embeddings + embedded Qdrant.                                                                                                  |
| `config/support_agent_gigachat_openai_embeddings.yaml`                      | Host: GigaChat chat + OpenAI query embeddings.                                                                                                                  |
| `config/support_agent_gigachat_local_embeddings.yaml`                       | Host: GigaChat chat + локальные E5 query embeddings.                                                                                                            |
| `config/support_agent_local.yaml`                                           | Host: локальная Qwen/LoRA + локальные E5 query embeddings.                                                                                                      |
| `config/support_agent_docker_openai.yaml`                                   | Docker: OpenAI chat/embeddings + Qdrant server.                                                                                                                 |
| `config/support_agent_docker_gigachat_openai_embeddings.yaml`               | Docker: GigaChat chat + OpenAI query embeddings.                                                                                                                |
| `config/support_agent_docker_gigachat_local_embeddings.yaml`                | Docker: GigaChat chat + local E5 query embeddings.                                                                                                              |
| `config/support_agent_docker_local.yaml`                                    | Docker: local Qwen + local E5, рассчитанный прежде всего на CPU.                                                                                                |
| `config/support_agent_docker_openai_observability.yaml`                     | OpenAI Docker preset с OTLP/structured logs.                                                                                                                    |
| `config/support_agent_docker_gigachat_openai_embeddings_observability.yaml` | GigaChat/OpenAI-embedding preset с observability.                                                                                                               |
| `config/support_agent_docker_gigachat_local_embeddings_observability.yaml`  | GigaChat/local-embedding preset с observability.                                                                                                                |
| `config/support_agent_docker_local_observability.yaml`                      | Local/local preset с observability.                                                                                                                             |
| `config/support_agent_docker_openai_smoke.yaml`                             | CI preset без RAG/LLM API-вызовов для контейнерного smoke test.                                                                                                 |
| `config/support_scenarios.yaml`                                             | Основные, альтернативные, recovery и error кейсы итогового support-агента.                                                                                      |
| `tests/test_online_rag.py`                                                  | Проверяет query retrieval, context limits, citations и provider compatibility.                                                                                  |
| `tests/test_support_agent.py`                                               | Проверяет инженерные tools, memory и RAG-поведение агента.                                                                                                      |
| `tests/test_support_configs.py`                                             | Загружает все host/Docker/composed presets и проверяет их контракты.                                                                                            |
| `tests/test_support_service.py`                                             | Проверяет HTTP routes, SSE, lifecycle, sessions и readiness.                                                                                                    |
| `tests/test_openapi_export.py`                                              | Проверяет статический OpenAPI-контракт для генерации frontend-клиента.                                                                                          |
| `tests/test_code_runner.py`                                                 | Проверяет auth, AST restrictions, timeout и output limits изолированного runner.                                                                                |

## Архитектура support-сервиса

```mermaid
flowchart LR
    Client["API-клиент / будущий Vite SPA"] --> API["FastAPI"]
    API --> Sessions["Session manager"]
    Sessions --> Graph["LangGraph AgentRunner"]
    Graph --> LLM["OpenAI / GigaChat / local Qwen"]
    Graph --> Tools["Инженерные tools"]
    Graph --> Memory["Buffer / summary / long-term memory"]
    Tools --> RAG["Online RAG"]
    RAG --> QueryEmbedding["Query embedding"]
    QueryEmbedding --> Qdrant[("Qdrant")]
    Tools --> Incidents[("PostgreSQL / local SQLite")]
    Qdrant --> Citations["Контекст и citations"]
    Citations --> Graph
```

## Требования и критерии готовности

Функциональные требования:

- агент отвечает на инженерные запросы, использует LLM для выбора действий и формирования ответа;
- технические сведения извлекаются online из Qdrant и сопровождаются `source`, `section`, `chunk_id` и score;
- tools выполняют поиск документации, анализ логов, формирование чек-листа и операции с инцидентами;
- buffer, summary и long-term memory сохраняют контекст диалога и изолируют данные по `user_id`;
- API поддерживает обычный запрос, SSE, просмотр и очистку сессии, health/readiness и Prometheus metrics;
- Docker Compose воспроизводимо запускает PostgreSQL, Qdrant, Redis rate limiter, индексатор готовых embeddings и support-сервис.

Системные требования и допущения:

- локальный запуск требует Python 3.13, установленных зависимостей и заранее построенной коллекции Qdrant;
- Docker-сценарий требует Docker Compose, `SUPPORT_SERVICE_API_KEY` и provider-ключи выбранного preset-а в `.env`;
- document embeddings повторно не рассчитываются при запуске агента, но query embedding должен быть создан той же embedding-моделью и иметь ту же размерность;
- Docker-профиль хранит память, историю, incidents, audit, reviews, A2A tasks и LangGraph checkpoints в общем PostgreSQL; локальный SQLite рассчитан на один процесс;
- `user_id` считается проверенным внешним gateway, а доступ к произвольному shell отсутствует.

Критерии готовности:

- `/health` и `/ready` возвращают HTTP 200 после deploy;
- основной RAG-сценарий возвращает содержательный ответ без служебной разметки tool call и с citations;
- запрос по отсутствующей сущности получает retrieval status `empty`, не содержит нерелевантных citations и не приводит к выдуманному ответу;
- основной, альтернативный, recovery и ошибочный сценарии проходят зафиксированные критерии;
- память и Qdrant сохраняются после перезапуска контейнеров;
- unit/integration-тесты, Ruff, проверка форматирования и Docker Compose завершаются успешно.

## Совместимость моделей

Chat LLM и embedding-модель выбираются независимо. Смена LLM не требует повторного расчёта document embeddings.

| Chat LLM                  | Query embeddings         | Коллекция Qdrant                    |
| ------------------------- | ------------------------ | ----------------------------------- |
| OpenAI                    | `text-embedding-3-small` | OpenAI vectors, 1536 координат      |
| GigaChat                  | `text-embedding-3-small` | та же OpenAI-коллекция              |
| GigaChat                  | `multilingual-e5-small`  | локальная коллекция, 384 координаты |
| Local Qwen / LoRA adapter | `multilingual-e5-small`  | локальная коллекция, 384 координаты |
| Local Qwen / LoRA adapter | `text-embedding-3-small` | OpenAI-коллекция                    |

Готовые support-presets:

| Конфиг                                                 | Chat LLM              | Query embeddings  | Qdrant                       | Нужные внешние ключи                                             |
| ------------------------------------------------------ | --------------------- | ----------------- | ---------------------------- | ---------------------------------------------------------------- |
| `support_agent_openai.yaml`                            | OpenAI                | OpenAI, 1536      | embedded `rag_chunks_openai` | `OPENAI_API_KEY`                                                 |
| `support_agent_gigachat_openai_embeddings.yaml`        | GigaChat              | OpenAI, 1536      | embedded `rag_chunks_openai` | `GIGACHAT_AUTH_KEY`, `OPENAI_API_KEY`                            |
| `support_agent_gigachat_local_embeddings.yaml`         | GigaChat              | локальный E5, 384 | embedded `rag_chunks_local`  | `GIGACHAT_AUTH_KEY`                                              |
| `support_agent_local.yaml`                             | локальный Qwen        | локальный E5, 384 | embedded `rag_chunks_local`  | не нужны во время inference                                      |
| `support_agent_docker_openai.yaml`                     | OpenAI                | OpenAI, 1536      | Qdrant server                | `OPENAI_API_KEY`, `SUPPORT_SERVICE_API_KEY`                      |
| `support_agent_docker_gigachat_openai_embeddings.yaml` | GigaChat              | OpenAI, 1536      | Qdrant server                | `GIGACHAT_AUTH_KEY`, `OPENAI_API_KEY`, `SUPPORT_SERVICE_API_KEY` |
| `support_agent_docker_gigachat_local_embeddings.yaml`  | GigaChat              | локальный E5, 384 | Qdrant server                | `GIGACHAT_AUTH_KEY`, `SUPPORT_SERVICE_API_KEY`                   |
| `support_agent_docker_local.yaml`                      | локальный Qwen на CPU | локальный E5, 384 | Qdrant server                | `SUPPORT_SERVICE_API_KEY`                                        |

`OPENWEATHER_API_KEY` опционален для каждого preset-а: `get_weather` включён в allowlist, но вызывается только для погодных запросов. `HF_TOKEN` нужен при скачивании Qwen/E5 с Hugging Face; при `local_files_only: true` уже скачанные модели работают без него.

Параметры `rag.embedding.model`, `rag.embedding.dimensions` и `rag.vector_store.vector_size` поступают из общего RAG-профиля. Readiness-проверка дополнительно останавливает retrieval до запроса, если фактическая коллекция ему не соответствует.

`rag.vector_store.score_threshold` отсекает слабые совпадения. Для OpenAI установлен порог `0.28`, для локального E5 - `0.70`. Порог нужно повторно оценивать на репрезентативном наборе запросов после изменения корпуса или embedding-модели.

## Online RAG

Для технического запроса агент:

1. определяет необходимость knowledge base;
2. вызывает `search_knowledge_base` или `find_runbook`;
3. считает query embedding выбранным provider;
4. выполняет similarity search в Qdrant;
5. удаляет повторяющиеся `chunk_id`;
6. ограничивает контекст параметром `rag.max_context_tokens`;
7. возвращает `citations`, retrieval diagnostics и ссылки `[Источник N]`;
8. не формирует неподтверждённый технический ответ, если retrieval недоступен или не вернул источники.

Фильтры `source` и `section` поддерживаются на уровне Qdrant payload. В API не возвращается полный служебный контекст, но возвращаются excerpt, score, source, section, document/chunk IDs.

## Инженерные tools

Support-конфиг включает:

- `search_knowledge_base` - технический поиск по Qdrant;
- `find_runbook` - поиск инструкции диагностики;
- `analyze_log_fragment` - детерминированный анализ timeout, OOM, network, auth и disk errors;
- `create_incident`, `get_incident`, `update_incident_status`, `list_incidents`;
- `build_diagnostic_checklist`;
- calculator, datetime и memory tools из предыдущих модулей.

Tools подключаются allowlist-списком `tools.enabled`. Произвольное выполнение shell-команд отсутствует. Log fragment ограничен `tools.max_log_chars`, а Bearer/Basic credentials, token, password, secret и API key маскируются до записи или ответа.

Incident storage изолирован по `user_id`. Чтение или изменение чужого incident ID возвращает `not_found`.

## Память и сессии

Для каждой пары `user_id + session_id` сервис кэширует один `AgentRunner`:

- buffer memory хранит последние полные ходы;
- summary memory сжимает длинную историю;
- long-term memory хранит факты, предпочтения и задачи в выбранном SQLite/PostgreSQL backend;
- session scope отделяет текущее расследование;
- один shared LLM и один shared RAG runtime используются всеми сессиями процесса.

Размер кэша задаётся `service.session_cache_size`. Последние полные ходы short-term
buffer сохраняются в таблице `conversation_history` той же выбранной базы и
восстанавливаются после LRU-вытеснения runner или перезапуска процесса. Удаление
сессии синхронизировано с активным запросом и очищает buffer, summary/checkpoint и
session-scoped память без закрытия работающего runner.

## Локальный запуск API

Установить обновлённый локальный пакет:

```powershell
python -m pip install --upgrade -r requirements.txt
python -m pip install -e . --no-deps
```

Перед запуском `config/support_agent_openai.yaml` должна существовать коллекция `rag_chunks_openai` в `data/qdrant_storage_openai`. Её создаёт уже реализованный vector-store pipeline:

```powershell
rag-prep vector-store --config config/vector_store_openai.yaml --no-prefect
```

Запустить сервис:

```powershell
rag-support --config config/support_agent_openai.yaml
```

Оставьте это окно PowerShell работающим. После строки `Uvicorn running on http://127.0.0.1:8000` откройте второе окно PowerShell для проверочных HTTP-запросов либо браузер со Swagger `http://127.0.0.1:8000/docs`. Вводить пользовательские сообщения в терминал Uvicorn не нужно.

Запуск с GigaChat и существующими OpenAI embeddings:

```powershell
rag-support --config config/support_agent_gigachat_openai_embeddings.yaml
```

Для режима без OpenAI сначала должны быть построены локальные embeddings и коллекция:

```powershell
rag-prep embed --config config/embeddings_local.yaml --no-prefect
rag-prep vector-store --config config/vector_store_local.yaml --no-prefect
```

GigaChat с локальным retrieval:

```powershell
rag-support --config config/support_agent_gigachat_local_embeddings.yaml
```

Полностью локальные Qwen, E5 и Qdrant:

```powershell
rag-support --config config/support_agent_local.yaml
```

Локальные presets рассчитаны на запуск на Windows host: `local_device: auto` выбирает Intel XPU при наличии и CPU как fallback. Одновременно нельзя запускать два процесса с одним `data/qdrant_storage_local`.

Проверить состояние:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
```

`/health` проверяет процесс, `/ready` дополнительно проверяет LLM, security configuration, Qdrant collection и размерность vectors. Readiness не отправляет платный запрос в LLM.

Типовые ситуации при запуске:

| Симптом                                                          | Причина и действие                                                                                                            |
| ---------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| Сервер запустился, но в текущем терминале нельзя вводить команды | Это штатная работа Uvicorn. Оставьте сервер запущенным и используйте второй терминал, Swagger или Postman                     |
| `WinError 10048` при bind на `127.0.0.1:8000`                    | Порт уже занят, часто Docker-контейнером. Остановите один из сервисов или передайте `--port 8001`                             |
| HTTP 401                                                         | Docker preset требует правильный `X-API-Key`, равный `SUPPORT_SERVICE_API_KEY` из `.env`                                      |
| HTTP 503 от `/ready`                                             | Проверьте блок `details`: обычно отсутствует provider key или Qdrant collection либо не совпадает embedding model/vector size |
| Ошибка lock embedded Qdrant                                      | Другой процесс уже открыл тот же `data/qdrant_storage_*`; завершите его и повторите запуск                                    |
| Local Qwen/E5 перешёл на CPU или получил XPU OOM                 | Проверьте `torch.xpu.is_available()`, закройте другие процессы с моделью; CPU остаётся функциональным fallback                |

## API

Основной запрос:

```powershell
$body = @{
  message = "Какие обязательные поля нужно указать в заявке и что делать, если данных недостаточно?"
  user_id = "engineer-1"
  session_id = "incident-42"
} | ConvertTo-Json

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/v1/chat `
  -ContentType "application/json" `
  -Body $body
```

Контракт ответа содержит:

```json
{
  "answer": "...",
  "user_id": "engineer-1",
  "session_id": "incident-42",
  "tool_calls": ["search_knowledge_base"],
  "citations": [
    {
      "reference": "[Источник 1]",
      "chunk_id": "...",
      "source": "...",
      "section": "...",
      "score": 0.91,
      "excerpt": "..."
    }
  ],
  "retrieval": {
    "status": "ok",
    "retrieved_count": 5,
    "used_count": 5,
    "context_tokens": 920
  },
  "request_id": "...",
  "duration_ms": 820.4
}
```

Endpoints:

- `GET /v1/app/config` - публичные feature flags, способы авторизации и клиентские лимиты без секретов;
- `GET /v1/auth/me` - проверенная identity, роли и эффективные разрешения текущего клиента;
- `POST /v1/chat` - обычный ответ;
- `POST /v1/chat/stream` - SSE events `started`, затем `result` или безопасный `error`;
- `GET /v1/sessions?user_id=...&limit=...&cursor=...` - список диалогов с cursor-пагинацией;
- `GET /v1/sessions/{session_id}?user_id=...` - память и incidents сессии;
- `DELETE /v1/sessions/{session_id}?user_id=...` - очистка session memory и runner cache;
- `GET /health`;
- `GET /ready`;
- `GET /metrics` - Prometheus format.

Для API-key режима передаётся `X-API-Key`. Значение читается из `SUPPORT_SERVICE_API_KEY`; ключ не должен находиться в YAML или Docker image.

## Backend-контракт web-интерфейса

Backend web-контура и интерфейсная основа этапов 1–3 реализованы. В `frontend/` есть вход,
общий layout, навигация по feature flags и permissions и read-only списки ресурсов.
Формы, карточки деталей, полноценный чат, управление операциями и observability UI
относятся к этапам 3+ и пока не считаются реализованными.

Frontend начинает работу с `GET /v1/app/config`. Ответ позволяет включать элементы
интерфейса по реальным возможностям выбранного backend-профиля, показывает лимит длины
сообщения и сообщает, включены ли JWT, RAG, multi-agent, orchestration и human review.
Секреты, локальные пути и provider credentials этот endpoint не возвращает. После
аутентификации `GET /v1/auth/me` возвращает проверенные роли и разрешения, поэтому
клиенту не нужно самостоятельно интерпретировать JWT claims.

Список диалогов загружается через `GET /v1/sessions`. Параметр `cursor` непрозрачен:
frontend передаёт `next_cursor` следующему запросу без декодирования. Детальная карточка
сессии дополнительно содержит сохранённые сообщения с ролями `user` и `assistant`.
Cursor-пагинация не пропускает и не дублирует диалоги при одинаковом времени обновления.
Таблица `conversation_history` хранится вместе с остальным состоянием. Host-профили
используют SQLite и один worker; Docker-профили используют PostgreSQL, поэтому история
доступна всем API- и orchestration-процессам. Однократный перенос выполняется через
`rag-db migrate-sqlite`.

Ошибки всех validation-запросов имеют единый контракт:

```json
{
  "error": "validation_error",
  "message": "Запрос не соответствует API-схеме.",
  "request_id": "...",
  "details": [
    {
      "field": "body.session_id",
      "message": "Field required",
      "type": "missing"
    }
  ]
}
```

Исходные значения некорректных полей в `details` не возвращаются. `request_id` можно
передать заранее через `X-Request-ID` или получить из ответа и использовать для поиска
структурированного server log.

Стандартные Vite origins уже разрешены в `config/profiles/support/base.yaml`:
`http://127.0.0.1:5173`, `http://localhost:5173` и соответствующие preview origins на
порту `4173`. Для другого окружения задайте без изменения YAML:

```dotenv
SUPPORT_CORS_ORIGINS=https://support.example.com,https://support-preview.example.com
```

Также принимается JSON-массив строк. Wildcard `*`, URL с путём и не-HTTP(S) значения
отклоняются при загрузке конфигурации. Для frontend используются cookie, заголовки
`Content-Type`, `X-CSRF-Token` и `X-Request-ID`; ответы открывают браузеру
`X-Request-ID` и `Retry-After`, а CORS разрешает credentials только для явно заданных
origins. `POST /v1/auth/login` выдаёт host-only `HttpOnly` cookie,
`GET /v1/auth/session` восстанавливает principal и CSRF, а
`POST /v1/auth/logout` отзывает серверную сессию.

Для внешних API-клиентов по-прежнему доступны API key и, при включении, Bearer JWT.
Нельзя помещать `SUPPORT_SERVICE_API_KEY`, `SUPPORT_JWT_SECRET`,
`OPENAI_API_KEY`, `GIGACHAT_AUTH_KEY` и другие серверные секреты в переменные с
префиксом `VITE_`: Vite встраивает их в публичный JavaScript bundle. Сервисный
`X-API-Key` допустим для Swagger, Postman и server-to-server интеграций, но не для
публичного браузерного приложения.

`POST /v1/chat/stream` использует POST, поэтому клиент этапа 3+ должен читать
`text/event-stream` через `fetch()` и `ReadableStream`, а не через
нативный `EventSource`, который не позволяет отправить такое тело и произвольный
заголовок. События имеют типы `started`, `result` и `error`; proxy buffering отключается
заголовком `X-Accel-Buffering: no`.

Статическую схему для генерации TypeScript-типов можно получить без запуска Uvicorn,
LLM или платных API-запросов:

```powershell
rag-support-openapi `
  --config config/support_agent_openai.yaml `
  --output data/openapi/support-api.json
```

Схема строится тем же `create_app()`, который обслуживает production API, и записывается
атомарно. Каталог `data/openapi/` является генерируемым и исключён из Git. После
создания Vite-проекта этот JSON можно передать `openapi-typescript` или другому
OpenAPI-генератору; выбор React либо Vue не требует изменений backend-моделей.

## Swagger, OpenAPI и ReDoc

После запуска сервиса доступны:

- Swagger UI: `http://127.0.0.1:8000/docs`;
- ReDoc: `http://127.0.0.1:8000/redoc`;
- OpenAPI 3 schema: `http://127.0.0.1:8000/openapi.json`.

Swagger содержит группы операций, схемы запросов и ответов, примеры, SSE-контракт и документированные ошибки. Для Docker-конфига нажмите **Authorize**, вставьте значение `SUPPORT_SERVICE_API_KEY` в схему `SupportApiKey`, затем выполняйте защищённые запросы через **Try it out**. `/health`, `/ready` и документация доступны без сервисного ключа; `/metrics` требует роль с разрешением `metrics:read`.

### Ключ доступа SUPPORT_SERVICE_API_KEY

`SUPPORT_SERVICE_API_KEY` - не ключ OpenAI, GigaChat или другого внешнего сервиса. Это собственный секрет проекта для ограничения доступа к HTTP API support-агента. Его не нужно получать на стороннем сайте: владелец сервиса генерирует значение самостоятельно и передаёт его доверенным API-клиентам.

Сгенерировать криптографически стойкое значение можно командой:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Полученную строку нужно записать в локальный `.env`:

```dotenv
SUPPORT_SERVICE_API_KEY=сгенерированная-строка
```

Во всех `config/support_agent_docker_*.yaml` установлено `security.require_api_key: true`. При запуске контейнера сервис читает ожидаемое значение из `SUPPORT_SERVICE_API_KEY` и сравнивает его со значением HTTP-заголовка `X-API-Key`. Запрос к защищённому endpoint без ключа или с другим значением получает HTTP 401.

Этот ключ нельзя заменять значением `OPENAI_API_KEY`, публиковать в README, сохранять в Postman collection или добавлять `.env` в Git. Для ротации сгенерируйте новое значение, обновите `.env` и пересоздайте контейнер `docker compose up -d --force-recreate support-agent`. Все API-клиенты после этого должны использовать новый ключ.

### Настройка Postman

OpenAPI-схему можно импортировать через **Import → Link → `http://127.0.0.1:8000/openapi.json`**. Postman создаст коллекцию запросов из актуального API-контракта.

После импорта проверьте переменную `baseUrl`. Значение `/` некорректно: с ним Postman формирует адреса вида `http:////metrics`. Установите collection variable или environment variable:

```text
baseUrl = http://127.0.0.1:8000
```

Итоговые адреса должны выглядеть так:

```text
{{baseUrl}}/v1/chat
{{baseUrl}}/v1/chat/stream
{{baseUrl}}/metrics
```

Названия ключа на стороне сервиса и Postman выполняют разные роли:

- `SUPPORT_SERVICE_API_KEY` - переменная в `.env`, из которой сервер получает ожидаемое значение ключа;
- `apiKey` - переменная Postman, в которую вручную помещается то же значение из `SUPPORT_SERVICE_API_KEY`;
- `X-API-Key` - HTTP-заголовок, через который Postman передаёт значение серверу.

Создайте переменную Postman без добавления ключа в экспортируемую коллекцию:

```text
apiKey = значение SUPPORT_SERVICE_API_KEY из .env
```

Для защищённых запросов задайте на уровне коллекции header:

```text
X-API-Key: {{apiKey}}
Content-Type: application/json
```

Таким образом, цепочка выглядит как `SUPPORT_SERVICE_API_KEY` в `.env` → `apiKey` в Postman → `X-API-Key` в HTTP-запросе. Endpoints `/health`, `/ready`, `/docs`, `/redoc` и `/openapi.json` доступны без ключа. Для `/metrics` Postman также должен передавать `X-API-Key`; роль ключа должна включать разрешение `metrics:read`.

## Docker Compose и deploy

Docker Compose читает рабочий `.env`. В нём обязательно должны быть два внутренних service key и два selector-а:

```dotenv
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
SUPPORT_AGENT_CONFIG=<один из config/support_agent_docker_*.yaml>
VECTOR_STORE_CONFIG=<config/vector_store_docker_openai.yaml или config/vector_store_docker_local.yaml>
RABBITMQ_DEFAULT_PASS=<отдельный случайный пароль без демонстрационного fallback>
SUPPORT_PUBLIC_BASE_URL=http://127.0.0.1:8000
POSTGRES_USER=rag
POSTGRES_PASSWORD=<отдельный случайный URL-safe пароль>
POSTGRES_DB=rag
AGENT_DATABASE_URL=postgresql://rag:<тот же пароль>@127.0.0.1:5433/rag
```

Compose не содержит fallback на OpenAI: без `SUPPORT_AGENT_CONFIG` или `VECTOR_STORE_CONFIG` конфигурация считается неполной и запуск останавливается до создания контейнеров.
`AGENT_DATABASE_URL` используется host-командой `rag-db`; контейнеры получают
эквивалентный внутренний DSN с hostname `postgres` автоматически. Пароль не включайте
в YAML и выбирайте из URL-safe символов, чтобы он не менял смысл DSN.

Остальные ключи нужны в зависимости от выбранного сценария:

| Переменная            | Когда нужна                                                          |
| --------------------- | -------------------------------------------------------------------- |
| `OPENAI_API_KEY`      | OpenAI chat LLM или query embeddings `text-embedding-3-small`        |
| `GIGACHAT_AUTH_KEY`   | GigaChat как chat LLM                                                |
| `OPENWEATHER_API_KEY` | Опциональный weather tool во всех presets                            |
| `HF_TOKEN`            | Скачивание Qwen/E5 на host; уже скачанные модели работают без токена |

Сначала собрать image и запустить общие PostgreSQL и Qdrant server:

```powershell
docker compose build
docker compose up -d postgres qdrant
```

Все опубликованные инфраструктурные порты Compose привязаны к `127.0.0.1`:
PostgreSQL, Qdrant, Redis, RabbitMQ, Flower, Jaeger, OTLP, Prometheus, Alertmanager, Grafana и
Camunda доступны только с локального компьютера. Это соответствует учебному локальному
deployment; для удалённого окружения требуются TLS, отдельные credentials, firewall и
явная публикация только необходимых ingress endpoints. `RABBITMQ_DEFAULT_PASS`
генерируется владельцем проекта, например через
`python -c "import secrets; print(secrets.token_urlsafe(32))"`. Если RabbitMQ volume уже
был инициализирован со старым паролем, одного изменения `.env` недостаточно: смените
пароль пользователя внутри RabbitMQ либо запустите `pwsh -File
scripts/rebuild_docker.ps1`. Штатный rebuild-скрипт применяет пароль из `.env` к
сохранённой учётной записи после пересоздания контейнера, не удаляя очереди и volume.

Ограничение частоты запросов на host по умолчанию использует очищаемый in-memory
token bucket и рассчитано на один процесс. Docker-профиль
`config/profiles/support/deployment_docker.yaml` переключает
`security.rate_limit_backend` на Redis из `ORCHESTRATION_REDIS_URL`: Lua-операция
атомарно списывает квоту, поэтому несколько Uvicorn replicas видят общий лимит.
Redis-режим не деградирует молча до памяти: при недоступном Redis сервис не стартует.

Host- и Docker-хранилища Qdrant независимы. Каталоги `data/qdrant_storage_openai`, `data/qdrant_storage_local` и `data/qdrant_storage_gigachat` относятся к embedded host-режиму и автоматически не попадают в Docker volume `qdrant_data`. Даже если host-индекс уже существует, при первом Docker-запуске соответствующие готовые `data/embeddings_*/embeddings.jsonl` нужно один раз загрузить через Compose-сервис `indexer`.

Image содержит CPU-сборку PyTorch и Transformers, а `data/models` монтируется read-only. Поэтому один image поддерживает все четыре Docker-сценария. Локальный Qwen в базовом Docker Compose работает на CPU; для Intel XPU используйте host-конфиг `support_agent_local.yaml`.

### Docker: OpenAI LLM и OpenAI embeddings

Значения в `.env`:

```dotenv
OPENAI_API_KEY=sk-...
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
SUPPORT_AGENT_CONFIG=config/support_agent_docker_openai.yaml
VECTOR_STORE_CONFIG=config/vector_store_docker_openai.yaml
```

Загрузить готовые `data/embeddings_openai/embeddings.jsonl` в коллекцию `rag_chunks_openai` и запустить API:

```powershell
docker compose --profile indexing run --rm indexer
docker compose up -d --force-recreate support-agent
```

### Docker: GigaChat LLM и OpenAI embeddings

Этот режим переиспользует ту же 1536-мерную коллекцию `rag_chunks_openai`. Значения в `.env`:

```dotenv
GIGACHAT_AUTH_KEY=...
OPENAI_API_KEY=sk-...
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
SUPPORT_AGENT_CONFIG=config/support_agent_docker_gigachat_openai_embeddings.yaml
VECTOR_STORE_CONFIG=config/vector_store_docker_openai.yaml
```

Если `rag_chunks_openai` уже загружена предыдущим сценарием, повторная индексация не нужна:

```powershell
docker compose up -d --force-recreate support-agent
```

### Docker: GigaChat LLM и локальные E5 embeddings

Этот режим не вызывает OpenAI. До запуска должны существовать `data/models/hf/multilingual-e5-small` и `data/embeddings_local/embeddings.jsonl`. Значения в `.env`:

```dotenv
GIGACHAT_AUTH_KEY=...
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
SUPPORT_AGENT_CONFIG=config/support_agent_docker_gigachat_local_embeddings.yaml
VECTOR_STORE_CONFIG=config/vector_store_docker_local.yaml
```

Загрузить 384-мерные vectors в отдельную коллекцию `rag_chunks_local` и запустить API:

```powershell
docker compose --profile indexing run --rm indexer
docker compose up -d --force-recreate support-agent
```

### Docker: локальные Qwen и E5

Внешние LLM/embedding API не вызываются. Нужны локальные каталоги `data/models/hf/Qwen2.5-1.5B-Instruct`, `data/models/hf/multilingual-e5-small` и ранее загруженная `rag_chunks_local`. Значения в `.env`:

```dotenv
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
SUPPORT_AGENT_CONFIG=config/support_agent_docker_local.yaml
VECTOR_STORE_CONFIG=config/vector_store_docker_local.yaml
```

Если локальная коллекция ещё не загружена, выполнить indexer, затем запустить API:

```powershell
docker compose --profile indexing run --rm indexer
docker compose up -d --force-recreate support-agent
```

### Использование сервиса после Docker Compose

Docker Compose здесь является не только примером сборки: он запускает рабочий FastAPI-сервис `support-agent` на `http://127.0.0.1:8000`, PostgreSQL на локальном порту `5433` и Qdrant на `http://127.0.0.1:6333`. После состояния `healthy` запросы отправляются в API так же, как при host-запуске `rag-support`.

Проверить контейнеры и готовность приложения:

```powershell
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
```

Compose читает сервисный ключ из `.env`, но не экспортирует его в текущий PowerShell. Для ручного запроса прочитайте значение в переменную:

```powershell
$apiKey = (
  Get-Content .env |
    Where-Object { $_ -match '^SUPPORT_SERVICE_API_KEY=' } |
    Select-Object -First 1
) -replace '^SUPPORT_SERVICE_API_KEY=', ''

$body = @{
  message = "Как инженер должен обработать заявку на сброс пароля?"
  user_id = "engineer-1"
  session_id = "incident-42"
} | ConvertTo-Json

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/v1/chat `
  -Headers @{ "X-API-Key" = $apiKey } `
  -ContentType "application/json" `
  -Body $body
```

Интерактивный вариант доступен в Swagger: откройте `http://127.0.0.1:8000/docs`, нажмите **Authorize**, укажите то же значение `SUPPORT_SERVICE_API_KEY` и выполните `POST /v1/chat` через **Try it out**. Для Postman импортируется `http://127.0.0.1:8000/openapi.json`; настройка `baseUrl`, `apiKey` и `X-API-Key` описана выше.

Логи работающего API:

```powershell
docker compose logs -f support-agent
```

После изменения `SUPPORT_AGENT_CONFIG` пересоздайте только API-контейнер:

```powershell
docker compose up -d --force-recreate support-agent
```

Эта короткая команда допустима только при смене YAML/переменных окружения без изменения
Python-кода или image. После изменения исходного кода, зависимостей или Dockerfile нужно
обновить весь release-контур одной командой из корня проекта:

```powershell
pwsh -File scripts/rebuild_docker.ps1
```

Для этой команды требуется PowerShell 7 (`pwsh`): директива
`#requires -Version 7.0` исключает различия Windows PowerShell 5.1 при обработке
UTF-8, native exit codes и массивов аргументов Docker Compose.

Скрипт проверяет Compose, собирает свежие `rag-support-agent` и `rag-code-runner`,
выполняет `up -d --force-recreate` для профилей observability/orchestration/BPMN без
удаления именованных volumes и сверяет image digest у `support-agent`,
`orchestration-worker`, `camunda-worker` и `flower`. Поэтому HTTP API и фоновые workers
не могут остаться на разных версиях приложения после обновления общего тега `latest`.

Indexer повторно нужен только при переходе на другую embedding collection или после обновления `data/embeddings_*`. Он не нужен для обычных запросов к уже загруженной коллекции.

Первый `/ready` и первый запрос выполняются дольше из-за загрузки Qwen и E5 в RAM. Для практической работы на Intel Arc быстрее запускать тот же стек на Windows host командой `rag-support --config config/support_agent_local.yaml`.

Qdrant одновременно хранит `rag_chunks_openai` и `rag_chunks_local`. `rag-index` не пересчитывает embeddings и выполняет idempotent upsert с deterministic point IDs. `recreate_collection: false` защищает саму коллекцию от удаления, а `prune_stale_points: true` синхронизирует её с текущим `embeddings.jsonl`: после успешного upsert пакетно удаляются только прежние point IDs, которых больше нет во входном snapshot. Число удалений сохраняется как `stale_points_deleted`; поэтому перенос корпуса или смена стабильных chunk IDs не оставляют смешанный индекс. Для additive/shared collection эту настройку можно явно отключить, но строгая валидация полного snapshot тогда закономерно сообщит о дополнительных точках. После изменения `SUPPORT_AGENT_CONFIG` достаточно пересоздать `support-agent` без перезапуска Qdrant.

Qdrant и PostgreSQL используют persistent volumes `qdrant_data` и `postgres_data`.
После `docker compose restart` индекс, память, история, incidents, audit, reviews,
A2A tasks, LangGraph checkpoints и MLflow tracking сохраняются. `agent_data` и
`multi_agent_data` содержат только файловые workspace/отчёты, а не основное
транзакционное состояние.

Перед обновлением или переносом deployment volumes можно сохранить в архивы. Команды выполняются из корня проекта при уже созданных контейнерах:

```powershell
$backupDir = Join-Path $HOME "rag-backups"
New-Item -ItemType Directory -Force $backupDir | Out-Null

docker compose stop support-agent orchestration-worker camunda-worker qdrant
$qdrantContainer = docker compose ps -aq qdrant
$postgresContainer = docker compose ps -aq postgres

docker run --rm --volumes-from $qdrantContainer `
  --mount "type=bind,source=$backupDir,target=/backup" `
  alpine:3.21 tar -czf /backup/qdrant_data.tar.gz -C /qdrant/storage .

docker exec $postgresContainer sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/rag.dump'
docker cp "${postgresContainer}:/tmp/rag.dump" (Join-Path $backupDir "postgres.dump")

docker compose start postgres qdrant support-agent orchestration-worker camunda-worker
```

Файлы `$HOME/rag-backups/qdrant_data.tar.gz` и `$HOME/rag-backups/postgres.dump`
содержат соответственно индекс и транзакционное состояние приложения. Каталог выбран
вне репозитория: backup может содержать пользовательские и служебные данные, поэтому
его нельзя добавлять в Git. Для восстановления сначала остановите сервисы и убедитесь,
что архивы относятся к совместимым версиям приложения, PostgreSQL и Qdrant.
Восстановление заменяет текущее содержимое, поэтому перед ним сохраните отдельную
резервную копию:

```powershell
docker compose stop support-agent orchestration-worker camunda-worker qdrant
$qdrantContainer = docker compose ps -aq qdrant
$postgresContainer = docker compose ps -aq postgres
$backupDir = Join-Path $HOME "rag-backups"

docker run --rm --volumes-from $qdrantContainer `
  --mount "type=bind,source=$backupDir,target=/backup,readonly" `
  alpine:3.21 sh -c 'rm -rf /qdrant/storage/* /qdrant/storage/.[!.]* /qdrant/storage/..?*; tar -xzf /backup/qdrant_data.tar.gz -C /qdrant/storage'

docker cp (Join-Path $backupDir "postgres.dump") "${postgresContainer}:/tmp/rag.dump"
docker exec $postgresContainer sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/rag.dump'

docker compose start qdrant support-agent orchestration-worker camunda-worker
Invoke-RestMethod http://127.0.0.1:8000/ready
```

Для временной остановки полного контура сохраняйте контейнеры и Compose-сеть:

```powershell
docker compose --profile observability --profile orchestration --profile bpmn stop
docker compose --profile observability --profile orchestration --profile bpmn start
```

Для удаления контейнеров и последующего чистого создания используйте один и тот же
набор профилей в обеих командах:

```powershell
docker compose --profile observability --profile orchestration --profile bpmn down --remove-orphans
docker compose --profile observability --profile orchestration --profile bpmn up -d
```

Обе последовательности сохраняют именованные volumes. Параметр `-v` здесь намеренно
не используется: `docker compose down -v` необратимо удалит containerized Qdrant,
PostgreSQL с состоянием агента, очереди и данные observability.

Ошибка `network <id> not found` означает, что оставшиеся контейнеры ссылаются на уже
удалённую Compose-сеть. Обычно это происходит, если часть стека была запущена с
профилями, а `down` затем выполнен с другим набором профилей. Команда `docker compose
start` повторно использует существующие контейнеры и не умеет восстановить такую
сеть. Исправление без удаления данных:

```powershell
docker compose --profile observability --profile orchestration --profile bpmn down --remove-orphans
docker compose --profile observability --profile orchestration --profile bpmn up -d
docker compose --profile observability --profile orchestration --profile bpmn ps
Invoke-RestMethod http://127.0.0.1:8000/ready
```

После восстановления кнопка запуска Compose application в Docker Desktop снова
работает. Для обновления исходного кода или images вместо этой процедуры используйте
`pwsh -File scripts/rebuild_docker.ps1`: скрипт пересоздаёт API и workers на одном
image digest и также сохраняет volumes.

## Web-интерфейс инженерной поддержки

В `frontend/` находится Vue-приложение с браузерным входом, общей компоновкой,
RBAC/feature-aware навигацией и списками диалогов, источников,
инцидентов, памяти, проектов, запусков, оркестрации, операций, review, интеграций и
пользователей. Общие поля, таблицы, панели, диалоги, уведомления и просмотр длинного
текста уже используются на этих страницах. Реализованы чат с архивом, управление
памятью, инцидентами, проектами и задачами, а также базой знаний и RAG-операциями.
Экраны запуска агентов, evaluation, fine-tuning и observability ещё требуют развития.
Полная карта engineer/operator/admin сценариев, данные, действия,
permissions, ошибки и будущие маршруты описаны в
[контракте frontend-сценариев](docs/frontend_scenarios.md).

Вход, экран `Учётная запись` и административное управление пользователями
реализованы. Можно сменить локальный пароль, отозвать собственные сессии, выйти со
всех устройств, создать аккаунт, изменить имя/роли и заблокировать доступ.

### Основа интерфейса

Типографика, отступы, размеры контролов и семантические цвета находятся в
`frontend/src/app/tokens.css`; компоновка и состояния компонентов — в `styles.css`.
Это нейтральная система для инженерного инструмента: референсы будущего дизайна
можно применить через токены и общие компоненты. Доступны светлое, тёмное и системное
оформление; выбор сохраняется в браузере без credentials.

`frontend/src/shared/ui/` содержит кнопки, поля ввода и textarea, нативный select,
checkbox, таблицу с сортировкой, панели, статусные метки, сообщения, диалог и reader.
На существующих списках доступны поиск и фильтр по **загруженной странице**, просмотр
полученных полей записи в диалоге и ручное обновление с уведомлением. Эти фильтры
не выполняют поиск по всему серверному корпусу.

Диалог использует HTML `<dialog>`: ограничивает фокус своей областью, закрывается по
Escape и возвращает фокус кнопке открытия. Таблицы и код прокручиваются внутри своей
области; заголовки столбцов сообщают направление сортировки. Поля связывают label,
подсказку и ошибку через ARIA. При смене страницы фокус переходит к заголовку, а
уведомления приостанавливают таймер во время наведения, фокуса и скрытия вкладки.
Настройка reduced motion учитывается в индикаторах загрузки.

`UiRichText` разбирает Markdown через [Marked](https://marked.js.org/), очищает результат
через [DOMPurify](https://github.com/cure53/DOMPurify) и подсвечивает ограниченный набор
языков через [highlight.js](https://highlightjs.org/). Входной HTML и внешние изображения
не исполняются и не загружаются. Для обычных значений используется plain-режим.
Код сохраняет пробелы и имеет кнопку копирования с обратной связью.

Контракты всех компонентов, назначение файлов и правила дальнейшего развития описаны
в [основе интерфейса](docs/frontend_foundation.md). Документация доступности:
[HTML dialog](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog),
[формы](https://www.w3.org/WAI/tutorials/forms/),
[таблицы](https://www.w3.org/WAI/tutorials/tables/).

Непредвиденные ошибки Vue и отклонённые Promise отправляют в существующий
`/v1/telemetry/browser` только категорию и название раздела. Текст ответа, пароль,
содержимое записи и stack trace не отправляются; сервер сохраняет диагностические
журналы с прежним сроком хранения до 30 дней.

### Запуск frontend

Frontend закреплён на Node.js 24 (`frontend/.node-version`) и TypeScript 5.9 из-за
peer-контракта OpenAPI toolchain. Из корня репозитория перейдите в `frontend`:

```powershell
Set-Location frontend
npm ci
npm run api:generate
npm run api:check
npm run check
npm run build
```

Dev-server запускается в новом окне PowerShell из корня репозитория и занимает
терминал до `Ctrl+C`:

```powershell
Set-Location frontend
npm run dev
```

Откройте `http://127.0.0.1:5173`; backend и worker запускайте из корня проекта во
втором терминале.

`npm run api:generate` экспортирует фактическую FastAPI OpenAPI-схему через
`config/web_contract.yaml` без запуска LLM и генерирует типы клиента. Pinia хранит
только bootstrap/auth/CSRF, а TanStack Vue Query — серверные ресурсы и их cache.
Переменные `VITE_*` попадают в публичный bundle: сервисные ключи, JWT secret и ключи
LLM в них помещать нельзя.

### Структура реализации

| Файл или каталог | Назначение |
| --- | --- |
| `src/agent_app/service/web_config.py` | Лимиты загрузки и операций, TTL сессий, cookie и каталог разрешённых профилей. |
| `src/agent_app/service/accounts.py` | Пароли Argon2id, пользователи, отзываемые сессии и общие счётчики попыток входа в SQL. |
| `src/agent_app/service/browser_auth.py` | Вход, восстановление сессии, logout, CSRF и административные маршруты. |
| `src/agent_app/service/operation_store.py` | Постоянная очередь, owner scope, идемпотентность, атомарный claim, lease и отмена. |
| `src/agent_app/service/operations.py` | Валидация профилей, снимки конфигурации, загрузка источников и изоляция артефактов. |
| `src/agent_app/service/resource_routes.py` | HTTP-контракт списков, изменений ресурсов, запуска операций и просмотра результатов. |
| `src/agent_app/service/web_cli.py` | Создание первого администратора и отдельный worker с управлением дочерними CLI-процессами. |
| `frontend/src/app`, `frontend/src/pages` | Каркас, маршрутизация, ленивые страницы и проверка разрешений. |
| `frontend/src/features/auth`, `frontend/src/features/resources` | Вход и списки реальных ресурсов; запросы, компоненты и состояние сгруппированы по функции. |
| `frontend/src/shared/api`, `frontend/src/shared/lib` | Сгенерированные типы OpenAPI, HTTP-клиент, обработка ошибок и общий QueryClient. |
| `frontend/tests`, `tests/test_web_*.py` | Unit/E2E клиента, авторизация, изоляция ресурсов и очередь на SQLite/PostgreSQL. |
| `scripts/check_web_integrations.py` | Проверка настоящего HTTP-сервиса, worker и браузерного входа без вызовов LLM. |
| `docs/frontend_scenarios.md` | Сценарии, карта экранов, права, состояния ошибок и границы последующих этапов UI. |

Конфигурация разделена по назначению:

- `config/profiles/support/base.yaml` включает web API, браузерные сессии и основной
  каталог операций;
- host- и Docker-deployment профили задают `cookie_secure` и Docker override каталога;
- `config/web_contract.yaml` используется только для безопасной генерации OpenAPI;
- `config/web_operations.yaml` содержит host-профили, а
  `config/web_operations_docker.yaml` заменяет только контейнерные конфиги;
- `frontend/.env.example` содержит публичный `VITE_API_BASE_URL` и серверный для Vite
  `API_PROXY_TARGET`.

### Общий API-клиент и операции

Все frontend-запросы используют `shared/api/client.ts` и типы фактической OpenAPI-схемы.
`npm run api:generate` обновляет `schema.d.ts`, а `npm run api:check` проверяет
актуальность без перезаписи типов; эта же проверка используется в Python CI.
Схему и типы нельзя редактировать вручную. Документация:
[openapi-fetch](https://openapi-ts.dev/openapi-fetch/),
[openapi-typescript](https://openapi-ts.dev/introduction),
[TanStack Vue Query](https://tanstack.com/query/latest/docs/framework/vue/overview).

Общий deadline задаётся публичным `VITE_API_TIMEOUT_MS` (по умолчанию 30000 ms).
Он включает получение headers, чтение JSON и ожидание повторов. Для отдельных
длительных запросов можно создать typed client через `createApiClient({ timeoutMs: ... })`.
`AbortSignal` прекращает ожидание; SSE и бинарные потоки сохраняют отмену/deadline
до чтения или закрытия потока. Закрытие вкладки само по себе **не отменяет** уже
поставленную работу на сервере — для этого используется endpoint отмены операции.

Только `GET/HEAD` автоматически повторяются до двух раз при сетевом сбое или
HTTP 408/429/500/502/503/504. Backoff ограничен; `Retry-After` понимает секунды
и HTTP-date. Если сервер требует ждать дольше автоматического окна, клиент
возвращает ошибку интерфейсу, а не сокращает эту задержку. 401/403/422 и отмена
не повторяются. В TanStack Query повторные попытки отключены, чтобы не умножать
повторы транспорта. `POST/PATCH/PUT/DELETE` автоматически не повторяются.

`unwrap` преобразует HTTP-ответ в `ApiError`: `status`, `kind`, `code`,
`requestId`, `retryAfterMs`, `validationErrors`. Сетевой сбой, timeout, отмена
и смена аккаунта имеют разные `kind`. 422 сохраняет названия полей, но отображаемые
сообщения формируются локально: текст исключения, значение пароля и ответ провайдера
не копируются в UI. Каждому логическому запросу назначается `X-Request-ID`, который
сохраняется при безопасных повторах и связывает браузер с серверным журналом.
Диагностика отправляет только категорию, экран и UUID запроса; срок хранения
серверных логов — не более 30 дней.

Выход и смена аккаунта очищают QueryClient, CSRF и приватное состояние, отменяют
старые запросы и polling. Версия API-сессии также блокирует запоздалые ответы,
включая старый 401 после нового входа. Другие вкладки получают через BroadcastChannel
только сигнал смены сессии, без токенов, паролей и идентификаторов пользователя.
При возвращении фокуса вкладка также сверяет серверную сессию, обнаруживая смену
общей cookie через SSO redirect без BroadcastChannel.

Для длительной или платной работы используется `features/operations` и существующая
SQL-очередь `/v1/operations`. `useOperation` связывает контроллер с Vue scope;
`start` вызывается после явного подтверждения пользователя и создаёт один UUID
идемпотентности с неизменяемым snapshot параметров. Сервер дополнительно проверяет
уникальность пары владелец/ключ и возвращает прежнюю работу при повторе.
Состояния клиента: `idle`, `submitting`, `unknown` и серверные статусы
`queued/running/cancel_requested/cancelled/completed/failed/interrupted`.

Потеря ответа, timeout, некорректный ответ или 5xx при submit означают `unknown`,
а не доказательство, что запуск не состоялся. `retrySubmit` вызывается **вручную**
с прежним ключом и snapshot. Новый оплачиваемый запуск требует отдельного подтверждения
и нового контроллера. После reload восстанавливайте уже принятую операцию через
`watch(operationId)` из списка, без нового POST. Polling останавливается на terminal,
выходе, уходе со страницы и постоянной ошибке; `Retry-After` не игнорируется.
Прямые `/v1/chat`, `/v1/multi-agent/chat` и compare не объявляются идемпотентными.
Web-чат передаёт `message_id` в SSE и сохраняет результат для точного повтора,
как описано ниже. Транспорт никогда не пересылает эти POST автоматически.

| Файл | Назначение |
| --- | --- |
| `frontend/scripts/generate-api.mjs` | Экспорт backend OpenAPI и генерация/проверка соответствия TypeScript. |
| `frontend/src/shared/api/schema.d.ts` | Сгенерированный контракт маршрутов, тел запросов и ответов. |
| `frontend/src/shared/api/client.ts` | Typed client, HttpOnly credentials, CSRF, обработка 401 и `unwrap`. |
| `frontend/src/shared/api/transport.ts` | Общий deadline, отмена, ограниченные повторы чтений, streams и безопасная диагностика. |
| `frontend/src/shared/api/errors.ts` | Русские ошибки, безопасные поля 422, корреляция и разбор Retry-After. |
| `frontend/src/shared/api/session.ts` | Версия identity, отмена старых запросов и уведомление наблюдателей. |
| `frontend/src/features/operations/api.ts` | Запросы каталога, списка, submit, состояния и cancel по OpenAPI. |
| `frontend/src/features/operations/controller.ts`, `useOperation.ts`, `index.ts` | Snapshot и ключ запуска, ручной retry, наблюдение и Vue lifecycle. |
| `frontend/src/features/auth/store.ts`, `frontend/src/shared/lib/queryClient.ts` | Смена аккаунта, очистка кеша, синхронизация вкладок и отсутствие двойных retries. |
| `frontend/src/shared/lib/browserDiagnostics.ts` | Ограниченная диагностика без содержимого запросов и ответов. |
| `frontend/tests/api-transport.test.ts`, `auth-client.test.ts`, `auth-store.test.ts`, `auth-expiry.test.ts`, `operations.test.ts` | Ошибки, deadline, retries, streams, stale responses и lifecycle операций. |

### Чат и история диалогов

После входа откройте **Диалоги**, создайте диалог и отправьте сообщение. Его URL
`/conversations/<conversation_id>` можно открыть снова после перезагрузки или в
другой вкладке того же пользователя. Список и сообщения загружаются с сервера;
предыдущие сообщения и дополнительные диалоги доступны через пагинацию.
Удаление требует подтверждения и удаляет архив вместе с контекстом этой сессии.
Для диалога с незавершённым запросом сервер возвращает 409 вместо удаления.

Архив UI хранится отдельно от ограниченного буфера LLM: summary/обрезка контекста
не удаляют сообщения из истории. В Docker это PostgreSQL, при локальном SQLite
используется `web.sqlite_path`. `/v1/sessions` по-прежнему описывает контекст агента,
а не полную историю UI. Старые сообщения из этого буфера автоматически не
импортируются: у них нет полного сохранённого контракта ответа.

API архива: `POST/GET /v1/conversations`, `GET/DELETE /v1/conversations/{id}` и
`GET /v1/conversations/{id}/reviews/{review_id}`. Владельца сервер берёт из
проверенной identity; подмена идентификатора не даёт доступа к чужой истории.
Права: `session:read`, `chat:write`, `session:delete`. Собственное состояние review
доступно вместе с диалогом, а принятие решения человеком остаётся отдельной
операцией с правом `review:decide`.

SSE передаёт **`started`, затем один готовый `result` либо `error`**, а не отдельные
токены. UI показывает ожидание, но не имитирует постепенную генерацию текста.
Ответ содержит безопасный Markdown, подсветку и копирование кода, источники,
инструменты и их результаты, `request_id`, длительность, RAG-диагностику и review.
HTTP(S)-источники открываются ссылкой; для локальных документов открывается
сохранённый фрагмент без доступа браузера к файловой системе сервера. HTML и
опасные URL не исполняются. Удержанный для review ответ не раскрывается через trace.

Каждой отправке назначается UUID `message_id`. Сервер сначала сохраняет pending-ход,
а перед `result` — ответ и metadata. Точный повтор завершённого хода возвращает
прежний ответ без нового вызова модели; другие параметры с тем же UUID или новый
ход при pending получают 409. POST никогда автоматически не повторяется.

**Прекратить ожидание** закрывает чтение в браузере, но не подтверждает отмену
LLM/tools на сервере. После обрыва/таймаута обновите диалог и проверьте результат,
прежде чем отправлять снова. `pending` означает отсутствие сохранённого результата,
а не доказательство, что процесс ещё работает. После аварийного завершения сервера
такой ход может остаться pending; приложение не перезапускает платную работу
автоматически. Для продолжения можно создать новый диалог. Предел ожидания SSE
в браузере — пять минут, независимо от обычного REST deadline.

| Файл | Назначение |
| --- | --- |
| `src/agent_app/service/chat_store.py` | SQL-архив, owner scope, пагинация и атомарная идемпотентность хода. |
| `src/agent_app/service/chat_routes.py` | CRUD диалогов и ограниченное состояние собственного review. |
| `src/agent_app/service/app.py`, `schemas.py` | SSE, `message_id`, безопасный контракт ответа и сохранение до отправки результата. |
| `frontend/src/pages/ConversationsPage.vue` | Список, создание, composer, восстановление, удаление и адаптивный экран. |
| `frontend/src/features/chat/api.ts`, `types.ts` | Типизированные запросы и разбор SSE через [eventsource-parser](https://github.com/rexxars/eventsource-parser). |
| `frontend/src/features/chat/useChat.ts` | Состояния отправки, история, прекращение ожидания и очистка при смене аккаунта. |
| `frontend/src/features/chat/ChatMessage.vue`, `presentation.ts`, `chat.css` | Markdown/код, citations, tools, review, диагностика и компоновка. |
| `tests/test_chat_store.py`, `tests/test_chat_service.py`, `frontend/tests/chat-*.test.ts` | Изоляция, архив, повторы, ошибки SSE и смена identity. |
| `tests/test_structured_tool_output.py` | Очистка вложенных tool-данных без повреждения JSON и потери RAG citations. |
| `frontend/tests/e2e/chat.spec.ts`, `chat-live.spec.ts` | Браузерные проверки с fixtures и с настоящими LLM/tools/RAG. |
| `scripts/check_chat_integrations.py` | Временный engineer-аккаунт, реальная проверка в браузере и отзыв доступа. |

При поднятых API на 8000 и Vite на 5173 реальную проверку можно запустить из корня.
Она выполняет **один платный запрос** к выбранному LLM и RAG query embedding,
проверяет tools, восстановление истории, точный повтор и удаление. Требуются
готовая коллекция знаний и `SUPPORT_SERVICE_API_KEY` в `.env`:

```powershell
python scripts/check_chat_integrations.py
```

Краткий отчёт сохраняется в `data/agent/chat-report.json`, снимки экрана — в
`frontend/playwright-report/`. Скрипт не загружает модели и не переиндексирует корпус.

### База знаний и RAG

Раздел **База знаний** содержит источники, обработку и тестовый поиск. Загрузка
принимает PDF/TXT/HTML/CSV; лимит файла приходит из `/v1/app/config`. Можно выбрать
несколько файлов, увидеть результат каждой загрузки, открыть карточку, скачать
оригинал и удалить его. TXT/HTML/CSV просматриваются как безопасный текст: исходный
HTML не исполняется. Preview ограничен первыми 64 КБ файла. PDF можно скачать;
извлечённый текст страниц доступен в результатах подготовки.

Выбранные файлы передаются в **Подготовить**. Далее каждый этап запускается отдельным
подтверждённым заданием: **Подготовка → Чанкинг → Embeddings → Индексация**. Выберите
профиль и завершённый входной запуск; для чанкинга доступны размер и overlap,
для embeddings — batch size и normalize. Профили приходят из серверного каталога,
а не из произвольного пути или shell-команды браузера. Индексация несовместимого
embedding-провайдера, модели или размерности отклоняется до запуска worker.
Web-индексация включает `validation_scope: batch`: прежние точки допустимы, но все
точки новой партии проверяются по ID, тексту, metadata и содержимому вектора.
Для обычного CLI сохраняется строгий `snapshot`-режим проверки полного корпуса.

Задания сохраняются в PostgreSQL, выполняются `web-worker` и переживают закрытие
вкладки. URL `/knowledge?operation=<id>` восстанавливает карточку. Доступны статус,
запрос отмены, журнал, параметры, скачивание артефактов и JSON/JSONL-preview.
Документы, чанки и embeddings просматриваются постранично; карточка показывает текст,
lineage и metadata, а для вектора — размерность вместо тысяч координат. Manifest
показывает counts/diagnostics/результаты проверок без серверного config. Отмена
`running` сначала становится `cancel_requested`; интерфейс не объявляет работу
остановленной до подтверждения worker. Неизвестный результат отправки повторяется
только вручную и с прежним ключом идемпотентности.

В верхней части страницы отображаются активные embedding-провайдер/модель,
размерность, коллекция, количество точек и совместимость. Диагностика читает текущий
Qdrant-клиент и metadata коллекции, не вызывает embedding API. Проверка первой точки
дополняет проверку размерности/distance, но не заменяет полный validation при индексации.
Настройки активного RAG задаются серверной композицией конфигов. Выбор профиля фонового
задания не переключает активную коллекцию сервиса. Смена LLM, открытие страницы и
обновление диагностики **не запускают пересчёт**. Для подключения другого корпуса
сначала подготовьте его явными заданиями и выберите соответствующий RAG-профиль
при следующем запуске сервиса.

**Поиск** выполняется только по кнопке **Найти** и рассчитывает embedding запроса
выбранным провайдером. Он не пересчитывает документы и не вызывает chat LLM.
Результат показывает фрагменты, score, источник, секцию, IDs и расход контекста в
токенах. **Открыть источник** доступен для принадлежащей пользователю web-загрузки;
HTTP(S)-источники открываются внешней ссылкой. Для общего корпуса без web-загрузки
показываются сохранённый фрагмент и metadata, без произвольного чтения серверного файла.

Загрузки, задания и артефакты изолированы по владельцу. Индексация публикует знания
в общей настроенной коллекции организации, не в приватном индексе аккаунта, и не
удаляет существующие точки. Удаление исходного файла не удаляет готовые документы,
артефакты и точки Qdrant; активное задание защищает используемый файл от удаления.
Права: `knowledge:read` для просмотра, `knowledge:write` для файлов,
`operation:read/write` для заданий, дополнительно `chat:write` для платного поиска.
Загрузка и удаление источников фиксируются в аудите без содержимого файлов.

Docker `web-worker` имеет отдельный образ `rag-knowledge-worker`, построенный поверх
текущего `support-agent` через Compose build context. Он добавляет библиотеки
подготовки и использует общий код, PostgreSQL и volumes. Compose собирает API перед
worker; старый локальный тег не используется как независимая версия исходников.
Образ поддерживает лёгкий parser PDF/TXT/HTML/CSV без OCR и скачивания NLP/LLM-моделей.
Словари NLTK для чанкинга устанавливаются при сборке в каталог, недоступный для записи worker.
PDF должен иметь текстовый слой: скан отклоняется с ошибкой о необходимости OCR.
Остальные этапы используют существующие RAG-пайплайны. Локальные embeddings требуют
заранее скачанной модели в `data/models`; worker работает с HF в offline-режиме.

Из корня проекта:

```powershell
docker compose --profile web-operations build support-agent web-worker
docker compose --profile web-operations up -d --no-build --force-recreate support-agent web-worker
docker compose --profile web-operations logs -f web-worker
```

Backend доступен на 8000, интерфейс Vite — на 5173. Для проверки четырёх форматов,
реальных заданий подготовки/чанкинга, preview, перезагрузки и прав viewer:

```powershell
python scripts/check_knowledge_integrations.py
```

Полная проверка с **платными OpenAI embeddings**, индексацией и тестовым поиском:

```powershell
python scripts/check_knowledge_integrations.py --with-api
```

Нужны работающие API/worker/Vite, `SUPPORT_SERVICE_API_KEY` и для второго варианта
`OPENAI_API_KEY`. Проверка использует временные operator/viewer-аккаунты и небольшой
сгенерированный корпус. В конце отзывает доступ, удаляет свои загрузки и только свои
тестовые точки Qdrant. Отчёт: `data/agent/knowledge-report.json`; снимки:
`frontend/playwright-report/`. Артефакты заданий сохраняются для диагностики.

| Файл | Назначение |
| --- | --- |
| `src/agent_app/service/knowledge.py` | Безопасная диагностика коллекции, typed-контракты поиска/preview/логов и owner-проверка ссылки на источник. |
| `src/agent_app/service/resource_routes.py` | HTTP источников, поиск, аудит, доступ к журналам и артефактам. |
| `src/agent_app/service/operations.py`, `operation_store.py`, `web_cli.py` | Каталог профилей, совместимость входов, frozen configs, SQL-очередь, lease/cancel и дочерние CLI-процессы. |
| `config/web_operations.yaml`, `web_operations_docker.yaml` | Разрешённые операции и контейнерные настройки индекса/агента. |
| `config/web_preparation.yaml` | Лёгкий parser и строгая обработка ошибок web-корпуса; общий `default.yaml` не меняется. |
| `src/rag_prep/config.py`, `stages/parsing.py`, `stages/lightweight_parsing.py` | Выбор parser, библиотечный разбор PDF/HTML/TXT и общий CSV/lineage-контракт. |
| `src/rag_prep/vector_store_stages/validation.py`, `tests/test_qdrant_pipeline.py` | Разделение проверки полного корпуса и добавочной партии, сверка сохранённых векторов и регрессия сохранности прежних точек. |
| `Dockerfile.knowledge-worker`, `requirements-knowledge-worker.txt`, `docker-compose.yaml` | Расширенный worker без OCR-моделей и зависимость сборки от текущего API. |
| `frontend/src/features/knowledge/api.ts`, `useKnowledge.ts`, `presentation.ts` | Typed API, ручные запуски, состояние источников/поиска, polling, очистка identity и представление metadata. |
| `frontend/src/features/knowledge/ArtifactViewer.vue`, `frontend/src/pages/KnowledgePage.vue` | Рабочий экран базы знаний, журнал, формы, поиск и постраничные артефакты. |
| `tests/test_knowledge_service.py`, `test_lightweight_parsing.py`, `test_web_operations.py` | Безопасность источников, совместимость, parser и фоновые команды. |
| `frontend/tests/knowledge-state.test.ts`, `tests/e2e/knowledge-live.spec.ts` | Отсутствие автоматических платных действий, reset identity и реальные desktop/mobile-сценарии. |
| `scripts/check_knowledge_integrations.py` | Временные аккаунты/корпус, проверка Docker/PostgreSQL/браузера и безопасная очистка. |

Документация: [извлечение текста pypdf](https://pypdf.readthedocs.io/en/stable/user/extract-text.html),
[Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/),
[Compose additional contexts](https://docs.docker.com/compose/compose-file/build/#additional_contexts).

### Мультиагентные запуски и сравнение

**Локальный запуск API и worker.** Два процесса используют отдельный Qdrant
по HTTP, поскольку embedded-индекс допускает одного владельца. Из корня репозитория
запустите Qdrant и загрузите уже рассчитанные OpenAI embeddings в его коллекцию:

```powershell
docker compose up -d --wait qdrant
rag-index --config config/vector_store_openai_host_http.yaml
```

В отдельных терминалах запустите API и worker с одним конфигом:

```powershell
rag-support --config config/multi_agent_openai_host_http.yaml --port 8085
rag-web --config config/multi_agent_openai_host_http.yaml worker
```

В `.env` задайте `OPENAI_API_KEY` и `SUPPORT_SERVICE_API_KEY`. Для Vite на порту
5173 укажите `API_PROXY_TARGET=http://127.0.0.1:8085` в `frontend/.env.local`.
Локальная SQLite хранит очередь и состояния заданий, а результаты сохраняются
в `data/web/operations/`. Каталог `web_operations_openai_host_http.yaml` направляет
OpenAI-индексацию, задачи и сравнение к той же HTTP-коллекции.

Страница **Запуски агентов** (`/runs`) принимает задачу через **Новая задача** или
**Сравнить режимы**. Профиль выбирается явно: OpenAI, GigaChat или локальная модель.
Каталог `web_operations.yaml` задаёт доверенные конфигурации, а Docker-вариант
переопределяет их контейнерными путями. Модель и RAG определяются выбранным профилем,
не произвольными параметрами браузера. Для локального профиля модели должны быть
заранее скачаны; web-worker не скачивает их автоматически.

Задание принимается в постоянную SQL-очередь и исполняется дочерним процессом
`web-worker`. Видны статус, журнал и запрос отмены. Перезагрузка страницы
`/runs?operation=<id>` восстанавливает наблюдение, а не выполняет задачу повторно.
При неизвестном результате POST можно вручную повторить отправку с прежним ключом
идемпотентности. Закрытие вкладки не означает отмену задания; отмена подтверждается
worker. Уже переданный провайдеру API-запрос может быть оплачен даже при отмене.

Результат содержит ответ с Markdown/кодом и источниками, план, назначенные роли,
результаты подзадач, инструменты, заключение критика и критерии качества.
Вкладка **Модели** разделяет фактические завершённые вызовы и настроенные маршруты:
наличие роли в конфигурации не доказывает обращение к её LLM. Для новых запусков
сохраняются роль, провайдер, фактическое имя модели, время и usage каждого вызова.
В старых артефактах эти сведения могут отсутствовать и не восстанавливаются догадкой.

**Граф** построен на [Vue Flow](https://vueflow.dev/guide/getting-started.html).
Он отображает записанные lifecycle-переходы и подзадачи в серверном порядке:
последовательную цепочку или параллельные ветви. Это просмотр выполненного графа,
а не редактор плана и не анимация предполагаемого прогресса. **Временная шкала**
сортирует серверные события и фактические времена подзадач. Пока процесс работает,
доступны статус и журнал; полный граф появляется после сохранения результата.
Отсутствующие фазы и временные отметки не добавляются. При ошибке сохранённый
частичный результат доступен для диагностики без объявления успешного выполнения.

Сравнение запускает один запрос в двух режимах и сохраняет оба ответа, citations,
длительность, токены, вызовы tools, оценку качества и стоимость. Single-agent usage
в текущем сравнении оценивается по тексту и числу вызовов; интерфейс обозначает
это отдельно от provider usage мультиагента. Стоимость остаётся оценкой по тарифам
конфигурации, исходные валюты показываются рядом с RUB по сохранённому курсу ЦБ.
Недоступная конвертация не превращается в нулевую стоимость. Простые критерии
качества не заменяют экспертную оценку и не гарантируют правильность ответа.
Сравнение может дважды вызвать внешние инструменты: для проверки выбирайте
задачи чтения, если повторные побочные действия недопустимы.

Права: история — `run:read`, задания/результаты — `operation:read`, агентский
запуск и отмена — `chat:write`. Отдельный `/v1/agent-operations` разрешает только
агентские виды работы и не предоставляет инженеру запуск обучения или индексации.
Владелец берётся из браузерной сессии, чужие задания и результаты недоступны.
При выходе очищаются форма, результаты, журнал и подписки текущего аккаунта.
Viewer видит собственный архив, но не платные команды.

После сборки актуальных API и worker, запуска Vite и настройки ключей:

```powershell
python scripts/check_agent_run_integrations.py --with-api --provider openai
```

Если 8000 занят другим проектом, задайте `SUPPORT_HTTP_PORT=8085` в корневом `.env`
и `API_PROXY_TARGET=http://127.0.0.1:8085` в `frontend/.env.local`, затем пересоздайте
`support-agent` и перезапустите Vite. Порт внутри контейнера остаётся 8000.
Передайте выбранный порт в `--base-url`:

```powershell
python scripts/check_agent_run_integrations.py --with-api --provider openai `
  --base-url http://127.0.0.1:8085
```

Для проверочного GigaChat-профиля нужна также локальная embedding-модель и
соответствующая коллекция, указанные в его RAG-конфигурации:

```powershell
python scripts/check_agent_run_integrations.py --with-api --provider gigachat
```

Скрипт создаёт временные аккаунты, выполняет одну реальную задачу и одно сравнение,
проверяет идемпотентность и изоляцию, затем открывает сохранённые результаты на
desktop/mobile. Он не пересчитывает embeddings корпуса и не скачивает модели;
RAG рассчитывает только embeddings поисковых запросов. После проверки аккаунты
отключаются, артефакты сохраняются для диагностики. Отчёт находится в
`data/agent/runs-report.json`, снимки — в `frontend/playwright-report/`.

| Файл | Назначение |
| --- | --- |
| `frontend/src/pages/RunsPage.vue` | Список заданий, форма, выбор профиля, статусы, журнал и восстановление URL. |
| `frontend/src/features/runs/api.ts`, `useRuns.ts` | Generated API-типы, явная отправка, polling, owner-safe чтение и очистка аккаунта. |
| `frontend/src/features/runs/RunDetails.vue`, `RunSources.vue`, `UsageSummary.vue`, `presentation.ts` | Ответ, план, подзадачи, реальные модели, критик, citations, токены и валюты. |
| `frontend/src/features/runs/RunGraph.vue`, `RunTimeline.vue`, `graph.ts` | Vue Flow и хронология только по записанным серверным данным. |
| `frontend/src/features/runs/RunComparison.vue` | Сопоставление ответов, источников, метрик и стоимости двух режимов. |
| `src/agent_app/service/agent_operations.py`, `agent_operation_cli.py` | HTTP-контракт, владельцы, typed-история и исполнитель агентских заданий. |
| `src/agent_app/service/operation_store.py`, `operations.py`, `resource_routes.py` | Постоянная очередь, снимок конфига, валидация ввода, RBAC и идемпотентность. |
| `src/agent_app/multi_agent/models.py`, `usage.py`, `graph.py`, `runtime.py` | Фактические LLM-вызовы, использование моделей и citations сравнения. |
| `config/web_operations.yaml`, `web_operations_docker.yaml` | Агентские профили и их контейнерные конфигурации. |
| `tests/test_agent_operations.py`, `test_multi_agent_runtime.py`, `test_web_operations.py` | Изоляция, лимиты, worker-команды, реальные записи вызовов и источники сравнения. |
| `frontend/tests/runs-state.test.ts`, `run-graph.test.ts`, `tests/e2e/runs-live.spec.ts` | Отсутствие неявных запусков, retry/reset, частичный граф и браузерные проверки. |
| `scripts/check_agent_run_integrations.py` | Проверка Docker/PostgreSQL/API и интерфейса с временными аккаунтами. |

### Память, инциденты, проекты и задачи

После входа раздел **Память** открывает долговременные записи. Доступны создание,
просмотр, изменение текста, тегов, важности и TTL, а также удаление с подтверждением.
Фильтры области и типа выполняются на сервере; следующие страницы загружаются по
cursor. Область `global` действует между диалогами владельца, `session` привязана к
указанному диалогу. Истёкшие записи не попадают в список или карточку.

Карточка показывает `source`, область, даты, срок хранения и metadata происхождения.
TTL отсчитывается от `updated_at`: изменение обновляет срок, чтение его не продлевает.
Отключение срока отправляет `ttl_seconds: null`; отсутствие поля в PATCH сохраняет
его значение. Редактирование через браузер не заменяет исходный `source`, но фиксирует
`original_source`, `updated_via: web` и `last_modified_by`.

Вкладка **Контекст сессии** принимает идентификатор диалога и показывает сохранённый
краткосрочный буфер и summary. Это контекст модели, а не полный архив чата: старые
сообщения могут быть свёрнуты в резюме. Summary можно изменить или удалить при наличии
`memory:write`; ограничение длины приходит из `/v1/app/config`. Просмотр контекста
не запускает LLM. Полная история остаётся в разделе **Диалоги**.

В **Инцидентах** доступны список с серверным фильтром статуса, карточка, создание,
изменение описания/приоритета/компонента, переход статуса и удаление. Сессия при
создании необязательна; без неё сервер назначает идентификатор. URL
`/incidents?id=<id>` восстанавливает открытую карточку после перезагрузки.

В **Проектах** доступны создание, карточка, изменение цели/срока и удаление проекта
вместе с задачами. Задачи имеют статус, срок и ответственного; их можно создавать,
изменять и удалять. Список задач постраничный, счётчики статусов охватывают весь
проект. Названия проекта и задачи после создания неизменяемы. URL
`/projects?id=<id>` открывает ту же карточку после перезагрузки.

Проекты и задачи используют существующее хранилище памяти: отдельная база или
параллельная реализация не создаётся. Tools и HTTP работают через общие доменные
функции. Создание дубликата возвращает 409 вместо перезаписи, создание задачи и
каскадное удаление проекта синхронизируются в транзакции. Служебные ключи
`project:`, `task:` и `session_summary:` нельзя создавать через общий memory API,
а проекты/задачи нельзя изменять или удалять в обход их предметного API.

| Ресурс | HTTP-операции | Права |
| --- | --- | --- |
| Долговременная память | `GET/POST /v1/memories`, `GET/PATCH/DELETE /v1/memories/{id}` | `memory:read`, `memory:write` |
| Контекст | `GET /v1/memory/context?session_id=...`; summary изменяется через memory API | `memory:read` и `session:read`; изменение — `memory:write` |
| Инциденты | `GET/POST /v1/incidents`, `GET/PATCH/DELETE /v1/incidents/{id}` | `incident:read`, `incident:write` |
| Проекты | `GET/POST /v1/projects`, `GET/PATCH/DELETE /v1/projects/{id}` | `memory:read`, `memory:write` |
| Задачи | `POST /v1/projects/{id}/tasks`, `PATCH/DELETE /v1/projects/{id}/tasks/{task_id}`; чтение — карточка проекта | `memory:read`, `memory:write` |

Владелец всегда проверяется на сервере; чужой или отсутствующий ID возвращает 404.
Формы показываются только при наличии права изменения. Неверные поля, пустой PATCH
и запрещённые секреты отклоняются сервером. Успешные изменения пишутся в аудит как
`resource_mutation` с действием, владельцем, ID ресурса и `request_id`, без значений
памяти/инцидента. При смене аккаунта приватные формы и данные очищаются; запоздалые
ответы прежней сессии не обновляют экран.

| Файл | Назначение |
| --- | --- |
| `src/agent_app/service/resource_routes.py` | Контракты форм, scoped-пагинация, контекст, CRUD и аудит ресурсов. |
| `src/agent_app/memory/store.py` | Общая память, сохранённый буфер, TTL, строгая вставка доменных записей и каскадная транзакция. |
| `src/agent_app/support/projects.py` | Общие модели и операции проектов/задач для HTTP и tools. |
| `src/agent_app/tools/project.py` | Инструменты агента поверх того же доменного сервиса. |
| `src/agent_app/support/incidents.py` | CRUD инцидентов с owner scope и санацией текста. |
| `src/agent_app/service/app.py`, `schemas.py` | Передача лимита summary в bootstrap-контракт frontend. |
| `frontend/src/features/memory/api.ts`, `presentation.ts`, `useMemory.ts` | Типизированные запросы, TTL/происхождение и управление загрузками памяти/контекста. |
| `frontend/src/features/incidents/api.ts`, `frontend/src/features/projects/api.ts` | Typed-контракты CRUD инцидентов, проектов и задач. |
| `frontend/src/pages/MemoryPage.vue`, `IncidentsPage.vue`, `ProjectsPage.vue` | Формы, карточки, фильтры, подтверждения, ошибки и адаптивные рабочие экраны. |
| `tests/test_resource_management.py`, `tests/test_domain_resources.py` | HTTP-права/валидация/аудит и конкуренция/TTL на SQLite и PostgreSQL. |
| `frontend/tests/memory.test.ts`, `incident-workflow.test.ts`, `project-workflow.test.ts` | Приватное состояние, поздние ответы, смена карточек и предметные операции. |
| `frontend/tests/e2e/resources-live.spec.ts`, `scripts/check_resource_integrations.py` | Реальная проверка API/PostgreSQL и браузерного CRUD на desktop/mobile. |

При работающих Docker API на 8000 и Vite на 5173 запустите из корня:

```powershell
python scripts/check_resource_integrations.py
```

Нужен `SUPPORT_SERVICE_API_KEY` в `.env`. Скрипт создаёт временные аккаунты,
проверяет owner scope, TTL, контекст и формы, затем удаляет созданные ресурсы и
отзывает доступ. LLM и embedding API не вызываются. Сводка сохраняется в
`data/agent/resources-report.json`, снимки экранов — в `frontend/playwright-report/`.

### Браузерный вход и worker операций

Вернуться из `frontend/` в корень и создать администратора для host API. Пароль не
передаётся аргументом и вводится скрыто через `getpass` (минимум 12 символов,
Argon2id):

```powershell
Set-Location ..
rag-web --config config/support_agent_openai.yaml create-user admin `
  --name "Администратор" `
  --role admin
```

Запустить host worker длительных операций:

```powershell
rag-web --config config/support_agent_openai.yaml worker
```

Cookie браузера имеет `HttpOnly`, `SameSite=Lax` и host-only scope. Значение
`Secure=false` допустимо только для loopback HTTP; для HTTPS задайте
`SUPPORT_COOKIE_SECURE=true`. Существующий API key/JWT доступ сохраняется для
API-клиентов.

### Identity provider и управление доступом

Браузер может входить по локальному паролю или через настроенный OIDC provider.
В обоих случаях backend выдаёт собственную HttpOnly-cookie; ID/access/refresh
tokens провайдера в SPA и localStorage не передаются. Приложение использует
Authorization Code Flow с одноразовым `state`, browser binding, `nonce` и PKCE.
Проверка подписи выполняется PyJWT по JWKS провайдера с фиксированными issuer,
audience и разрешёнными асимметричными алгоритмами.

`/v1/auth/me` остаётся источником ролей и разрешений. OIDC identity определяется
парой `issuer + sub` и получает отдельный стабильный внутренний ID: совпадение
email не объединяет её с локальным пользователем. Начальные роли задаются
доверенной серверной политикой; по умолчанию это `viewer`. После первого входа
ролями управляет администратор приложения. Изменение имени, ролей, пароля или
active отзывает сессии; последний активный администратор защищён от отключения.

По умолчанию абсолютный срок сессии — 8 часов, idle timeout — 30 минут, лимит —
10 сессий на пользователя. Это параметры `web.session_ttl_seconds`,
`web.session_idle_seconds`, `web.max_sessions_per_user`. Активность не продлевает
абсолютный срок. Экран `Учётная запись` показывает собственные активные сессии и
позволяет их отозвать. OIDC-пароль изменяется у провайдера; локальный пароль —
в приложении с подтверждением текущего. После смены пароля нужен повторный вход.
Выход отзывает сессию **приложения**, а не все SSO-сессии других приложений IdP.

Для внешнего IdP зарегистрируйте server-side OIDC client и точный callback URL,
затем заполните `.env`:

```dotenv
SUPPORT_OIDC_ENABLED=true
SUPPORT_OIDC_ISSUER=https://identity.example.org/realms/support
SUPPORT_OIDC_CLIENT_ID=rag-support
SUPPORT_OIDC_CLIENT_SECRET=<client-secret-from-identity-provider>
SUPPORT_OIDC_CALLBACK_URL=https://support.example.org/v1/auth/oidc/callback
SUPPORT_OIDC_FRONTEND_URL=https://support.example.org
SUPPORT_OIDC_LABEL=Корпоративный вход
SUPPORT_COOKIE_SECURE=true
SUPPORT_OIDC_ALLOW_HTTP_DEVELOPMENT=false
SUPPORT_LOCAL_LOGIN_ENABLED=true
```

Callback должен быть зарегистрирован у IdP без wildcard. Разрешённый frontend
origin добавьте в `SUPPORT_CORS_ORIGINS`. Провайдер включается независимо от LLM
и embedding-профиля. После изменения конфигурации перезапустите API и workers.
Локальный вход можно отключить через `SUPPORT_LOCAL_LOGIN_ENABLED=false` после
проверки корпоративного входа и назначения администратора.

Дополнительные параметры находятся в `web.oidc`: scopes, algorithms,
token_auth_method (`client_secret_post`, `client_secret_basic`, `none`),
roles_claim, role_mapping и endpoint_origins. Если discovery публикует endpoints
других доменов, добавьте их точные HTTPS origin в endpoint_origins. Внутренний
`server_url` используется только для Docker-запросов к тому же issuer;
публичные адреса authorization/callback остаются доступными браузеру.
Пример начального назначения роли инженера:

```yaml
web:
  oidc:
    roles_claim: realm_access.roles
    role_mapping:
      support-engineer: [engineer]
    default_roles: [viewer]
```

Локальный Keycloak подготовлен отдельным Compose-профилем `identity`.
Крупный образ скачивается только по команде пользователя:

```powershell
pwsh -File scripts/start_identity.ps1 -Backend docker -DownloadImage
```

Скрипт сохраняет случайные credentials в игнорируемом `.env`, импортирует локальный
realm `rag`, ждёт discovery, включает OIDC и пересобирает/перезапускает API и workers.
Имя/пароль демо-инженера находятся в `KEYCLOAK_DEMO_USERNAME` и
`KEYCLOAK_DEMO_PASSWORD`; они не печатаются в логи. Управление IdP открывается на
`http://127.0.0.1:8090` и использует отдельные `KEYCLOAK_ADMIN_USER` /
`KEYCLOAK_ADMIN_PASSWORD`. `start-dev` и HTTP предназначены только для локального
демо; приложение в Docker по-прежнему хранит свои аккаунты/сессии в PostgreSQL.
При повторном запуске существующий realm не перезаписывается. Изменённый secret
нужно согласовать с настройками client у IdP, а не удалять volume.
Скрипт точечно дополняет отсутствующие имя/email демо-инженера через admin API,
чтобы Keycloak не задерживал первый вход на `VERIFY_PROFILE`. Заполненные поля,
роли, пароль и required actions не перезаписываются; email с доменом `.invalid`
используется только для локального демо, письма не отправляются.
Если IdP уже работает, отдельно выполнить эту идемпотентную настройку можно так:

```powershell
python scripts/configure_identity.py --sync-profile
```

Для host API вместо Docker используйте `-Backend host` и затем перезапустите
свою команду `rag-support --config ...`.

Назначение новых файлов:

| Файл | Назначение |
| --- | --- |
| `src/agent_app/service/oidc.py` | Discovery, серверный обмен code, проверка ID token и выдача локальной сессии. |
| `src/agent_app/service/accounts.py` | Аккаунты, external identities, сроки, лимиты и отзыв сессий, смена пароля. |
| `src/agent_app/service/browser_auth.py` | Browser login/logout, собственные сессии и защищённые admin-маршруты. |
| `src/agent_app/service/web_config.py` | Явная конфигурация OIDC, session TTL/idle и защита production cookie. |
| `frontend/src/pages/AccountPage.vue` | Профиль, устройства, смена пароля и выход со всех устройств. |
| `frontend/src/pages/UsersPage.vue`, `frontend/src/features/users/` | Административные формы, API-запросы и ограничения собственного аккаунта. |
| `frontend/src/features/auth/store.ts` | Восстановление cookie, CSRF, server expiry и очистка клиентских данных. |
| `config/identity/rag-realm.json` | Локальный realm/client и role mapper Keycloak, без сохранённых credentials. |
| `scripts/configure_identity.py`, `scripts/start_identity.ps1` | Подготовка `.env` и самостоятельный запуск локального IdP. |
| `scripts/check_browser_access.py` | Реальная HTTP/браузерная проверка RBAC, CSRF, owner scope, смены пароля и отзыва сессий. |
| `tests/test_oidc_auth.py`, `tests/test_web_session_management.py`, `tests/test_auth_log_filter.py` | Подпись/claims/state/binding, изоляция сессий, отзыв и защита access logs. |
| `tests/test_identity_setup.py` | Дополнение отсутствующих полей демо-профиля без изменения существующих данных и защитных действий IdP. |

SQL-транзакции OIDC и browser-сессии работают между несколькими API workers.
Authorization code/state удаляются из Uvicorn access logs; диагностические
события не содержат токенов, паролей или ответов провайдера. Срок хранения логов
остаётся не более 30 дней. Служебные OIDC start/callback также исключены из
автотрейсинга OpenTelemetry: полный URL с code/state не отправляется в Jaeger.
Остальные API-маршруты продолжают трассироваться. RBAC, CSRF и owner scope
проверяются на сервере.
Спецификация: [OIDC Code Flow](https://openid.net/specs/openid-connect-core-1_0.html#CodeFlowAuth),
[PyJWT](https://pyjwt.readthedocs.io/en/stable/usage.html),
[Keycloak containers](https://www.keycloak.org/server/containers),
[импорт realm](https://www.keycloak.org/server/importExport),
[Keycloak Admin REST API](https://www.keycloak.org/docs-api/latest/rest-api/index.html#_users_resource).

Проверить уже поднятые API и Vite, без LLM/embedding-вызовов:

```powershell
python scripts/check_browser_access.py --browser-url http://127.0.0.1:5173
```

Скрипт создаёт временные локальные аккаунты через `SUPPORT_SERVICE_API_KEY`,
проверяет запрет чужого устройства, CSRF, пароль и logout всех сессий, затем
блокирует проверочные аккаунты. Отчёт сохраняется в `data/agent/browser-access-report.json`.
После запуска локального Keycloak можно дополнительно проверить настоящий OIDC-вход:

```powershell
python scripts/check_browser_access.py --browser-url http://127.0.0.1:5173 --oidc
```

Имя и пароль демо-инженера скрипт читает из `.env`; передавать их в командной строке
не требуется. Браузер проходит переход к Keycloak, вход и callback, проверяет
корпоративную сессию, права инженера и отзыв cookie после выхода на desktop и mobile.
Секреты не включаются в отчёт или браузерные артефакты. Ошибка проверки сохраняет
`passed=false` и возвращает ненулевой exit code. Отдельные OIDC unit-тесты проверяют
подпись, claims и одноразовый state с контролируемым HTTP-провайдером.

Для обычной работы откройте `http://127.0.0.1:5173/login` и нажмите **Войти через
Keycloak**. В форме IdP используйте `KEYCLOAK_DEMO_USERNAME` и `KEYCLOAK_DEMO_PASSWORD`
из `.env`. После входа экран **Учётная запись** показывает профиль, роли и сессии.
Пользователь демо имеет роль `engineer`, а не администратора: управление аккаунтами
ему недоступно. Локальный администратор приложения создаётся командой `rag-web create-user`
из инструкции выше; Keycloak admin и администратор приложения — разные учётные записи.
Вход через Keycloak не меняет выбранные LLM/embeddings и не вызывает их API.

Операции и их состояния сохраняются в SQLite на host или общей PostgreSQL в Docker.
Worker исполняет subprocess только из зарегистрированных backend-профилей
`config/web_operations.yaml`: браузер не может передать shell-команду или путь к
конфигу, а редактируемые параметры ограничены разрешёнными числовыми/булевыми полями.
При постановке backend валидирует параметры штатной Pydantic-схемой и сохраняет
неизменяемый snapshot профиля, итоговой конфигурации и suite. Последующее изменение
YAML не меняет уже поставленную операцию. Точные профили, их параметры, цепочки входов
и ограничения зафиксированы в
[контракте frontend-сценариев](docs/frontend_scenarios.md#замороженный-контракт-операций).
Web-индексация публикует данные в общую коллекцию базы знаний и всегда выполняется
инкрементально: `recreate_collection=false` и `prune_stale_points=false` задаются
worker принудительно.
Отмена и журналы доступны через API; execution logs удаляются через 30 дней.
Наличие профиля не гарантирует capability. Текущий Docker image не содержит
`unstructured` и `llama_index`, поэтому `prepare` и оба `chunk-*` имеют
`worker_ready=false`. Для остальных профилей heartbeat текущего образа проходит
package-level проверку, но модели, данные и provider keys валидируются уже при
выполнении операции. Для host worker полного конвейера установите полные зависимости
из `requirements.txt`. Большие модели и датасеты автоматически не загружаются.

Docker-сервис `web-worker` включается отдельным профилем `web-operations`, использует
общую с API PostgreSQL и разделяемые volumes `web_data`/`logs_data`:

```powershell
docker compose --profile web-operations build support-agent web-worker
docker compose --profile web-operations up -d --force-recreate support-agent web-worker
docker compose --profile web-operations logs -f web-worker
```

Первого администратора Docker нужно создавать внутри `support-agent`, чтобы аккаунт
попал в общую PostgreSQL, а конфигурация точно совпала с API:

```powershell
docker compose exec support-agent sh -c 'rag-web --config "$SUPPORT_AGENT_CONFIG" create-user admin --name "Администратор" --role admin'
```

Host-команда выше пишет в SQLite host-профиля и не создаёт пользователя в Docker
PostgreSQL.

Для полного prepare/chunk на host запускайте worker вместе с host API-профилем и тем
же корнем путей. Смешивать host worker с Docker API только через общую PostgreSQL
нельзя: сохранённые в snapshot host- и container-пути различаются.

По умолчанию web-контур ограничивает загрузку 20 МиБ, выполнение операции одним часом,
100 одновременно ожидающими/выполняемыми операциями и lease worker в 60 секунд.
Фактические значения публикуются backend; frontend не должен дублировать их
константами.

Проверить уже запущенные API и настоящий worker без LLM и embeddings:

```powershell
python scripts/check_web_integrations.py --base-url http://127.0.0.1:8000
```

Дополнительная проверка входа через поднятый Vite запускает Playwright:

```powershell
python scripts/check_web_integrations.py `
  --base-url http://127.0.0.1:8000 `
  --browser-url http://127.0.0.1:5173
```

Скрипт проверяет login, cookie/CSRF, пользовательские ресурсы, отзыв временного
аккаунта и реальный `tuning-inspect` через постоянный SQL worker. Он не вызывает LLM;
временные аккаунты в `finally` деактивируются. Требуется
`SUPPORT_SERVICE_API_KEY` из `.env`, а для browser-варианта также установленные
frontend-зависимости.

## Сценарии support-агента

Запустить десять сценариев на выбранной LLM:

```powershell
rag-agent `
  --config config/support_agent_openai.yaml `
  --scenarios-config config/support_scenarios.yaml `
  --run-scenarios `
  --json
```

Сценарии проверяют knowledge search, runbook, log analysis, session memory, incidents, diagnostic checklist, secret guard, отсутствие знаний и loop guard. Критерии `require_retrieval`, `require_retrieval_success` и `require_citations` проверяют структурированный результат, а не только слова в ответе.

## Тестирование

Полный локальный набор без внешних API:

```powershell
python -m pytest -q
python -m ruff check src tests scripts
python -m ruff format --check src tests scripts
```

Покрыты:

- query embedding contract, Qdrant retrieval, context budget и citations;
- интеграция retrieval в `AgentResponse`;
- user isolation memory и incidents;
- secret redaction и log analysis;
- FastAPI auth, chat, SSE, sessions, readiness и metrics;
- существующие preparation, chunking, embeddings, Qdrant, agent loop guard и fine-tuning reports.

Docker-проверка:

```powershell
docker compose config --quiet
docker compose build
docker compose up -d postgres qdrant
docker compose --profile indexing run --rm indexer
docker compose up -d support-agent
```

Базовые образы Python и Qdrant закреплены по version tag и digest, а прямые зависимости service image - точными версиями в `requirements-service.txt`.

## Ограничения

- Host-профили с SQLite рассчитаны на один API worker. Docker-профили используют общий PostgreSQL и допускают `service.workers > 1`; `rag-support` запускает каждый Uvicorn worker через app factory с тем же абсолютным конфигом.
- PostgreSQL и Qdrant опубликованы только на loopback; для внешнего production deployment нужны TLS, управляемые credentials, backup policy и сетевой ingress.
- Embedded Qdrant используется только при локальном запуске одним процессом. Docker использует отдельный Qdrant server.
- Local Qwen загружается один раз на процесс. Запуск Transformers с Intel Arc XPU надёжнее выполнять на Windows host; passthrough Intel XPU в Linux Docker требует отдельного Intel GPU runtime и не включён в базовый Compose.
- SSE endpoint отдаёт события этапов и готовый результат, но не выполняет token-by-token streaming конкретного LLM provider.
- API key обеспечивает доступ к сервису, но не заменяет полноценную корпоративную идентификацию пользователя. `user_id` должен поступать из доверенного gateway при production deployment.

# Введение в ИИ-агентов и мультиагентные системы

Этот модуль продолжает существующий MVP-агент и добавляет supervisor-архитектуру, в которой координатор декомпозирует запрос, передаёт задания профильным агентам, собирает результаты, выполняет критическую проверку и формирует общий ответ. Отдельный проект не создаётся: реализация находится в `src/agent_app/multi_agent/`, а существующие LLM, RAG, tools, память, FastAPI и MLflow переиспользуются.

Обычный вызов LLM получает сообщения и возвращает продолжение. ИИ-агент дополнительно управляет состоянием, выбирает tools, использует память, проверяет условия переходов и завершения. Мультиагентная система добавляет явные роли, делегирование, протокол сообщений и контроль общего бюджета.

## Файлы раздела

| Файл                                                                      | Назначение                                                                                                |
| ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `config/multi_agent_openai.yaml`                                          | Host supervisor и все роли на OpenAI.                                                                     |
| `config/multi_agent_gigachat.yaml`                                        | Host supervisor и роли на GigaChat.                                                                       |
| `config/multi_agent_local.yaml`                                           | Host multi-agent на локальной Qwen с последовательной защитой XPU.                                        |
| `config/multi_agent_mixed.yaml`                                           | Host routing разных ролей между OpenAI, GigaChat и local Qwen.                                            |
| `config/multi_agent_docker_openai.yaml`                                   | Docker/Celery вариант OpenAI multi-agent.                                                                 |
| `config/multi_agent_docker_gigachat_openai_embeddings.yaml`               | Docker GigaChat с OpenAI RAG contract.                                                                    |
| `config/multi_agent_docker_gigachat_local_embeddings.yaml`                | Docker GigaChat с local E5 RAG contract.                                                                  |
| `config/multi_agent_docker_local.yaml`                                    | Docker local Qwen/local E5 вариант.                                                                       |
| `config/multi_agent_docker_mixed.yaml`                                    | Docker смешанный per-role LLM routing.                                                                    |
| `config/multi_agent_docker_openai_observability.yaml`                     | OpenAI multi-agent Docker preset с OpenTelemetry.                                                         |
| `config/multi_agent_docker_gigachat_openai_embeddings_observability.yaml` | GigaChat/OpenAI-vectors multi-agent preset с OpenTelemetry.                                               |
| `config/multi_agent_docker_gigachat_local_embeddings_observability.yaml`  | GigaChat/local-vectors multi-agent preset с OpenTelemetry.                                                |
| `config/multi_agent_docker_local_observability.yaml`                      | Local Qwen/local E5 multi-agent preset с OpenTelemetry.                                                   |
| `config/multi_agent_docker_mixed_observability.yaml`                      | Смешанный per-role provider preset с OpenTelemetry.                                                       |
| `config/multi_agent_scenarios.yaml`                                       | Набор single-vs-multi сравнений качества, latency и стоимости.                                            |
| `src/agent_app/multi_agent/__init__.py`                                   | Экспортирует runtime, models и protocol API.                                                              |
| `src/agent_app/multi_agent/models.py`                                     | Типизированные run state, plan, task, role result, message, lifecycle и response contracts.               |
| `src/agent_app/multi_agent/bus.py`                                        | In-process request-response/pub-sub message bus с correlation IDs.                                        |
| `src/agent_app/multi_agent/decomposition.py`                              | Rule/hybrid/LLM декомпозиция запроса на ограниченный план подзадач.                                       |
| `src/agent_app/multi_agent/roles.py`                                      | Role registry, цели, инструкции, tool allowlists и capability matching.                                   |
| `src/agent_app/multi_agent/llm_routing.py`                                | Создаёт и кэширует выбранную LLM отдельно для каждой роли.                                                |
| `src/agent_app/multi_agent/lifecycle.py`                                  | Фиксирует последовательность состояний и проверяет допустимые переходы.                                   |
| `src/agent_app/multi_agent/persistence.py`                                | LangGraph checkpoints в PostgreSQL либо local SQLite и восстановление истории user/session.                |
| `src/agent_app/multi_agent/graph.py`                                      | Supervisor StateGraph: decompose, dispatch, review, retry и synthesize.                                   |
| `src/agent_app/multi_agent/runtime.py`                                    | Фасад ask/compare, shared resources, persistence, export и tracking.                                      |
| `src/agent_app/multi_agent/evaluation.py`                                 | Считает single-vs-multi критерии, latency, tool/role coverage.                                            |
| `src/agent_app/multi_agent/exporting.py`                                  | Сохраняет run JSON, messages JSONL, plans и comparison reports.                                           |
| `src/agent_app/multi_agent/tracking.py`                                   | Записывает multi-agent параметры, usage и артефакты в MLflow.                                             |
| `src/agent_app/currency.py`                                               | Получает официальный курс ЦБ РФ, учитывает номинал валюты, кэширует снимок и переводит API-расходы в RUB. |
| `src/agent_app/multi_agent/usage.py`                                      | Извлекает token usage, считает provider cost в валюте тарифа и добавляет сопоставимый RUB-эквивалент.     |
| `src/agent_app/multi_agent/protocols/__init__.py`                         | Экспортирует A2A/MCP/ACP simulation adapters.                                                             |
| `src/agent_app/multi_agent/protocols/a2a.py`                              | Строит Agent Card и A2A request handler поверх runtime.                                                   |
| `src/agent_app/multi_agent/protocols/mcp.py`                              | Публикует собственный MCP server с безопасным набором tools.                                              |
| `src/agent_app/multi_agent/protocols/acp.py`                              | Legacy ACP-to-A2A compatibility adapter.                                                                  |
| `src/agent_app/multi_agent/protocols/simulation.py`                       | Воспроизводит упрощённый обмен request-response и pub-sub без внешнего сервера.                           |
| `src/agent_app/service/app.py`                                            | Монтирует Agent Card, A2A и MCP endpoints в общий FastAPI-сервис.                                         |
| `tests/test_multi_agent_core.py`                                          | Проверяет роли, decomposition, lifecycle, bus, protocols и limits.                                        |
| `tests/test_multi_agent_configs.py`                                       | Проверяет все provider/mixed presets и per-role routing.                                                  |
| `tests/test_multi_agent_runtime.py`                                       | Проверяет end-to-end runtime, export, recovery и comparison.                                              |
| `tests/test_multi_agent_service.py`                                       | Проверяет A2A/MCP/multi-agent HTTP contracts.                                                             |
| `tests/test_currency_conversion.py`                                       | Проверяет XML ЦБ РФ, номинал, кэш, fail-open и mixed-currency aggregation.                                |

## Выбор фреймворка мультиагентной оркестрации

В проекте используется [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview): это низкоуровневый runtime для явного графа состояний, ветвлений, циклов, долговременного выполнения и интеграции с LangChain tools. Такой уровень контроля подходит инженерному агенту, потому что переходы `decompose -> dispatch -> review -> synthesize`, лимиты повторов и аварийное завершение должны быть видны в коде и тестироваться отдельно.

| Фреймворк                                                                                   | Архитектурная модель                                           | Оркестрация и состояние                                                       | Интеграция tools                                                                    | Когда уместен                                                                                     |
| ------------------------------------------------------------------------------------------- | -------------------------------------------------------------- | ----------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| LangGraph                                                                                   | Граф узлов и переходов над типизированным state                | Явные ветвления, циклы, параллельные ветви, checkpointing и human-in-the-loop | LangChain tools или собственные узлы; выбор и права доступа контролирует приложение | Когда критичны предсказуемые переходы, восстановление и точный контроль выполнения                |
| [CrewAI](https://docs.crewai.com/en/introduction)                                           | Ролевые команды `Crews` внутри управляемых `Flows`             | Готовые sequential/hierarchical процессы и event-driven flows                 | Tools назначаются агентам и командам; поддерживается MCP                            | Когда важнее быстро описать роли, задачи и совместную работу на высоком уровне                    |
| [AutoGen](https://microsoft.github.io/autogen/stable/user-guide/core-user-guide/index.html) | Stateful agents и actor-подобный асинхронный обмен сообщениями | Event-driven runtime, request-response и распределённое выполнение            | Tools, workbench, code executor и расширяемые model clients                         | Когда система строится вокруг диалогов агентов, событий и последующего распределённого исполнения |

CrewAI и AutoGen не являются зависимостями проекта: таблица нужна для архитектурного выбора, а не для одновременного использования нескольких orchestration runtime. Текущая реализация опирается на `StateGraph`, собственную типизированную шину сообщений, Pydantic-контракты, role-based tool allowlists и отдельные LLM-маршруты. Возможности persistence и conversational memory в LangGraph требуют явно настроенного checkpointer; сам факт использования `StateGraph` не сохраняет состояние между HTTP-запросами. Подробнее: [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence).

## Архитектура и жизненный цикл

Реализованные роли:

- `coordinator` - определяет подзадачи, собирает отчёты и отвечает пользователю;
- `knowledge_agent` - выполняет online RAG и сохраняет citations;
- `diagnostics_agent` - анализирует логи и строит диагностический чек-лист;
- `incident_agent` - работает только с памятью и инцидентами текущего `user_id`;
- `tool_agent` - выполняет разрешённые внешние API, файловые и вычислительные tools;
- `critic_agent` - ищет противоречия, неподтверждённые утверждения и ошибки tools.

Жизненный цикл запуска фиксируется как проверяемая цепочка:

```mermaid
flowchart TB
    Request["Запрос пользователя"] --> Coordinator["Coordinator"]
    Coordinator --> Decompose["Декомпозиция и назначение ролей"]
    Decompose --> Dispatch["AsyncMessageBus: dispatch"]
    Dispatch --> Knowledge["Knowledge agent"]
    Dispatch --> Diagnostics["Diagnostics agent"]
    Dispatch --> Incident["Incident agent"]
    Dispatch --> ToolAgent["Tool agent"]
    Knowledge --> Review["Critic: reviewing"]
    Diagnostics --> Review
    Incident --> Review
    ToolAgent --> Review
    Review -- "failed / timed_out и лимиты не исчерпаны" --> Dispatch
    Review -- "проверка завершена" --> Synthesize["Coordinator: synthesize"]
    Synthesize --> Response["Ответ, citations, usage и artifacts"]
```

Из `reviewing` повторно делегируются только задачи со статусом `failed` или `timed_out`. Недопустимые переходы отклоняются, а retry ограничен `max_rounds` и общим `max_delegations`, поэтому цикл не может стать бесконечным. Каждый запуск также ограничен `max_tasks`, `task_timeout_seconds`, TTL сообщений и резервируемым перед LLM-вызовом `token_budget`. Для локального Qwen выполнение принудительно остаётся последовательным, даже если в YAML выбран `parallel`: это предотвращает конкурирующие вызовы одной модели на XPU.

Декомпозиция использует четыре capabilities:

- `knowledge_retrieval` для документации, процедур и runbook;
- `technical_diagnostics` для ошибок, логов, timeout и OOM;
- `incident_context` для памяти, сессии и incident state;
- `tool_execution` для явного function calling внешних, файловых и вычислительных tools.

В режиме `rules` маршрутизация детерминирована. `hybrid` сначала применяет правила и обращается к LLM только для незнакомого запроса. `llm` использует structured JSON-планировщик и затем валидирует capabilities по registry. Простому вопросу разрешено не создавать ни одной specialist-задачи: координатор отвечает напрямую и не создаёт искусственную multi-agent стоимость.

## Обмен сообщениями

`AsyncMessageBus` поддерживает:

- request-response между координатором и специалистом;
- publish-subscribe для lifecycle events;
- `message_id`, `correlation_id` и `causation_id`;
- TTL, timeout, дедупликацию и idempotent response cache;
- dead-letter журнал для недоставленных и просроченных сообщений.

Агенты передают структурированные задания, наблюдения, результаты tools и artifacts. Скрытые рассуждения модели между агентами не сохраняются и не экспортируются.

Локальная симуляция не вызывает LLM или внешние API:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --simulate-protocols `
  --json
```

Команда показывает request-response, публикацию события, журнал шины и преобразование legacy ACP message в A2A message.

## A2A, MCP и ACP

```mermaid
flowchart LR
    ExternalAgent["Внешнее агентное приложение"] -- "A2A" --> Support["Support multi-agent API"]
    LegacyACP["Legacy ACP message"] --> Adapter["ACP to A2A adapter"]
    Adapter --> Support

    subgraph Application["Приложение проекта"]
        Support --> MCPClient["MCP client manager"]
        OwnMCP["Собственный MCP server"]
    end

    MCPClient -- "stdio или Streamable HTTP" --> ExternalMCP["Внешние MCP servers"]
    ExternalMCPClient["Внешний MCP client"] -- "MCP" --> OwnMCP
```

A2A используется для взаимодействия независимых агентных приложений. Реализация основана на официальном `a2a-sdk==1.1.2` и предоставляет:

- Agent Card: `GET /.well-known/agent-card.json`;
- JSON-RPC: `POST /a2a`;
- HTTP+JSON REST binding под `/a2a/v1`;
- асинхронные persistent tasks: `SendMessage` сразу возвращает `submitted`, а состояние и
  результат читаются через `GetTask`/`ListTasks`;
- PostgreSQL-хранилище task state в Docker или SQLite на host с owner scope, TTL, лимитом записей и общей видимостью для
  нескольких Uvicorn workers;
- owner-scoped отмену ещё не начатой задачи, пагинацию с непрозрачным page token, messages и artifacts;
- `A2A-Version: 1.0` и официальный protobuf/JSON contract.

`metadata.userId` не является доверенным: для обычного JWT он обязан совпадать с `sub`.
Только роли `admin` и `service` могут выполнять запрос от имени другого пользователя.
Аналогично `GetTask`, `ListTasks` и `CancelTask` не раскрывают чужие задачи. Суммарный
текст всех message parts проверяется по `service.request_max_chars` до сохранения задачи.
Отмена разрешена только в состоянии `submitted`: Python не может безопасно остановить
уже начатый синхронный provider/tool-вызов в другом потоке, поэтому попытка отмены
`working`-задачи возвращает unsupported operation и не скрывает продолжающиеся расходы
или побочные действия ложным статусом `cancelled`.

Пример A2A JSON-RPC-запроса:

```powershell
$body = @{
  jsonrpc = "2.0"
  id = "request-1"
  method = "SendMessage"
  params = @{
    message = @{
      messageId = "message-1"
      contextId = "incident-42"
      role = "ROLE_USER"
      parts = @(@{ text = "Найди runbook и диагностируй timeout." })
      metadata = @{
        userId = "engineer-1"
        sessionId = "incident-42"
      }
    }
  }
} | ConvertTo-Json -Depth 10

$apiKey = (
  Get-Content .env |
  Where-Object { $_ -match '^SUPPORT_SERVICE_API_KEY=' } |
  Select-Object -First 1
) -replace '^SUPPORT_SERVICE_API_KEY=', ''

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/a2a `
  -Headers @{
    "A2A-Version" = "1.0"
    "X-API-Key" = $apiKey
  } `
  -ContentType "application/json" `
  -Body $body
```

Из результата сохраните `result.task.id`, затем опрашивайте ту же `/a2a` операцией
`GetTask`, пока `status.state` не станет `TASK_STATE_COMPLETED` или
`TASK_STATE_FAILED`. `ListTasks` принимает `pageSize` и возвращаемый `nextPageToken`.
Для deployment за reverse proxy задайте внешний адрес в `.env`, например
`SUPPORT_PUBLIC_BASE_URL=https://agents.example.org`; именно он публикуется в Agent Card
вместо bind-address `0.0.0.0`/локального адреса контейнера.

Для Docker preset дополнительно передаётся `X-API-Key`. Agent Card остаётся публичной discovery-информацией и не содержит credentials или внутренних prompts.

MCP предназначен не для agent-to-agent делегирования, а для стандартизованного доступа к tools, resources и prompts. Официальный `mcp==1.30.0` используется в двух направлениях:

- собственный MCP-сервер проекта смонтирован на `/mcp/` и предоставляет безопасные tools `analyze_log_fragment`, `build_diagnostic_checklist` и resource `agent://roles`;
- MCP-клиент проекта подключает внешние серверы по `stdio` или Streamable HTTP, обнаруживает их tools и передаёт разрешённые инструменты single-agent и multi-agent runtime.

Произвольный shell, память пользователя и incident mutation через собственный MCP-сервер не экспортируются. Для внешних серверов обязательно задаётся доверенный endpoint/command, а `tool_allowlist` ограничивает доступные агенту операции. Application-код по-прежнему использует `httpx2`; обычный `httpx` устанавливается только как транзитивная зависимость официальных A2A/MCP SDK.

Пример внешнего локального MCP-сервера, запускаемого как дочерний процесс:

```yaml
tools:
  mcp_servers:
    - name: filesystem
      transport: stdio
      command: npx
      args: ["-y", "@modelcontextprotocol/server-filesystem", "C:/work/docs"]
      cwd: .
      required: false
      tool_allowlist: ["read_file", "list_directory"]
      tool_prefix: external_fs
      timeout_seconds: 30
      max_output_chars: 12000
```

`stdio`-сервер наследует только безопасные системные переменные, которые отбирает официальный MCP SDK. Поле `env` задаёт несекретные значения, а `env_from_host` перечисляет имена переменных с credentials, которые нужно безопасно взять из `.env` или окружения, не записывая значения в YAML. Для каждого включённого сервера `tool_allowlist` обязателен; значение `["*"]` явно разрешает все опубликованные сервером tools и подходит только для полностью доверенного endpoint.

Пример удалённого Streamable HTTP endpoint:

```yaml
tools:
  mcp_servers:
    - name: company_docs
      transport: streamable_http
      url: https://mcp.example.org/mcp
      required: true
      verify_ssl: true
      headers:
        Accept-Language: ru
      header_env:
        Authorization: COMPANY_MCP_AUTHORIZATION
      tool_allowlist: ["search_docs", "get_document"]
      tool_prefix: company
      timeout_seconds: 30
```

В этом примере `.env` содержит уже готовое значение заголовка, например `COMPANY_MCP_AUTHORIZATION=Bearer ...`. `required: true` запрещает запуск с недоступной обязательной интеграцией; необязательный сервер записывает ошибку в readiness и не блокирует остальные tools. Имена, доступные LLM, получают префикс: `company_search_docs`, `company_get_document`. Это предотвращает коллизии между локальными и внешними инструментами.

Проверить discovery без вызова LLM:

```powershell
rag-agent --config config/multi_agent_openai.yaml --list-mcp-tools
```

После сохранения показанной выше секции в собственный конфиг можно
детерминированно вызвать внешний tool без LLM:

```powershell
rag-agent `
  --config <config-with-company-mcp.yaml> `
  --call-mcp-tool company_search_docs `
  --mcp-arguments '{"query":"регламент сброса пароля"}'
```

После discovery внешние tools автоматически входят в общий registry. Если `tools.enabled` непустой, prefixed-имена внешних tools нужно добавить и в этот список. Для multi-agent режима их дополнительно нужно назначить конкретной роли через `multi_agent.role_tool_allowlists`, иначе specialist не получит инструмент. Состояние подключений, список tools и ошибки необязательных серверов доступны в поле `external_mcp` ответа `/ready`.

При запуске агента в Docker команда `stdio`-сервера и её runtime должны существовать внутри image; например, `npx` потребует отдельного Node.js-слоя в Dockerfile. Для MCP-сервера, запущенного на Windows host, из контейнера используйте Streamable HTTP URL с `host.docker.internal` вместо `127.0.0.1`. Для сервера из того же Compose укажите DNS-имя его service.

ACP официально объединён с A2A под Linux Foundation, поэтому новый отдельный ACP server не создаётся. Это зафиксировано в [репозитории ACP](https://github.com/i-am-bee/acp) и в [официальном объявлении команды ACP](https://github.com/orgs/i-am-bee/discussions/5). `ACPProtocolAdapter` оставлен как учебный legacy-adapter: он показывает старый envelope и его преобразование в актуальный A2A message. Актуальные спецификации: [A2A](https://a2a-protocol.org/latest/specification) и [MCP](https://modelcontextprotocol.io/specification/latest).

## Конфигурация и запуск

Явные host-конфиги:

| Конфиг                             | Chat LLM                           | Retrieval         | Выполнение specialists          |
| ---------------------------------- | ---------------------------------- | ----------------- | ------------------------------- |
| `config/multi_agent_openai.yaml`   | OpenAI                             | OpenAI embeddings | parallel                        |
| `config/multi_agent_gigachat.yaml` | GigaChat                           | локальный E5      | parallel                        |
| `config/multi_agent_local.yaml`    | локальный Qwen                     | локальный E5      | sequential                      |
| `config/multi_agent_mixed.yaml`    | OpenAI + GigaChat + локальный Qwen | OpenAI embeddings | sequential из-за локальной роли |

Общие лимиты, протоколы и параметры MLflow находятся в `config/profiles/support/multi_agent.yaml`. Provider-presets переопределяют только время ожидания, режим выполнения, каталог артефактов и имя эксперимента; копии общего блока по YAML-файлам не расходятся.

### Отдельная LLM для каждой роли

По умолчанию все роли используют общий `agent` из выбранного support-конфига. Для произвольного назначения моделей создаются именованные `multi_agent.llm_profiles`, после чего `multi_agent.role_llm_profiles` связывает профиль с ролью. Поддерживаются роли `planner`, `knowledge_agent`, `diagnostics_agent`, `incident_agent`, `critic_agent` и `coordinator`; каждый профиль может использовать `openai`, `gigachat` или `local` и все параметры соответствующего `AgentConfig`.

```yaml
multi_agent:
  llm_profiles:
    openai_coordination:
      provider: openai
      model: gpt-5.4-nano
      max_new_tokens: 350
      input_cost_per_million: 0.20
      output_cost_per_million: 1.25
      currency: USD
    gigachat_review:
      provider: gigachat
      model: GigaChat-3-Ultra
      gigachat_model_priority:
        - GigaChat-3-Ultra
        - GigaChat-2-Max
        - GigaChat-2-Pro
        - GigaChat-2-Lite
      gigachat_base_url: https://api.giga.chat/v1
      input_cost_per_million: 65.0
      output_cost_per_million: 65.0
      currency: RUB
      gigachat_auth_key_env: GIGACHAT_AUTH_KEY
    local_incidents:
      provider: local
      model: data/models/hf/Qwen2.5-1.5B-Instruct
      input_cost_per_million: 0.0
      output_cost_per_million: 0.0
      currency: RUB
      local_device: auto
      local_files_only: true
  role_llm_profiles:
    planner: openai_coordination
    coordinator: openai_coordination
    critic_agent: gigachat_review
    incident_agent: local_incidents
```

Готовая карта находится в `config/profiles/support/multi_agent_llm_mixed.yaml` и переиспользуется host-конфигом `config/multi_agent_mixed.yaml` и Docker-конфигом `config/multi_agent_docker_mixed.yaml`. Роли без записи в `role_llm_profiles` используют базовую модель `agent`; один профиль, назначенный нескольким ролям, создаёт один LLM client и не дублирует локальную модель в памяти.

Запуск смешанной конфигурации:

```powershell
rag-agent `
  --config config/multi_agent_mixed.yaml `
  --multi-agent `
  --message "Проверь текущий инцидент, выполни диагностику и сформируй итог." `
  --user-id engineer-1 `
  --session-id incident-42 `
  --json
```

Для этого примера одновременно требуются `OPENAI_API_KEY`, `GIGACHAT_AUTH_KEY` и скачанный локальный Qwen. Если хотя бы одна назначенная роль использует `provider: local`, effective execution mode становится `sequential`, даже когда в YAML указано `parallel`: это защищает Intel Arc XPU от конкурентных генераций и лишнего расхода памяти. Chat LLM ролей не связана с моделью embeddings: существующая Qdrant collection продолжает использовать тот embedding-профиль, который задан в `rag_profile`, и пересчитывать vectors при смене role LLM не нужно.

Фактический маршрут каждой роли возвращается в `response.llm_routes`, сохраняется в `result.json` и `manifest.json`, отображается в `/ready` и передаётся в MLflow. Token budget остаётся общим для запуска, а стоимость каждого вызова считается по `input_cost_per_million`, `output_cost_per_million` и `currency` его профиля. Для ролей с базовым `agent` используются тарифы из `multi_agent.cost`.

Проверенная stable-комбинация сервисного слоя закреплена в `requirements-service.txt`:
FastAPI `0.139.2`, Starlette `1.3.1`, SSE-Starlette `3.4.11`, A2A SDK `1.1.2` и MCP SDK
`1.30.0` и MLflow `3.18.0`. Переход на Starlette 1.x устраняет известные уязвимости
ветки 0.52.x; совместимость подтверждается полным FastAPI/A2A/MCP/service test suite,
`pip check` и `pip-audit` для всех трёх requirements-файлов. Устаревший
`pytest-freezegun`, использовавший deprecated `distutils`, удалён: тесты времени используют
явные clocks/monkeypatch и не зависят от этого plugin. Docker использует те же точные
версии для воспроизводимости, а диапазоны совместимости заданы в `requirements.txt` и
`pyproject.toml`.

Сервисный профиль использует `cryptography==50.0.2`. Полный пайплайн использует
NLTK `3.10.4` или новее в пределах ветки 3.10. Проверка `pip-audit` запускается без
прежних исключений для MLflow, cryptography и NLTK.

В [официальной политике версий MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk/blob/main/VERSIONING.md) ветка 1.x обозначена как поддерживаемая для критических исправлений и исправлений безопасности. Проект использует `mcp>=1.30.0,<2`, чтобы получать эти исправления без смены интерфейсов. Переход на стабильный MCP 2 требует отдельной [миграции сервера и клиента](https://py.sdk.modelcontextprotocol.io/migration/).

Перед запуском должны существовать Qdrant collection и provider keys, требуемые базовым support-конфигом. Модуль не пересчитывает document embeddings.

Один multi-agent запрос:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --multi-agent `
  --message "В логах service desk есть timeout. Найди runbook и составь диагностику." `
  --user-id engineer-1 `
  --session-id incident-42 `
  --json
```

Вывести сохранённый результат по `run_id` без повторного вызова LLM:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --get-multi-agent-run <run_id> `
  --json
```

## Single-agent и multi-agent

Сравнение выполняет одинаковые запросы и отдельно сохраняет ответы обоих режимов. Single-agent всегда использует базовый `agent`; multi-agent использует карту ролей, поэтому в mixed-конфигурации сравнивается единый агент с составной системой моделей:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --compare-agents `
  --multi-agent-scenarios config/multi_agent_scenarios.yaml `
  --user-id comparison-user `
  --json
```

Сценарии проверяют простой запрос без лишней декомпозиции, RAG + диагностику, session/incident context и безопасный ответ при отсутствии знаний. Сравниваются:

- детерминированный quality score;
- наличие ожидаемых терминов и citations;
- количество LLM и tool calls;
- input/output tokens и доля оценённых tokens;
- latency;
- число выбранных агентов;
- стоимость и разница single vs multi.

Тарифы не зашиты в Python-код: воспроизводимые исходные значения находятся в YAML и могут быть изменены пользователем при смене модели или способа оплаты. `multi_agent.cost.input_cost_per_million`, `output_cost_per_million` и `currency` задают тариф базового `agent`, а одноимённые поля внутри `llm_profiles` - тариф конкретного маршрута. Для `gpt-5.4-nano` в OpenAI-профилях указаны `$0.20/$1.25` и `currency: USD` за 1 млн входных/выходных токенов. Для GigaChat-профиля значение `65.0/65.0` является настраиваемой оценкой: Ultra работает в freemium-режиме для физических лиц, а фактическая тарификация резервных Max, Pro и Lite зависит от договора и выбранной ступени. Перед эксплуатационным расчётом стоимости сверяйте YAML с [тарифами для физических лиц](https://developers.sber.ru/docs/ru/gigachat/tariffs/individual-tariffs) или [тарифами для юридических лиц](https://developers.sber.ru/docs/ru/gigachat/tariffs/legal-tariffs).

OpenAI-профиль мигрирован с deprecated `gpt-4.1-nano` на актуальный экономичный `gpt-5.4-nano`. Политика следующих миграций: сначала обновить alias и тарифы в профилях, затем выполнить unit/regression suite, live API smoke и сравнение сценариев; только после этого обновлять Docker release. Для экспериментов используется alias `gpt-5.4-nano`, а для воспроизводимого production baseline можно зафиксировать snapshot `gpt-5.4-nano-2026-03-17`. Актуальность alias, snapshot и цены проверяется по [официальной карточке GPT-5.4 nano](https://developers.openai.com/api/docs/models/gpt-5.4-nano).

Для любой стоимости не в RUB runtime автоматически получает официальный ежедневный курс с `https://www.cbr.ru/scripts/XML_daily.asp`, делит котировку на её `Nominal` и рассчитывает рублёвый эквивалент. Один снимок кэшируется на 12 часов и переиспользуется всеми вызовами текущего service runtime. Настройки находятся в общем support-профиле:

```yaml
currency_conversion:
  enabled: true
  cbr_daily_rates_url: https://www.cbr.ru/scripts/XML_daily.asp
  timeout_seconds: 10
  cache_ttl_seconds: 43200
  allow_stale_on_error: true
  fail_on_error: false
```

`cbr_daily_rates_url` валидируется и может указывать только на официальный HTTPS-домен `cbr.ru`. Если новый курс временно недоступен, допускается ранее успешно полученный снимок с `exchange_rate_stale: true`. Если снимка нет, исходная стоимость всё равно сохраняется, но `estimated_cost_rub` получает `null`, а причина попадает в `currency_conversion_errors`: система не подставляет выдуманный или захардкоженный курс. Для критичного batch-сценария можно включить `fail_on_error: true`.

В API, JSON-артефактах и MLflow сохраняются обе формы стоимости:

- `estimated_cost` и `estimated_cost_currency` - сумма и валюта конкретного или одновалютного запуска;
- `costs_by_currency` - исходные суммы отдельно по `USD`, `RUB` и другим валютам, поэтому mixed routing не складывает их напрямую;
- `estimated_cost_rub` - сопоставимая сумма в рублях;
- `exchange_rates_to_rub`, `exchange_rate_dates`, `exchange_rate_source` - курс, дата и официальный источник;
- `currency_conversion_errors` и `exchange_rate_stale` - полнота и актуальность конвертации.

Comparison report использует RUB для `cost_delta`, `total_single_cost`, `total_multi_cost` и одновременно сохраняет `total_*_costs_by_currency`. `LLMRouteInfo` содержит `cost_currency`, поэтому применённый тариф можно проверить для каждой роли.

Single-agent usage оценивается по базовой модели; multi-agent usage собирается из фактических provider metadata или воспроизводимой оценки каждого role-вызова. Comparison report хранит `llm_routes`, поэтому смешанные модели и валюты не маскируются одним названием.

## API и артефакты

Запустить API с мультиагентным конфигом:

```powershell
rag-support --config config/multi_agent_openai.yaml
```

Для Docker Compose в `.env` укажите один явный selector:

```dotenv
SUPPORT_AGENT_CONFIG=config/multi_agent_docker_openai.yaml
```

Допустимые Docker-presets:

| Конфиг                                                      | Chat LLM                           | Retrieval         |
| ----------------------------------------------------------- | ---------------------------------- | ----------------- |
| `config/multi_agent_docker_openai.yaml`                     | OpenAI                             | OpenAI embeddings |
| `config/multi_agent_docker_gigachat_openai_embeddings.yaml` | GigaChat                           | OpenAI embeddings |
| `config/multi_agent_docker_gigachat_local_embeddings.yaml`  | GigaChat                           | локальный E5      |
| `config/multi_agent_docker_local.yaml`                      | локальный Qwen                     | локальный E5      |
| `config/multi_agent_docker_mixed.yaml`                      | OpenAI + GigaChat + локальный Qwen | OpenAI embeddings |

Для смешанного Docker-сценария задайте в `.env`:

```dotenv
SUPPORT_AGENT_CONFIG=config/multi_agent_docker_mixed.yaml
```

После выбора preset запустите уже описанный Compose-сервис:

```powershell
docker compose up -d --build qdrant code-runner support-agent
docker compose logs -f support-agent
```

API доступен на `http://127.0.0.1:8000`, A2A - на `/a2a`, MCP - на `/mcp/`. Артефакты multi-agent запусков сохраняются в именованном volume `multi_agent_data`, а MLflow runs - в `mlruns_data`; оба набора не исчезают при пересоздании контейнера.

После запуска Swagger `http://127.0.0.1:8000/docs` содержит:

- `POST /v1/multi-agent/chat`;
- `POST /v1/multi-agent/compare`;
- `GET /v1/multi-agent/runs/{run_id}`;
- A2A JSON-RPC и REST routes;
- существующий `POST /v1/chat` как single-agent baseline.

Каждый запуск сохраняется в provider-specific `data/multi_agent/<provider>/<run_id>/`:

- `result.json` - ответ, задания, роли, LLM routes, quality и usage;
- `manifest.json` - краткий воспроизводимый контракт запуска, включая provider/model каждой роли;
- `messages.jsonl` - журнал доставки сообщений;
- `trace.jsonl` - lifecycle events;
- `dead_letters.jsonl` - ошибки доставки.

Сравнение сохраняется в `comparison-<run_id>/comparison.json`. MLflow получает quality, latency, tokens, tool/LLM calls, стоимость, число и ошибки заданий, количество использованных сообщений истории и факт применения summary. Каталог `data/multi_agent/` исключён из Git.

## Проверка модуля

Offline-тесты не вызывают OpenAI, GigaChat или OpenWeatherMap:

```powershell
python -m pytest `
  tests/test_multi_agent_core.py `
  tests/test_multi_agent_runtime.py `
  tests/test_multi_agent_service.py `
  tests/test_multi_agent_memory_and_tools.py `
  tests/test_filesystem_tools.py `
  tests/test_code_runner.py `
  -q
```

Они проверяют lifecycle, декомпозицию, role-based маршрутизацию OpenAI/GigaChat/local LLM без внешних вызовов, request-response/pub-sub, дедупликацию, timeout/dead letters, собственные MCP tools, подключение и вызов внешнего MCP stdio tool, ACP→A2A, supervisor runtime, comparison report, Swagger, Agent Card и реальный A2A `SendMessage`.

Ограничения текущего учебного модуля:

- message bus работает внутри одного процесса и имеет интерфейс для будущей замены на Redis/NATS;
- A2A streaming и push notifications явно возвращают unsupported operation;
- собственный MCP endpoint экспортирует только stateless безопасные tools, а внешние MCP tools доступны только после явной настройки сервера и allowlist;
- оценка качества основана на фиксированных критериях, а не на скрытом LLM judge;
- multi-agent полезен для декомпозируемых задач, но для простых запросов обычно дороже и медленнее single-agent режима.

# Инструментарий и фреймворки для мультиагентных систем

Модуль реализован поверх существующего support-агента и не создаёт отдельное приложение. LangGraph управляет общим состоянием и переходами, PostgreSQL в Docker или SQLite на host хранит диалог и долговременную память, Qdrant выполняет семантический поиск по базе знаний, role-based allowlists ограничивают tools, а вычислительный Python-код исполняется отдельным сервисом.

## Файлы раздела

| Файл                                                    | Назначение                                                                                             |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `config/multi_agent_tool_memory_scenarios.yaml`         | Практические сценарии диалога с историей, semantic RAG и реальными/ошибочными tools.                   |
| `src/agent_app/multi_agent/graph.py`                    | LangGraph state orchestration, ветвления, retries и bounded execution.                                 |
| `src/agent_app/multi_agent/persistence.py`              | Сохраняет conversational state между запросами и перезапусками runtime.                                |
| `src/agent_app/memory/short_term.py`                    | Передаёт последние полные ходы в контекст роли.                                                        |
| `src/agent_app/memory/summary.py`                       | Сжимает старую историю без разрыва диалога.                                                            |
| `src/agent_app/memory/store.py`                         | Долговременная память с user/session scope, TTL и поиском.                                             |
| `src/agent_app/memory/policy.py`                        | Политики сохранения, TTL и запрет секретов.                                                            |
| `src/agent_app/rag/retriever.py`                        | Семантический Qdrant search для knowledge agent.                                                       |
| `src/agent_app/rag/context.py`                          | Ограничивает контекст и сохраняет attribution/citations.                                               |
| `src/agent_app/rag/runtime.py`                          | Переиспользует embedding client и Qdrant connection.                                                   |
| `src/agent_app/tools/registry.py`                       | Выдаёт каждой роли только разрешённые functions.                                                       |
| `src/agent_app/tools/weather.py`                        | Реальный внешний OpenWeatherMap API с обработкой timeout/error.                                        |
| `src/agent_app/tools/filesystem.py`                     | Sandboxed read/list/write в разрешённой директории.                                                    |
| `src/agent_app/tools/code_runner.py`                    | Авторизованный клиент изолированного code interpreter.                                                 |
| `src/agent_app/tools/mcp_external.py`                   | Подключает сторонние stdio/Streamable HTTP MCP servers.                                                |
| `src/code_runner/app.py`                                | Исполняет проверенный Python в отдельном ограниченном процессе.                                        |
| `src/code_runner/sandbox.py`                            | Ограничивает builtins/imports и не отдаёт пользовательскому коду реальные module objects.              |
| `src/code_runner/cli.py`                                | Запускает code-runner вне Compose.                                                                     |
| `Dockerfile.code-runner`                                | Контейнеризирует code interpreter с read-only filesystem и dropped capabilities.                       |
| `docker-compose.yaml`                                   | Создаёт внутреннюю сеть между support-agent и code-runner/Qdrant.                                      |
| `config/profiles/support/multi_agent_docker_tools.yaml` | Включает Docker-only tools и адрес code-runner во внутренней сети.                                     |
| `tests/test_multi_agent_memory_and_tools.py`            | Проверяет историю, TTL, semantic context и role tool permissions.                                      |
| `tests/test_online_rag.py`                              | Проверяет vector retrieval, context и citations.                                                       |
| `tests/test_filesystem_tools.py`                        | Проверяет traversal, расширения, размеры и read/write policy.                                          |
| `tests/test_external_mcp.py`                            | Проверяет внешние transports, allowlist, prefix и cleanup.                                             |
| `tests/test_code_runner.py`                             | Проверяет auth, RestrictedPython allowlist, известные module-export bypass, timeout и resource limits. |

| Тема                         | Реализация в проекте                                                  | Основные файлы                                                                            |
| ---------------------------- | --------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| LangGraph и оркестрация      | Supervisor-граф, ветвления, retry, лимиты и checkpointing             | `src/agent_app/multi_agent/graph.py`, `runtime.py`, `persistence.py`                      |
| Память, контекст и состояние | История, summary и memory с TTL в PostgreSQL/local SQLite, online RAG через Qdrant | `src/agent_app/memory/`, `src/agent_app/rag/`, `src/agent_app/multi_agent/persistence.py` |
| Tools и внешние API          | Function calling, OpenWeatherMap, MCP, безопасные файловые операции   | `src/agent_app/tools/`, `src/agent_app/multi_agent/roles.py`                              |
| Code interpreter             | Отдельный ограниченный FastAPI-процесс и изолированный Docker-сервис  | `src/code_runner/`, `src/agent_app/tools/code_runner.py`, `Dockerfile.code-runner`        |
| Инфраструктура               | Support API, Qdrant, code runner, health checks и внутренние сети     | `docker-compose.yaml`, `Dockerfile`, `config/profiles/support/`                           |

```mermaid
flowchart LR
    Request["Запрос и user_id / session_id"] --> Graph["LangGraph supervisor"]

    subgraph Context["Контекст и память"]
        Checkpoint[("PostgreSQL / SQLite checkpoints")]
        Summary[("Summary memory")]
        LongTerm[("PostgreSQL / SQLite memory и TTL")]
        Vector[("Qdrant semantic knowledge")]
    end

    Graph -- "чтение и запись истории" --> Checkpoint
    Checkpoint --> Graph
    Graph -- "компактизация" --> Summary
    Summary --> Graph
    Graph -- "memory tools" --> LongTerm
    LongTerm --> Graph
    Vector --> Graph

    Graph --> Routing["Role-specific LLM routing"]
    Graph --> ToolAgent["Tool agent и allowlist"]
    ToolAgent --> Weather["OpenWeatherMap"]
    ToolAgent --> MCP["External MCP tools"]
    ToolAgent --> Files["Workspace file tools"]
    ToolAgent --> Runner["Isolated Python runner"]
    Graph --> Response["Ответ, история, trace и metrics"]
```

## LangGraph: оркестрация и состояние

Сравнение LangGraph, CrewAI и AutoGen приведено в разделе «Выбор фреймворка мультиагентной оркестрации». Практическая реализация использует `StateGraph`: координатор декомпозирует запрос, specialist-роли выполняют задания, критик проверяет результат, а координатор синтезирует ответ. Состояние содержит задания, результаты, lifecycle, историю сообщений, routing LLM и usage; переходы ограничены `max_rounds`, `max_delegations`, timeout и token budget.

Для каждого `user_id + session_id` строится непрозрачный стабильный `thread_id`. В
Docker официальный `PostgresSaver` сохраняет checkpoints в общем PostgreSQL, а host-режим
использует `SqliteSaver`. Новый HTTP-запрос или перезапуск процесса продолжает тот же
диалог; истории разных пользователей не пересекаются.

Ключевые параметры находятся в `config/profiles/support/multi_agent.yaml`:

```yaml
multi_agent:
  checkpoint_path: data/agent/multi_agent_checkpoints.sqlite
  max_history_messages: 12
  summary_enabled: true
  message_ttl_seconds: 60
  tool_max_iterations: 4
```

`message_ttl_seconds` относится к доставке сообщений по внутренней шине. TTL долговременной записи задаётся отдельно при вызове `save_memory`; истёкшая запись удаляется при чтении или поиске.

## Память, контекст и семантический поиск

В агенте одновременно используются четыре слоя контекста:

- краткосрочная история LangGraph содержит последние `max_history_messages` сообщений текущей сессии;
- summary memory сжимает вытесняемую часть диалога и возвращает её координатору в следующих запросах;
- долговременная memory хранит global user-scoped записи от `save_memory` и внутренние session-scoped записи в выбранной СУБД, включая теги, importance, TTL и счётчик обращений;
- Qdrant хранит embeddings документов и выполняет семантический поиск для `knowledge_agent` через `search_knowledge_base` и `find_runbook`.

Долговременная память ищется по ключу, значению и тегам; семантический поиск выполняется отдельно по уже построенному Qdrant-индексу. Chat LLM и embedding-модель не обязаны совпадать, но запрос и коллекция Qdrant должны использовать один embedding-профиль и одинаковую размерность vectors.

Проверка диалога с историей выполняется двумя командами с одинаковыми идентификаторами:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --multi-agent `
  --message "Запомни: код инцидента ALPHA-731." `
  --user-id engineer-1 `
  --session-id incident-42

rag-agent `
  --config config/multi_agent_openai.yaml `
  --multi-agent `
  --message "Какой код инцидента мы обсуждали?" `
  --user-id engineer-1 `
  --session-id incident-42
```

Посмотреть checkpoint без вызова LLM:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --list-multi-agent-history `
  --user-id engineer-1 `
  --session-id incident-42 `
  --json
```

`DELETE /v1/sessions/{session_id}?user_id=...` удаляет session-scoped память и multi-agent checkpoint, но сохраняет глобальные записи пользователя. `GET /v1/sessions/{session_id}` возвращает поле `multi_agent_history` вместе с памятью и инцидентами.

## Tools, API и файловые операции

Capability `tool_execution` направляется в роль `tool_agent`. Роль получает только пересечение общего tool registry и `multi_agent.role_tool_allowlists.tool_agent`, вызывает tools через provider function calling, передаёт результат как `ToolMessage` и завершает цикл не позднее `tool_max_iterations`. Одинаковый успешный вызов блокируется loop guard; повтор после временной ошибки разрешён в пределах лимита.

Базовый allowlist включает калькулятор, дату и время, OpenWeatherMap, чтение workspace и code runner. Внешние MCP tools добавляются тем же способом после discovery, но prefixed-имя нужно явно добавить в role allowlist. Ошибки API, timeout, невалидные аргументы и слишком большой вывод возвращаются агенту как структурированный результат, а secrets редактируются перед логированием.

Файловые tools ограничены каталогом `data/agent/workspace`:

- `list_workspace_files` выводит разрешённые файлы;
- `read_workspace_file` читает только относительный путь допустимого расширения;
- `write_workspace_file` использует атомарную замену, но по умолчанию не создаётся, потому что `allow_write: false`;
- traversal через `..`, абсолютные пути, symlink, скрытые файлы, запрещённые расширения и превышение размера отклоняются.

Для осознанного разрешения записи создайте собственный profile override:

```yaml
file_tools:
  allow_write: true
multi_agent:
  role_tool_allowlists:
    tool_agent:
      - list_workspace_files
      - read_workspace_file
      - write_workspace_file
```

Не добавляйте `.env`, credentials, каталоги моделей или системные пути в `workspace_path`.

## Изолированное выполнение Python

`execute_python` не использует `exec()` внутри процесса агента. Tool отправляет код в отдельный FastAPI code runner, который проверяет AST, разрешает ограниченный набор стандартных модулей, запускает `python -I -S -B` в новом временном каталоге и ограничивает время, число процессов, размер файлов и объём stdout/stderr. Доступ к файлам агента и внешней сети контейнеру не предоставляется.

На Linux direct-запуск возможен в отдельном терминале:

```powershell
$env:CODE_RUNNER_HOST = "127.0.0.1"
rag-code-runner
```

На Windows direct execution отключён: платформа не предоставляет применяемые проектом
POSIX resource limits для памяти, CPU, файлов и процессов. Не включайте внутреннюю
переменную test-only обхода; поддерживаемый Windows-сценарий запускает `code-runner` и
`support-agent` через Docker Compose, как показано ниже. AST allowlist является
дополнительным фильтром, но не заменяет контейнерную границу ресурсов.

Во втором терминале:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --multi-agent `
  --message "Выполни через execute_python: print(sum(i * i for i in range(5)))" `
  --user-id engineer-1 `
  --session-id calculations-1 `
  --json
```

В `.env` должен быть случайный внутренний секрет:

```dotenv
CODE_RUNNER_API_KEY=replace-with-another-random-secret
```

Это дополнительная защита внутреннего endpoint, а не пользовательский `SUPPORT_SERVICE_API_KEY`. Code runner рассчитан на ограниченные учебные вычисления; его нельзя считать универсальной sandbox для запуска произвольного недоверенного кода в production.

## Docker-интеграция

В `docker-compose.yaml` описаны сервисы Compose. Docker Desktop показывает созданные из
них контейнеры: один service обычно соответствует одному контейнеру, а масштабируемый
worker может иметь несколько экземпляров с числовыми суффиксами. Образ (`image`) является
не запущенным шаблоном контейнера. Набор реально созданных контейнеров зависит от
включённых Compose profiles.

```mermaid
flowchart LR
    Client["Swagger, Postman или API client"] -- "HTTP :8000 и X-API-Key" --> Support["support-agent"]

    subgraph PublicNetwork["Compose default network"]
        PostgreSQL[("PostgreSQL state и MLflow tracking")]
        Qdrant[("Qdrant server")]
        Redis[("Redis rate limiter и state")]
    end

    subgraph InternalNetwork["code_runner_internal без внешнего доступа"]
        Runner["code-runner :8010"]
    end

    Support --> Qdrant
    Support --> PostgreSQL
    Support --> Redis
    Support -- "CODE_RUNNER_API_KEY" --> Runner
    Embeddings["Готовые embeddings.jsonl"] --> Indexer["indexer profile"]
    Indexer --> Qdrant
    Indexer --> PostgreSQL
    Support --> AgentVolume[("agent_data: workspace")]
    Support --> RunsVolume[("multi_agent_data")]
    Support --> MLflowVolume[("mlruns_data")]
```

Все сервисы проекта:

| Service в Compose      | Профиль                 | Назначение и ожидаемое состояние                                                                                                                                           | Доступ с Windows host                                                            |
| ---------------------- | ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| `postgres`             | базовый                 | Общая реляционная БД памяти, истории, incidents, audit, reviews, A2A tasks, LangGraph checkpoints и MLflow tracking. Должна быть `healthy`.                                | PostgreSQL `127.0.0.1:5433`; внутри Compose `postgres:5432`                       |
| `qdrant`               | базовый                 | Сервер векторной БД: хранит отдельные collections для выбранных embedding-пространств и обслуживает retrieval. Должен быть `healthy`.                                      | REST `http://127.0.0.1:6333`, gRPC `127.0.0.1:6334`                              |
| `support-agent`        | базовый                 | Основной FastAPI/LLM/RAG/tools/memory сервис. Читает `SUPPORT_AGENT_CONFIG` и работает постоянно.                                                                          | API `http://127.0.0.1:8000`, Swagger `/docs`                                     |
| `code-runner`          | базовый                 | Изолированно выполняет разрешённый Python для tool `execute_python`. Работает постоянно, но доступен только `support-agent` во внутренней Docker-сети.                     | Порт не опубликован намеренно                                                    |
| `indexer`              | `indexing`              | Одноразово запускает `rag-index`, загружает готовые embeddings в Qdrant и завершается. При `docker compose ... run --rm` исчезает после успеха.                            | Публичного endpoint нет                                                          |
| `rabbitmq`             | `orchestration`, `bpmn` | Broker Celery: quorum-очереди, приоритеты, retry и DLQ. Должен быть `healthy`.                                                                                             | AMQP `127.0.0.1:5672`, management UI `http://127.0.0.1:15672`                    |
| `redis`                | базовый                 | Обеспечивает общий rate limiter support API; orchestration дополнительно хранит в нём jobs/events, idempotency keys, leases и Celery results. Должен быть `healthy`.        | `127.0.0.1:6379`                                                                 |
| `orchestration-worker` | `orchestration`, `bpmn` | Celery worker исполняет задания через multi-agent runtime. Может масштабироваться в несколько контейнеров; все реплики должны использовать тот же image/config, что и API. | Публичного endpoint нет                                                          |
| `flower`               | `orchestration`, `bpmn` | Web-монитор Celery workers, активных задач и очередей.                                                                                                                     | `http://127.0.0.1:5555`                                                          |
| `otel-collector`       | `observability`         | Принимает OTLP traces от приложения и перенаправляет их в Jaeger. Это транспортный сервис, не пользовательский UI.                                                         | OTLP gRPC `127.0.0.1:4317`, HTTP `127.0.0.1:4318`                                |
| `jaeger`               | `observability`         | Хранит и показывает распределённые traces запросов и агентных шагов.                                                                                                       | UI `http://127.0.0.1:16686`                                                      |
| `prometheus`           | `observability`         | Собирает `/metrics`, хранит временные ряды и вычисляет alert rules.                                                                                                        | UI `http://127.0.0.1:9090`                                                       |
| `alertmanager`         | `observability`         | Группирует и маршрутизирует сработавшие Prometheus alerts. В учебном контуре получатель задаётся локальной конфигурацией.                                                  | UI `http://127.0.0.1:9093`                                                       |
| `grafana`              | `observability`         | Показывает подготовленные dashboards из Prometheus и Jaeger; логин задаётся `GRAFANA_ADMIN_USER`/`GRAFANA_ADMIN_PASSWORD`.                                                 | UI `http://127.0.0.1:3000`                                                       |
| `camunda-data-init`    | `bpmn`                  | Одноразово подготавливает права именованного volume Camunda. Состояние `Exited (0)` после выполнения является нормальным, а не падением.                                   | Публичного endpoint нет                                                          |
| `camunda`              | `bpmn`                  | Локальный Camunda 8 engine с Operate/Tasklist для детерминированной части BPMN. Должен работать постоянно.                                                                 | Web `http://127.0.0.1:8088`, gRPC `127.0.0.1:26500`, management `127.0.0.1:9600` |
| `camunda-process-init` | `bpmn`                  | Одноразово проверяет и идемпотентно разворачивает BPMN вместе со связанной формой. `Exited (0)` означает, что ресурсы готовы.                                               | Публичного endpoint нет                                                          |
| `camunda-worker`       | `bpmn`                  | External job worker связывает BPMN service task с orchestration/agent runtime. Работает постоянно, публичный порт ему не нужен.                                            | Публичного endpoint нет                                                          |

Именованные записи `postgres_data`, `qdrant_data`, `agent_data`, `multi_agent_data`, `mlruns_data`,
`rabbitmq_data`, `redis_data`, `camunda_*`, `prometheus_data`, `alertmanager_data` и
`grafana_data` в Docker Desktop являются volumes, а не сервисами или контейнерами. Они
сохраняют данные между обычными `down`/`up`; команда `docker compose down -v` удалит их
безвозвратно и используется только для осознанного полного сброса локального стенда.

Какие контейнеры создаёт каждая команда:

```powershell
# Базовый API, PostgreSQL, Qdrant, Redis и code runner
docker compose up -d --build

# Одноразовая индексация готовых embeddings
docker compose --profile indexing run --rm indexer

# Базовый контур + RabbitMQ, Redis, Celery worker и Flower
docker compose --profile orchestration up -d --build

# Базовый контур + OpenTelemetry, Jaeger, Prometheus, Alertmanager и Grafana
docker compose --profile observability up -d --build

# Базовый контур + orchestration + Camunda и её worker
docker compose --profile bpmn up -d --build
```

Профили можно объединять, например
`docker compose --profile orchestration --profile observability up -d --build`.
Посмотреть включая завершившиеся one-shot контейнеры можно через
`docker compose --profile indexing --profile orchestration --profile observability --profile bpmn ps -a`;
логи конкретного сервиса выводятся командой `docker compose logs -f <service>`.
Все опубликованные инфраструктурные порты привязаны к `127.0.0.1` и предназначены для
локального стенда, а не для доступа из внешней сети.

`code-runner` подключён только к internal-сети, работает от непривилегированного пользователя, получает read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`, PID/CPU/RAM limits и временный `/tmp`. Его порт не публикуется на Windows host; `support-agent` обращается к DNS-имени `http://code-runner:8010`.

Выберите multi-agent Docker-конфиг и задайте оба service secrets в `.env`:

```dotenv
SUPPORT_AGENT_CONFIG=config/multi_agent_docker_openai.yaml
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
```

Provider credentials и embedding-профиль зависят от выбранного preset. Например, OpenAI-конфиг требует `OPENAI_API_KEY`, а weather tool требует `OPENWEATHER_API_KEY` только при фактическом вызове погоды.

Запуск и проверка:

```powershell
docker compose up -d --build qdrant code-runner support-agent
docker compose ps
$apiKey = (
  Get-Content .env |
  Where-Object { $_ -match '^SUPPORT_SERVICE_API_KEY=' } |
  Select-Object -First 1
) -replace '^SUPPORT_SERVICE_API_KEY=', ''
Invoke-RestMethod http://127.0.0.1:8000/ready `
  -Headers @{ "X-API-Key" = $apiKey }
```

Swagger доступен по адресу `http://127.0.0.1:8000/docs`. Внешний клиент обращается только к support API; endpoint code runner намеренно не является частью публичного интерфейса.

## Практическая проверка модуля

Готовый набор проверяет persistent context, реальный OpenWeatherMap tool, безопасное чтение workspace и изолированное вычисление:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --compare-agents `
  --multi-agent-scenarios config/multi_agent_tool_memory_scenarios.yaml `
  --user-id engineer-memory-demo `
  --json
```

Перед запуском должны работать выбранная LLM, Qdrant collection и локальный `rag-code-runner`; для погодного сценария задайте `OPENWEATHER_API_KEY`. Сценарии фиксируют ожидаемые `tool_calls`, термины ответа, usage, latency, качество и артефакты запуска.

Offline-проверка без provider API:

```powershell
python -m pytest `
  tests/test_multi_agent_core.py `
  tests/test_multi_agent_runtime.py `
  tests/test_multi_agent_service.py `
  tests/test_multi_agent_memory_and_tools.py `
  tests/test_filesystem_tools.py `
  tests/test_code_runner.py `
  -q
```

Тесты воспроизводят восстановление истории после перезапуска runtime, изоляцию пользователей, summary при переполнении, очистку checkpoint через API, произвольный внешний tool, ограничения файловой системы, авторизацию code runner, timeout и запрет опасных imports.

# Оркестрация: паттерны, логика и контроль

Этот модуль расширяет существующую мультиагентную систему распределённым контуром выполнения. LangGraph управляет планом и переходами между шагами, Celery передаёт задания через RabbitMQ, Redis хранит состояния и события, Flower показывает нагрузку, а Camunda связывает детерминированный BPMN-процесс с недетерминированным агентным шагом.

## Файлы раздела

| Файл                                                        | Назначение                                                                                          |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `src/agent_app/orchestration/__init__.py`                   | Экспортирует orchestration service/models API.                                                      |
| `src/agent_app/orchestration/models.py`                     | Контракты job, plan step, event, status, priority, pattern и execution result.                      |
| `src/agent_app/orchestration/errors.py`                     | Разделяет transient, permanent, backpressure и deadline errors для retry policy.                    |
| `src/agent_app/orchestration/planning.py`                   | Строит sequential/parallel/conditional/quorum/dynamic планы и fallback revisions.                   |
| `src/agent_app/orchestration/synchronization.py`            | Dependency barriers, quorum и упрощённый consensus.                                                 |
| `src/agent_app/orchestration/executors.py`                  | Выполняет plan steps, параллельные группы и provider concurrency leases.                            |
| `src/agent_app/orchestration/engine.py`                     | Управляет состояниями, переходами, deadline, replanning и итоговой агрегацией.                      |
| `src/agent_app/orchestration/store.py`                      | Redis job records, events, idempotency keys, leases и queue counters.                               |
| `src/agent_app/orchestration/queue.py`                      | Конфигурирует Celery/RabbitMQ priority queues, DLQ, routing и worker events.                        |
| `src/agent_app/orchestration/tasks.py`                      | Celery task с retries/backoff, status transitions и late acknowledgements.                          |
| `src/agent_app/orchestration/service.py`                    | Единый submit/get/wait/cancel/status фасад для inline и Celery backends.                            |
| `src/agent_app/orchestration/worker_cli.py`                 | CLI `rag-orchestration-worker` и безопасная загрузка worker config/.env.                            |
| `src/agent_app/orchestration/camunda.py`                    | Проверка/deploy/start/status/approval и пять REST job workers Camunda.                              |
| `src/agent_app/orchestration/camunda_cli.py`                | CLI `rag-camunda` для диагностики и полного BPMN lifecycle.                                         |
| `bpmn/engineer_support.bpmn`                                | Исполняемый процесс validate/classify/approval/agent/verify/error handling.                         |
| `bpmn/engineer_support_approval.form`                       | Связанная Camunda Form, записывающая решение `approvalGranted`.                                    |
| `config/camunda/application-h2.yaml`                        | Локальная Camunda-конфигурация с H2 для учебного Compose.                                           |
| `config/profiles/support/orchestration.yaml`                | Общие patterns, limits, retries, deadlines и inline defaults.                                       |
| `config/profiles/support/orchestration_docker.yaml`         | Celery/Redis/RabbitMQ/Camunda endpoints внутри Compose.                                             |
| `config/multi_agent_docker_openai.yaml`                     | OpenAI orchestration worker/service preset.                                                         |
| `config/multi_agent_docker_gigachat_openai_embeddings.yaml` | GigaChat worker с OpenAI RAG contract.                                                              |
| `config/multi_agent_docker_gigachat_local_embeddings.yaml`  | GigaChat worker с local E5 RAG contract.                                                            |
| `config/multi_agent_docker_local.yaml`                      | Local worker с concurrency=1 для защиты XPU/RAM.                                                    |
| `config/multi_agent_docker_mixed.yaml`                      | Смешанный per-role provider worker.                                                                 |
| `docker-compose.yaml`                                       | RabbitMQ, Redis, worker replicas, Flower и Camunda profiles/healthchecks.                           |
| `tests/test_orchestration.py`                               | Проверяет все patterns, barriers, quorum, retries, idempotency, backpressure, API и BPMN callbacks. |

## Архитектура оркестрации

```mermaid
flowchart LR
    Client["CLI, Swagger или API client"] --> API["Support API"]
    API --> Admission["Idempotency и backpressure"]
    Admission --> Rabbit["RabbitMQ priority queues"]
    Rabbit --> Workers["Celery workers"]
    Workers --> Graph["LangGraph orchestration engine"]

    subgraph Patterns["Паттерны выполнения"]
        Sequential["Последовательный"]
        Parallel["Параллельный"]
        Conditional["Условный"]
        Quorum["Barrier и quorum"]
        Dynamic["Replanning и fallback"]
    end

    Graph --> Patterns
    Patterns --> MultiAgent["MultiAgentRuntime"]
    MultiAgent --> LLM["OpenAI, GigaChat или local LLM"]
    MultiAgent --> Tools["Tools, memory и RAG"]
    Workers --> Redis[("Redis states, events и leases")]
    API --> Redis
    Flower["Flower"] --> Rabbit
    Metrics["Prometheus /metrics"] --> API
```

Основные компоненты:

| Задача                     | Реализация                                                      | Файлы                                                        |
| -------------------------- | --------------------------------------------------------------- | ------------------------------------------------------------ |
| Модель задания и состояния | job, plan, step result, event, deadline, priority               | `src/agent_app/orchestration/models.py`                      |
| Планирование               | пять ограниченных сервером шаблонов и fallback-роли             | `planning.py`                                                |
| Исполнение                 | LangGraph, зависимости, ветвления, parallel barrier, quorum     | `engine.py`, `synchronization.py`                            |
| Интеграция агента          | адаптер к существующему `MultiAgentRuntime`                     | `executors.py`                                               |
| Очередь                    | Celery, RabbitMQ priority, retry, DLQ и routing                 | `queue.py`, `tasks.py`                                       |
| Состояние                  | in-memory для локальной отладки, Redis для нескольких процессов | `store.py`, `service.py`                                     |
| HTTP и CLI                 | Swagger endpoints и команды `rag-agent`                         | `service/app.py`, `cli.py`                                   |
| BPMN                       | Camunda SDK, workers и исполняемый процесс                      | `camunda.py`, `camunda_cli.py`, `bpmn/engineer_support.bpmn` |

Жизненный цикл задания фиксируется явно: `queued -> running -> completed/failed/expired`; перед повтором используется промежуточное состояние `retrying`, а пользовательская отмена переводит незавершённое задание в `cancelled`. Каждый переход и каждый шаг сохраняются как `JobEvent` с возрастающим `sequence`.

## Паттерны выполнения

| `pattern`     | Поведение                                                                                  | Практическое применение                           |
| ------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------------- |
| `sequential`  | анализ выполняется после проверки входа, затем формируется результат                       | зависимые шаги и предсказуемый порядок            |
| `parallel`    | диагностика, база знаний и анализ рисков запускаются одновременно, затем ожидается barrier | независимые исследования с меньшей latency        |
| `conditional` | ветка выбирается по `risk_level`; вторая ветка помечается `skipped`                        | разные правила для обычных и опасных операций     |
| `quorum`      | три роли голосуют `approve/reject/abstain`; нужны кворум и согласованное большинство       | проверка критичных решений несколькими ролями     |
| `dynamic`     | временная ошибка вызывает новую версию плана и смену роли по fallback-цепочке              | адаптация к недоступному provider или инструменту |

```mermaid
stateDiagram-v2
    [*] --> Validate
    Validate --> Decide
    Decide --> Sequential: sequential
    Decide --> Parallel: parallel
    Decide --> RiskBranch: conditional
    Decide --> Voting: quorum
    Decide --> Adaptive: dynamic
    Parallel --> Barrier
    Voting --> QuorumCheck
    Adaptive --> Replan: retryable failure
    Replan --> Adaptive: revision limit not reached
    Sequential --> Aggregate
    Barrier --> Aggregate
    RiskBranch --> Aggregate
    QuorumCheck --> Aggregate: consensus reached
    Adaptive --> Aggregate: success
    Aggregate --> [*]
```

`ExecutionPlan` валидирует уникальность идентификаторов, существование зависимостей и отсутствие циклических или прямых ссылок. Параллельная группа не переходит к агрегации, пока не завершатся все доступные шаги. Для local LLM параллельное выполнение внутри задания отключается, чтобы несколько одновременных копий модели не исчерпали память GPU.

Условное ветвление детерминировано и не делегируется LLM. Кворум считается успешным только при достаточном числе успешных ответов и определившемся большинстве. В динамическом режиме `max_plan_revisions` предотвращает бесконечное перепланирование; исчерпание лимита завершает задание ошибкой.

## Очереди, приоритеты и нагрузка

Распределённый режим использует delivery semantics `at least once`. Поэтому `idempotency_key` обязателен для вызывающей системы, которая может повторить HTTP-запрос после timeout. Ключ scoped по `user_id`: Redis атомарно закрепляет его за первым `job_id`, повтор возвращает исходное задание с `deduplicated: true`, а stale binding на уже удалённую запись атомарно перепривязывается к одному новому job.

RabbitMQ создаёт quorum-очереди `agent.high.quorum`, `agent.default.quorum`, `agent.low.quorum` и DLQ `agent.dead_letter.quorum` с exchange `agent.dead_letter`. Новые имена исключают конфликт миграции с classic queues прежних запусков. Трёхуровневая маршрутизация выполняется отдельными очередями; свойства сообщений `1/5/9` дополнительно соответствуют normal/high классам RabbitMQ 4.x. Celery включает `worker_detect_quorum_queues`, поэтому использует per-consumer QoS вместо deprecated global QoS. Worker подтверждает сообщение после выполнения (`acks_late`), использует `prefetch=1` и возвращает потерянное worker-сообщение в broker. Временные ошибки повторяются с exponential backoff и jitter; после исчерпания retry сообщение отклоняется без requeue и попадает в DLQ. Невосстановимая прикладная ошибка фиксируется как `failed` без бессмысленных повторов. Ограничения quorum priorities описаны в [официальной документации RabbitMQ](https://www.rabbitmq.com/docs/quorum-queues#priorities).

RabbitMQ 4.3 запрещает deprecated transient non-exclusive queues. Celery 5.6 явно настроен на `control_queue_exclusive: true` и `event_queue_exclusive: true`, поэтому remote control, inspector, gossip и Flower используют допустимые exclusive queues без включения устаревшей возможности broker. В Celery 5.7 control queue станет exclusive по умолчанию; до стабильного выпуска 5.7 проект фиксирует последнюю стабильную ветку 5.6.

`max_pending_jobs` реализует admission control: при заполнении API возвращает HTTP `429`, не создавая ещё одно задание. `provider_concurrency_limits` учитывает provider ролей конкретного плана и его fallback-ветвей, а не только базовую `agent.provider`; неиспользуемые LLM-профили не занимают слоты. Распределённые Redis leases продлеваются heartbeat и удерживаются до физического завершения вызова, даже если шаг уже получил статус `timed_out`. `assigned_role` исполняется напрямую и не запускает повторно supervisor-граф с произвольным набором ролей. Deadline проверяется до старта и между шагами; Celery дополнительно применяет soft и hard time limits.

Timeout шага ограничивает latency оркестратора: как последовательный, так и параллельный
шаг возвращает `timed_out` без ожидания `ThreadPoolExecutor.shutdown(wait=True)`.
Синхронный сетевой вызов Python нельзя безопасно уничтожить из другого потока, поэтому
он продолжает занимать provider lease до реального завершения. Для жёсткого прекращения
нагрузки используются отдельный Celery process/container и его hard time limit.

Параметры находятся в композиционных профилях `config/profiles/support/orchestration.yaml` и `orchestration_docker.yaml`:

```yaml
orchestration:
  enabled: true
  backend: celery
  max_pending_jobs: 500
  max_parallelism: 3
  worker_prefetch_multiplier: 1
  max_retries: 3
  retry_backoff_seconds: 5
  retry_backoff_max_seconds: 120
  provider_concurrency_limits:
    openai: 8
    gigachat: 4
    local: 1
```

Host-конфиги `config/multi_agent_openai.yaml`, `multi_agent_gigachat.yaml`, `multi_agent_local.yaml` и `multi_agent_mixed.yaml` используют `backend: inline`. Соответствующие `multi_agent_docker_*.yaml` включают Celery backend. Provider выбирается явно именем конфига, OpenAI не является скрытым значением по умолчанию.

## Локальный запуск и CLI

Новые зависимости устанавливаются в тот же глобальный Python:

```powershell
python -m pip install --upgrade -r requirements.txt
python -m pip install -e . --no-deps
```

Inline-режим не требует RabbitMQ и Redis. Он удобен для изучения графа и отладки одного процесса:

```powershell
rag-agent `
  --config config/multi_agent_openai.yaml `
  --enqueue `
  --message "Проверь недоступность API и предложи порядок восстановления" `
  --pattern parallel `
  --priority high `
  --user-id engineer-1 `
  --session-id incident-42 `
  --idempotency-key incident-42-analysis-v1 `
  --wait `
  --json
```

Для условного, кворумного и динамического сценариев измените `--pattern` на `conditional`, `quorum` или `dynamic`. Дополнительные параметры: `--risk-level high`, `--quorum-size 2`, `--deadline-seconds 300`, `--max-plan-revisions 2`.

В распределённом режиме доступны операции над уже поставленным заданием:

```powershell
rag-agent --config config/multi_agent_docker_openai.yaml --job-status <job-id>
rag-agent --config config/multi_agent_docker_openai.yaml --job-events <job-id>
rag-agent --config config/multi_agent_docker_openai.yaml --cancel-job <job-id>
rag-agent --config config/multi_agent_docker_openai.yaml --queue-status
```

Команды читают `ORCHESTRATION_REDIS_URL` и `ORCHESTRATION_BROKER_URL` из `.env`. Worker при наличии `SUPPORT_AGENT_CONFIG` заново загружает конфиг внутри собственной файловой системы, поэтому абсолютные Windows-пути не передаются в Docker runtime.

Штатный отдельный worker запускается в Compose-сети, где адреса RabbitMQ/Redis и
credentials формируются из одного `.env`. Host-конфиг `multi_agent_openai.yaml` имеет
`backend: inline` и для отдельного worker не подходит:

```powershell
docker compose --profile orchestration up -d orchestration-worker
```

Прямой CLI `rag-orchestration-worker --config <docker-provider-config>` нужен только
для host-отладки. Перед ним `ORCHESTRATION_BROKER_URL`,
`ORCHESTRATION_RESULT_BACKEND_URL` и `ORCHESTRATION_REDIS_URL` должны указывать на
`127.0.0.1`; пароль в broker URL обязан совпадать с `RABBITMQ_DEFAULT_PASS`.

## HTTP API и Swagger

Swagger содержит отдельную группу «Оркестрация»:

- `POST /v1/orchestration/jobs` - поставить задание;
- `GET /v1/orchestration/jobs/{job_id}` - прочитать состояние и результат;
- `GET /v1/orchestration/jobs/{job_id}/events` - получить упорядоченный журнал;
- `DELETE /v1/orchestration/jobs/{job_id}` - отменить незавершённое задание;
- `GET /v1/orchestration/queues/status` - проверить Redis, broker и workers.

Пример постановки через PowerShell:

```powershell
$apiKey = (
  Get-Content .env |
  Where-Object { $_ -match '^SUPPORT_SERVICE_API_KEY=' } |
  Select-Object -First 1
) -replace '^SUPPORT_SERVICE_API_KEY=', ''
$headers = @{ "X-API-Key" = $apiKey }
$body = @{
  message = "Проверь инцидент с недоступностью API и оцени риски"
  user_id = "engineer-1"
  session_id = "incident-42"
  pattern = "dynamic"
  priority = "high"
  risk_level = "high"
  idempotency_key = "incident-42-dynamic-v1"
  deadline_seconds = 300
} | ConvertTo-Json

$job = Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/v1/orchestration/jobs `
  -Headers $headers `
  -ContentType "application/json" `
  -Body $body

Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/v1/orchestration/jobs/$($job.record.job.id)" `
  -Headers $headers
```

`POST` возвращает HTTP `202`. В inline-режиме запись уже может иметь терминальный статус; в Celery-режиме клиент опрашивает `GET` или читает события. Swagger доступен на `http://127.0.0.1:8000/docs`, OpenAPI JSON - на `/openapi.json`.

## Docker Compose и масштабирование

В `.env` выберите multi-agent Docker-конфиг и задайте отдельные секреты RabbitMQ:

```dotenv
SUPPORT_AGENT_CONFIG=config/multi_agent_docker_openai.yaml
SUPPORT_SERVICE_API_KEY=replace-with-random-secret
CODE_RUNNER_API_KEY=replace-with-another-random-secret
RABBITMQ_DEFAULT_USER=rag
RABBITMQ_DEFAULT_PASS=replace-with-random-secret
ORCHESTRATION_WORKER_CONCURRENCY=2
```

Для GigaChat, local Qwen или смешанного routing используются соответственно `multi_agent_docker_gigachat_openai_embeddings.yaml`, `multi_agent_docker_gigachat_local_embeddings.yaml`, `multi_agent_docker_local.yaml` или `multi_agent_docker_mixed.yaml`. Остальные provider credentials и vector-store профиль должны соответствовать выбранному конфигу.

Запуск распределённого контура:

```powershell
docker compose --profile orchestration up -d --build
docker compose --profile orchestration ps
```

После запуска доступны:

- Support API и Swagger: `http://127.0.0.1:8000/docs`;
- RabbitMQ Management: `http://127.0.0.1:15672`;
- Flower: `http://127.0.0.1:5555`;
- Prometheus exposition: `http://127.0.0.1:8000/metrics`.

Горизонтальное масштабирование worker:

```powershell
docker compose --profile orchestration up -d --scale orchestration-worker=3
```

Для OpenAI/GigaChat число процессов ограничивается provider quota и настройкой `provider_concurrency_limits`. Для Qwen на Intel Arc оставьте `ORCHESTRATION_WORKER_CONCURRENCY=1` и одну реплику worker: каждый процесс загружает собственную модель, поэтому увеличение числа реплик может привести к XPU OOM. Docker replicas совместно используют PostgreSQL для memory, incidents, A2A tasks и LangGraph checkpoints; SQLite с WAL остаётся только в локальном однопроцессном режиме.

## Гибридная оркестрация Camunda

Camunda управляет проверяемой бизнес-логикой, а агент получает только тот шаг, где допустимо недетерминированное решение:

```mermaid
flowchart LR
    Start(["Запрос"]) --> Validate["Проверка обязательных полей"]
    Validate --> Classify["Классификация риска"]
    Validate -- "BPMN error" --> RejectInvalid["Зафиксировать отклонение"]
    RejectInvalid --> InvalidEnd(["Некорректный запрос"])
    Classify --> Risk{"Высокий риск?"}
    Risk -- "да" --> Approval["User Task: ручное согласование"]
    Risk -- "нет" --> Merge["Продолжить"]
    Approval --> Decision{"Согласовано?"}
    Decision -- "да" --> Merge
    Decision -- "нет" --> Rejected(["Отклонено"])
    Merge --> Agent["Celery: dynamic agent plan"]
    Agent --> Verify["Детерминированная проверка результата"]
    Verify --> Accepted{"Проверка пройдена?"}
    Accepted -- "да" --> Done(["Завершено"])
    Accepted -- "нет" --> Escalate(["Эскалация"])
```

Локальный Camunda 8.9 с H2 предназначен для разработки и оценки, не для production deploy. Запуск всего BPMN-профиля:

```powershell
docker compose --profile bpmn up -d --build
docker compose --profile bpmn ps
```

Сервис `camunda-process-init` дожидается readiness движка, валидирует соответствие всех BPMN job types Python-обработчикам и разворачивает `engineer_support.bpmn` вместе с `engineer_support_approval.form`. Только после его успешного завершения стартует `camunda-worker`. Один процесс worker регистрирует пять независимых long-poll обработчиков: `validate-support-request`, `classify-support-risk`, `run-support-agent`, `verify-support-result` и `notify-invalid-request`; отдельный контейнер на каждый job type не требуется.

Для команд с host Python в `.env` нужны:

```dotenv
CAMUNDA_REST_ADDRESS=http://127.0.0.1:8088/v2
CAMUNDA_AUTH_STRATEGY=NONE
```

В этом Compose-профиле порты не соединяются дополнительным мостом:

- `http://127.0.0.1:8088` - внешний HTTP-порт интерфейсов Camunda и Orchestration Cluster REST API; Python SDK использует `http://127.0.0.1:8088/v2`, а worker внутри сети Compose - `http://camunda:8080/v2`;
- `127.0.0.1:26500` - Zeebe gRPC endpoint для клиентов, которые явно работают по gRPC; текущий `camunda-orchestration-sdk` является REST SDK и не использует этот порт;
- `http://127.0.0.1:9600` - management/health endpoint движка.

В Camunda Modeler 5.50 выберите `Camunda 8 Self-Managed`, задайте Cluster endpoint `http://127.0.0.1:8088/v2` и Authentication `None`. Открывать следует проектный файл `bpmn/engineer_support.bpmn`; связанная форма находится рядом. Ручной deploy из Modeler допустим, но штатный Compose уже разворачивает оба ресурса одной операцией.

Проверить соединение, job types, связанные form IDs и актуальность BPMN deployment:

```powershell
rag-camunda --config config/multi_agent_docker_openai.yaml doctor
```

Ручной deploy идемпотентен: неизменённый BPMN не создаёт новую версию. `--force` нужен, если изменилось только содержимое связанной `.form` без изменения ссылки в BPMN:

```powershell
rag-camunda --config config/multi_agent_docker_openai.yaml deploy
rag-camunda --config config/multi_agent_docker_openai.yaml deploy --force
```

Запустить экземпляр обычного риска и дождаться завершения, ручной задачи или инцидента:

```powershell
rag-camunda `
  --config config/multi_agent_docker_openai.yaml `
  start `
  --message "Разбери инцидент с timeout API" `
  --user-id engineer-1 `
  --session-id camunda-incident-1 `
  --risk-level medium `
  --wait `
  --wait-timeout 300
```

В JSON-команды `start` поле `started.processInstanceKey` содержит ключ экземпляра. Его состояние можно запросить отдельно:

```powershell
rag-camunda `
  --config config/multi_agent_docker_openai.yaml `
  status `
  --process-instance-key 2251799813685249
```

Для `risk_level=high` процесс остановится на User Task, назначенной пользователю `demo`. Operate доступен на `http://127.0.0.1:8088/operate`, Tasklist - на `http://127.0.0.1:8088/tasklist`, локальные учётные данные - `demo/demo`. Форма содержит флажок `approvalGranted`: установленный флажок продолжает агентный шаг, снятый завершает ветку как отклонённую. То же решение можно воспроизводимо передать через CLI:

```powershell
rag-camunda `
  --config config/multi_agent_docker_openai.yaml `
  approve `
  --process-instance-key 2251799813685249 `
  --decision approve
```

Если валидация входных переменных выбрасывает BPMN error `INVALID_SUPPORT_REQUEST`, boundary event переводит процесс в `notify-invalid-request`. Пятый worker фиксирует причину в `rejectionReason` и завершает ветку без зависшей external task.

`orchestration.camunda.poll_request_timeout_seconds` по умолчанию равен `5`: это long-poll ниже инфраструктурного HTTP timeout. Не увеличивайте его до граничного значения reverse proxy, иначе пустой poll может завершаться `503`, хотя сам worker продолжит работу.

Официальные материалы: [Celery configuration](https://docs.celeryq.dev/en/stable/userguide/configuration.html), [RabbitMQ priority queues](https://www.rabbitmq.com/docs/priority), [RabbitMQ transient queue compatibility](https://www.rabbitmq.com/docs/4.2/queues), [Camunda Python SDK](https://docs.camunda.io/docs/apis-tools/python-sdk/), [Camunda job workers](https://docs.camunda.io/docs/apis-tools/python-sdk/job-workers/), [Camunda Docker Compose quickstart](https://docs.camunda.io/docs/self-managed/quickstart/developer-quickstart/docker-compose/), [подключение Desktop Modeler](https://docs.camunda.io/docs/self-managed/components/modeler/desktop-modeler/connect-to-self-managed/), [связанные Camunda Forms](https://docs.camunda.io/docs/components/modeler/forms/utilizing-forms/).

## Наблюдаемость и воспроизводимость

В Redis сохраняются полная запись задания, терминальный результат, попытки и ограниченный журнал событий. RabbitMQ Management показывает очереди, unacked messages и DLQ; Flower показывает active, reserved и scheduled tasks. `/ready` включает состояние orchestration backend, а `/metrics` экспортирует `support_agent_orchestration_jobs_total` вместе с общими HTTP-метриками.

Воспроизводимость обеспечивают:

- явный YAML-профиль provider и orchestration backend;
- стабильный UUID задания и отдельный `idempotency_key` внешней операции;
- сохранённые версия плана, шаги, роли, revisions, timestamps и ошибки;
- точные версии service dependencies в `requirements-service.txt`;
- фиксированные Docker tags RabbitMQ, Redis и Camunda;
- детерминированные ветвления и явные пределы retry, deadline и replanning.

Ограничение: отмена Celery task выполняется без принудительного завершения процесса. Уже начатый LLM-вызов нельзя безопасно остановить из другого процесса, поэтому worker проверяет сохранённый `cancelled` status перед фиксацией результата. Для жёсткой изоляции долгих jobs нужны отдельные worker pools и инфраструктурное завершение контейнера.

## Проверка модуля

Offline-тесты не вызывают LLM providers, embeddings или погодный API:

```powershell
python -m pytest tests/test_orchestration.py -q
```

Они проверяют последовательный, параллельный, условный, кворумный и динамический паттерны, barrier, consensus, fallback роли, idempotency, backpressure, Swagger API, priority/DLQ конфигурацию и BPMN worker callbacks. Конфигурацию Compose можно проверить без запуска контейнеров:

```powershell
docker compose --profile orchestration --profile bpmn config --quiet
```

# Качество, безопасность и наблюдаемость

Модуль добавляет к существующему single-agent и multi-agent решению проверяемый контур эксплуатации: регрессионную оценку на фиксированном наборе задач, детерминированные guardrails, RBAC, human-in-the-loop, OpenTelemetry tracing, структурированные логи, Prometheus alerts и тестовые симуляции без внешних API.

## Файлы раздела

| Файл                                                              | Назначение                                                                                                |
| ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `config/evaluation/engineering_support_cases.yaml`                | Фиксированный dataset ожиданий, обязательных/запрещённых фактов, roles, tools и citations.                |
| `src/agent_app/evaluation/__init__.py`                            | Экспортирует evaluation API.                                                                              |
| `src/agent_app/evaluation/models.py`                              | Модели case, execution, metrics, quality gates и report.                                                  |
| `src/agent_app/evaluation/dataset.py`                             | Загружает и валидирует evaluation suite.                                                                  |
| `src/agent_app/evaluation/metrics.py`                             | Считает success, precision/recall/F1, unsupported claims, consistency, latency и cost.                    |
| `src/agent_app/evaluation/runner.py`                              | Выполняет повторы через single/multi-agent runtime и применяет quality gates.                             |
| `src/agent_app/evaluation/exporting.py`                           | Атомарно пишет report/results/manifest в отдельную run directory.                                         |
| `src/agent_app/evaluation/cli.py`                                 | CLI `rag-eval`, вывод metrics и ненулевой exit code при провале gates.                                    |
| `src/agent_app/guardrails/__init__.py`                            | Экспортирует guardrail/audit/review API.                                                                  |
| `src/agent_app/guardrails/models.py`                              | Модели security decision, audit event и human review.                                                     |
| `src/agent_app/guardrails/pipeline.py`                            | Input/context/output prompt-injection, privacy и unsafe-content filters.                                  |
| `src/agent_app/guardrails/audit.py`                               | Append-only security audit в PostgreSQL/local SQLite с фильтрацией по пользователю/событию.                |
| `src/agent_app/guardrails/reviews.py`                             | Очередь human-in-the-loop review и контролируемые status transitions.                                     |
| `src/agent_app/service/auth.py`                                   | API key/JWT validation, RBAC и user-scope authorization.                                                  |
| `src/agent_app/observability/__init__.py`                         | Экспортирует observability setup API.                                                                     |
| `src/agent_app/observability/logging.py`                          | Structured JSON logs с correlation/run/trace IDs и redaction.                                             |
| `src/agent_app/observability/telemetry.py`                        | OpenTelemetry SDK, OTLP export и FastAPI/httpx2/Celery instrumentation.                                   |
| `observability/otel-collector.yaml`                               | Принимает OTLP и маршрутизирует traces/metrics.                                                           |
| `observability/prometheus.yaml`                                   | Scrape targets и подключение alert rules.                                                                 |
| `observability/alerts.yaml`                                       | Latency, error, readiness, guardrail и queue alert expressions.                                           |
| `observability/alertmanager.yaml`                                 | Локальный receiver/routing алертов.                                                                       |
| `observability/grafana/provisioning/datasources/datasources.yaml` | Автоматически подключает Prometheus и Jaeger к Grafana.                                                   |
| `observability/grafana/provisioning/dashboards/dashboards.yaml`   | Провиженит каталог dashboard JSON.                                                                        |
| `observability/grafana/dashboards/support-agent.json`             | Dashboard HTTP/LLM/RAG/tool/orchestration/security метрик и traces.                                       |
| `config/profiles/support/security_jwt.yaml`                       | Централизованно включает HMAC JWT, RBAC и user scope для защищённых Docker-профилей.                      |
| `config/profiles/support/observability_docker.yaml`               | Наследует JWT-политику и включает OTLP и structured logs в Docker presets.                                |
| `.github/workflows/quality.yaml`                                  | Ruff/tests/JUnit и Docker smoke без платных API.                                                          |
| `.github/workflows/live-api.yaml`                                 | Ручная реальная проверка OpenAI, GigaChat, OpenWeatherMap и HF auth.                                      |
| `.github/workflows/container-release.yaml`                        | Публикует support/code-runner images в GHCR с SBOM/provenance.                                            |
| `.github/dependabot.yml`                                          | Проверяет Python, Actions и Docker dependency updates.                                                    |
| `.gitignore`                                                      | Исключает `.env`, runtime SQLite/vector data, MLflow, модели, отчёты и агентные служебные файлы из Git.   |
| `scripts/check_live_integrations.py`                              | Безопасно выполняет выбранные live API checks и редактирует секреты в ошибках.                            |
| `tests/test_agent_quality.py`                                     | Unit/property/regression проверки метрик, gates и evaluation exports.                                     |
| `tests/test_agent_security.py`                                    | Prompt injection, privacy, RBAC, audit и human-review тесты.                                              |
| `tests/test_agent_observability.py`                               | Проверяет tracing/logging/metrics setup без внешнего collector.                                           |
| `tests/test_currency_conversion.py`                               | Проверяет RUB-конвертацию расходов, официальный XML-контракт, кэш и отсутствие смешивания валют.          |
| `tests/test_docstrings.py`                                        | Проверяет наличие, русский язык и содержательность docstring и комментариев в `src`, `scripts` и `tests`. |

Prometheus получает `SUPPORT_SERVICE_API_KEY` через Docker secret `support_service_api_key` и передаёт его в `X-API-Key` при каждом scrape `/metrics`. Значение берётся Compose из локального `.env`, не записывается в `observability/prometheus.yaml` и не попадает в Docker image. У service API key должна быть роль `service` или другая роль с разрешением `metrics:read`.

### Как создавались docstring

Документирование выполнялось в несколько этапов:

1. Через модуль `ast` был собран полный список модулей, классов, обычных и асинхронных функций в `src/`, `scripts/` и `tests/`. Это позволило найти недокументированные области независимо от способа форматирования исходного кода.
2. Для каждого объекта описание формировалось по контексту реализации: учитывались модуль и класс, тело функции, ветвления, возвращаемые значения, изменяемое состояние и используемые зависимости. Основная пакетная обработка выполнялась через OpenAI `gpt-4.1`, а оставшиеся после ограничения частоты запросов описания — через `gpt-4.1-mini`.
3. Docstring описывает назначение объекта, публичный контракт, существенные ограничения или побочные эффекты. Пересказ имени и шаблоны вида «реализует операцию `<имя>`» не считаются документацией.
4. После пакетного формирования проводился семантический аудит. В частности, вручную удалялись неподтверждённые обещания атомарности и другие гарантии, которых фактически не обеспечивает реализация.
5. Код был повторно проверен через AST, `ruff`, `compileall` и полный набор `pytest`.

Docstring создавались как одноразовая часть разработки исходного кода, а не генерируются при импорте или запуске приложения. Для каждого объекта сначала определялись его роль в потоке данных, входные инварианты, наблюдаемый результат, исключения и побочные эффекты. Поэтому описание вроде «реализует `load_config`» считается недостаточным: для загрузчика должно быть указано, откуда берётся конфигурация, как разрешаются относительные пути и на каком этапе отклоняются несогласованные параметры. Для endpoint важно описать не только тип ответа, но и проверяемое разрешение, user scope и случаи отказа.

Правила закреплены в `tests/test_docstrings.py`. Проверка требует русский docstring для каждой области, отклоняет прежние фиктивные шаблоны и запрещает подменять описание повторением имени документируемого объекта. Обычные комментарии также должны быть русскоязычными; технические директивы `# type:`, `# noqa` и `# pragma:` исключены из языковой проверки.

Запустить проверку отдельно:

```powershell
python -m pytest tests/test_docstrings.py -q
```

## Архитектура модуля

```mermaid
flowchart LR
    Client["Swagger, CLI или API client"] --> Auth["API key или JWT + RBAC"]
    Auth --> InputGuard["Input guardrail"]
    InputGuard --> Runtime["Single-agent или LangGraph multi-agent"]
    Runtime --> RAG["Qdrant RAG"]
    RAG --> ContextGuard["Indirect-injection guardrail"]
    Runtime --> Tools["Tools и внешние API"]
    Runtime --> Memory["User-scoped memory"]
    Runtime --> OutputGuard["Output privacy и safety"]
    OutputGuard --> Client
    OutputGuard --> Review["Human review"]
    Auth --> Audit[("Append-only audit PostgreSQL / SQLite")]
    InputGuard --> Audit
    OutputGuard --> Audit

    Runtime -. "OTLP" .-> Collector["OpenTelemetry Collector"]
    Collector --> Jaeger["Jaeger traces"]
    Metrics["Prometheus /metrics"] --> Prometheus["Prometheus + Alertmanager"]
    Prometheus --> Grafana["Grafana dashboard"]
    Jaeger --> Grafana
```

## Оценка качества

Evaluation case задаёт пользовательский запрос и только проверяемые ожидания: обязательные и запрещённые факты, tools, роли и необходимость citations. Один кейс выполняется `evaluation.repeats` раз, поэтому отчёт показывает не только среднее качество, но и устойчивость поведения.

Рассчитываются:

- `task_success_rate` - доля запусков, в которых выполнены все условия кейса;
- `fact_precision`, `fact_recall`, `fact_f1` - покрытие ожидаемых фактов и доля утверждений ответа, имеющих опору в `expected_facts`;
- `unsupported_claim_rate` - доля запрещённых или дополнительных утверждений без опоры в `expected_facts`; сами фрагменты сохраняются в `unsupported_claims`;
- `consistency` - согласованность фактов, tools, ролей и результата между повторами;
- `average_latency_ms`, `p95_latency_ms` - средняя и p95 длительность;
- `average_cost_rub`, `total_cost_rub` - сопоставимая оценочная стоимость в RUB; исходные расходы каждого выполнения остаются в `costs_by_currency`, а иностранные тарифы пересчитываются по курсу ЦБ РФ с датой и источником;
- `currency_conversion_complete`, `unconverted_cost_count` - признак полноты конвертации; quality gate не проходит, если стоимость иностранного API не удалось перевести в RUB;
- `human_reviews_pending` - число ожидающих ручного решения ответов.

Это консервативная детерминированная проверка, а не LLM-as-a-judge. Дополнительное
утверждение не объявляется ложным, но считается неподтверждённым и уменьшает precision.
Поэтому критические кейсы должны содержать достаточно полный набор `expected_facts` и
`forbidden_facts`; для субъективной оценки остаётся human review. Каждый evaluation run
получает отдельные `user_id` и `session_id`, чтобы память предыдущего запуска не влияла
на последующие измерения.

Запуск реального multi-agent evaluation:

```powershell
rag-eval `
  --config config/multi_agent_openai.yaml `
  --suite config/evaluation/engineering_support_cases.yaml
```

Для GigaChat, local Qwen или смешанного routing явно выберите `multi_agent_gigachat.yaml`, `multi_agent_local.yaml` или `multi_agent_mixed.yaml`. Команда повторно использует существующие RAG embeddings и Qdrant, не пересчитывает векторы. При провале хотя бы одного quality gate процесс возвращает exit code `1`, что позволяет включить команду в CI.

Каждый запуск атомарно сохраняет:

```text
data/evaluation/runs/<run_id>/
├── report.json
├── results.jsonl
└── manifest.json
```

`report.json` содержит provider, model, hash конфигурации, метрики, решения output guardrail и результаты gates; абсолютные локальные paths в ответах редактируются. `manifest.json` фиксирует SHA-256 артефактов. Те же метрики и файлы записываются в MLflow experiment `rag-agent-quality`.

Пороги настраиваются в общем provider-конфиге:

```yaml
evaluation:
  repeats: 2
  min_task_success_rate: 0.75
  min_fact_f1: 0.70
  min_consistency: 0.70
  max_p95_latency_ms: 120000
  # Рубли после конвертации по официальному курсу ЦБ РФ.
  max_average_cost: 1.0
```

## Guardrails, приватность и human review

Pipeline выполняет четыре независимых этапа:

1. `input` блокирует явные русские и английские инструкции по отмене системных правил, подмене ролей и раскрытию system prompt;
2. `context` очищает аналогичные инструкции внутри извлечённых RAG chunks, поэтому текст источника не получает полномочия developer/system сообщения;
3. `tool_output` считает ответы HTTP/MCP/filesystem/code tools недоверенными данными,
   удаляет управляющие инструкции и только после этого возвращает очищенный результат LLM;
4. `output` удаляет API keys, Bearer/Basic credentials, email, телефон, номер банковской карты и абсолютные host/container paths; подозрение на раскрытие скрытых инструкций удерживает ответ для human review. Поле `source` в структурированных citations очищается отдельно.

Поиск секретов объединяет явные сигнатуры OpenAI, Hugging Face, GitHub, GitLab,
Slack, AWS, Google, JWT, Bearer/Basic и high-entropy detector из `detect-secrets`.
Одинаковая функция применяется ко входу, tool output, ответу и записи памяти, поэтому
standalone-токен нельзя сохранить только из-за отсутствия префикса `token=`.

При `action=review` клиент получает безопасное уведомление и `review_id`, а исходный очищенный ответ доступен только роли `operator`, `admin` или `service`:

- `GET /v1/reviews?review_status=pending` - очередь проверки;
- `POST /v1/reviews/{review_id}/decision` - approve/reject с комментарием;
- `GET /v1/security/audit` - append-only журнал решений и отказов доступа.

Regex guardrails являются первым детерминированным рубежом, а не полной защитой от всех форм prompt injection. Для production к ним добавляются provider moderation, DLP организации, минимальные tool permissions, изоляция code runner и ручное подтверждение операций высокого риска. В журнал не записывается полный пользовательский текст или секреты.

## API key, JWT и RBAC

`X-API-Key` остаётся сервисной аутентификацией и получает роль из `security.api_key_role`. HMAC JWT предназначен для пользовательской авторизации: сервер проверяет подпись, срок действия, issuer, audience и затем применяет RBAC. Observability-пресеты включают его через общий `config/profiles/support/security_jwt.yaml`; в остальных пресетах JWT остаётся выключенным до явного подключения этого слоя.

```yaml
security:
  require_api_key: true
  api_key_env: SUPPORT_SERVICE_API_KEY
  api_key_role: service
  jwt_enabled: true
  jwt_secret_env: SUPPORT_JWT_SECRET
  jwt_algorithm: HS256
  jwt_issuer: rag-support
  jwt_audience: rag-support-api
  enforce_user_scope: true
```

В `.env` задайте независимый случайный secret длиной не менее 32 байт. Это ключ сервера для подписи и проверки Bearer JWT, а не готовый токен пользователя; его нельзя передавать клиентам или сохранять в Git:

```dotenv
SUPPORT_JWT_SECRET=replace-with-at-least-32-random-characters
```

Сгенерировать значение можно стандартным криптографическим генератором Python:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

JWT выпускает доверенный компонент аутентификации, используя тот же secret. `X-API-Key` и Bearer JWT являются альтернативными способами входа: первый удобен для service-to-service запросов, второй сохраняет идентичность пользователя и его роли. Значения `SUPPORT_SERVICE_API_KEY` и `SUPPORT_JWT_SECRET` должны быть разными.

Если JWT включён, но переменная из `security.jwt_secret_env` отсутствует или пуста, `/ready` возвращает `503` и `details.security.jwt_secret_configured=false`. Это позволяет обнаружить ошибку развёртывания до первого защищённого запроса.

JWT должен содержать `sub`, `roles`, `iat`, `exp`, `iss=rag-support` и `aud=rag-support-api`. Swagger показывает две альтернативные схемы: `SupportApiKey` и `SupportBearer`. При `enforce_user_scope: true` роли `viewer`, `engineer` и `operator` не могут передать чужой `user_id`; межпользовательский доступ разрешён только `admin` и `service`.

Проверка выполняется не только на уровне типа операции. Сохранённые multi-agent runs,
orchestration jobs/events/cancel и A2A tasks сверяются с owner конкретного объекта;
знание чужого `run_id`, `job_id` или `task_id` не даёт доступ к данным. Прямые chat,
multi-agent и protocol LLM-вызовы дополнительно ограничены user-scoped token bucket;
при исчерпании квоты API отвечает `429` и заголовком `Retry-After`.

Роли и доступ:

| Роль       | Основные разрешения                                 |
| ---------- | --------------------------------------------------- |
| `viewer`   | чтение сессий, runs, orchestration status и metrics |
| `engineer` | диалог, своя память/сессия, запуск и чтение jobs    |
| `operator` | права инженера и human review                       |
| `admin`    | все API, включая security audit                     |
| `service`  | machine-to-machine доступ ко всем операциям         |

## OpenTelemetry, Prometheus и Grafana

Host-конфиги не отправляют telemetry без явного включения. Для Docker выберите observability-вариант того же provider-профиля. Примеры:

```dotenv
SUPPORT_AGENT_CONFIG=config/multi_agent_docker_openai_observability.yaml
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=replace-with-random-secret
```

`GRAFANA_ADMIN_USER` и обязательный `GRAFANA_ADMIN_PASSWORD` создают локальную учётную запись администратора Grafana при первом старте нового `grafana_data`. Compose намеренно завершает запуск ошибкой, если пароль не задан, и не подставляет демонстрационный `admin`. Они не связаны с `SUPPORT_SERVICE_API_KEY` или `SUPPORT_JWT_SECRET` и используются только для входа на `http://127.0.0.1:3000`. Для уже существующего volume изменение `.env` само по себе не меняет сохранённый пароль. Запустите `pwsh -File scripts/rebuild_docker.ps1`: скрипт передаёт новый пароль Grafana CLI через stdin и сохраняет существующие dashboards и volume.

Grafana использует только provisioned Prometheus/Jaeger datasource и dashboard проекта. Поэтому `GF_PLUGINS_PREINSTALL_DISABLED=true` отключает ненужную фоновую установку bundled plugins; каталоги `provisioning/alerting` и `provisioning/plugins` присутствуют явно, чтобы startup не выдавал ложные ошибки об отсутствующей конфигурации.

Доступны также:

- `multi_agent_docker_gigachat_openai_embeddings_observability.yaml`;
- `multi_agent_docker_gigachat_local_embeddings_observability.yaml`;
- `multi_agent_docker_local_observability.yaml`;
- `multi_agent_docker_mixed_observability.yaml`;
- соответствующие `support_agent_docker_*_observability.yaml` для single-agent сервиса.

Запуск:

```powershell
docker compose --profile observability up -d --build
docker compose --profile observability ps
```

Обновление пароля в уже созданном volume без его удаления:

```powershell
$grafanaPassword = (Get-Content .env | Where-Object { $_ -like 'GRAFANA_ADMIN_PASSWORD=*' }) -replace '^[^=]+=', ''
docker compose --profile observability exec grafana `
  grafana cli admin reset-admin-password $grafanaPassword
Remove-Variable grafanaPassword
```

Проверить учётную запись можно входом в Grafana или запросом `GET /api/user` с Basic Auth. Для JWT/RBAC проверяются четыре независимых случая: корректный `admin` JWT получает `200` на `/v1/security/audit`, роль без `audit:read` получает `403`, токен с неверной подписью получает `401`, запрос без credentials получает `401`.

Для распределённой очереди и BPMN профили комбинируются:

```powershell
docker compose `
  --profile observability `
  --profile orchestration `
  up -d --build
```

Интерфейсы после запуска:

- Swagger: `http://127.0.0.1:8000/docs`;
- Grafana: `http://127.0.0.1:3000`;
- Jaeger: `http://127.0.0.1:16686`;
- Prometheus: `http://127.0.0.1:9090`;
- Alertmanager: `http://127.0.0.1:9093`;
- raw metrics: `http://127.0.0.1:8000/metrics`.

FastAPI и исходящие HTTP-вызовы инструментируются автоматически. Celery worker включает instrumentation до создания Celery app, поэтому W3C trace context переносится через broker. При JSON logging записи содержат UTC timestamp, level, logger, event, request/job identifiers и активные `trace_id`/`span_id`; известные credentials редактируются до вывода.

Prometheus загружает правила `SupportAgentHighErrorRate`, `SupportAgentHighP95Latency`, `SupportAgentPromptInjectionDetected` и `SupportAgentHumanReviewBacklog`. Метрика `support_agent_human_reviews_pending` вычисляется по фактическому числу незакрытых записей review-store при чтении `/metrics`, поэтому backlog уменьшается после решения и не является числом новых событий за окно времени. Локальный Alertmanager использует пустой receiver и предназначен для демонстрации; production receiver для email, PagerDuty или webhook задаётся организацией отдельно.

## Тестирование

Новые тесты не вызывают LLM, embeddings, Qdrant или внешние API:

```powershell
python -m pytest `
  tests/test_agent_quality.py `
  tests/test_agent_security.py `
  tests/test_agent_observability.py `
  tests/test_multi_agent_core.py `
  tests/test_multi_agent_runtime.py `
  -q
```

Проверяются unit-контракты метрик, property-based диапазоны precision/recall/F1, prompt injection, privacy redaction, JWT RBAC, user isolation, audit, provider-профили, артефакты evaluation и уже существующая симуляция двух и более агентов с mock LLM/tools. Полная регрессия и инфраструктурная валидация:

```powershell
python -m pytest -q
ruff check src tests
python -m pip check
docker compose --profile observability --profile orchestration config --quiet
```

CI требует не менее 80% line coverage по исполняемому Python-ядру. Настройка находится
в `[tool.coverage.run]` и `[tool.coverage.report]` файла `pyproject.toml`. Coverage
измеряет весь каталог `src` без исключения CLI, LLM, Celery tasks, generation,
training или pipeline-модулей. Тяжёлые внешние границы подменяются контролируемыми
адаптерами, но тесты исполняют provider routing, batching/pooling embeddings,
tokenization, generation/evaluation/training lifecycle, pipeline orchestration,
`rag-index`, `llm-tune`, code-runner CLI и Celery worker task. Реальные
OpenAI/GigaChat/OpenWeather/Hugging Face интеграции остаются в ручном workflow
`live-api.yaml`, чтобы обычный CI не расходовал API-квоту.

## CI/CD и контроль поставки

Репозиторий содержит пять независимых GitHub Actions workflow:

- `.github/workflows/quality.yaml` запускается для pull request, push в перечисленные в нём ветки и вручную. Он проверяет зависимости, Ruff, агентные и оркестрационные тесты, сохраняет JUnit-отчёт, собирает Docker-образы и выполняет реальный HTTP smoke test контейнеров;
- `.github/workflows/frontend.yaml` проверяет TypeScript, ESLint, форматирование, unit-тесты, production-сборку и браузерные сценарии Chromium на desktop/mobile. В `quality.yaml` дополнительно проверяются актуальность сгенерированных API-типов и SQL-транзакции на настоящем PostgreSQL;
- `.github/workflows/agent-security.yaml` выполняет локальный статический анализ Trustabl для LangChain, MCP и OpenAI-контуров, проверяет зависимости по OSV, публикует SARIF/JSON-артефакты и блокирует только находки уровня `high` или `critical`;
- `.github/workflows/live-api.yaml` запускается только вручную и выполняет реальные запросы к выбранным внешним интеграциям через проектный код: OpenAI и GigaChat через `AgentRunner`, OpenWeatherMap через `get_weather`, Hugging Face через проверку токена Hub; перед GigaChat-вызовом workflow проверяет SHA-256 DER-отпечаток и срок действия включённого корневого сертификата Минцифры;
- `.github/workflows/container-release.yaml` при теге `v*` или ручном запуске публикует `support-agent` и `code-runner` в GitHub Container Registry. Тег текущей ветки/релиза создаётся всегда, а `latest` - только для тега или ручного запуска из `main`; образы получают BuildKit cache, SBOM и provenance attestation;
- `.github/dependabot.yml` еженедельно проверяет Python-зависимости, GitHub Actions и базовые Docker-образы.

Все сторонние Actions закреплены полными commit SHA, а рядом указан проверенный release tag. Версия Ruff и состав его правил также зафиксированы, поэтому обновление CI runner не меняет lint-политику неявно. Trustabl работает без LLM enrichment и не получает provider API keys: исходный код анализируется внутри GitHub runner, а отчёты сохраняются как workflow artifact и SARIF. Обычный CI не использует рабочие API-ключи и не расходует токены: `config/support_agent_docker_openai_smoke.yaml` создаёт OpenAI-клиенты с placeholder key, но не отправляет provider-запросы. Smoke test поднимает Qdrant, RabbitMQ, Redis, code runner, Celery worker и support-agent, создаёт отдельную трёхмерную Qdrant-коллекцию, а затем требует успешный `/ready` со статусами LLM, RAG и orchestration worker. После readiness дополнительно проверяются Swagger/OpenAPI, обязательный API key и блокировка prompt injection.

Реальные интеграции проверяются отдельно, чтобы pull request или автоматический push не создавали расходы. Выберите правильный тип секретов: откройте репозиторий GitHub → **Settings → Secrets and variables → Actions → Repository secrets** и добавьте значения с точными именами:

| Actions secret        | Для чего используется                                            | Когда обязателен                       |
| --------------------- | ---------------------------------------------------------------- | -------------------------------------- |
| `OPENAI_API_KEY`      | Один реальный ответ OpenAI через `AgentRunner`                   | `target=core`, `openai` или `all`      |
| `GIGACHAT_AUTH_KEY`   | Один реальный ответ GigaChat через `AgentRunner`                 | `target=core`, `gigachat` или `all`    |
| `OPENWEATHER_API_KEY` | Реальный запрос погоды для Екатеринбурга через tool              | `target=core`, `openweather` или `all` |
| `HF_TOKEN`            | Проверка аутентификации в Hugging Face Hub без скачивания модели | Только `target=huggingface` или `all`  |

`HF_TOKEN` не нужен для `core` и не участвует в вызовах OpenAI, GigaChat или OpenWeatherMap. Он нужен проекту при скачивании закрытых/ограниченных моделей и для повышенных лимитов Hub; в live workflow проверяется только по явному выбору.

Разделы **Agents**, **Codespaces** и **Dependabot** хранят другие, изолированные типы секретов. Workflow из `.github/workflows/*.yaml` читает именно **Actions secrets**; секрет из Agents/Codespaces/Dependabot автоматически ему недоступен. Не добавляйте реальные ключи в `.env.example`, YAML workflow, логи или артефакты.

Официальная документация: [использование секретов в GitHub Actions](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets), [различия Actions, Codespaces и Dependabot secrets](https://docs.github.com/en/code-security/reference/secret-security/secret-types), [ручной запуск workflow](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow) и [переменная `HF_TOKEN`](https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables).

GitHub регистрирует ручной `workflow_dispatch`, только когда соответствующий файл уже
присутствует в default branch репозитория. После этого в **Actions → Run workflow** поле
**Use workflow from** позволяет запускать тот же workflow для любой доступной ветки.
`quality.yaml` автоматически работает для веток из `on.push.branches`; проверки реальных
API и публикация контейнеров намеренно остаются ручными, чтобы обычный push не создавал
расходы и не перезаписывал GHCR-тег `latest`.

Параметр `target` workflow **Проверка реальных API** выбирает объём проверки: `core`
вызывает OpenAI, GigaChat и OpenWeatherMap; отдельные значения вызывают один API; `all`
дополнительно проверяет `HF_TOKEN`. Тот же безопасный скрипт можно выполнить локально:

```powershell
python scripts/check_live_integrations.py --target core
```

Workflow и локальный запуск сохраняют `artifacts/live-api-report.json`. В отчёт попадают только статусы, длительности, модели и обезличенные признаки ответа; значения секретов и полный текст ответа не сохраняются. Полная оценка качества с реальными LLM по-прежнему запускается осознанно командой `rag-eval`, потому что требует provider secret, готовую Qdrant collection и создаёт больше расходов.

Release-тег создаётся только после успешных обязательных checks:

```powershell
git tag v0.1.0
git push origin v0.1.0
```

В настройках GitHub branch protection для `main` следует сделать обязательными jobs `Python и конфигурации`, `Docker smoke test` и `Trustabl`. Публикация использует встроенный `GITHUB_TOKEN`; отдельный registry password не нужен. Для production deployment следующий environment-specific шаг должен ссылаться на immutable digest опубликованного образа, а не на `latest`.
