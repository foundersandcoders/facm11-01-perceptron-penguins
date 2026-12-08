# Shared fakes for the cognito_lookup_user tests: a fake boto3 Session/client so no test ever reaches AWS or needs a login.
import os
import sys
from datetime import datetime, timezone

import pytest

import app.core.langgraph.tools  # noqa: F401  (loads the tool module)
from tests.pii import EMAIL, NAME, PHONE  # made-up defaults, or your own TEST_PII_* (./test.sh: 1Password)

# The package re-exports the @tool under the module's own name, so fetch the module itself.
MODULE = sys.modules["app.core.langgraph.tools.cognito_lookup_user"]

POOL_ID = "eu-west-2_TESTPOOL1"  # fake pool; the region is the part before "_"
SUB = "0f8fad5b-d9cb-469f-a165-70867728950e"
CREATED = datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)
UPDATED = datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class UserNotFoundException(Exception):
    """Stands in for client.exceptions.UserNotFoundException."""


class FakeCognito:
    """Stands in for boto3's cognito-idp client. Only has the three read calls the tool may use, so any write call
    (admin_disable_user, admin_update_user_attributes, ...) fails the test with AttributeError.

    responses: "list_users" -> list of users (or an Exception), "admin_get_user" -> user dict / None (not found) /
    Exception, "groups" -> {username: [group names]}.
    """

    exceptions = type("Exceptions", (), {"UserNotFoundException": UserNotFoundException})

    def __init__(self, responses: dict):
        self.responses = responses
        self.calls: list[tuple[str, dict]] = []

    def _answer(self, name):
        result = self.responses.get(name)
        if isinstance(result, Exception):
            raise result
        return result

    def list_users(self, **kwargs):
        self.calls.append(("list_users", kwargs))
        return {"Users": self._answer("list_users") or []}

    def admin_get_user(self, **kwargs):
        self.calls.append(("admin_get_user", kwargs))
        user = self._answer("admin_get_user")
        if user is None:
            raise UserNotFoundException("User does not exist.")
        return user

    def admin_list_groups_for_user(self, **kwargs):
        self.calls.append(("admin_list_groups_for_user", kwargs))
        names = self.responses.get("groups", {}).get(kwargs["Username"], [])
        return {"Groups": [{"GroupName": g} for g in names]}


@pytest.fixture
def mod():
    """The cognito_lookup_user module (helpers + tool)."""
    return MODULE


@pytest.fixture
def cognito_setup(monkeypatch):
    """Configure fake pools and make boto3.Session return a FakeCognito client.

    Usage: aws = cognito_setup({...responses...}, pools={"zim": POOL_ID}, profile="zim-readonly")
    Returns a dict that fills in as the tool runs: {"client": FakeCognito, "profile": ..., "service": ..., "region": ...}.
    """
    for name in list(os.environ):
        if name.startswith("AWS_"):
            monkeypatch.delenv(name)  # never let a real AWS profile or credentials from the shell into a test

    def configure(responses: dict, pools: dict | None = None, profile: str = "test-profile"):
        seen: dict = {}
        monkeypatch.setattr(MODULE.settings, "cognito_pools", {"zim": POOL_ID} if pools is None else pools)
        monkeypatch.setattr(MODULE.settings, "aws_profile", profile)

        class FakeSession:
            def __init__(self, profile_name=None):
                seen["profile"] = profile_name

            def client(self, service, region_name=None):
                seen.update(service=service, region=region_name, client=FakeCognito(responses))
                return seen["client"]

        monkeypatch.setattr(MODULE.boto3, "Session", FakeSession)
        return seen

    return configure


def attrs(**values) -> list[dict]:
    """Cognito's attribute list shape: [{"Name": ..., "Value": ...}]."""
    return [{"Name": k.replace("__", ":"), "Value": v} for k, v in values.items()]


def listed_user(username: str = SUB, **overrides) -> dict:
    """A user as list_users returns it (Attributes, MFAOptions)."""
    return {"Username": username, "UserStatus": "CONFIRMED", "Enabled": True, "UserCreateDate": CREATED,
            "UserLastModifiedDate": UPDATED,
            "Attributes": attrs(sub=SUB, email=EMAIL, email_verified="true", name=NAME, phone_number=PHONE),
            **overrides}


def got_user(username: str = "jdoe", **overrides) -> dict:
    """A user as admin_get_user returns it (UserAttributes, UserMFASettingList)."""
    return {"Username": username, "UserStatus": "FORCE_CHANGE_PASSWORD", "Enabled": False, "UserCreateDate": CREATED,
            "UserLastModifiedDate": UPDATED, "UserAttributes": attrs(sub=SUB, email=EMAIL),
            "UserMFASettingList": ["SOFTWARE_TOKEN_MFA"], **overrides}
