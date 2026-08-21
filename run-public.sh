#!/usr/bin/env bash
# Internet-facing run: no reload, bind all interfaces, public hardening defaults.
# Prefer putting nginx/Caddy in front for TLS. Set ACCESS_TOKEN and ALLOWED_HOSTS.
cd "$(dirname "$0")"

export PIXEL_STITCHER_ENV="${PIXEL_STITCHER_ENV:-public}"
export RATE_LIMIT_PER_MINUTE="${RATE_LIMIT_PER_MINUTE:-60}"

if [[ -z "${ALLOWED_HOSTS:-}" ]]; then
  echo "Warning: ALLOWED_HOSTS is unset — only localhost/127.0.0.1 are accepted."
  echo "         Example: ALLOWED_HOSTS=stitch.example.com,www.stitch.example.com $0"
fi

if [[ -z "${ACCESS_TOKEN:-}" ]]; then
  echo "Warning: ACCESS_TOKEN is unset — /api/* is open to anyone who can reach the host."
  echo "         Example: ACCESS_TOKEN=$(openssl rand -hex 16) $0"
fi

exec .venv/bin/uvicorn app.main:app \
  --host "${HOST:-0.0.0.0}" \
  --port "${PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
  --workers "${WORKERS:-1}"
