# Unit tests for db_schema_lookup: finds tables and example SQL by meaning, an exact table name first, and reports a
# missing catalogue as an error (no DB calls).
import json

from app.core.langgraph.tools import db_schema_lookup
from app.services import zim_db_semantic as sem


def test_finds_tables_and_example_sql_by_meaning(catalogue):
    out = sem.search("plans sold")
    assert out["tables"][0]["table"] == "Orders"
    assert out["example_sql"][0]["metric"] == "plans_sold"
    assert out["rules"] == ["Names are double-quoted."] and "Weather" in out["all_tables"]


def test_exact_table_name_comes_first(catalogue):
    assert sem.search('"Users"')["tables"][0]["table"] == "Users"


def test_tool_reports_a_missing_catalogue(monkeypatch, tmp_path):
    monkeypatch.setattr(sem, "CATALOGUE_PATH", tmp_path / "nope.json")
    sem._cache.update(mtime=None, catalogue=None)
    assert db_schema_lookup.invoke({"question": "x"}).startswith("Error: no DB catalogue")


def test_tool_returns_json(catalogue):
    assert json.loads(db_schema_lookup.invoke({"question": "sign-ups"}))["tables"]
