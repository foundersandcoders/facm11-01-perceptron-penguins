# Fake Kibana for the apm_* unit tests: replaces kibana_apm._http_get, so no test reaches a real Kibana or needs a key.
import pytest

from app.services import kibana_apm

KIBANA = "https://kibana.test"
SUB = "0f8fad5b-d9cb-469f-a165-70867728950e"
GROUP = "a1b2c3d4e5f6"
SERVICES = ["zim-api", "zim-provider-connector", "zim-timeseries"]


@pytest.fixture
def kibana_setup(monkeypatch):
    """Configure a fake Kibana. Usage: calls = kibana_setup({path_or_callable...}).

    responses maps an exact path to a JSON body, an Exception to raise, or a function(params) -> body. A path with no
    entry fails the test, so a tool can only call what the test expects. Returns the list of (path, params) calls.
    """
    def configure(responses: dict, url: str = KIBANA, key: str = "test-key"):
        calls: list[tuple[str, dict]] = []
        monkeypatch.setattr(kibana_apm.settings, "kibana_url", url)
        monkeypatch.setattr(kibana_apm.settings, "kibana_api_key", key)
        monkeypatch.setattr(kibana_apm.settings, "kibana_basic_user", "")
        monkeypatch.setattr(kibana_apm.settings, "kibana_basic_password", "")
        monkeypatch.setattr(kibana_apm.settings, "kibana_apm_environment", "production")
        monkeypatch.setattr(kibana_apm.settings, "kibana_apm_services", list(SERVICES))

        def fake_get(path, params):
            calls.append((path, params))
            if path not in responses:
                raise AssertionError(f"unexpected Kibana call: {path}")
            answer = responses[path]
            if isinstance(answer, Exception):
                raise answer
            return answer(params) if callable(answer) else answer

        monkeypatch.setattr(kibana_apm, "_http_get", fake_get)
        return calls

    return configure


def errors_path(service: str = "zim-api") -> str:
    return f"/internal/apm/services/{service}/errors/groups/main_statistics"
