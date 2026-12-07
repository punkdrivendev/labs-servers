
# Технології розроблення серверних компонентів

## Лабораторна робота №1

Налаштування середовища, Docker Compose, Healthcheck API,
керування залежностями та GitHub Actions CI.

### Використані технології

- Python 3.14
- Flask
- Docker
- Docker Compose
- Ruff
- GitHub Actions

### Вимоги до середовища

- Git
- Docker Engine
- Docker Compose
- curl

### Запуск застосунку

Перейти до директорії першої лабораторної роботи:

```bash
cd lab1
```

Зібрати образ та запустити контейнер:

```bash
docker compose up --build
```

Застосунок буде доступний за адресою:
http://localhost:8080

### Перевірка Healthcheck API

Перевірка працездатності застосунку (Liveness):

```bash
curl -i http://localhost:8080/healthz/live
```

Перевірка готовності застосунку (Readiness):

```bash
curl -i http://localhost:8080/healthz/ready
```

Обидва ендпоінти повертають HTTP 200 OK та JSON
з відповідним статусом і актуальним часом UTC.

На цьому етапі підключення до бази даних не реалізовано.

### Перевірка стану контейнера

```bash
docker compose ps
```

### Зупинка застосунку

```bash
docker compose down
```

### Безперервна інтеграція (CI)

GitHub Actions запускає автоматичну перевірку коду 
та збірку проєкту після внесення змін до головної гілки (push або pull request). 
Процес включає такі етапи:

- Встановлення залежностей.
- Статичний аналіз коду за допомогою Ruff.
- Збірка Docker-образу.
- Перевірка конфігурації Docker Compose.

Залежності проєкту зафіксовано у requirements.txt.
