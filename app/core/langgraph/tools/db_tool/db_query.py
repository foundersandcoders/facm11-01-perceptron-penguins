# Tool: any SQL on the local prod-testing Postgres (a weekly prod copy), for counts and support investigations. Full
# freedom but clean data: runs as a role that can't write and is always rolled back (app/services/zim_db.py).
# Unit tests: tests/zim/unit/db_tool/; integration: tests/zim/integration/db_tool/.
import json

from langchain_core.tools import tool

from app.services import zim_db


@tool
def db_query(sql: str) -> str:
    """Run SQL on ZIM's production database copy (Postgres 17; zim-api tables like "Orders", "Users", "Subscriptions").
    Call db_schema_lookup first for table meanings, the default filters and verified example SQL. Anything goes: CTEs,
    window functions, temp tables, several statements separated by ; (the last result is returned). Nothing is ever
    saved: each call is its own transaction, rolled back, so temp tables only live within one call. Names are CamelCase
    and double-quoted ("Orders"."createdAt"). Session tables user_apps (uuid, app) and stripe_customers (stripe_id,
    stripe_account) give each user's app. Returns JSON: columns, rows (max 500), truncated, and data_as_of (newest order
    in the copy: say the numbers are as of that date)."""
    try:
        return json.dumps(zim_db.run(sql), indent=1, default=str)
    except zim_db.ZimDbError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
