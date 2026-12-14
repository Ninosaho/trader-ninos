FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    TT_DATA_DIR=/app/data TT_REPORTS_DIR=/app/reports

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY trader_ninos ./trader_ninos
RUN useradd --create-home ninos && mkdir -p data reports && chown -R ninos /app
USER ninos

EXPOSE 8000
# Molntjänster som Render talar om vilken port appen ska lyssna på via PORT. Lokalt blir det 8000.
ENV PORT=8000
# Docker (och t.ex. Kubernetes) kan se om appen lever, inte bara om processen körs
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://localhost:{os.environ[\"PORT\"]}/api/health', timeout=4)"
CMD ["sh", "-c", "exec uvicorn trader_ninos.api:app --host 0.0.0.0 --port $PORT"]
