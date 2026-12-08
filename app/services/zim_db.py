# Runs Claude's SQL on the local prod-testing Postgres (a weekly prod copy in Docker on this machine) with full freedom but
# clean data: any statement is allowed, every call runs as a non-superuser read-only role and is always rolled back, so
# nothing is ever committed. Connects to loopback only. Every result is tokenised here, before it leaves this module:
# identifying columns (by their source table, so aliases don't help) and id-shaped values anywhere become PII-vault
# tokens, and it refuses to run without a vault. Used by the db_tool tools. Unit tests: tests/zim/unit/db_tool/.
import csv
import json
import re
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import psycopg

from app.core.config import settings
from app.services import local_config
from app.services.pii_vault import current_vault

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
USER_APPS_PATH = DATA_DIR / "zim-db-user-apps.csv"  # built by scripts/build_user_apps.py after each refresh
STRIPE_APPS_PATH = DATA_DIR / "zim-db-stripe-customers.csv"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
TIMEOUT_MS = 30_000
MAX_ROWS = 500
MAX_CHARS = 30_000
UUID_RE = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
# The schema-specific rules (read-only role, columns never returned, columns always tokenised, id prefixes, the
# data_as_of query, connection defaults) live in the "db" section of data/zim-config.json, local only, so the public
# repo doesn't describe ZIM's database. No file, no queries: every call refuses (fails closed).


def rules() -> dict:
    try:
        return local_config.section("db", required=True)
    except local_config.LocalConfigError as e:
        raise ZimDbNotConfiguredError(str(e)) from None


def blocked_columns() -> list[str]:
    """Never returned: activation credentials, secrets, hashes and free-text payloads that hold personal data."""
    return list(rules().get("blocked_columns") or [])


def tokenised_columns() -> dict[tuple[str, str], str]:
    """(table, column) -> token kind for source columns that identify a person, account or purchase; table "*" = any
    table, including the user_apps / stripe_customers session tables."""
    return {(t, c): kind for t, c, kind in rules().get("tokenised_columns") or []}


def readable_columns() -> set[tuple[str, str]]:
    """Catalogue ids (not people) that stay readable."""
    return {(t, c) for t, c in rules().get("readable_columns") or []}


def id_value_re() -> re.Pattern:
    """Id-shaped values anywhere (free text, computed columns): UUIDs and prefixed ids (lowercase prefix + _ + a 10+
    character random body with a digit or capital, so words like IN_BASKET or user_history aren't ids)."""
    prefixes = tuple(rules().get("id_prefixes") or [])
    return _id_re(prefixes)


@lru_cache
def _id_re(prefixes: tuple[str, ...]) -> re.Pattern:
    alts = UUID_RE + (rf"|(?:{'|'.join(map(re.escape, prefixes))})_(?=[a-z]*[0-9A-Z])[A-Za-z0-9]{{10,}}" if prefixes else "")
    return re.compile(rf"\b(?:{alts})\b")


def role() -> str:
    """The read-only role every call runs as (no writes, not a superuser)."""
    name = rules().get("role") or ""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ZimDbNotConfiguredError("the db role in data/zim-config.json is missing or not a plain name")
    return name


# Statements that would leave the read-only role or the rolled-back transaction, or reach outside the database (the
# connection's login is a superuser, so these are refused before anything runs; the rollback still covers the rest).
STATEMENT_ESCAPES = re.compile(r"^\s*(?:commit|end|rollback|abort|savepoint|release|prepare|begin|start|do|reset|copy|"
                               r"alter\s+system|set\s+(?:local\s+|session\s+)?(?:role|session)|load|checkpoint|vacuum)\b", re.I)
ANYWHERE_ESCAPES = re.compile(r"\b(?:set_config|session_authorization|program|pg_read_file|pg_read_binary_file|pg_write_file|"
                              r"pg_ls_dir|pg_stat_file|lo_import|lo_export|lo_from_bytea|dblink\w*|pg_terminate_backend|"
                              r"pg_cancel_backend|pg_reload_conf|pg_promote)\b", re.I)


class ZimDbError(Exception):
    """The query was refused or failed; the message says why."""


class ZimDbNotConfiguredError(ZimDbError):
    """The DB settings are missing or point somewhere that isn't this machine."""


