# Технології розроблення серверних компонентів

Серверний застосунок для обліку витрат користувачів. Застосунок складається з двох мікросервісів з незалежними базами PostgreSQL. У ЛР №6 додано спостережуваність: розподілене трасування, метрики, структуровані логи та Grafana Dashboard.

## Лабораторні роботи

- ЛР №1 (`lab1`) — Docker, Healthcheck API та CI.
- ЛР №2 (`lab2`) — REST API та In-Memory сховище.
- ЛР №3 (`lab3`) — PostgreSQL, ORM, Alembic та DTO.
- ЛР №4 (`lab4`) — Argon2id, JWT, RBAC та Pytest.
- ЛР №5 (`lab5`) — мікросервісна декомпозиція, gRPC, Protobuf та JSON-RPC 2.0.
- ЛР №6 (`lab6`) — OpenTelemetry, Jaeger, Prometheus, Grafana та кореляція логів.

## Індивідуальний варіант

N = 19; V = (19 % 3) + 1 = 2 — персональні та глобальні категорії витрат.

## Архітектура

| Сервіс | Відповідальність | Адреса на хості |
|---|---|---|
| User Service | Користувачі, Argon2id, JWT, RBAC | http://localhost:8082 |
| Expense Service | Категорії, витрати, JSON-RPC | http://localhost:8081 |
| AuthService (gRPC) | ValidateToken, CheckUser | localhost:50051 |
| ExpenseMaintenance (gRPC) | CleanupUser | Внутрішня адреса expense-service:50052 |

Кожен сервіс має власні ORM-моделі, міграції Alembic та контейнер PostgreSQL 16. Бази ізольовані окремими Docker-мережами й не публікують порти на хості. Expense Service перевіряє JWT та існування користувача через gRPC; токен передається в Metadata `authorization: Bearer <token>`. Перехоплювач перевіряє токени та ролі. Видалення користувача викликає CleanupUser для видалення його витрат і персональних категорій. Операція синхронна, але не є атомарною розподіленою транзакцією.

Ролі: `user` — власні дані, `auditor` — читання всіх даних, `admin` — повний доступ і керування ролями. Глобальні категорії доступні всім для читання, створення та видалення — лише адміністратору.

## Запуск

Потрібні Docker Compose та Python 3.14 (для локальних тестів і генерації ключа).

```bash
if [ ! -e .env ]; then
  (umask 077; python -c 'import secrets; print("JWT_SECRET_KEY=" + secrets.token_hex(32))' > .env)
fi
docker compose up --build -d
```

Міграції застосовуються автоматично. Дані PostgreSQL зберігаються у volumes `user_data` та `expense_data`, метрики Prometheus і налаштування Grafana — у `prometheus_data` та `grafana_data`. Старі дані моноліту не імпортуються автоматично.

Одноразове створення адміністратора:

```bash
docker compose exec user-service flask --app user_service.app create-admin --username admin --name Administrator
```

Перевірка готовності:

```bash
curl -fsS http://localhost:8082/healthz/ready
curl -fsS http://localhost:8081/healthz/ready
```

Зупинка зі збереженням даних: `docker compose down`.

## API

| Метод | User Service |
|---|---|
| POST | `/register`, `/login`, `/user` |
| GET | `/users`, `/user/<id>` |
| PATCH | `/user/<id>/role` |
| DELETE | `/user/<id>` |

| Метод | Expense Service |
|---|---|
| GET | `/category`, `/record/<id>`, `/record?user_id=X&category_id=Y` |
| POST | `/category`, `/category/global`, `/record`, `/rpc` |
| DELETE | `/category/<id>`, `/record/<id>` |

Обидва сервіси підтримують GET `/healthz/live` та `/healthz/ready`. Реєстрація, логін і Healthcheck — публічні; інші операції потребують JWT.

```bash
curl -X POST http://localhost:8082/register \
  -H 'Content-Type: application/json' \
  -d '{"name":"Demo User","username":"demouser","password":"DemoPassword123"}'
```

```bash
curl -X POST http://localhost:8082/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"demouser","password":"DemoPassword123"}'
```

