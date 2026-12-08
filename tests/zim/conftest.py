# ZIM's part of the test guard: on top of tests/conftest.py (no keys, no network), block every ZIM client so a forgotten fake fails loudly.
import json
import os

import boto3
import psycopg
import pytest
import stripe

from app.services import kibana_apm, local_config, mixpanel
from tests.guard import blocked

ZIM_PREFIXES = ("COGNITO_", "KIBANA_", "MIXPANEL_", "ZIM_DB_", "PG")  # ZIM settings the shared guard doesn't already drop
# A made-up stand-in for data/zim-config.json (the real one is local only): generic tables, columns and app names.
TEST_CONFIG = {
    "db": {
        "role": "analyst",
        "connection": {"port": 5432, "dbname": "testdb", "user": "tester"},
        "as_of_sql": 'SELECT max("created") FROM "Orders"',
        "blocked_columns": ["secretToken", "activationCode", "payload", "inviteCode"],
        "tokenised_columns": [["Accounts", "name", "NAME"], ["*", "uuid", "ID"], ["*", "stripe_id", "ID"],
                              ["*", "publicId", "ID"], ["*", "code", "ID"]],
        "readable_columns": [["Plans", "publicId"]],
        "id_prefixes": ["cus", "pi", "order"],
    },
    "cognito_apps": {"zim": "ZIM", "two": "Two", "three": "App Three"},
    "user_app_names": {"three": "app_three"},
    "mixpanel_apps": {"app_one": "App One", "app_two": "App Two", "app_three": "App Three", "app_four": "App Four",
                      "app_five": "App Five"},
    "mixpanel_referrals": {"join_projects": ["app_one", "app_two", "app_three"], "invite_project": "app_one"},
}


@pytest.fixture(autouse=True)
def no_real_zim_services(request, monkeypatch, tmp_path):
    """Before every ZIM unit test (autouse, so before each suite's own fakes, which then replace these blocks).
    Integration tests (tests/zim/integration/, marked `integration`) skip it: they make real read-only calls."""
    if request.node.get_closest_marker("integration"):
        return
    for name in list(os.environ):
        if name.startswith(ZIM_PREFIXES):
            monkeypatch.delenv(name)
    config = tmp_path / "zim-config.json"  # never the real local file
    config.write_text(json.dumps(TEST_CONFIG))
    monkeypatch.setattr(local_config, "PATH", config)
    # boto3 can't find ~/.aws profiles, SSO tokens or instance credentials
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setattr(kibana_apm, "_http_get", blocked("Kibana (kibana_apm._http_get)"))
    monkeypatch.setattr(mixpanel, "_http", blocked("Mixpanel (mixpanel._http)"))
    mixpanel._cache.clear()  # module-level cache and budget: start every test empty
    mixpanel._sent.clear()
    monkeypatch.setattr(boto3, "Session", blocked("AWS (boto3.Session)"))
    monkeypatch.setattr(boto3, "client", blocked("AWS (boto3.client)"))
    monkeypatch.setattr(stripe, "StripeClient", blocked("Stripe (StripeClient)"))
    monkeypatch.setattr(psycopg, "connect", blocked("the ZIM database (psycopg.connect)"))
