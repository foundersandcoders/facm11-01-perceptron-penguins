# Semantic search over the local ZIM DB catalogue (data/zim-db-semantic.json, gitignored): what each zim-api table, column
# and status means, plus verified example SQL for the business metrics. Ranks by meaning with the same embeddings model as
# the Mixpanel catalogue. No DB calls. The catalogue holds meanings only: one containing emails, phones or ids is refused.
# Used by db_schema_lookup. Unit tests: tests/zim/unit/db_tool/.
import json
from pathlib import Path

from app.services.mixpanel_semantic import EmbeddingsUnavailableError, _encode  # noqa: F401 (re-exported for the tool)
from app.services.pii_vault import EMAIL_RE, PHONE_RE
from app.services.zim_db import id_value_re

CATALOGUE_PATH = Path(__file__).resolve().parents[2] / "data" / "zim-db-semantic.json"
MIN_SCORE = 0.15
TABLE_LIMIT = 6
METRIC_LIMIT = 3


class CatalogueError(Exception):
    """The catalogue file is missing, unreadable or the wrong shape."""


_cache: dict = {"mtime": None, "catalogue": None, "tables": None, "metrics": None}


def load_catalogue(path: Path | None = None) -> dict:
    """The catalogue, re-read only when the file changes."""
    path = path or CATALOGUE_PATH
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        raise CatalogueError(f"no DB catalogue at {path.name} (data/ is local-only: ZIM staff keep their own copy)") from None
    if _cache["mtime"] == mtime and _cache["catalogue"] is not None:
        return _cache["catalogue"]
    try:
        catalogue = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise CatalogueError(f"can't read {path.name}: {e}") from None
    text = json.dumps(catalogue)
    if m := (EMAIL_RE.search(text) or id_value_re().search(text) or PHONE_RE.search(text)):
        raise CatalogueError(f"{path.name} contains a personal value or id at character {m.start()}: the catalogue holds "
                             "meanings only, never data")
    tables, metrics = catalogue.get("tables"), catalogue.get("metrics", [])
    if not isinstance(tables, list) or not all(isinstance(t, dict) and t.get("table") and t.get("meaning") for t in tables):
        raise CatalogueError(f"{path.name} needs a 'tables' list where every entry has 'table' and 'meaning'")
    if not isinstance(metrics, list) or not all(isinstance(m, dict) and m.get("metric") and m.get("sql") for m in metrics):
        raise CatalogueError(f"{path.name}: every entry in 'metrics' needs 'metric' and 'sql'")
    catalogue.setdefault("metrics", [])
    catalogue.setdefault("rules", [])
    _cache.update(mtime=mtime, catalogue=catalogue, tables=None, metrics=None)
    return catalogue


def _table_text(t: dict) -> str:
    return " ".join([f"{t['table']}.", t["meaning"], " ".join(f"{k}: {v}" for k, v in (t.get("columns") or {}).items()),
                     t.get("tags", "")])


def _metric_text(m: dict) -> str:
    return " ".join([f"{m.get('name', m['metric'])}.", m.get("meaning", ""), *(m.get("questions") or [])])


def search(question: str) -> dict:
    """The rules, the tables and the example metrics that best match the question (an exact table name always first)."""
    question = (question or "").strip()
    if not question:
        raise ValueError("question is required, e.g. 'plans sold last month by app' or a table name")
    catalogue = load_catalogue()
    if _cache["tables"] is None:
        _cache["tables"] = _encode([_table_text(t) for t in catalogue["tables"]])
        _cache["metrics"] = _encode([_metric_text(m) for m in catalogue["metrics"]]) if catalogue["metrics"] else None
    q = _encode([question])[0]
    wanted = question.strip().strip('"').lower()
    t_scores = _cache["tables"] @ q
    ranked = sorted(range(len(catalogue["tables"])),
                    key=lambda i: (catalogue["tables"][i]["table"].lower() != wanted, -t_scores[i]))
    tables = [{**catalogue["tables"][i], "score": round(float(t_scores[i]), 2)} for i in ranked[:TABLE_LIMIT]
              if catalogue["tables"][i]["table"].lower() == wanted or t_scores[i] >= MIN_SCORE]
    for t in tables:
        t.pop("tags", None)
    metrics = []
    if _cache["metrics"] is not None:
        m_scores = _cache["metrics"] @ q
        best = sorted(range(len(catalogue["metrics"])), key=lambda i: -m_scores[i])[:METRIC_LIMIT]
        metrics = [{k: catalogue["metrics"][i].get(k) for k in ("metric", "name", "meaning", "sql")}
                   | {"score": round(float(m_scores[i]), 2)} for i in best if m_scores[i] >= MIN_SCORE]
    return {"question": question, "rules": catalogue["rules"], "example_sql": metrics, "tables": tables,
            "all_tables": sorted(t["table"] for t in catalogue["tables"]),
            "note": f"Catalogue updated {catalogue.get('updated', '?')}. Example SQL is verified; change the dates and "
                    "filters to fit the question, then run it with db_query."}
