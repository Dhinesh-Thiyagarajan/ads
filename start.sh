#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p .local
chmod 700 .local
[ -f .env ] || { echo "Copy .env.example to .env and set database and application keys."; exit 1; }
if [ ! -x .venv/bin/python ]; then "${PYTHON_BIN:-python3}" -m venv .venv; fi
.venv/bin/python -c 'import fastapi, psycopg, uvicorn, argon2, cryptography, PIL, dotenv, python_multipart, onnxruntime' 2>/dev/null ||
  .venv/bin/python -m pip install -r requirements.txt

if [ -s .local/api.pid ] && kill -0 "$(cat .local/api.pid)" 2>/dev/null &&
   ps -p "$(cat .local/api.pid)" -o command= | grep -F 'uvicorn backend.app:app' >/dev/null; then
  echo "TwoByte Ads is already running."
  ./health-check.sh
  exit 0
fi

.venv/bin/python -m backend.core
command -v npm >/dev/null || { echo "Node.js and npm are required."; exit 1; }
if [ ! -d frontend/node_modules ]; then npm --cache "$PWD/.local/npm-cache" --prefix frontend ci --no-audit --no-fund; fi
npm --prefix frontend run build

dotenv_value() {
  .venv/bin/python -c 'import os,sys; from dotenv import load_dotenv; load_dotenv(); print(os.getenv(sys.argv[1],sys.argv[2]))' "$1" "$2"
}
host="$(dotenv_value APP_HOST 127.0.0.1)"
port="$(dotenv_value APP_PORT 4173)"
origin="$(dotenv_value APP_ORIGIN http://127.0.0.1:4173)"
probe="http://127.0.0.1:$port"
run() {
  name="$1"
  shift
  .venv/bin/python deployment/detach.py "$name" "$@"
}
trap './stop.sh >/dev/null 2>&1 || true' ERR
run api .venv/bin/python -m uvicorn backend.app:app --host "$host" --port "$port" --no-access-log
for index in {1..35}; do
  if curl -fsS "$probe/api/health" >/dev/null 2>&1; then break; fi
  sleep 0.3
done
curl -fsS "$probe/api/health" >/dev/null 2>&1 || { echo "API did not start. See .local/api.log."; false; }
for worker in scheduler generation publication growth; do
  if [ -s ".local/$worker.pid" ] && kill -0 "$(cat ".local/$worker.pid")" 2>/dev/null &&
     ps -p "$(cat ".local/$worker.pid")" -o command= | grep -F "backend.workers $worker" >/dev/null; then continue; fi
  run "$worker" .venv/bin/python -m backend.workers "$worker"
done
./health-check.sh
echo "TwoByte Ads is running at $origin"
