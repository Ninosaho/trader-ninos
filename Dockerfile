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
CMD ["uvicorn", "trader_ninos.api:app", "--host", "0.0.0.0", "--port", "8000"]
