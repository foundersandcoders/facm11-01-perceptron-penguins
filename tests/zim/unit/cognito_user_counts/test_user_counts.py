# Unit tests for cognito_user_counts: one describe_user_pool per prod pool (dev/old pools skipped), app names, sorted
# counts, a failing pool left out with a lower logged confidence, and no user data. Fake boto3 only.
import json
import os
import sys

import pytest

import app.core.langgraph.tools  # noqa: F401  (loads the tool module)

MODULE = sys.modules["app.core.langgraph.tools.cognito_user_counts"]
POOLS = {"zim": "eu-west-2_ZIM", "zim_dev": "eu-west-2_ZIMDEV", "two": "eu-west-2_TWO", "three": "eu-west-2_THREE",
         "two_dev_old": "eu-west-2_OLD"}


@pytest.fixture
def cognito(monkeypatch):
    """Fake pools + boto3.Session; counts: pool id -> users, or an Exception to raise. Returns the calls made."""
    for name in list(os.environ):
        if name.startswith("AWS_"):
            monkeypatch.delenv(name)

    def configure(counts: dict, pools: dict = POOLS):
        calls: list = []
        monkeypatch.setattr(MODULE.settings, "cognito_pools", pools)
        monkeypatch.setattr(MODULE.settings, "aws_profile", "test-profile")

        class FakeClient:
            def describe_user_pool(self, UserPoolId):
                calls.append(UserPoolId)
                n = counts[UserPoolId]
                if isinstance(n, Exception):
                    raise n
                return {"UserPool": {"Id": UserPoolId, "EstimatedNumberOfUsers": n}}

        class FakeSession:
            def __init__(self, profile_name=None):
                pass

            def client(self, service, region_name=None):
                assert service == "cognito-idp" and region_name == "eu-west-2"
                return FakeClient()

        monkeypatch.setattr(MODULE.boto3, "Session", FakeSession)
        return calls

    return configure


def test_counts_every_prod_pool_by_app_name(cognito):
    calls = cognito({"eu-west-2_ZIM": 300, "eu-west-2_TWO": 500, "eu-west-2_THREE": 4})
    r = MODULE.user_counts()
    assert sorted(calls) == ["eu-west-2_THREE", "eu-west-2_TWO", "eu-west-2_ZIM"]  # no dev / old pools
    assert [(a["app"], a["users"]) for a in r["apps"]] == [("Two", 500), ("ZIM", 300), ("App Three", 4)]
    assert r["total_users"] == 804 and not r["not_counted"]
    assert r["apps"][0]["link"].startswith("https://eu-west-2.console.aws.amazon.com/cognito/v2/idp/user-pools/eu-west-2_TWO/")
    assert r["confidence"]["level"] == "high"


def test_a_failing_pool_is_left_out_and_lowers_confidence(cognito):
    cognito({"eu-west-2_ZIM": 300, "eu-west-2_TWO": RuntimeError("boom"), "eu-west-2_THREE": 4})
    r = MODULE.user_counts()
    assert r["total_users"] == 304 and r["not_counted"] == [{"app": "Two", "why": "RuntimeError"}]
    assert r["confidence"]["score"] < 0.8


def test_every_pool_failing_is_an_error_not_zero_users(cognito):
    class SSOTokenLoadError(Exception):
        pass

    cognito({"eu-west-2_ZIM": SSOTokenLoadError("token expired")}, pools={"zim": "eu-west-2_ZIM"})
    out = MODULE.cognito_user_counts.invoke({})
    assert out.startswith("Error: SSOTokenLoadError") and "aws sso login" in out


def test_tool_returns_json_or_a_plain_error(cognito):
    cognito({"eu-west-2_ZIM": 7}, pools={"zim": "eu-west-2_ZIM"})
    assert json.loads(MODULE.cognito_user_counts.invoke({}))["apps"][0] == {
        "app": "ZIM", "pool": "zim", "users": 7,
        "link": "https://eu-west-2.console.aws.amazon.com/cognito/v2/idp/user-pools/eu-west-2_ZIM/user-management/users?region=eu-west-2"}
    cognito({}, pools={"zim_dev": "eu-west-2_ZIMDEV"})
    assert MODULE.cognito_user_counts.invoke({}).startswith("Error: Cognito not configured")
