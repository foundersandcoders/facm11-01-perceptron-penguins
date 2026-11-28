# Tests the @tool cognito_lookup_user: what Claude actually receives (JSON, "No user found" or "Error: ..."), never a raise.
import json

import pytest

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
