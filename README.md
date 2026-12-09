# Технології розроблення серверних компонентів

Серверний застосунок для обліку витрат користувачів. У ЛР №5 моноліт декомпоновано на два мікросервіси з незалежними базами PostgreSQL.

## Лабораторні роботи

- ЛР №1 (`lab1`) — Docker, Healthcheck API та CI.
- ЛР №2 (`lab2`) — REST API та In-Memory сховище.
- ЛР №3 (`lab3`) — PostgreSQL, ORM, Alembic та DTO.
- ЛР №4 (`lab4`) — Argon2id, JWT, RBAC та Pytest.
- ЛР №5 (`lab5`) — мікросервісна декомпозиція, gRPC, Protobuf та JSON-RPC 2.0.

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

Міграції застосовуються автоматично. Дані зберігаються у volumes `user_data` та `expense_data`. Старі дані моноліту не імпортуються автоматично.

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

## Тестування

### Pytest

Окреме тестове середовище використовує порти 18082, 18081 та 15051 і незалежні volumes.

```bash
docker compose -p lab5-test -f docker-compose.yaml -f docker-compose.test.yaml up --build -d
```

Після готовності обох сервісів (`/healthz/ready` на портах 18082 та 18081):

```bash
docker compose -p lab5-test -f docker-compose.yaml -f docker-compose.test.yaml exec -T user-service \
  flask --app user_service.app create-admin --username testadmin \
  --name 'Test Administrator' --password Lab5TestPassword123
python -m pytest tests/ -v
```

Результат локального тестування: **18/18**.

Очищення тільки тестового середовища:

```bash
docker compose -p lab5-test -f docker-compose.yaml -f docker-compose.test.yaml down -v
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

Результат локального HTTP-тестування: **80/80**. Для gRPC у Bruno відкрити запити 81–84, встановити змінну `adminToken` та `grpcUserId` (ID наявного користувача), використати `proto/auth.proto` із колекції. Очікувані статуси: OK, OK, UNAUTHENTICATED, UNAUTHENTICATED. gRPC також перевірено автоматично через Pytest.

## CI

GitHub Actions: встановлення залежностей, Ruff, перевірка Compose, запуск двох сервісів та двох PostgreSQL, створення тестового адміністратора, Pytest, очищення тестового середовища. Залежності зафіксовані в `requirements.txt`.

Локальна конфігурація використовує HTTP та gRPC без TLS на loopback-адресах. Для production необхідні TLS, захищене керування секретами та механізми узгодженого міжсервісного видалення.
