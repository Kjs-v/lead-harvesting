#!/usr/bin/env bash
# Restores a backup into the database. REPLACES all current leads data.
# Usage:  bash restore.sh /opt/kjs-leads-backups/leads-2026-12-05_0300.sql.gz
set -euo pipefail
cd "$(dirname "$0")"
FILE="${1:?Usage: bash restore.sh <backup file .sql.gz>}"
read -r -p "This replaces ALL current leads data with $FILE. Type YES to continue: " ok
[ "$ok" = "YES" ] || { echo "Cancelled."; exit 1; }
docker compose stop backend agent
docker compose exec -T db psql -U kjs -d postgres -c "DROP DATABASE kjs_leads WITH (FORCE);" -c "CREATE DATABASE kjs_leads OWNER kjs;"
gunzip -c "$FILE" | docker compose exec -T db psql -U kjs -d kjs_leads -v ON_ERROR_STOP=1 -q
docker compose start backend agent
echo "Restored from $FILE"
