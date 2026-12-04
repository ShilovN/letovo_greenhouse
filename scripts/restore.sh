#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
[ "$#" -eq 1 ] || { echo 'Usage: scripts/restore.sh BACKUP.dump'; exit 1; }
echo 'Восстановление перезапишет схему. Остановите backend и bot перед запуском.'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --exit-on-error' < "$1"
