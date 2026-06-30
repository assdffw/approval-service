# approval-service

Backend-сервис согласования контента перед публикацией: принимает заявки на
согласование, фиксирует решение (approve / reject / cancel) и хранит
неизменяемый аудит-трейл по каждой заявке.

Стек: Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, PostgreSQL (prod/docker)
или SQLite (локально/тесты), pytest.

## Быстрый старт (Docker, рекомендуется)

```bash
docker compose up --build
```

Поднимется PostgreSQL и сам сервис. Миграции (`alembic upgrade head`)
прогоняются автоматически при каждом старте контейнера `api` — это
безопасно, Alembic просто ничего не делает, если схема уже актуальна.

API будет доступен на `http://localhost:8000`. Документация Swagger —
`http://localhost:8000/docs`.

Проверка:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

## Локальный запуск без Docker (SQLite)

Требуется Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                # по умолчанию использует SQLite-файл
alembic upgrade head
uvicorn app.main:app --reload
```

## Тесты

```bash
pip install -r requirements.txt     # pytest и httpx уже в requirements.txt
pytest -v
```

Тесты используют отдельный временный SQLite-файл и не трогают `.env` /
DATABASE_URL из окружения, поэтому их можно гонять без поднятого Postgres.

## Аутентификация (заглушка)

Реального identity-провайдера у сервиса нет — workspace, пользователь и
права приходят от вызывающей стороны. Для локального запуска и тестов
используется простая схема:

```
Authorization: Bearer <base64(json)>
```

где JSON внутри токена выглядит так:

```json
{
  "workspaceId": "ws_1",
  "userId": "usr_1",
  "actions": ["approval:read", "approval:create", "approval:decide", "approval:cancel"]
}
```

| Действие | Когда требуется |
|---|---|
| `approval:read` | `GET` заявок (список и одна заявка) |
| `approval:create` | создание заявки |
| `approval:decide` | `approve` / `reject` |
| `approval:cancel` | `cancel` |

`workspaceId` из токена обязан совпадать с `{workspace_id}` в пути запроса —
иначе `403`. Это и есть механизм изоляции между workspace'ами: токен,
выданный для `ws_1`, физически не может прочитать или изменить данные
`ws_2`, даже если в URL подставить чужой id.

Сгенерировать тестовый токен (Python):

```python
import base64, json
token = base64.urlsafe_b64encode(json.dumps({
    "workspaceId": "ws_1",
    "userId": "usr_1",
    "actions": ["approval:read", "approval:create", "approval:decide", "approval:cancel"],
}).encode()).decode()
print(f"Authorization: Bearer {token}")
```

В реальном развёртывании эта заглушка меняется на один dependency
(`app/auth.py: get_auth_context`) — например, на проверку подписанного JWT
или интроспекцию токена через auth-сервис платформы. Остальной код сервиса
этого изменения не заметит.

## Пример использования

```bash
TOKEN="<вставить токен из примера выше>"

curl -X POST http://localhost:8000/api/v1/workspaces/ws_1/approval-requests \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{
    "sourceType": "publication",
    "sourceId": "pub_123",
    "title": "Instagram reel draft",
    "description": "Needs final approval",
    "reviewerUserIds": ["usr_1", "usr_2"]
  }'

curl http://localhost:8000/api/v1/workspaces/ws_1/approval-requests \
  -H "Authorization: Bearer $TOKEN"

curl -X POST http://localhost:8000/api/v1/workspaces/ws_1/approval-requests/<id>/approve \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"comment": "Approved"}'
```

`Idempotency-Key` опционален на всех `POST`-эндпоинтах, но рекомендуется:
повтор того же запроса с тем же ключом не создаст дубль и не изменит
состояние дважды (см. `DESIGN.md`).

## Структура проекта

```
app/
  main.py                  # FastAPI app, middleware, обработчики ошибок
  config.py                # настройки из переменных окружения
  database.py               # engine/session/Base
  models.py                  # ORM-модели (ApprovalRequest, AuditLog, OutboxEvent, IdempotencyKey)
  schemas.py                # Pydantic-схемы запросов/ответов
  auth.py                    # auth-заглушка
  crud.py                    # бизнес-логика и переходы состояний
  audit.py                   # запись в аудит-трейл
  events.py                  # outbox для событий
  idempotency.py             # дедупликация повторных запросов
  routers/
    health.py                # /health, /ready
    approval_requests.py     # основной API
alembic/                     # миграции БД
tests/                        # pytest
Dockerfile
docker-compose.yml
DESIGN.md                    # модель данных, границы сервиса, компромиссы
```

Подробности по модели данных, обработке повторов, событиям/интеграции и
известным компромиссам — в [`DESIGN.md`](./DESIGN.md).
