# Tests _summarise: maps a Cognito user (list_users or admin_get_user shape) to compact fields, plus its groups and console link.
from .conftest import CREATED, EMAIL, POOL_ID, SUB, UPDATED, FakeCognito, got_user, listed_user


def test_listed_user_fields(mod):
    client = FakeCognito({"groups": {SUB: ["admins", "beta"]}})
    out = mod._summarise(client, "eu-west-2", POOL_ID, listed_user())
    assert out["username"] == SUB
    assert out["status"] == "CONFIRMED" and out["enabled"] is True
    assert out["created"] == CREATED.isoformat() and out["updated"] == UPDATED.isoformat()
    assert out["attributes"]["email"] == EMAIL and out["attributes"]["email_verified"] == "true"
    assert out["groups"] == ["admins", "beta"]
    assert out["mfa"] == []
    assert out["links"] == {"cognito_console": mod._console_url("eu-west-2", POOL_ID, SUB)}


def test_admin_get_user_shape(mod):
    out = mod._summarise(FakeCognito({}), "eu-west-2", POOL_ID, got_user())
    assert out["attributes"] == {"sub": SUB, "email": EMAIL}  # from UserAttributes
    assert out["mfa"] == ["SOFTWARE_TOKEN_MFA"]  # from UserMFASettingList
    assert out["status"] == "FORCE_CHANGE_PASSWORD" and out["enabled"] is False


def test_groups_looked_up_for_this_user(mod):
    client = FakeCognito({})
    mod._summarise(client, "eu-west-2", POOL_ID, got_user("jdoe"))
    assert client.calls == [("admin_list_groups_for_user", {"UserPoolId": POOL_ID, "Username": "jdoe"})]


def test_missing_dates_and_attributes(mod):
    user = {"Username": "bare"}
    out = mod._summarise(FakeCognito({}), "eu-west-2", POOL_ID, user)
    assert out["created"] is None and out["updated"] is None
    assert out["attributes"] == {} and out["groups"] == [] and out["mfa"] == []


def test_custom_attributes_kept_by_name(mod):
    user = listed_user(Attributes=[{"Name": "custom:tenant", "Value": "b2b"}])
    assert mod._summarise(FakeCognito({}), "eu-west-2", POOL_ID, user)["attributes"] == {"custom:tenant": "b2b"}


def test_legacy_mfa_options_kept(mod):
    opts = [{"DeliveryMedium": "SMS", "AttributeName": "phone_number"}]
    out = mod._summarise(FakeCognito({"admin_get_user": None}), "eu-west-2", POOL_ID, listed_user(MFAOptions=opts))
    assert out["mfa"] == opts and out["preferred_mfa"] is None


def test_attribute_without_value(mod):
    out = mod._summarise(FakeCognito({}), "eu-west-2", POOL_ID, got_user(UserAttributes=[{"Name": "email_verified"}]))
    assert out["attributes"] == {"email_verified": None}
