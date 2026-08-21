FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY static/ static/
COPY templates/ templates/

RUN useradd --create-home --uid 1000 stitch
USER stitch

ENV PIXEL_STITCHER_ENV=public \
    PYTHONUNBUFFERED=1

EXPOSE 8000

# Rate limit is per-process in memory, so keep workers at 1.
# Put TLS on a reverse proxy; --proxy-headers trusts X-Forwarded-*.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1"]
