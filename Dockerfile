FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DB_PATH=/app/data/admins.db

WORKDIR /app

RUN useradd --create-home --shell /bin/bash botuser && mkdir -p /app/data && chown -R botuser:botuser /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY bot ./bot

RUN chown -R botuser:botuser /app

USER botuser

VOLUME ["/app/data"]

CMD ["python", "main.py"]
