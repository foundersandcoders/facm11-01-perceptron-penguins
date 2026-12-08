# Unit tests for the db_query tool's log: every SQL it runs, or that is refused, goes to the logs with the row count.
import importlib

db_query_module = importlib.import_module("app.core.langgraph.tools.db_tool.db_query")  # the module, not the tool the package exports


def logged(monkeypatch):
    lines = []
    monkeypatch.setattr(db_query_module, "log", lambda msg, level="info": lines.append((level, msg)))
    return lines


def test_the_sql_and_row_count_are_logged(fake_db, monkeypatch):
    lines = logged(monkeypatch)
    sql = 'SELECT count(*) AS n FROM "Orders"'
    fake_db.user_sql, fake_db.rows = sql, [(5,)]
    db_query_module.db_query.invoke({"sql": sql})
    assert lines == [("info", f"db_query SQL (1 rows):\n{sql}")]


def test_refused_sql_is_logged_as_a_warning(fake_db, monkeypatch):
    lines = logged(monkeypatch)
    out = db_query_module.db_query.invoke({"sql": "RESET ROLE"})
    assert out.startswith("Error:")
    assert lines[0][0] == "warning" and lines[0][1].endswith("\nRESET ROLE")
