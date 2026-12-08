# Fakes for the db_tool tests: a psycopg connection that records every statement and returns canned rows, plus a tiny
# catalogue and a bag-of-words encoder for db_schema_lookup (no DB, no model download, no network).
import json
import re
import zlib
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services import zim_db
from app.services.pii_vault import PiiVault, current_vault
from app.services import zim_db_semantic as sem

AS_OF = datetime(2026, 11, 16, 11, 42, tzinfo=timezone.utc)


class FakeCursor:
    def __init__(self, conn):
        self.conn, self.description, self.rowcount, self._rows = conn, None, -1, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append(sql)
        if self.conn.error and sql == self.conn.user_sql:
            raise self.conn.error
        if "FROM pg_roles" in sql:
            self._rows, self.description = ([(1,)] if self.conn.role_exists else []), [SimpleNamespace(name="?")]
        elif 'max("created")' in sql:  # the test config's as_of_sql
            self._rows, self.description = [(AS_OF,)], [SimpleNamespace(name="max")]
        elif sql == self.conn.user_sql:
            self.description = [SimpleNamespace(name=c) for c in self.conn.columns] if self.conn.columns else None
            self._rows, self.rowcount = list(self.conn.rows), len(self.conn.rows)
            sources = self.conn.sources  # column index -> (table, column) it really comes from
            self.pgresult = SimpleNamespace(ftable=lambda i: 1000 + i if i in sources else 0, ftablecol=lambda i: 1)
        elif "FROM pg_class" in sql:
            self._rows = [(1000 + i, 1, t, c) for i, (t, c) in self.conn.sources.items()]
        else:
            self.description, self._rows = None, []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def fetchmany(self, n):
        return self._rows[:n]

    def nextset(self):
        return None

    def copy(self, sql):
        conn = self.conn

        class Copy:
            def __enter__(self):
                conn.statements.append(sql)
                return self

            def __exit__(self, *exc):
                return False

            def write_row(self, row):
                conn.copied.append(row)

        return Copy()


class FakeConn:
    def __init__(self):
        self.statements, self.copied, self.rolled_back, self.closed, self.committed = [], [], False, False, False
        self.user_sql, self.columns, self.rows, self.error, self.role_exists = None, ["n"], [(1,)], None, True
        self.sources = {}

    def cursor(self):
        return FakeCursor(self)

    def rollback(self):
        self.rolled_back = True

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


@pytest.fixture
def fake_db(monkeypatch, tmp_path):
    """The fake connection zim_db.run gets; set .rows/.columns/.error before calling run(sql), with sql as .user_sql."""
    conn = FakeConn()
    conn.vault = PiiVault()
    token = current_vault.set(conn.vault)  # db_query only runs inside a tokenising run
    monkeypatch.setattr(zim_db, "_connect", lambda: conn)
    monkeypatch.setattr(zim_db, "USER_APPS_PATH", tmp_path / "user-apps.csv")
    monkeypatch.setattr(zim_db, "STRIPE_APPS_PATH", tmp_path / "stripe.csv")
    yield conn
    current_vault.reset(token)


CATALOGUE = {
    "updated": "2026-12-03",
    "rules": ["Names are double-quoted."],
    "tables": [
        {"table": "Orders", "meaning": "one plan purchase", "columns": {"status": "FULFILLED sale"}, "tags": "sales plans sold"},
        {"table": "Users", "meaning": "one person who logged in", "columns": {"created": "sign-up date"}, "tags": "sign-ups"},
        {"table": "Weather", "meaning": "rain sunshine clouds"},
    ],
    "metrics": [
        {"metric": "plans_sold", "name": "Plans sold", "meaning": "fulfilled one-off orders", "questions": ["plans sold"],
         "sql": 'SELECT count(*) FROM "Orders"'},
    ],
}


def fake_encode(texts: list[str]):
    import numpy as np  # here, not at the top: only the catalogue tests need the opt-in "semantic" group

    rows = np.zeros((len(texts), 256), dtype=np.float32)
    for i, text in enumerate(texts):
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            rows[i, zlib.crc32(word.encode()) % 256] += 1
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    return rows / np.where(norms == 0, 1, norms)


@pytest.fixture
def catalogue(monkeypatch, tmp_path):
    pytest.importorskip("numpy", reason="needs the opt-in semantic group: uv sync --group semantic")
    path = tmp_path / "zim-db-semantic.json"
    path.write_text(json.dumps(CATALOGUE))
    monkeypatch.setattr(sem, "CATALOGUE_PATH", path)
    monkeypatch.setattr(sem, "_encode", fake_encode)
    sem._cache.update(mtime=None, catalogue=None, tables=None, metrics=None)
    return path
