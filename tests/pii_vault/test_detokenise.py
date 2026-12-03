# Tests PiiVault.detokenise: tokens in tool args or the answer go back to real values; unknown tokens stay as they are.
from app.services.pii_vault import PiiVault
from tests.pii_vault.people import EMAIL, NAME


def _vault():
    vault = PiiVault()
    vault.tokenise({"email": EMAIL, "name": NAME})
    return vault


def test_round_trip():
    vault = _vault()
    text = f"{NAME} <{EMAIL}> is locked out"
    assert vault.detokenise(vault.tokenise(text)) == text


def test_nested_args():
    vault = _vault()
    email_token = vault.tokens[EMAIL.lower()]
    args = {"query": email_token, "options": {"names": ["<NAME_1>"]}, "days": 7}
    assert vault.detokenise(args) == {"query": EMAIL, "options": {"names": [NAME]}, "days": 7}


def test_unknown_token_stays():
    assert _vault().detokenise("<EMAIL_9@example.com> and <NAME_7>") == "<EMAIL_9@example.com> and <NAME_7>"


def test_token_map_is_token_to_value():
    vault = _vault()
    assert set(vault.token_map().values()) == {EMAIL, NAME}
