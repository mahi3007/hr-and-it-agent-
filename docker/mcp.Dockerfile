FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements-mcp.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements-mcp.txt

# Copy ONLY shared db repositories + mcp_server (NO agent, LLM, RAG, or monday code!)
RUN mkdir -p app
COPY app/__init__.py ./app/__init__.py
COPY app/db ./app/db
COPY mcp_server ./mcp_server

RUN useradd --create-home --uid 10002 mcpuser && \
    chown -R mcpuser:mcpuser /app
USER mcpuser

EXPOSE 8100

CMD ["uvicorn", "mcp_server.server:app", "--host", "0.0.0.0", "--port", "8100", "--workers", "1"]
