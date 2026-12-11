# Образ застосунку для серверного деплою (веб-режим).
FROM python:3.11-slim

WORKDIR /app

COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt

COPY app ./app

# Дані (uploads) — у томі; базу вкажи через DATABASE_URL (Postgres у продакшні).
ENV AO_SCHEDULER=1
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
