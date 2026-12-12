# Slim image: no build tools, no SDKs, one process.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    DB_PATH=/data/spotline.db

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY spotline ./spotline
COPY tools ./tools
COPY data ./data

RUN mkdir -p /data && useradd -m -u 10001 spotline && chown -R spotline /data /app
USER spotline

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/healthz',timeout=4)"

# --proxy-headers + --forwarded-allow-ips keep the public URL (and therefore the
# Twilio signature check) correct when the platform terminates TLS for us.
CMD ["sh", "-c", "uvicorn spotline.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 20 --ws-ping-timeout 20 --timeout-keep-alive 75"]
