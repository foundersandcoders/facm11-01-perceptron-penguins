# Tests find_users: picks the right read-only Cognito call for an email, sub or username, uses the pool's region and the profile.
import pytest

from .conftest import EMAIL, POOL_ID, SUB, FakeCognito, got_user, listed_user


def test_email_uses_list_users_filter(mod, cognito_setup):
    aws = cognito_setup({"list_users": [listed_user()]})
    users = mod.find_users(EMAIL)
    assert [u["username"] for u in users] == [SUB]
    assert aws["client"].calls[0] == ("list_users", {"UserPoolId": POOL_ID, "Filter": f'email = "{EMAIL}"', "Limit": 5})


def test_sub_uses_list_users_by_sub(mod, cognito_setup):
    aws = cognito_setup({"list_users": [listed_user()]})
    mod.find_users(SUB.upper())  # recognised in any case, sent lowercase (Cognito subs are lowercase, the filter is exact)
    assert aws["client"].calls[0] == ("list_users", {"UserPoolId": POOL_ID, "Filter": f'sub = "{SUB}"', "Limit": 1})


def test_username_uses_admin_get_user(mod, cognito_setup):
    aws = cognito_setup({"admin_get_user": got_user("jdoe")})
    assert [u["username"] for u in mod.find_users("jdoe")] == ["jdoe"]
    assert aws["client"].calls[0] == ("admin_get_user", {"UserPoolId": POOL_ID, "Username": "jdoe"})


def test_unknown_username_gives_empty_list(mod, cognito_setup):
    cognito_setup({"admin_get_user": None})  # FakeCognito raises UserNotFoundException
    assert mod.find_users("ghost") == []


def test_no_email_match_gives_empty_list(mod, cognito_setup):
    cognito_setup({"list_users": []})
    assert mod.find_users(EMAIL) == []


def test_several_matches_each_summarised(mod, cognito_setup):
    aws = cognito_setup({"list_users": [listed_user("u1"), listed_user("u2")], "groups": {"u2": ["admins"]}})
    users = mod.find_users(EMAIL)
    assert [(u["username"], u["groups"]) for u in users] == [("u1", []), ("u2", ["admins"])]
    # per listed user: its groups, then admin_get_user for its MFA settings (list_users doesn't return them)
    assert [c[0] for c in aws["client"].calls] == ["list_users", "admin_list_groups_for_user", "admin_get_user",
                                                   "admin_list_groups_for_user", "admin_get_user"]


def test_query_trimmed_and_quotes_removed(mod, cognito_setup):
    aws = cognito_setup({"list_users": []})
    mod.find_users(f'  {EMAIL}" or email ^= "a \n')  # a quote can't break out of the Filter string
    assert aws["client"].calls[0][1]["Filter"] == f'email = "{EMAIL} or email ^= a"'


def test_region_comes_from_pool_id_and_profile_is_used(mod, cognito_setup):
    aws = cognito_setup({"list_users": []}, pools={"zim": "us-east-1_ABC"}, profile="zim-readonly")
    mod.find_users(EMAIL)
    assert (aws["service"], aws["region"], aws["profile"]) == ("cognito-idp", "us-east-1", "zim-readonly")


def test_blank_profile_means_default_chain(mod, cognito_setup):
    aws = cognito_setup({"list_users": []}, profile="")
    mod.find_users(EMAIL)
    assert aws["profile"] is None


def test_other_pool_by_name(mod, cognito_setup):
    aws = cognito_setup({"list_users": []}, pools={"zim": POOL_ID, "sbb": "eu-central-1_SBB"})
    mod.find_users(EMAIL, "sbb")
    assert aws["region"] == "eu-central-1" and aws["client"].calls[0][1]["UserPoolId"] == "eu-central-1_SBB"


def test_unknown_pool_raises_with_configured_list(mod, cognito_setup):
    cognito_setup({}, pools={"zim": POOL_ID, "sbb": "eu-central-1_SBB"})
    with pytest.raises(mod.UnknownPoolError, match="unknown pool 'nope'. Configured: zim, sbb"):
        mod.find_users(EMAIL, "nope")


