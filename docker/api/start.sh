#!/bin/sh
set -eu
# Create one fresh directory per server start, shared by all Granian children.
export PROMETHEUS_MULTIPROC_DIR="$(mktemp -d)"
exec python -m granian --interface asgi --host 0.0.0.0 --port 8000 \
    --workers "${API_WORKERS:-2}" --no-access-log application:app