Передавати отриманий Access Token у заголовку `Authorization: Bearer <token>`.

### JSON-RPC 2.0

POST `http://localhost:8081/rpc`, методи `create_record` та `get_record`. Підтримуються одиночні, пакетні запити та notifications. Приклад batch payload (ID користувача й категорії замінити на наявні):

```json
[
  {"jsonrpc":"2.0","method":"create_record","params":{"user_id":1,"category_id":1,"amount":100.0},"id":1},
  {"jsonrpc":"2.0","method":"create_record","params":{"user_id":1,"category_id":1,"amount":45.5},"id":2}
]
```

Кожен елемент пакета обробляється незалежно. Помилки повертаються в полі `error`.

### Генерація Protobuf stubs

```bash
python -m pip install -r requirements.txt
python -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. proto/auth.proto proto/expense.proto
```

## Спостережуваність (ЛР №6)

Спільний модуль `telemetry.py` налаштовує OpenTelemetry SDK, експорт OTLP, інструментування Flask, gRPC і SQLAlchemy та JSON-логування для обох мікросервісів.

```mermaid
flowchart LR
    U[User Service] <-->|gRPC + Trace Context| E[Expense Service]
    U -->|OTLP| C[OTel Collector]
    E -->|OTLP| C
    C -->|Traces| J[Jaeger]
    P[Prometheus] -->|Scrape :8889| C
    G[Grafana] -->|PromQL| P
    U --> L[JSON logs / Docker]
    E --> L
```

| Компонент | Адреса |
|---|---|
| OpenTelemetry Collector | `otel-collector:4317` (OTLP gRPC), `:4318` (OTLP HTTP), внутрішні порти |
| Jaeger | http://localhost:16686 |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000/d/lab6-observability |

Конфігурація Collector: `monitoring/otel-collector-config.yaml`; конфігурація Prometheus: `monitoring/prometheus.yaml`. Collector приймає spans та метрики через OTLP, передає трасування до Jaeger та надає метрики для опитування Prometheus на внутрішньому порту 8889. Період експорту метрик і scrape interval — 5 секунд.

### Distributed Tracing

Контекст W3C Trace Context передається через HTTP-заголовок `traceparent` та gRPC Metadata. HTTP-запит до Expense Service, виклик `ValidateToken` у User Service та SQL-операції утворюють єдине дерево spans.

Для демонстрації виконати авторизований запит (отримання `ADMIN_TOKEN` описано в розділі Bruno):

```bash
curl -fsS http://localhost:8081/category -H "Authorization: Bearer $ADMIN_TOKEN"
```

У Jaeger вибрати `expense-service`, знайти трасування `GET /category` і відкрити дерево spans обох сервісів. Експорт виконується асинхронно.

### Метрики

| Метрика Prometheus | Тип | Призначення |
|---|---|---|
| `app_http_requests_total` | Counter | Завершені HTTP-запити |
| `app_http_request_duration_milliseconds_bucket` | Histogram | Розподіл тривалості HTTP-запитів, мс |
| `app_users_registered_total` | Counter | Успішні реєстрації |
| `app_expenses_created_total` | Counter | Успішно створені витрати (REST та JSON-RPC) |

HTTP-метрики містять атрибути `service_name`, `http_request_method`, `http_route`, `http_response_status_code`. Histogram також експортує серії `_count` та `_sum`. Бізнес-лічильники збільшуються після успішного збереження даних; вони відображають події, а не загальну кількість записів у БД, і скидаються при перезапуску процесу.

Приклади PromQL:

```promql
sum by (service_name) (rate(app_http_requests_total[1m]))
histogram_quantile(0.95, sum by (service_name, le) (rate(app_http_request_duration_milliseconds_bucket[1m])))
```

### Grafana Dashboard

Джерело даних Prometheus та дашборд `Lab 6 - Microservices Observability` створюються автоматично через provisioning. JSON дашборду: `monitoring/grafana/dashboards/lab6-observability.json`.

