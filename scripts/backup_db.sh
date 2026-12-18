#!/usr/bin/env sh
# Logical backup of the production database to ./backups/travelmate-<UTC timestamp>.sql.gz
# Usage (on the server, repo root):  sh scripts/backup_db.sh
set -eu
mkdir -p backups
FILE="backups/travelmate-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
docker compose -f docker-compose.prod.yml --env-file .env.production exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --clean --if-exists' | gzip -9 > "$FILE"
test -s "$FILE" || { echo "backup is empty, something went wrong" >&2; rm -f "$FILE"; exit 1; }
chmod 600 "$FILE"
echo "Wrote $FILE ($(wc -c < "$FILE") bytes). Copy it OFF this server; a backup on the same disk is not a backup."
