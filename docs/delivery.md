# Комплект сдачи и матрица соответствия

Документ собирает четыре обязательных элемента [комплекта сдачи](validation.md#комплект-сдачи): инструкции запуска и сброса с закреплёнными версиями, описание фасадного API для мобильного клиента с примерами, сводку прогонов по источникам данных и таблицу соответствия требованиям ТЗ v2 и положения.

## 1. Локальный стенд, сброс и закреплённые версии

### Сборка, запуск и сброс

Подробные команды приведены в [плане разработки](project-plan.md#первый-запуск-бэкенда-и-фронтенда).

- **Локальная установка и импорт пакета организаторов (`docs/Хакатон/`)**:
  ```bash
  test -f .env || cp .env.example .env
  uv sync --locked
  uv run --locked --env-file .env python -m backend.archive
  (cd frontend/frontend && npm ci && npx expo export --platform web)
  uv run --locked --env-file .env uvicorn backend.web:create_web_app --factory --host 127.0.0.1 --port 8000 --no-access-log
  ```
- **Запуск в Docker Compose (`whisper` + `backend` + Metro для Expo Go)**. Сначала поднимите [нативный `llama-server` с Metal](project-plan.md#qwen-на-macos).
  ```bash
  docker compose up --build
  ```
  Порты `11434` (`llama`), `9000` (`whisper`), `8000` (`backend`) и `8081` (`expo`) на хосте привязаны к `127.0.0.1`. Бэкенд обращается к нативной Qwen через `http://host.docker.internal:11434/v1`. Контекст модели составляет 32 768 токенов. Сервис `whisper` работает полностью офлайн по смонтированному пути `WHISPER_MODEL_DIR` (`WHISPER_MODEL_PATH=/whisper-models/large-v3-turbo`). Контейнер `expo` запускается в режиме `--tunnel` с проксированием `/api/*` и `/healthz` на `http://backend:8000` для быстрого показа на телефоне через QR в Expo Go.
- **Сброс состояния стенда**:
  - Локальный запуск: удалите файл SQLite, указанный в `VADAROD_DB` (по умолчанию `.var/demo.sqlite3`), заново выполните `uv run --locked --env-file .env python -m backend.archive` и перезапустите `uvicorn`.
  - Docker Compose: `docker compose down -v && docker compose up --build` (удаляет том `vadarod_var` и при старте импортирует пакет заново).
  - Сценарий отказа после приёма: запускайте с отдельной свежей базой и `VADAROD_DEMO_DECLINE=1`.
  - Сценарий синтетической регулярности: `uv run --locked python -m backend.archive --db .var/forecast-demo.sqlite3 --forecast-demo`.

### Закреплённые версии модели и зависимостей

- **Локальная модель на macOS**: `Qwen3.5-4B-Q4_K_M.gguf` (`llama-server` 0.9.0, сборка 12110, Metal, `--n-gpu-layers all`, alias `Qwen3.5-4B`, `--ctx-size 32768`, `--flash-attn on`, `--cache-type-k q8_0`, `--cache-type-v q8_0`, бюджет `LLAMA_CONTEXT_MEMORY_MB=2048`, `--parallel 1`, `--reasoning off`, `--reasoning-budget 0`) и офлайн-сервис `whisper` (`Dockerfile.whisper`, `faster-whisper==1.2.1`, смонтированный путь `WHISPER_MODEL_PATH=/whisper-models/large-v3-turbo`, `compute_type=int8`, `beam_size=5`, `language=ru`, `local_files_only=True`).
- **Python (`pyproject.toml`, `uv.lock`)**: `Python >= 3.12`, `fastapi==0.165.0`, `httpx2==2.17.0`, `pydantic==2.14.4`, `python-multipart==0.0.34`, `starlette==1.10.0`, `uvicorn==0.55.0`.
- **Мобильный и веб-клиент (`frontend/frontend/package.json`, `package-lock.json`)**: `expo ~58.1.0`, `expo-audio ~58.0.12`, `expo-router ~58.0.33`, `react 19.3.0`, `react-native 0.88.1`, `react-native-web ~0.21.4`, `typescript ~6.0.3`.

## 2. Описание фасада для мобильного клиента

Фасад реализован в [backend/api.py](../backend/api.py). Сессия передаётся через HTTP-only cookie `vadarod_demo` и заголовок `X-Demo-Session` (для Expo Go / нативного клиента). Все ответы содержат `"simulation": true`.

| Маршрут | Назначение |
| --- | --- |
| `POST /api/session`, `GET /api/session`, `POST /api/session/logout` | Открытие/переключение демо-профиля, восстановление сессии, отзыв сессии |
| `GET /api/accounts`, `GET /api/documents`, `GET /api/documents/{id}` | Счета и остатки активного профиля, пагинированный список и карточка документа |
| `POST /api/chat` | Отправка текстовой реплики, продолжение уточнения (`trace_id`, `version`), явная отмена карточки (`draft_id`, `draft_version`), кросс-ходовой контекст и цепочка рассуждений |
| `POST /api/speech/transcribe` | Передача голосовой записи (`multipart/form-data`) в локальный офлайн-сервис Whisper для подстановки распознанного русского текста в чат |
| `POST /api/chat/choices` | Выбор варианта уточнения (`trace_id`, `version`, `choice`) |
| `POST /api/chat/forecast-action` | Действия в карточке прогноза: `compare`, `prepare`, `update`, `remove` |
| `GET /api/drafts`, `GET /api/drafts/{id}` | Список и актуальное состояние карточки платежа |
| `POST /api/drafts/{id}/signature-challenge` | Запрос учебного 4-значного SMS-кода и проверка возможного дубля (без записи в банк) |
| `POST /api/drafts/{id}/confirm` | Подтверждение конкретной версии карточки кодом и последовательная отправка `POST -> PATCH -> POST sign` |
| `POST /api/drafts/{id}/cancel` | Отмена открытой карточки до подписания с отзывом учебного кода |
| `GET /api/traces/{id}` | Объяснение и структурированный журнал событий для конкретной трассы |

### Примеры запросов и ответов

1. **Начальный запрос и уточнение (`POST /api/chat`)**:
   ```json
   // Запрос 1
   {"message": "Переведи денег"}
   // Ответ 1
   {
     "trace_id": "a1b2...",
     "version": 1,
     "state": "clarification",
     "message": "Укажите сохранённого получателя, сумму, назначение. Назначение введите после «назначение:».",
     "data": {},
     "actions": [],
     "can_continue": true,
     "simulation": true
   }
   ```
   ```json
   // Запрос 2 (уточнение в той же трассе)
   {"message": "850 BYN для 200000101, назначение: Оплата по договору", "trace_id": "a1b2...", "version": 1}
   ```
2. **Запрос учебного SMS-кода (`POST /api/drafts/{id}/signature-challenge`)**:
   ```json
   // Запрос (при первом обращении или с acknowledged_document_id при предупреждении о дубле)
   {"version": 1}
   // Ответ (учебный код; банковская запись ещё не создана)
   {"code": "4812", "expires_at": 1796197720.0, "simulation": true}
   ```
3. **Подтверждение версии и отправка в симуляцию (`POST /api/drafts/{id}/confirm`)**:
   ```json
   // Запрос
   {"version": 1, "code": "4812"}
   // Ответ (после POST -> PATCH -> POST sign)
   {
     "id": "d4e5...",
     "version": 1,
     "trace_id": "a1b2...",
     "stage": "accepted",
     "bank_status": 17020,
     "document_id": 20095222,
     "payment_status": {
       "document_id": 20095222,
       "stage": "accepted",
       "bank_status": 17020,
       "source": "mock_sign",
       "beneficiary_credit": "unknown",
       "message": "Платёж принят банком, исполнение ещё не подтверждено..."
     },
     "simulation": true
   }
   ```
4. **Чтение результата и объяснения (`GET /api/drafts/{id}`, `GET /api/traces/{id}`)**:
   - `GET /api/drafts/{id}` возвращает обновлённое состояние (`executed` / `17041` или `declined` с `business_description`).
   - `GET /api/traces/{id}` возвращает `facts` и хронологический журнал `events` (`bank.call`, `bank.result` с парным `request_id`, `preview.ready`, `signature.requested`, `confirm.recorded`, `sign.accepted`, `payment.executed`/`payment.declined`) без кода и полных счетов.

## 3. Сводка источников данных по проверкам

Согласно § 3 ТЗ v2 и Q&A Лашутко, в отчёте различаются прогоны на локальном импорте пакета организаторов (`docs/Хакатон/`) и на детерминированных собственных фикстурах той же схемы.

| Источник данных | Где используется | Что покрывает |
| --- | --- | --- |
| Импорт пакета организаторов (`docs/Хакатон/`) | `tests/test_archive.py`, `tests/test_api.py`, `tests/test_bank_gateway.py`, `tests/test_demo_integration.py`, `tests/test_dialogue_regressions.py`, `tests/test_duplicate_payments.py`, `tests/test_forecast.py`, `tests/test_forecast_features.py`, `tests/test_chat_live.py`, браузерный стенд и ролики | T1–T16 (P1 `20095193` ООО Альфа, P2 `20095197` ООО Гамма, P3 клиенты без счетов `2000000024` и многосчётовый профиль `2000000030` с `CP-007-1`/`CP-007-2`), T17–T20, T22–T25 |
| Собственные детерминированные фикстуры той же схемы | `tests/test_bank.py`, `tests/test_chat.py`, `tests/test_forecast_history.py` (`--forecast-demo`) | Изолированные юнит-проверки контрактов `bank.py` (T7–T10, T15–T16), маршрутизация и классификатор `chat.py` (T1–T6, T11–T14), оценка регулярных списаний по 3 месяцам истории (T21) |

## 4. Таблица соответствия ТЗ v2 и публичному положению

Сопоставление охватывает операции F1–F7 (§ 2.1 ТЗ v2) и обе оценочные матрицы (§ 3 ТЗ v2 и п. 17 [положения](sources/vadarod-regulations.pdf#page=5)).

| Требование / критерий | Баллы (v2 / Положение) | Сценарий демо | Автотест и живая проверка | Трасса и события аудита |
| --- | --- | --- | --- | --- |
| F1 · Приём запроса | 4 / 3 | Ввод текста в чат, уточнение суммы/получателя/назначения | `test_chat.py`, `test_dialogue_regressions.py`, `test_chat_live.py` (T1, T2, T22) | `intent.local_model`, `payment.missing_fields`, `input.invalid` |
| F2 · Цепочка действий (multi-step) | 4 / 3 + 10 / 10 | Быстрый запрос P1, повтор пустого поиска с новым периодом | `test_api.py`, `test_bank_gateway.py`, `test_chat_live.py` (T3–T5, T9, T15) | `bank.call` ↔ `bank.result` с общим `request_id`, единый `document_id` для `create`/`patch`/`sign` |
| F3 · Поиск и разбор транзакций | 4 / 3 | «Найди платёж…» → карточка с датой, суммой, назначением и кнопкой «Открыть в документах» | `test_chat.py`, `test_dialogue_regressions.py`, `test_chat_live.py` (T4–T5) | `history.selected`, `history.empty`, `open_document` |
| F4 · Подготовка платежа и подтверждение | 4 / 3 + 12 / 12 | Предпросмотр, запрос учебного SMS-кода, ввод кода, отмена «нет» / «отмени» | `test_api.py`, `test_bank.py`, `test_duplicate_payments.py`, `test_chat_live.py` (T3, T7–T10, T24) | `preview.ready`, `signature.requested`, `confirm.recorded`, `confirm.chat_denied`, `draft.cancelled` |
| F5 · Финансовый прогноз | 4 / 3 | Вопрос «Хватит ли…?» без плана и с датами/резервом/поступлением (P5) | `test_forecast.py`, `test_forecast_features.py`, `test_forecast_history.py`, `test_chat_live.py` (T11–T12, T17–T21, T23, T25) | `forecast.calculated`, `forecast.plan_updated`, `forecast.plan_removed`, `forecast.prepare` |
| F6 · Обработка ошибок и неоднозначностей | 4 / 3 + 16 / 12 | Конфликт счёта P2 (`ООО Гамма`), HTTP 500 при чтении/записи, отрицательная сумма, пустой период | `test_api.py`, `test_bank_gateway.py`, `test_dialogue_regressions.py`, `test_chat_live.py` (T2, T4–T6, T13) | `recipient.conflict`, `bank.result` (`status: 500/502/504`, `code`), `history.incomplete`, `payment.structure_invalid` |
| F7 · Объяснимость и логирование | 4 / 3 + 8 / 8 + 14 / 15 + 12 / 12 | Кнопка «Почему? · Журнал», вопрос «Почему ты так решил?», «Деньги уже у получателя?» | `test_api.py`, `test_dialogue_regressions.py`, `test_chat_live.py` (T6, T11–T14, T16) | `GET /api/traces/{id}`, разделение фактов/допущений, `beneficiary_credit: "unknown"`, маски без кода и полных IBAN |
| Расширяемость слоя доступа к данным | — / 10 | Изоляция оркестратора через `BankGateway` и типизированный HTTP-контракт | `test_bank_gateway.py`, `test_archive.py` (T15) | `backend/bank_gateway.py`, `bank.call` / `bank.result` |
| § 5 Регуляторные ограничения | Обязательно | Вход в демо, учебный SMS-код в карточке, локальная Qwen, loopback-порты, отсутствие записи без кода | `test_api.py`, `test_chat.py`, `docker compose config` | Отсутствие внешних LLM-вызовов, фильтрация секретов/кода из журнала |
