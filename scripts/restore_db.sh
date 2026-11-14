#!/usr/bin/env sh
# Restore a backup made by backup_db.sh. DESTRUCTIVE: replaces the current database contents.
# Usage:  sh scripts/restore_db.sh backups/travelmate-XXXX.sql.gz
set -eu
FILE="${1:?usage: restore_db.sh <backup.sql.gz>}"
printf 'This REPLACES the production database with %s. Type RESTORE to continue: ' "$FILE"
read -r answer
[ "$answer" = "RESTORE" ] || { echo "aborted"; exit 1; }
docker compose -f docker-compose.prod.yml --env-file .env.production stop backend worker frontend
gunzip -c "$FILE" | docker compose -f docker-compose.prod.yml --env-file .env.production exec -T postgres \
  sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
docker compose -f docker-compose.prod.yml --env-file .env.production up -d
echo "Restored. Check https://<your domain>/_stcore/health and sign in."
