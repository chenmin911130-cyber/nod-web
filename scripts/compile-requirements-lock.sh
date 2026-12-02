#!/usr/bin/env bash
# Regenerate requirements.lock from requirements.txt for Python 3.12
# (the Dockerfile runtime). Needs uv or docker.
set -euo pipefail
cd "$(dirname "$0")/.."

if command -v uv >/dev/null 2>&1; then
  uv pip compile --generate-hashes --python-version 3.12 \
    --output-file requirements.lock requirements.txt
else
  docker run --rm -v "$PWD":/src -w /src python:3.12-slim bash -lc \
    'pip install -q pip-tools && pip-compile --generate-hashes --output-file requirements.lock requirements.txt'
fi
