# Fake Mixpanel for the mixpanel_* unit tests: replaces mixpanel._http, so no test reaches Mixpanel or needs a key.
import pytest

from app.services import mixpanel

HOST = "https://mixpanel.test"
PROJECTS = {
    "zim_app": {"id": 111, "workspace": 11, "tz": "Europe/London", "env": "Environment"},
    "zim_b2b": {"id": 222, "workspace": 22, "tz": "US/Pacific", "env": "environment"},
    "softbank_webapp": {"id": 333, "workspace": None, "tz": "Europe/London", "env": None},
}
DISTINCT_ID = "user_AbCdEfGhIjKlMnOpQrStU"  # shaped like a zim-api user nanoID (made up)
EMAIL = "a@b.com"


def series(**days) -> dict:
    """{"2026-11-01": 3, ...} from keyword args like d01=3 -> 2026-11-01."""
    return {f"2026-11-{k[1:]}": v for k, v in days.items()}


def body(values: dict) -> dict:
    """A Mixpanel /events or /segmentation answer."""
    dates = sorted({d for s in values.values() for d in s})
    return {"data": {"series": dates, "values": values}, "legend_size": len(values)}


@pytest.fixture
def mixpanel_setup(monkeypatch):
    """Configure a fake Mixpanel. Usage: calls = mixpanel_setup({path: answer, ...}).

    path is the Query API path (e.g. "/api/query/events"); answer is a JSON body, an Exception to raise, or a
    function(params) -> body. A path with no entry fails the test. Returns the list of (method, path, params) calls.
    """
    def configure(responses: dict, projects: dict | None = None, user: str = "sa-user", secret: str = "sa-secret"):
        calls: list[tuple[str, str, dict]] = []
        monkeypatch.setattr(mixpanel, "ENABLED", True)  # offline fake only: the real switch stays off
        monkeypatch.setattr(mixpanel.settings, "mixpanel_service_account_username", user)
        monkeypatch.setattr(mixpanel.settings, "mixpanel_service_account_secret", secret)
        monkeypatch.setattr(mixpanel.settings, "mixpanel_api_host", HOST)
        monkeypatch.setattr(mixpanel.settings, "mixpanel_projects", dict(PROJECTS if projects is None else projects))

        def fake_http(method, path, params):
            calls.append((method, path, params))
            if path not in responses:
                raise AssertionError(f"unexpected Mixpanel call: {path}")
            answer = responses[path]
            if isinstance(answer, Exception):
                raise answer
            return answer(params) if callable(answer) else answer

        monkeypatch.setattr(mixpanel, "_http", fake_http)
        return calls

    return configure
