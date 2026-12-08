#!/usr/bin/env bash
# Reloads the local prod-testing Postgres (Docker) from a fresh plain-SQL prod dump, then rebuilds the user -> app maps
# the DB tool joins on. Replaces the whole database. Usage: scripts/refresh_local_db.sh <dump.sql>
set -euo pipefail
DUMP="${1:?usage: scripts/refresh_local_db.sh <dump.sql>}"
CONTAINER="${ZIM_DB_CONTAINER:-prod-testing}"
# Names come from ZIM_DB_* or the "db" section of data/zim-config.json (local only, never committed).
conf() { python3 -c "import json,sys; d=json.load(open('data/zim-config.json'))['db']
for k in sys.argv[1].split('.'): d = d[k]
print(d)" "$1"; }
cd "$(dirname "$0")/.."
DB="${ZIM_DB_NAME:-$(conf connection.dbname)}"
USER="${ZIM_DB_USER:-$(conf connection.user)}"
ROLE="$(conf role)"
AS_OF_SQL="$(conf as_of_sql)"

echo "Reloading $DB in $CONTAINER from $(basename "$DUMP")..."
docker exec "$CONTAINER" psql -U "$USER" -d postgres -v ON_ERROR_STOP=1 -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" \
  -c "CREATE DATABASE $DB OWNER \"$USER\""
docker exec -i "$CONTAINER" psql -U "$USER" -d "$DB" -q -o /dev/null -v ON_ERROR_STOP=1 < "$DUMP"
docker exec "$CONTAINER" psql -U "$USER" -d "$DB" -Atc \
  "SELECT 'data up to ' || ($AS_OF_SQL); SELECT 'read-only role present: ' || EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$ROLE' AND NOT rolsuper)"
echo "Rebuilding the user -> app maps (Cognito + Stripe, read-only)..."
./run.sh -- uv run python -u scripts/build_user_apps.py
