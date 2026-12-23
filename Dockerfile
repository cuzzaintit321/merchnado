FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MERCHNADO_DATA_DIR=/app/data \
    STUDIO_HOST=0.0.0.0 \
    STUDIO_PORT=8085

RUN groupadd --gid 10001 merchnado \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home merchnado

WORKDIR /app

COPY requirements-app.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements-app.txt

COPY app.py net.py discovery.py research.py automation.py social.py ./
COPY templates ./templates
COPY static ./static
COPY research ./research

RUN mkdir -p /app/data && chown -R merchnado:merchnado /app

USER 10001:10001

EXPOSE 8085

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import http.client; c = http.client.HTTPConnection('127.0.0.1', 8085, timeout=3); c.request('GET', '/healthz'); r = c.getresponse(); raise SystemExit(0 if r.status == 200 else 1)"]

CMD ["gunicorn", "--bind", "0.0.0.0:8085", "--workers", "2", "--threads", "2", "--timeout", "180", "--graceful-timeout", "30", "--worker-tmp-dir", "/tmp", "app:app"]
