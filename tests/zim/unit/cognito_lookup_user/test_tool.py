# Tests the @tool cognito_lookup_user: what Claude actually receives (JSON, "No user found" or "Error: ..."), never a raise.
import json

import pytest
from botocore.exceptions import ClientError, NoCredentialsError, ProfileNotFound, UnauthorizedSSOTokenError

from .conftest import EMAIL, NAME, PHONE, SUB, listed_user


def test_returns_json_list(mod, cognito_setup):
    cognito_setup({"list_users": [listed_user()]})
    out = json.loads(mod.cognito_lookup_user.invoke({"query": EMAIL}))
    assert out[0]["username"] == SUB and out[0]["links"]["cognito_console"].startswith("https://")


def test_dates_are_json_safe(mod, cognito_setup):
    cognito_setup({"list_users": [listed_user()]})
    out = json.loads(mod.cognito_lookup_user.invoke({"query": EMAIL}))
    assert out[0]["created"].startswith("2023-11-14T22:13:20")


def test_no_user_is_plain_text(mod, cognito_setup):
    cognito_setup({"admin_get_user": None})
    assert mod.cognito_lookup_user.invoke({"query": ' ghost" '}) == "No user found for ghost in pool zim"


def test_unknown_pool_is_an_error_string(mod, cognito_setup):
    cognito_setup({})
    assert mod.cognito_lookup_user.invoke({"query": "x", "pool": "nope"}) == "Error: unknown pool 'nope'. Configured: zim"


def test_aws_error_never_raises(mod, cognito_setup):
    cognito_setup({"list_users": RuntimeError("Token has expired")})
    assert mod.cognito_lookup_user.invoke({"query": EMAIL}) == "Error: RuntimeError: Token has expired"


def test_tool_schema_for_claude(mod):
    assert set(mod.cognito_lookup_user.args) == {"query", "pool"}
    assert "read-only" in mod.cognito_lookup_user.description


@pytest.mark.xfail(strict=True, reason="Known gap: Cognito output isn't masked yet (planned: tokenisation). "
                                       "When this starts passing, remove the xfail.")
def test_output_has_no_pii(mod, cognito_setup):
    cognito_setup({"list_users": [listed_user()]})
    out = mod.cognito_lookup_user.invoke({"query": EMAIL})
    for secret in [EMAIL, NAME, PHONE]:
        assert secret not in out


def test_client_error_string(mod, cognito_setup):
    cognito_setup({"list_users": ClientError({"Error": {"Code": "NotAuthorizedException", "Message": "Access denied"}}, "ListUsers")})
    assert mod.cognito_lookup_user.invoke({"query": EMAIL}) == \
        "Error: ClientError: An error occurred (NotAuthorizedException) when calling the ListUsers operation: Access denied"


def test_no_credentials_error_has_login_hint(mod, cognito_setup):
    cognito_setup({"list_users": NoCredentialsError()}, profile="test-profile")
    out = mod.cognito_lookup_user.invoke({"query": EMAIL})
    assert out.startswith("Error: NoCredentialsError: Unable to locate credentials")
    assert "aws sso login --profile test-profile" in out


def test_sso_expired_error_has_login_hint(mod, cognito_setup):
    cognito_setup({"list_users": UnauthorizedSSOTokenError()}, profile="test-profile")
    out = mod.cognito_lookup_user.invoke({"query": EMAIL})
    assert out.startswith("Error: UnauthorizedSSOTokenError:") and "aws sso login --profile test-profile" in out


def test_missing_profile_error_string(mod, cognito_setup, monkeypatch):
    cognito_setup({})
    def no_profile(profile_name=None):
        raise ProfileNotFound(profile="test-profile")
    monkeypatch.setattr(mod.boto3, "Session", no_profile)
    assert mod.cognito_lookup_user.invoke({"query": EMAIL}).startswith(
        "Error: ProfileNotFound: The config profile (test-profile) could not be found")


def test_no_pools_is_an_error_string(mod, cognito_setup):
    cognito_setup({}, pools={})
    assert mod.cognito_lookup_user.invoke({"query": EMAIL}) == "Error: unknown pool 'zim'. Configured: none"


def test_empty_query_is_an_error_string(mod, cognito_setup):
    cognito_setup({})
    assert mod.cognito_lookup_user.invoke({"query": "  "}) == "Error: empty query: give an email, sub or username"


def test_several_users_all_in_json(mod, cognito_setup):
    cognito_setup({"list_users": [listed_user("u1"), listed_user("u2")]})
    assert [u["username"] for u in json.loads(mod.cognito_lookup_user.invoke({"query": EMAIL}))] == ["u1", "u2"]


@pytest.mark.xfail(strict=True, reason="Cognito output isn't masked yet: the not-found message repeats the email")
def test_no_match_message_has_no_email(mod, cognito_setup):
    cognito_setup({"list_users": []})
    assert EMAIL not in mod.cognito_lookup_user.invoke({"query": EMAIL})
