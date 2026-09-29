#!/usr/bin/env bash
# Pull, build and restart. Run on the VPS as the `pd` user from anywhere:
#   /srv/pd/deploy/deploy.sh
set -euo pipefail

cd "$(dirname "$0")/.."

echo "==> git pull"
before=$(git rev-parse HEAD)
git pull --ff-only

echo "==> backend"
(cd backend && uv sync --frozen --no-dev && .venv/bin/alembic upgrade head)

echo "==> frontend"
(cd frontend && npm ci --no-audit --no-fund && npm run build)

echo "==> agent tools"
# Python with document libraries, first on the agent's PATH (codex_env in codex_adapter.py).
tools="${PD_DATA_DIR:-$PWD/data}/agent-env/py"
uv venv -q --allow-existing "$tools"
uv pip install -q --python "$tools" openpyxl python-docx python-pptx pypdf

echo "==> restart"
# The shared Codex app-server also carries desktop-client sessions: restart it only when what
# it runs has changed.
if systemctl cat pd-codex >/dev/null 2>&1 &&
  ! git diff --quiet "$before" HEAD -- backend/uv.lock backend/app/runner/daemon.py \
    backend/app/runner/codex_settings.py; then
  sudo systemctl restart pd-codex
fi
sudo systemctl restart pd-app pd-runner

for _ in $(seq 1 40); do
  if curl -fs -o /dev/null http://127.0.0.1:8000/api/v1/views/counts; then
    echo "==> up: $(git log -1 --format='%h %s')"
    exit 0
  fi
  sleep 0.5
done
echo "!! app did not come up; see: journalctl -u pd-app -n 50" >&2
exit 1
