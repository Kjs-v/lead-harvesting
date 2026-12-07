#!/usr/bin/env bash
# Daily database backup. Keeps the last 14 days in /opt/kjs-leads-backups.
# Installed by the guide as a daily cron job (DEPLOY.md step 9); can also be run by hand:  bash backup.sh
set -euo pipefail
cd "$(dirname "$0")"
DEST=/opt/kjs-leads-backups
KEEP_DAYS=14
mkdir -p "$DEST"
chmod 700 "$DEST"
FILE="$DEST/leads-$(date +%Y-%m-%d_%H%M).sql.gz"
docker compose exec -T db pg_dump -U kjs -d kjs_leads --no-owner | gzip > "$FILE.part"
mv "$FILE.part" "$FILE"
find "$DEST" -name 'leads-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
echo "Backup written: $FILE ($(du -h "$FILE" | cut -f1))"
