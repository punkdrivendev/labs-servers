# Технології розроблення серверних компонентів

Серверний застосунок для обліку витрат користувачів.

## Використані технології

Python 3.14, Flask, PostgreSQL 16, SQLAlchemy,
Alembic, Pydantic, Argon2id, JWT, Pytest, Ruff,
Docker Compose, Bruno OpenCollection, GitHub Actions.

## Лабораторні роботи

- ЛР №1 — контейнеризація, Healthcheck API та CI.
- ЛР №2 — REST API та In-Memory сховище.
- ЛР №3 — PostgreSQL, ORM, міграції та DTO.
- ЛР №4 — JWT-аутентифікація, RBAC та автоматизоване тестування.

## Індивідуальний варіант

N = 19

V = (19 % 3) + 1 = 2

Варіант №2 — персональні та глобальні категорії.

Глобальні категорії доступні всім користувачам,
персональні — їхньому власникові та відповідно
до прав доступу адміністратора й аудитора.

## Запуск застосунку

Створити файл `.env` із секретним ключем JWT
(якщо файл ще не існує):

```bash
if [ ! -e .env ]; then
  (umask 077; python -c 'import secrets; print("JWT_SECRET_KEY=" + secrets.token_hex(32))' > .env)
fi
```

Запустити контейнери:

```bash
docker compose up --build -d
```

Адреса застосунку: http://localhost:8080

Міграції Alembic застосовуються автоматично.
Дані PostgreSQL зберігаються у volume `postgres_data`.

Створення адміністратора:

```bash
docker compose exec app flask --app app create-admin --username admin --name Administrator
```

Зупинка застосунку:

```bash
docker compose down
```

## Аутентифікація

Реєстрація:

```bash
curl -X POST http://localhost:8080/register \
  -H "Content-Type: application/json" \
  -d '{"name":"Test User","username":"testuser","password":"TestPassword123"}'
```

Вхід:

```bash
curl -X POST http://localhost:8080/login \
  -H "Content-Type: application/json" \
  -d '{"username":"testuser","password":"TestPassword123"}'
```

Отриманий JWT передається в заголовку
`Authorization: Bearer <access_token>`.

Паролі зберігаються у вигляді хешів Argon2id.
Термін дії Access Token — одна година.

## Рольова модель RBAC

| Роль | Права доступу |
|---|---|
| user | Робота з власними даними |
| auditor | Перегляд даних без можливості зміни |
| admin | Повний доступ та керування ролями |

Коди помилок доступу:

- 401 — відсутній або недійсний токен.
- 403 — недостатньо прав.
- 404 — ресурс відсутній або недоступний користувачеві.

## REST API

| Метод | Ендпоінт |
|---|---|
| GET | `/healthz/live` |
| GET | `/healthz/ready` |
| POST | `/register` |
| POST | `/login` |
| GET | `/users` |
| GET | `/user/<id>` |
| POST | `/user` |
| DELETE | `/user/<id>` |
| PATCH | `/user/<id>/role` |
| GET | `/category` |
| POST | `/category` |
| POST | `/category/global` |
| DELETE | `/category/<id>` |
| POST | `/record` |
| GET | `/record/<id>` |
| DELETE | `/record/<id>` |
| GET | `/record?user_id=X&category_id=Y` |

## Тестування

### Pytest

Одноразово створити окрему тестову базу:

```bash
docker compose exec db createdb -U expense_user expense_test
```

Запустити тести:

```bash
docker compose build app

docker compose run --rm --no-deps \
  -e TEST_DATABASE_URL=postgresql+psycopg://expense_user:expense_password@db:5432/expense_test \
  app python -m pytest tests/ -v
```

Результат локального тестування: 31/31.

### Bruno OpenCollection

Колекція містить 70 HTTP-запитів у форматі YAML.

Отримати JWT адміністратора:

```bash
ADMIN_TOKEN=$(python -c 'import json,getpass; print(json.dumps({"username":"admin","password":getpass.getpass("Admin password: ")}))' \
  | curl -fsS -X POST http://localhost:8080/login \
  -H "Content-Type: application/json" \
  --data-binary @- \
  | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
```

Запустити колекцію:

```bash
cd bruno_collection
bru run --env-var "adminToken=$ADMIN_TOKEN"
cd ..
```

## GitHub Actions CI

Автоматично виконуються:

- Встановлення залежностей.
- Статичний аналіз Ruff.
- Запуск Pytest з PostgreSQL.
- Збірка Docker-образу.
- Перевірка Docker Compose.

Залежності зафіксовано у `requirements.txt`.
