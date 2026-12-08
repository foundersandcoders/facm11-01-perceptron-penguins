# Unit tests for zim_db.check_sql: any analysis SQL passes; role/transaction escapes, out-of-database functions and
# secret columns are refused before anything runs.
import pytest

from app.services.zim_db import ZimDbError, check_sql

ALLOWED = [
    'SELECT count(*) FROM "Orders"',
    'WITH x AS (SELECT status FROM "Orders") SELECT status, count(*) FROM x GROUP BY 1',
    'CREATE TEMP TABLE t AS SELECT 1 AS n; SELECT n FROM t',
    'SELECT CASE WHEN 1 = 1 THEN 2 END AS x',  # END inside CASE is fine
    'SELECT o.status FROM "Orders" o WHERE o."note" ILIKE \'%secretToken%\'',  # a literal, not the column
    'SELECT o."commitDate" FROM "Orders" o',  # names that merely start with a keyword
    'UPDATE "Orders" SET status = status WHERE false',  # allowed through: the role can't write, the call rolls back
]
REFUSED = [
    ("RESET ROLE; SELECT 1", "RESET"),
    ("SET ROLE \"other-user\"; SELECT 1", "SET ROLE"),
    ("set local role postgres", "SET LOCAL ROLE"),
    ("SET SESSION AUTHORIZATION postgres", "SET SESSION"),
    ("SELECT set_config('role', 'other-user', false)", "set_config"),
    ("SELECT 1; COMMIT", "COMMIT"),
    ("END; SELECT 1", "END"),
    ("DO $$ BEGIN PERFORM 1; END $$", "DO"),
    ("COPY (SELECT 1) TO PROGRAM 'id'", "COPY"),
    ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
    ("SELECT pg_terminate_backend(1)", "pg_terminate_backend"),
    ("ALTER SYSTEM SET work_mem = '1GB'", "ALTER SYSTEM"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_analysis_sql_is_allowed(sql):
    assert check_sql(sql) == sql


@pytest.mark.parametrize(("sql", "word"), REFUSED)
def test_escapes_are_refused(sql, word):
    with pytest.raises(ZimDbError) as e:
        check_sql(sql)
    assert word.lower() in str(e.value).lower()


@pytest.mark.parametrize("sql", ['SELECT secretToken FROM "Keys"', 'SELECT k."activationCode" FROM "Keys" k',
                                 'SELECT "payload" AS x FROM "Orders"', 'SELECT "inviteCode" FROM "Invites"'])
def test_secret_columns_are_refused(sql):
    with pytest.raises(ZimDbError, match="never returned"):
        check_sql(sql)


def test_empty_sql_is_refused():
    with pytest.raises(ZimDbError, match="required"):
        check_sql("  ")


def test_without_the_local_rules_nothing_runs(monkeypatch, tmp_path):
    from app.services import local_config
    from app.services.zim_db import ZimDbNotConfiguredError
    monkeypatch.setattr(local_config, "PATH", tmp_path / "none" / "zim-config.json")  # not created
    with pytest.raises(ZimDbNotConfiguredError, match="zim-config.json"):
        check_sql('SELECT count(*) FROM "Orders"')
