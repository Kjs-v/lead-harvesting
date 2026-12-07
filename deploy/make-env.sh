#!/usr/bin/env bash
# Creates deploy/.env with fresh random secrets. Run once on the server:  bash make-env.sh
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then
  echo ".env already exists. Not overwriting it (the database password inside it is in use)."
  exit 1
fi
rand() { openssl rand -hex "$1"; }
sed -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand 24)|" \
    -e "s|^LEADS_AGENT_SECRET=.*|LEADS_AGENT_SECRET=$(rand 32)|" \
    -e "s|^SEARXNG_SECRET=.*|SEARXNG_SECRET=$(rand 32)|" \
    -e "s|^LEADS_ADMIN_TOKEN=.*|LEADS_ADMIN_TOKEN=$(rand 16)|" \
    .env.example > .env
chmod 600 .env
echo "Created deploy/.env"
echo "Login token for the Leads pages (save it in a password manager):"
grep '^LEADS_ADMIN_TOKEN=' .env | cut -d= -f2