def _strip_literals(sql: str) -> str:
    """The SQL without comments and string literals, so checks only look at the code."""
    sql = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"\$(\w*)\$.*?\$\1\$", "''", sql, flags=re.S)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def check_sql(sql: str) -> str:
    """The SQL if it may run; raises ZimDbError for role, transaction or out-of-database escapes and blocked columns."""
    sql = (sql or "").strip()
    if not sql:
        raise ZimDbError("sql is required")
    code = _strip_literals(sql)
    for statement in code.split(";"):
        if m := STATEMENT_ESCAPES.match(statement):
            raise ZimDbError(f"{m.group(0).strip().upper()!r} isn't allowed: every call already runs in its own transaction, "
                             "as a role that can't write, and is always rolled back")
    if m := ANYWHERE_ESCAPES.search(code):
        raise ZimDbError(f"{m.group(0)!r} isn't allowed: it would reach outside the database or change the role")
    lowered = code.lower()
    for col in blocked_columns():
        if re.search(rf'"{col.lower()}"|\b{col.lower()}\b', lowered):
            raise ZimDbError(f"column {col!r} is never returned (secret, activation or personal data)")
    return sql


def _conninfo() -> dict:
    host = (settings.zim_db_host or "").strip()
    if host not in LOCAL_HOSTS:
        raise ZimDbNotConfiguredError(f"ZIM_DB_HOST must be this machine ({', '.join(LOCAL_HOSTS)}), not {host!r}")
    local = rules().get("connection") or {}  # this machine's container: from data/zim-config.json unless a ZIM_DB_* setting overrides it
    info = {"host": host, "port": settings.zim_db_port or local.get("port") or 5432,
            "dbname": settings.zim_db_name or local.get("dbname"), "user": settings.zim_db_user or local.get("user"),
            "connect_timeout": 5, "application_name": "incident-trawlers"}
    if not info["dbname"] or not info["user"]:
        raise ZimDbNotConfiguredError("the DB name and user aren't set (ZIM_DB_NAME / ZIM_DB_USER, or data/zim-config.json)")
    if settings.zim_db_password:
        info["password"] = settings.zim_db_password
    return info


def _connect():
    try:
        return psycopg.connect(**_conninfo(), autocommit=False)
    except psycopg.OperationalError as e:
        text = str(e)
        if "password" in text:
            raise ZimDbNotConfiguredError("the local DB needs a password: add ZIM_DB_PASSWORD to your settings (.env or 1Password) "
                                          "and restart ./run.sh") from None
        if "refused" in text or "timeout" in text:
            raise ZimDbNotConfiguredError(f"the local DB isn't running on {settings.zim_db_host}:{settings.zim_db_port}: "
                                          "start the prod-testing container") from None
        raise ZimDbError(f"can't connect to the local DB: {text.splitlines()[0][:200]}") from None


def _load_csv(cur, table: str, path: Path, columns: tuple[str, str]) -> None:
    """A session temp table from a local CSV (empty if the file isn't there yet)."""
    cur.execute(f"CREATE TEMP TABLE {table} ({columns[0]} text, {columns[1]} text) ON COMMIT DROP")
    if not path.exists():
        return
    with path.open(newline="") as f:
        rows = [(r[0], r[1]) for r in csv.reader(f) if len(r) >= 2 and r[0] != columns[0]]
    if rows:
        with cur.copy(f"COPY {table} ({columns[0]}, {columns[1]}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)


def _jsonable(v):
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, UUID):
        return str(v)
    if isinstance(v, bytes | memoryview):
        return "<binary>"
    return v


