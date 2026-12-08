# Unit tests for zim_db.run with a fake connection: the role and timeout are set before Claude's SQL, every call ends in a
# rollback (even on errors) and never commits, results are capped, and only this machine's DB is ever used.
import pytest
import psycopg

from app.core.config import settings
from app.services import zim_db


def run(fake_db, sql, **kw):
    fake_db.user_sql = sql
    for k, v in kw.items():
        setattr(fake_db, k, v)
    return zim_db.run(sql)


def test_runs_as_analyst_with_a_timeout_then_rolls_back(fake_db):
    out = run(fake_db, 'SELECT count(*) AS n FROM "Orders"', rows=[(229431,)])
    assert out["rows"] == [{"n": 229431}] and out["data_as_of"].startswith("2026-11-16")
    s = fake_db.statements
    assert s.index("SET LOCAL ROLE analyst") < s.index('SELECT count(*) AS n FROM "Orders"')
    assert any("statement_timeout" in x for x in s[: s.index('SELECT count(*) AS n FROM "Orders"')])
    assert fake_db.rolled_back and fake_db.closed and not fake_db.committed


def test_rolls_back_when_the_query_fails(fake_db):
    err = psycopg.errors.InsufficientPrivilege("permission denied for table Orders")
    with pytest.raises(zim_db.ZimDbError, match="permission denied"):
        run(fake_db, 'UPDATE "Orders" SET status = status', error=err)
    assert fake_db.rolled_back and fake_db.closed and not fake_db.committed


def test_refuses_to_run_without_the_analyst_role(fake_db):
    with pytest.raises(zim_db.ZimDbError, match="never runs as a superuser"):
        run(fake_db, "SELECT 1", role_exists=False)
    assert not any(x == "SELECT 1" for x in fake_db.statements) and fake_db.rolled_back


def test_secret_columns_from_select_star_are_refused(fake_db):
    with pytest.raises(zim_db.ZimDbError, match="secretToken"):
        run(fake_db, 'SELECT * FROM "Keys"', columns=["id", "secretToken"], rows=[(1, "x")])


def test_rows_are_capped(fake_db):
    out = run(fake_db, 'SELECT id FROM "Orders"', columns=["id"], rows=[(i,) for i in range(zim_db.MAX_ROWS + 5)])
    assert out["row_count"] == zim_db.MAX_ROWS and "LIMIT" in out["truncated"]


def test_statements_without_rows_say_so(fake_db):
    out = run(fake_db, "CREATE TEMP TABLE t (n int)", columns=None, rows=[])
    assert out["rows"] == [] and "rolled back" in out["note"]


def test_user_apps_csv_is_loaded_into_the_session(fake_db):
    zim_db.USER_APPS_PATH.write_text("uuid,app\nabc,zim\ndef,two\n")
    run(fake_db, "SELECT 1")
    assert fake_db.copied == [("abc", "zim"), ("def", "two")]
    assert any("CREATE TEMP TABLE user_apps" in x for x in fake_db.statements)


@pytest.mark.parametrize("host", ["db.example.com", "10.0.0.5", ""])
def test_only_this_machine(monkeypatch, host):
    monkeypatch.setattr(settings, "zim_db_host", host)
    with pytest.raises(zim_db.ZimDbNotConfiguredError, match="this machine"):
        zim_db._conninfo()


def test_tool_returns_errors_as_text(fake_db):
    from app.core.langgraph.tools import db_query
    assert db_query.invoke({"sql": "RESET ROLE"}).startswith("Error: 'RESET")
