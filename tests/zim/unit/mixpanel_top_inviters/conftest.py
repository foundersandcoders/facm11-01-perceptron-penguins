# Fakes for mixpanel_top_inviters: the shared fake Mixpanel (mixpanel_setup) plus a recorder for the confidence log line.
import pytest

from app.services import confidence


@pytest.fixture
def logged(monkeypatch):
    lines: list[tuple[str, str]] = []
    monkeypatch.setattr(confidence, "log", lambda message, level="info": lines.append((message, level)))
    return lines
