# Integration tests: real read-only calls to Cognito, Stripe, prod Kibana, Mixpanel and the local ZIM DB copy through our tools. Run with ./integration_test.sh,
# never ./test.sh.
# Each run writes a Markdown report to tests/output/ (gitignored: it holds prod data and Kibana links).
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import settings

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output"
REPORT = OUTPUT_DIR / f"integration-{datetime.now(timezone.utc):%Y-%m-%dT%H-%M-%SZ}.md"
_sections: dict[str, list[str]] = {}  # test name -> what it found
_results: dict[str, str] = {}  # test name -> passed / failed / skipped (+ reason)


def pytest_collection_modifyitems(items):
    for item in items:
        item.add_marker(pytest.mark.integration)  # every test here is an integration test (skips the offline guard)


def skip_without_kibana() -> None:
    if not settings.kibana_url or not (settings.kibana_api_key or settings.kibana_basic_user):
        pytest.skip("Kibana not configured: run ./integration_test.sh (loads the settings from 1Password)")


def account_email() -> str:
    """Your own ZIM account (IT_ACCOUNT_EMAIL in the 1Password item), the known subject of the Cognito/Stripe tests."""
    email = os.environ.get("IT_ACCOUNT_EMAIL", "").strip()
    if "@" not in email:
        pytest.skip("IT_ACCOUNT_EMAIL not set: add it to the 1Password item and run ./integration_test.sh")
    return email


def masked(email: str) -> str:
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


def skip_without_cognito() -> None:
    if not settings.cognito_pools:
        pytest.skip("Cognito not configured: run ./integration_test.sh (loads COGNITO_POOLS and AWS_PROFILE)")


def skip_without_mixpanel() -> None:
    from app.services import mixpanel
    if not mixpanel.ENABLED:
        pytest.skip("Mixpanel is switched off (app/services/mixpanel.py ENABLED)")
    if not (settings.mixpanel_service_account_secret and settings.mixpanel_projects):
        pytest.skip("Mixpanel not configured: run ./integration_test.sh (loads MIXPANEL_*)")


def skip_without_zim_db() -> None:
    from app.services import zim_db
    from app.services.pii_vault import PiiVault, current_vault
    token = current_vault.set(PiiVault())
    try:
        zim_db.run("SELECT 1 AS ok")
    except Exception as e:
        pytest.skip(f"local prod-testing DB not reachable ({e}): start it and set ZIM_DB_PASSWORD")
    finally:
        current_vault.reset(token)


def skip_without_stripe() -> None:
    if not settings.stripe_accounts:
        pytest.skip("Stripe not configured: run ./integration_test.sh (loads STRIPE_*)")


@pytest.fixture(autouse=True)
def needs_service(request):
    """Skip a test whose service isn't configured, by its folder (cognito_lookup_user/, stripe_*/,
    mixpanel_*/, else APM)."""
    path = str(request.node.path)
    if "mixpanel_" in path:
        skip_without_mixpanel()
    elif "cognito_lookup_user" in path:
        skip_without_cognito()
    elif "db_tool" in path:
        skip_without_zim_db()
    elif "stripe_" in path:
        skip_without_stripe()
    else:
        skip_without_kibana()


def call(tool, **args) -> dict:
    """Invoke a tool like the agent does and parse its JSON; a tool error fails the test with its message."""
    out = tool.invoke(args)
    assert not out.startswith("Error:"), out
    return json.loads(out)


def show(title: str, lines: list[str]) -> None:
    """Print what a scenario found (visible with -s) and keep it for the run's report in tests/output/."""
    print(f"\n--- {title} ---")
    for line in lines:
        print(f"  {line}")
    _sections[title] = lines


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if report.when == "call" or (report.when == "setup" and not report.passed):
        outcome = report.outcome
        detail = ""
        if report.failed:
            detail = str(report.longrepr.reprcrash.message if hasattr(report.longrepr, "reprcrash") else report.longrepr)
        elif report.skipped and isinstance(report.longrepr, tuple):
            detail = report.longrepr[2]
        _results[item.name] = f"{outcome}" + (f": {detail.splitlines()[0][:300]}" if detail else "")


def pytest_sessionfinish(session):
    """Write the run's report: results table, then what each scenario found (with real, clickable Kibana and Mixpanel links)."""
    if not _results:
        return
    OUTPUT_DIR.mkdir(exist_ok=True)
    icon = {"passed": "✅", "failed": "❌", "skipped": "⏭️"}
    lines = [f"# Integration tests, {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", "",
             f"Real Cognito, Stripe, Kibana APM (`{settings.kibana_apm_environment}`) and Mixpanel (prod events), read-only. Holds prod data: "
             "don't share or commit.", "",
             "| Test | Result |", "|---|---|"]
    for name, result in _results.items():
        status = result.split(":", 1)[0]
        lines.append(f"| `{name}` | {icon.get(status, '')} {result.replace('|', '/')} |")
    for title, found in _sections.items():
        lines += ["", f"## {title}", ""] + [f"- {line}" for line in found]
    REPORT.write_text("\n".join(lines) + "\n")
    print(f"\nReport: {REPORT}")
