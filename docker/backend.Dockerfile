FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install system dependencies for offline TTS (espeak-ng + ffmpeg) and build tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    espeak-ng \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-backend.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements-backend.txt

# Install spaCy English model for Presidio NER (best-effort; regex backstop stays active)
RUN python -m spacy download en_core_web_sm || true

COPY app ./app
COPY scripts ./scripts
COPY documents ./documents
COPY evaluation ./evaluation
COPY tests ./tests
COPY pyproject.toml .
COPY langgraph.json .

RUN useradd --create-home --uid 10001 appuser && \
    mkdir -p /home/appuser/.cache/huggingface && \
    chown -R appuser:appuser /app /home/appuser/.cache
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
