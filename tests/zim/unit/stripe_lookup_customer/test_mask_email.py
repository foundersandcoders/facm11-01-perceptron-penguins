# Tests _mask_email: emails are cut to first letter + domain, so results show who without exposing the address.
from .conftest import EMAIL, MASKED_EMAIL


def test_masks_local_part(mod):
    assert mod._mask_email("jane+prod@example.com") == "j***@example.com"


def test_masks_the_1password_test_email(mod):
    assert mod._mask_email(EMAIL) == MASKED_EMAIL


def test_single_letter_local_part(mod):
    assert mod._mask_email("j@x.com") == "j***@x.com"


def test_none_and_empty_pass_through(mod):
    assert mod._mask_email(None) is None
    assert mod._mask_email("") == ""


def test_not_an_email_is_left_alone(mod):
    assert mod._mask_email("not-an-email") == "not-an-email"


def test_empty_local_part(mod):
    assert mod._mask_email("@x.com") == "***@x.com"