def _column_kinds(cur, columns: list[str]) -> list[str | None]:
    """The token kind for each result column, from the table and column it really comes from (Postgres reports the
    source even through an alias), or from its name; None = not identifying on its own."""
    sources: dict[int, tuple[int, int]] = {}
    pgresult = getattr(cur, "pgresult", None)
    if pgresult is not None:
        for i in range(len(columns)):
            if pgresult.ftable(i):
                sources[i] = (pgresult.ftable(i), pgresult.ftablecol(i))
    names: dict[tuple[int, int], tuple[str, str]] = {}
    if sources:
        cur.execute("SELECT c.oid::int, a.attnum::int, c.relname::text, a.attname::text FROM pg_class c "
                    "JOIN pg_attribute a ON a.attrelid = c.oid WHERE c.oid = ANY(%s)",
                    ([oid for oid, _ in sources.values()],))
        names = {(oid, num): (table, col) for oid, num, table, col in cur.fetchall()}
    tokenised, readable = tokenised_columns(), readable_columns()
    kinds = []
    for i, label in enumerate(columns):
        table, col = names.get(sources.get(i, (0, 0)), ("", label))
        if (table, col) in readable:
            kinds.append(None)
            continue
        kinds.append(tokenised.get((table, col)) or tokenised.get(("*", col)) or tokenised.get(("*", label)))
    return kinds


def _tokenise(vault, value, kind: str | None):
    """A cell with every identifying part swapped for a vault token (the vault also catches emails and phones)."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if not isinstance(value, str):
        value = json.dumps(value, default=str)
    if kind and value.strip():
        return vault.token_for(value.strip(), kind)
    value = id_value_re().sub(lambda m: vault.token_for(m.group(0), "ID"), value)
    return vault.tokenise(value)


def run(sql: str) -> dict:
    """Runs the SQL (any statements, separated by ;) and returns the last result set. Nothing is ever committed."""
    sql = check_sql(sql)
    vault = current_vault.get()
    if vault is None:
        raise ZimDbError("the database is only read inside a workflow that tokenises PII (Workflow(tokenise_pii=True))")
    read_role, as_of_sql, blocked = role(), rules().get("as_of_sql"), {b.lower() for b in blocked_columns()}
    conn = _connect()
    try:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s AND NOT rolsuper", (read_role,))
                if cur.fetchone() is None:
                    raise ZimDbError(f"the {read_role!r} role is missing from this DB (see data/zim-config.json): re-run "
                                     "the refresh, the tool never runs as a superuser")
                _load_csv(cur, "user_apps", USER_APPS_PATH, ("uuid", "app"))
                _load_csv(cur, "stripe_customers", STRIPE_APPS_PATH, ("stripe_id", "stripe_account"))
                cur.execute(f"GRANT SELECT ON user_apps, stripe_customers TO {read_role}")
                cur.execute(f"SET LOCAL ROLE {read_role}")
                cur.execute(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
                as_of = None
                if as_of_sql:  # the newest row in the copy, so answers can say "as of"
                    cur.execute(as_of_sql)
                    as_of = cur.fetchone()[0]
                try:
                    cur.execute(sql)
                except psycopg.Error as e:
                    raise ZimDbError(f"{type(e).__name__}: {(e.diag.message_primary or str(e)).strip()}"
                                     + (f" (hint: {e.diag.message_hint})" if e.diag.message_hint else "")) from None
                while cur.nextset():  # keep the last statement's result
                    pass
                if cur.description is None:
                    return {"columns": [], "rows": [], "row_count": cur.rowcount, "truncated": None,
                            "data_as_of": _jsonable(as_of), "note": "the last statement returned no rows (rolled back)"}
                columns = [d.name for d in cur.description]
                refused = [c for c in columns if c.lower() in blocked]
                if refused:
                    raise ZimDbError(f"column {refused[0]!r} is never returned (secret, activation or personal data)")
                rows = cur.fetchmany(MAX_ROWS + 1)
                kinds = _column_kinds(cur, columns)
        finally:
            conn.rollback()
    finally:
        conn.close()
    truncated = None
    if len(rows) > MAX_ROWS:
        rows, truncated = rows[:MAX_ROWS], f"more than {MAX_ROWS} rows: aggregate, filter or add a LIMIT"
    out = [{c: _tokenise(vault, _jsonable(v), kinds[i]) for i, (c, v) in enumerate(zip(columns, row))} for row in rows]
    text = json.dumps(out, default=str)
    if len(text) > MAX_CHARS:
        keep = max(1, int(len(out) * MAX_CHARS / len(text)))
        out, truncated = out[:keep], f"result was {len(text)} characters: aggregate, filter or select fewer columns"
    return {"columns": columns, "rows": out, "row_count": len(out), "truncated": truncated,
            "data_as_of": _jsonable(as_of)}
