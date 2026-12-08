# Semantic search over the local Mixpanel event catalogue (data/mixpanel-semantic.json, gitignored): embeds each event's
# meaning once with a small sentence-transformers model, then ranks events by similarity to a plain-English question.
# No Mixpanel calls: the catalogue is the source of truth for what each event means and for the business metrics
# (`metrics`: which events make up e.g. "plans purchased"). Used by mixpanel_event_lookup and mixpanel_metric.
import json
from pathlib import Path

CATALOGUE_PATH = Path(__file__).resolve().parents[2] / "data" / "mixpanel-semantic.json"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"  # ~90 MB, CPU-fast; downloaded once to ~/.cache/huggingface
MIN_SCORE = 0.2  # cosine similarity below this is noise for short texts
MAX_LIMIT = 15
TOPIC_LIMIT = 2
METRIC_LIMIT = 2
EVENT_FIELDS = ("event", "projects", "system", "kind", "business", "meaning", "timing", "backend", "properties",
                "caveats")
METRIC_FIELDS = ("metric", "name", "meaning", "also")


class CatalogueError(Exception):
    """The catalogue file is missing, unreadable or the wrong shape."""


class EmbeddingsUnavailableError(Exception):
    """sentence-transformers isn't installed (it's in the 'semantic' dependency group)."""


_cache: dict = {"mtime": None, "catalogue": None, "event_vectors": None, "topic_vectors": None, "metric_vectors": None}
_model = None


def load_catalogue(path: Path | None = None) -> dict:
    """The catalogue as a dict, re-read only when the file changes. Checks the shape the search relies on."""
    path = path or CATALOGUE_PATH
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        raise CatalogueError(f"no Mixpanel catalogue at {path.name} (data/ is local-only: ZIM staff keep their own copy)") from None
    if _cache["mtime"] == mtime and _cache["catalogue"] is not None:
        return _cache["catalogue"]
    try:
        catalogue = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise CatalogueError(f"can't read {path.name}: {e}") from None
    events = catalogue.get("events") if isinstance(catalogue, dict) else None
    if not isinstance(events, list) or not all(isinstance(ev, dict) and ev.get("event") and ev.get("meaning") for ev in events):
        raise CatalogueError(f"{path.name} needs an 'events' list where every entry has 'event' and 'meaning'")
    catalogue.setdefault("topics", [])
    metrics = catalogue.setdefault("metrics", [])
    if not isinstance(metrics, list) or not all(_valid_metric(m) for m in metrics):
        raise CatalogueError(f"{path.name}: every entry in 'metrics' needs 'metric', 'name', 'meaning' and a 'counts' list "
                             "of {project, event or event_prefix}")
    _cache.update(mtime=mtime, catalogue=catalogue, event_vectors=None, topic_vectors=None, metric_vectors=None)
    return catalogue


def _valid_metric(m) -> bool:
    if not (isinstance(m, dict) and m.get("metric") and m.get("name") and m.get("meaning")):
        return False
    counts = m.get("counts")
    return isinstance(counts, list) and bool(counts) and all(
        isinstance(c, dict) and c.get("project") and (c.get("event") or c.get("event_prefix")) for c in counts)


def metric(name: str) -> dict:
    """One business metric by its id (e.g. "plans_purchased"), with the business meaning of each event it counts."""
    catalogue = load_catalogue()
    key = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    for m in catalogue["metrics"]:
        if m["metric"] == key:
            return m
    known = ", ".join(m["metric"] for m in catalogue["metrics"]) or "none in the catalogue"
    raise CatalogueError(f"unknown metric {name!r}; use one of: {known}")


def event_entry(event: str, project: str) -> dict | None:
    """The catalogue entry for an event in one project (names can mean different things per project)."""
    for ev in load_catalogue()["events"]:
        if ev["event"] == event and project in (ev.get("projects") or []):
            return ev
    return None


