#!/usr/bin/env bash
# Pull, build and restart. Run on the VPS as the `pd` user from anywhere:
#   /srv/pd/deploy/deploy.sh
set -euo pipefail

cd "$(dirname "$0")/.."

echo "==> git pull"
git pull --ff-only

echo "==> backend"
(cd backend && uv sync --frozen --no-dev && .venv/bin/alembic upgrade head)

echo "==> frontend"
(cd frontend && npm ci --no-audit --no-fund && npm run build)

echo "==> restart"
sudo systemctl restart pd-app pd-runner

for _ in $(seq 1 20); do
  if curl -fsS -o /dev/null http://127.0.0.1:8000/api/v1/views/counts; then
    echo "==> up: $(git log -1 --format='%h %s')"
    exit 0
  fi
  sleep 0.5
done
echo "!! app did not come up; see: journalctl -u pd-app -n 50" >&2
exit 1
