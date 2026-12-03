#!/usr/bin/env bash
# Reloads the local prod-testing Postgres (Docker) from a fresh plain-SQL prod dump, then rebuilds the user -> app maps
# the DB tool joins on. Replaces the whole prod_testing database. Usage: scripts/refresh_prod_testing.sh <dump.sql>
set -euo pipefail
DUMP="${1:?usage: scripts/refresh_prod_testing.sh <dump.sql>}"
CONTAINER="${ZIM_DB_CONTAINER:-prod-testing}"
DB="${ZIM_DB_NAME:-prod_testing}"
USER="${ZIM_DB_USER:-zim-user}"
cd "$(dirname "$0")/.."

echo "Reloading $DB in $CONTAINER from $(basename "$DUMP")..."
docker exec "$CONTAINER" psql -U "$USER" -d postgres -v ON_ERROR_STOP=1 -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" \
  -c "CREATE DATABASE $DB OWNER \"$USER\""
docker exec -i "$CONTAINER" psql -U "$USER" -d "$DB" -q -o /dev/null -v ON_ERROR_STOP=1 < "$DUMP"
docker exec "$CONTAINER" psql -U "$USER" -d "$DB" -Atc \
  "SELECT 'orders up to ' || max(\"createdAt\") FROM \"Orders\"; SELECT 'analyst can read Orders: ' || has_table_privilege('analyst', '\"Orders\"', 'SELECT')"
echo "Rebuilding the user -> app maps (Cognito + Stripe, read-only)..."
./run.sh -- uv run python -u scripts/build_user_apps.py