def _encode(texts: list[str]):
    """Unit-length embeddings (one row per text). The model loads once per process."""
    global _model
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            raise EmbeddingsUnavailableError("sentence-transformers isn't installed: run uv sync (group 'semantic')") from None
        _model = SentenceTransformer(MODEL_NAME)
    return _model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)


def _event_text(ev: dict) -> str:
    return " ".join(str(part) for part in (
        f"{ev['event']}.", ev.get("system", ""), ev.get("kind", ""), ev.get("business") or "", ev["meaning"],
        ev.get("caveats") or "",
        " ".join(ev.get("tags") or [])) if part)


def _metric_text(m: dict) -> str:
    return " ".join([f"{m['name']}.", m["meaning"], *(m.get("questions") or [])])


def _vectors(catalogue: dict):
    """Event, topic and metric embeddings, cached until the file changes."""
    if _cache["event_vectors"] is None:
        _cache["event_vectors"] = _encode([_event_text(ev) for ev in catalogue["events"]])
        topics, metrics = catalogue["topics"], catalogue["metrics"]
        _cache["topic_vectors"] = _encode([f"{t['topic']}. {t['text']}" for t in topics]) if topics else None
        _cache["metric_vectors"] = _encode([_metric_text(m) for m in metrics]) if metrics else None
    return _cache["event_vectors"], _cache["topic_vectors"], _cache["metric_vectors"]


def search(question: str, project: str | None = None, limit: int = 6) -> dict:
    """Events that best match the question (an exact event name always first), plus the closest context topics."""
    question = (question or "").strip()
    if not question:
        raise ValueError("question is required, e.g. 'customer charged but no eSIM' or an event name")
    limit = max(1, min(int(limit), MAX_LIMIT))
    project = (project or "").strip().lower().replace(" ", "_").replace("-", "_") or None
    catalogue = load_catalogue()
    event_vectors, topic_vectors, metric_vectors = _vectors(catalogue)
    q = _encode([question])[0]
    scores = event_vectors @ q
    wanted = question.lower()
    ranked = []
    for i, ev in enumerate(catalogue["events"]):
        if project and project not in (ev.get("projects") or []):
            continue
        exact = ev["event"].strip().lower() == wanted.strip()
        score = float(scores[i])
        if exact or score >= MIN_SCORE:
            ranked.append((exact, score, ev))
    ranked.sort(key=lambda r: (not r[0], -r[1]))
    events = [{**{k: ev.get(k) for k in EVENT_FIELDS}, "score": round(score, 2)} for _, score, ev in ranked[:limit]]
    context = []
    if topic_vectors is not None:
        topic_scores = topic_vectors @ q
        best = sorted(range(len(catalogue["topics"])), key=lambda i: -topic_scores[i])[:TOPIC_LIMIT]
        context = [catalogue["topics"][i] for i in best if topic_scores[i] >= MIN_SCORE]
    metrics = []
    if metric_vectors is not None:
        metric_scores = metric_vectors @ q
        best = sorted(range(len(catalogue["metrics"])), key=lambda i: -metric_scores[i])[:METRIC_LIMIT]
        metrics = [{**{k: catalogue["metrics"][i].get(k) for k in METRIC_FIELDS if catalogue["metrics"][i].get(k)},
                    "score": round(float(metric_scores[i]), 2)} for i in best if metric_scores[i] >= MIN_SCORE]
    projects = sorted({p for ev in catalogue["events"] for p in ev.get("projects") or []})
    return {"question": question, "project": project, "metrics": metrics, "events": events, "context": context,
            "note": "Meanings from ZIM's validated catalogue (updated " + str(catalogue.get("updated", "?")) + "). Use the exact "
                    "`event` names with mixpanel_event_counts / mixpanel_user_activity; the same name can mean different things "
                    "in different projects. For a business number, count a matching `metrics` entry with mixpanel_metric. "
                    "Projects: " + ", ".join(projects)}
