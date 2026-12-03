# Tests PiiVault.tokenise: emails, phones and PII JSON fields become tokens everywhere they appear; other text stays readable.
import json
from urllib.parse import quote

from app.services.pii_vault import PiiVault
from tests.pii import ADDRESS, EMAIL, EMAIL_DOMAIN, NAME, PHONE

PERSON = {"sub": "0b1c2d3e-0000-4000-8000-000000000000", "email": EMAIL, "name": NAME, "phone_number": PHONE,
          "address": ADDRESS}


def _no_real_values(text: str):
    for value in (EMAIL, NAME, PHONE, ADDRESS):
        assert value.lower() not in text.lower()


def test_email_in_text_keeps_its_domain():
    out = PiiVault().tokenise(f"{EMAIL} can't log in")
    assert out == f"<EMAIL_1@{EMAIL_DOMAIN.lower()}> can't log in"


def test_same_value_same_token_any_case():
    vault = PiiVault()
    assert vault.tokenise(EMAIL) == vault.tokenise(EMAIL.upper())
    assert vault.counts == {"EMAIL": 1}


def test_tool_json_fields_any_depth():
    vault = PiiVault()
    out = vault.tokenise(json.dumps({"users": [{"username": "u1", "attributes": PERSON}]}, indent=2))
    _no_real_values(out)
    data = json.loads(out)  # still valid JSON
    attrs = data["users"][0]["attributes"]
    assert attrs["name"] == "<NAME_1>" and attrs["phone_number"] == "<PHONE_1>" and attrs["address"] == "<ADDRESS_1>"
    assert attrs["sub"] == PERSON["sub"]  # subs stay visible


def test_value_seen_once_is_replaced_in_later_free_text_and_links():
    vault = PiiVault()
    vault.tokenise({"attributes": PERSON})
    link = f"https://console/users/details/{quote(EMAIL, safe='')}?region=eu-west-2"
    out = vault.tokenise(f"{NAME} opened {link}")
    _no_real_values(out)
    assert quote(EMAIL, safe="") not in out
    assert out.startswith("<NAME_1> opened https://console/users/details/<EMAIL_1@")


def test_plain_name_key_without_person_keys_stays():
    out = PiiVault().tokenise(json.dumps({"groups": [{"name": "GET /plans", "latency_ms": 900}]}))
    assert "GET /plans" in out


def test_phone_regex_skips_amounts_timestamps_and_ids():
    text = "amount 1299, at 2026-11-30T10:15:00Z, cus_123456789, +1 2, order 4400 1234 5678"
    vault = PiiVault()
    assert vault.tokenise(text) == text
    assert vault.tokenise("call +44 7700 900123") == "call <PHONE_1>"


def test_masked_email_is_not_an_email():
    masked = f"{EMAIL[:1]}***@{EMAIL_DOMAIN}"
    assert PiiVault().tokenise(masked) == masked


def test_short_name_does_not_eat_other_words():
    vault = PiiVault()
    vault.tokenise({"email": "x@y.com", "given_name": "Al"})
    assert vault.tokenise("Al raised an Alarm") == "<NAME_1> raised an Alarm"


def test_non_text_passes_through():
    assert PiiVault().tokenise(42) == 42


def test_mixpanel_ids_and_profile_fields_are_tokenised():
    from app.services.pii_vault import PiiVault
    vault = PiiVault()
    out = vault.tokenise({"distinct_id": "01ABCDEF", "$device_id": "dev-123", "$city": "Leeds", "$name": "Sam Example"})
    assert out == {"distinct_id": "<ID_1>", "$device_id": "<ID_2>", "$city": "<ADDRESS_1>", "$name": "<NAME_1>"}
    assert vault.detokenise("<ID_1> in <ADDRESS_1>") == "01ABCDEF in Leeds"