def test_no_pools_configured(mod, cognito_setup):
    cognito_setup({}, pools={})
    with pytest.raises(mod.UnknownPoolError, match="Configured: none"):
        mod.find_users(EMAIL)


def test_aws_errors_are_raised(mod, cognito_setup):
    cognito_setup({"list_users": RuntimeError("ExpiredToken")})
    with pytest.raises(RuntimeError, match="ExpiredToken"):
        mod.find_users(EMAIL)


def test_only_read_calls(mod, cognito_setup):
    aws = cognito_setup({"list_users": [listed_user()], "admin_get_user": got_user()})
    mod.find_users(EMAIL)
    mod.find_users("jdoe")
    assert {c[0] for c in aws["client"].calls} <= {"list_users", "admin_get_user", "admin_list_groups_for_user"}
    # FakeCognito has no write methods: any admin_disable_user / update call would have raised AttributeError


def test_unknown_pool_never_opens_a_session(mod, cognito_setup):
    aws = cognito_setup({}, pools={"zim": POOL_ID})
    with pytest.raises(mod.UnknownPoolError):
        mod.find_users(EMAIL, "nope")
    assert "profile" not in aws and "client" not in aws


def test_malformed_pool_id_rejected(mod, cognito_setup):
    aws = cognito_setup({}, pools={"zim": "badpool"})
    with pytest.raises(mod.UnknownPoolError, match="malformed"):
        mod.find_users(EMAIL)
    assert "client" not in aws


def test_empty_query_rejected_before_aws(mod, cognito_setup):
    aws = cognito_setup({"admin_get_user": got_user()})
    with pytest.raises(ValueError, match="empty query"):
        mod.find_users('  "" ')
    assert "client" not in aws


def test_backslash_removed_from_filter(mod, cognito_setup):
    aws = cognito_setup({"list_users": []})
    mod.find_users(EMAIL + "\\")
    assert aws["client"].calls[0][1]["Filter"] == f'email = "{EMAIL}"'


def test_username_other_aws_error_is_raised(mod, cognito_setup):
    cognito_setup({"admin_get_user": RuntimeError("AccessDenied")})
    with pytest.raises(RuntimeError, match="AccessDenied"):
        mod.find_users("jdoe")


def test_not_found_skips_groups_call(mod, cognito_setup):
    aws = cognito_setup({"admin_get_user": None})
    mod.find_users("ghost")
    assert [c[0] for c in aws["client"].calls] == ["admin_get_user"]


def test_username_with_at_sign_uses_email_filter(mod, cognito_setup):
    aws = cognito_setup({"list_users": []})
    mod.find_users("jdoe@legacy")
    assert aws["client"].calls[0][0] == "list_users"  # anything with @ is treated as an email


def test_braced_uuid_is_treated_as_username(mod, cognito_setup):
    aws = cognito_setup({"admin_get_user": None})
    mod.find_users("{" + SUB + "}")
    assert aws["client"].calls[0][0] == "admin_get_user"


def test_groups_error_is_raised(mod, cognito_setup, monkeypatch):
    cognito_setup({"list_users": [listed_user()]})
    def throttled(self, **kwargs):
        raise RuntimeError("Throttled")
    monkeypatch.setattr(FakeCognito, "admin_list_groups_for_user", throttled)
    with pytest.raises(RuntimeError, match="Throttled"):
        mod.find_users(EMAIL)


def test_listed_user_mfa_comes_from_admin_get_user(mod, cognito_setup):
    aws = cognito_setup({"list_users": [listed_user()], "admin_get_user": got_user(SUB, PreferredMfaSetting="SOFTWARE_TOKEN_MFA")})
    [user] = mod.find_users(EMAIL)
    assert user["mfa"] == ["SOFTWARE_TOKEN_MFA"] and user["preferred_mfa"] == "SOFTWARE_TOKEN_MFA"
    assert ("admin_get_user", {"UserPoolId": POOL_ID, "Username": SUB}) in aws["client"].calls  # read-only
