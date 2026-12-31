FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY api/ ./api/
COPY connectors/ ./connectors/
COPY engine/ ./engine/
COPY models/ ./models/
COPY frontend/ ./frontend/
COPY data/ ./data/
COPY .env.example ./.env.example

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
