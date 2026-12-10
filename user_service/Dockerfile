FROM python:3.14-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY user_service/ user_service/
COPY proto/ proto/
COPY telemetry.py .
EXPOSE 8080 50051
CMD ["sh", "-c", "alembic -c user_service/alembic.ini upgrade head && exec python -m user_service.run"]
