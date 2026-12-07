# Технології розроблення серверних компонентів

## Використані технології

Python 3.14, Flask, Docker, Docker Compose, Ruff,
GitHub Actions, Bruno OpenCollection.

## Запуск застосунку

З кореня репозиторію виконати:

```bash
docker compose up --build -d
```

Адреса застосунку: http://localhost:8080

Перевірка стану контейнера:

```bash
docker compose ps
```

Зупинка:

```bash
docker compose down
```

## Лабораторна робота №1

Налаштування середовища, Docker Compose, Healthcheck API,
керування залежностями та GitHub Actions CI.

Перевірка Healthcheck API:

```bash
curl -i http://localhost:8080/healthz/live
curl -i http://localhost:8080/healthz/ready
```

Обидва ендпоінти повертають HTTP 200 OK,
відповідний статус та актуальний час UTC.
Підключення до бази даних не реалізовано.

## Лабораторна робота №2

Реалізація REST API для обліку витрат користувачів
зі зберіганням даних в оперативній пам'яті (In-Memory).

Моделі даних:

- User: id, name.
- Category: id, name.
- Record: id, user_id, category_id, created_at, amount.

### REST API

| Метод | Ендпоінт | Опис |
| GET | `/users` | Список користувачів |
| GET | `/user/<user_id>` | Отримання користувача |
| POST | `/user` | Створення користувача |
| DELETE | `/user/<user_id>` | Видалення користувача |
| GET | `/category` | Список категорій |
| POST | `/category` | Створення категорії |
| DELETE | `/category/<category_id>` | Видалення категорії |
| POST | `/record` | Створення запису |
| GET | `/record/<record_id>` | Отримання запису |
| DELETE | `/record/<record_id>` | Видалення запису |
| GET | `/record?user_id=X&category_id=Y` | Фільтрація записів |

Реалізовано валідацію вхідних даних, обробку помилок
та каскадне видалення пов'язаних записів.
Використовуються HTTP-коди 200, 201, 204, 400 та 404.

Приклади фільтрації:

```bash
curl "http://localhost:8080/record?user_id=1"
curl "http://localhost:8080/record?category_id=1"
curl "http://localhost:8080/record?user_id=1&category_id=1"
```

За відсутності обох параметрів фільтрації
повертається HTTP 400 Bad Request.

Дані втрачаються після перезапуску застосунку.

### Тестування

Колекція Bruno OpenCollection знаходиться
в директорії `bruno_collection/` у форматі YAML.
Базова адреса задається змінною `baseUrl`.

Встановлення Bruno CLI:

```bash
npm install -g @usebruno/cli
```

Запуск тестів при запущеному застосунку:

```bash
cd bruno_collection
bru run
```

Результати:
- Локальний запуск: 30/30.
- Запуск у Docker: 30/30.

## GitHub Actions CI

При push або pull request до головної гілки виконуються:

- Встановлення залежностей.
- Перевірка коду за допомогою Ruff.
- Збірка Docker-образу.
- Перевірка конфігурації Docker Compose.

Залежності зафіксовано у `requirements.txt`.
