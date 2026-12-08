# Fakes for mixpanel_event_lookup: a small generic catalogue in tmp_path and a bag-of-words encoder instead of the real
# sentence-transformers model (no download, no network, deterministic scores).
import json
import re
import zlib

import pytest

np = pytest.importorskip("numpy", reason="needs the opt-in semantic group: uv sync --group semantic")

from app.services import mixpanel_semantic as ms

DIM = 256

CATALOGUE = {
    "updated": "2026-01-01",
    "events": [
        {"event": "Purchase Failed", "projects": ["app_a"], "system": "purchase", "kind": "failure",
         "meaning": "payment declined by the card provider", "tags": ["payment", "declined"]},
        {"event": "Purchase Completed", "projects": ["app_a"], "system": "purchase", "kind": "success",
         "meaning": "payment taken and order confirmed", "tags": ["payment", "order"]},
        {"event": "Login", "projects": ["app_a"], "system": "auth", "kind": "success",
         "meaning": "credentials accepted before the session call", "tags": ["sign in"]},
        {"event": "Login", "projects": ["web_b"], "system": "auth", "kind": "success",
         "meaning": "signed in and session loaded", "tags": ["sign in"]},
        {"event": "Install Started", "projects": ["app_a"], "system": "install", "kind": "intent",
         "meaning": "user tapped install on the device", "tags": ["install", "device"]},
    ],
    "topics": [
        {"topic": "Payments", "text": "payment outcomes and declines"},
        {"topic": "Weather", "text": "rain sunshine clouds"},
    ],
}


def fake_encode(texts: list[str]):
    """Each word hashed into one of DIM buckets, then unit length: shared words -> higher cosine similarity."""
    rows = np.zeros((len(texts), DIM), dtype=np.float32)
    for i, text in enumerate(texts):
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            rows[i, zlib.crc32(word.encode()) % DIM] += 1
        norm = np.linalg.norm(rows[i])
        if norm:
            rows[i] /= norm
    return rows


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    """Points the service at a fresh catalogue file and the fake encoder; returns a writer to change the file."""
    path = tmp_path / "mixpanel-semantic.json"
    calls = []

    def encode(texts):
        calls.append(list(texts))
        return fake_encode(texts)

    def write(data=CATALOGUE, raw: str | None = None):
        path.write_text(raw if raw is not None else json.dumps(data))
        return path

    monkeypatch.setattr(ms, "CATALOGUE_PATH", path)
    monkeypatch.setattr(ms, "_encode", encode)
    monkeypatch.setattr(ms, "_cache", {"mtime": None, "catalogue": None, "event_vectors": None, "topic_vectors": None,
                                        "metric_vectors": None})
    write()
    write.path = path
    write.calls = calls
    return write
