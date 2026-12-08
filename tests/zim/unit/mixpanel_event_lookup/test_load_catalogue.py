# Unit tests for mixpanel_semantic.load_catalogue: missing/broken/wrong-shape files and reloading when the file changes.
import os

import pytest

from app.services import mixpanel_semantic as ms
from tests.zim.unit.mixpanel_event_lookup.conftest import CATALOGUE


def test_missing_file(catalogue):
    catalogue.path.unlink()
    with pytest.raises(ms.CatalogueError, match="local-only"):
        ms.load_catalogue()


def test_broken_json(catalogue):
    catalogue(raw="{not json")
    with pytest.raises(ms.CatalogueError, match="can't read"):
        ms.load_catalogue()


@pytest.mark.parametrize("data", [[], {"events": "x"}, {"events": [{"event": "Login"}]}])
def test_wrong_shape(catalogue, data):
    catalogue(data)
    with pytest.raises(ms.CatalogueError, match="'events' list"):
        ms.load_catalogue()


def test_topics_are_optional(catalogue):
    catalogue({"events": CATALOGUE["events"]})
    assert ms.load_catalogue()["topics"] == []
    assert ms.search("payment declined")["context"] == []


def test_reloads_and_re_embeds_when_the_file_changes(catalogue):
    assert len(ms.load_catalogue()["events"]) == 5
    ms.search("payment")
    catalogue({**CATALOGUE, "events": CATALOGUE["events"][:2]})
    stat = catalogue.path.stat()
    os.utime(catalogue.path, (stat.st_atime, stat.st_mtime + 5))  # make sure the mtime moves
    assert [e["event"] for e in ms.search("login")["events"]] == []
    assert len(ms.load_catalogue()["events"]) == 2


@pytest.mark.parametrize("metrics", ["x", [{"metric": "m"}], [{"metric": "m", "name": "M", "meaning": "x", "counts": []}],
                                     [{"metric": "m", "name": "M", "meaning": "x", "counts": [{"project": "a"}]}]])
def test_bad_metrics(catalogue, metrics):
    catalogue({**CATALOGUE, "metrics": metrics})
    with pytest.raises(ms.CatalogueError, match="'metrics'"):
        ms.load_catalogue()
