#!/usr/bin/env bash
# Daily restic backup of the drive and the agent home to R2 (ARCHITECTURE.md §6).
# Run by pd-backup.service with the repository and keys from /etc/pd/restic.env.
set -euo pipefail

data="${PD_DATA_DIR:-/srv/pd/data}"

# First run: create the repository.
restic cat config >/dev/null 2>&1 || restic init

restic backup --tag pd --exclude-caches "$data/drive" "$data/agent"
restic forget --tag pd --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