Панелі: статус Collector, частота HTTP-запитів, HTTP-коди відповідей, частка помилок 5xx, середня затримка, P95, реєстрації та створені витрати. Для появи бізнес-метрик необхідно виконати відповідні успішні операції після запуску сервісів. Стандартні облікові дані Grafana: `admin` / `admin`; початковий пароль можна задати через `GRAFANA_ADMIN_PASSWORD` у `.env` перед першим запуском Grafana.

### Структуровані логи

```bash
docker compose logs --tail=50 user-service expense-service
```

Приклад прикладного JSON-логу:

```json
{"timestamp":"2026-12-10T22:21:21.674841+00:00","level":"INFO","service":"expense-service","logger":"expense_service.app","message":"HTTP GET /category -> 200","trace_id":"4c9b4fabb075bcaadf9362598bf938f1","span_id":"cb0185bf4466fe76"}
```

Повідомлення HTTP та відповідного gRPC-виклику мають однаковий `trace_id` та різні `span_id`. За `trace_id` можна знайти трасування в Jaeger. Для повідомлень поза активним span ідентифікатори дорівнюють `"0"`. Логи доступні через Docker; окреме централізоване сховище логів не використовується.

## Тестування

### Pytest

Окреме тестове середовище `lab6-test` використовує незалежні volumes та порти: User REST — 18082, Expense REST — 18081, User gRPC — 15051, Jaeger — 16687, Prometheus — 19090, Grafana — 13000.

```bash
docker compose -p lab6-test -f docker-compose.yaml -f docker-compose.test.yaml up --build -d
```

Після готовності обох сервісів (`/healthz/ready` на портах 18082 та 18081):

```bash
docker compose -p lab6-test -f docker-compose.yaml -f docker-compose.test.yaml exec -T user-service \
  flask --app user_service.app create-admin --username testadmin \
  --name 'Test Administrator' --password Lab5TestPassword123
python -m pytest tests/ -v
```

Результат локального тестування ЛР №6: **18/18** (4,66 с). Перевірено REST, JSON-RPC, gRPC, RBAC, каскадне видалення, надходження spans і метрик, а також автоматичне створення дашборду в новому тестовому середовищі.

```bash
curl -fsS http://localhost:16687/api/v3/services
curl -fsS http://localhost:19090/api/v1/label/__name__/values
curl -fsS http://localhost:13000/api/health
```

Очищення тільки тестового середовища:

```bash
docker compose -p lab6-test -f docker-compose.yaml -f docker-compose.test.yaml down -v
```

### Bruno OpenCollection

Колекція містить 84 YAML-запити: 72 REST, 8 JSON-RPC та 4 gRPC.

Отримання JWT адміністратора без збереження пароля в історії команд:

```bash
ADMIN_TOKEN=$(python -c 'import json,getpass; print(json.dumps({"username":"admin","password":getpass.getpass("Admin password: ")}))' \
  | curl -fsS -X POST http://localhost:8082/login -H 'Content-Type: application/json' --data-binary @- \
  | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
```

```bash
cd bruno_collection
bru run --exclude-tags=grpc --env-var "adminToken=$ADMIN_TOKEN"
cd ..
```

Результат локального HTTP-тестування у ЛР №5: **80/80**. Для gRPC у Bruno відкрити запити 81–84, встановити змінну `adminToken` та `grpcUserId` (ID наявного користувача), використати `proto/auth.proto` із колекції. Очікувані статуси: OK, OK, UNAUTHENTICATED, UNAUTHENTICATED. gRPC перевіряється автоматично через Pytest.

## CI

GitHub Actions: встановлення залежностей, Ruff, перевірка Compose, запуск восьми контейнерів, створення тестового адміністратора, Pytest, перевірка наявності обох сервісів у Jaeger, доступності Collector та кастомних метрик у Prometheus, автоматично створеного дашборду Grafana. Після завершення тестове середовище очищується. Залежності зафіксовані в `requirements.txt`.

Локальна конфігурація використовує HTTP та gRPC без TLS на loopback-адресах. Для production необхідні TLS, захищене керування секретами та механізми узгодженого міжсервісного видалення.
