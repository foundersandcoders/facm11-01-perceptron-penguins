# mask_text: personal data and secrets never leave the APM tools, but code paths, UUIDs and names survive.
from app.services.kibana_apm import mask_text
from tests.pii import EMAIL, EMAIL_LOCAL, MASKED_EMAIL, PHONE, URL_TOKEN


def test_masks_email():
    out = mask_text(f"User {EMAIL} not found")
    assert MASKED_EMAIL in out and f"{EMAIL_LOCAL}@" not in out


def test_drops_query_string():
    out = mask_text(f"GET https://api.example.com/v1/users?token={URL_TOKEN}&x=1 failed")
    assert URL_TOKEN not in out and "https://api.example.com/v1/users?[query removed]" in out


def test_drops_query_on_bare_path():
    assert mask_text("/v1/orders?email=a@b.com") == "/v1/orders?[query removed]"


def test_redacts_jwt_bearer_and_keys():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJl"
    out = mask_text(f"bad token {jwt} / Bearer abc.def-123 / sk_live_abc123 / rk_test_XyZ9")
    for secret in (jwt, "abc.def-123", "sk_live_abc123", "rk_test_XyZ9"):
        assert secret not in out


def test_redacts_long_mixed_tokens():
    token = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
    assert token not in mask_text(f"hash {token}")


def test_keeps_uuid_paths_and_names():
    text = ("TypeError at /app/dist/src/node_modules/typeorm/query_builder/SelectQueryBuilder.js user "
            "0f8fad5b-d9cb-469f-a165-70867728950e SubscriptionCancellationServiceImplementation")
    assert mask_text(text) == text


def test_masks_iccids_and_long_numeric_ids():
    iccid = "89852350426079149010"
    out = mask_text(f"User is null for Subscription ID, {iccid} / path /m2m/subscriptions/{iccid}")
    assert iccid not in out and out.count("…9010") == 2
    assert mask_text("imsi 234150123456789") == "imsi …6789"


def test_keeps_short_numbers():
    text = "next=31899, prev=4853269 status 404 line 637 /m2m/subscriptions/268999326"
    assert mask_text(text) == text


def test_none_and_empty():
    assert mask_text(None) is None and mask_text("") == ""


def test_masks_email_inside_url_path():
    out = mask_text(f"https://x.io/u/{EMAIL}/p")
    assert MASKED_EMAIL in out and f"{EMAIL_LOCAL}@" not in out


def test_masks_url_encoded_email():
    assert EMAIL_LOCAL not in mask_text(EMAIL.replace("@", "%40"))


def test_masks_iccid_next_to_text():
    assert mask_text("iccid=89852350426079149010abc") == "iccid=…9010abc"


def test_masks_phone_numbers():
    # build every format from the last 10 digits, so the 1Password value can be stored as +44... or 0...
    digits = "".join(c for c in PHONE if c.isdigit())[-10:]
    intl, local = "+44" + digits, "0" + digits  # +447700900123, 07700900123
    spaced = "+44 " + digits[:4] + " " + digits[4:]  # +44 7700 900123
    for phone in (PHONE, intl, local, spaced):
        assert phone not in mask_text(f"call {phone} now"), phone


def test_drops_url_fragment():
    assert URL_TOKEN not in mask_text(f"https://app/cb#access_token={URL_TOKEN}")


def test_keeps_plain_words_after_basic_and_bearer():
    for text in ("basic validation failed", "bearer token expired", "apikey missing", "Basic Authentication required"):
        assert mask_text(text) == text


def test_redacts_webhook_secret_publishable_key_and_basic_credentials():
    out = mask_text("whsec_abc123 pk_test_y9z Basic dXNlcjpwYXNzMTIz")
    for secret in ("whsec_abc123", "pk_test_y9z", "dXNlcjpwYXNzMTIz"):
        assert secret not in out
