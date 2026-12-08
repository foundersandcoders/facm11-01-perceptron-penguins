# Fake personal test data, shared by every tool's tests: made-up defaults, or your own values from TEST_PII_* (./test.sh loads them from 1Password).
import os

import pytest

# Defaults use reserved domains and numbers (nobody real), so a fresh clone runs `uv run pytest` with no setup.
# Set TEST_PII_* (e.g. ./test.sh loads them from the 1Password item Incident-Trawlers-TestData) to test other values.
DEFAULTS = {
    "TEST_PII_EMAIL": "jane.doe@example.com",
    "TEST_PII_NAME": "Jane Doe",
    "TEST_PII_PHONE": "+44 7700 900123",  # Ofcom's range reserved for drama, never a real line
    "TEST_PII_ADDRESS": "1 Example Street, London",
    "TEST_PII_CARD_LAST4": "4242",  # Stripe's test card
    "TEST_PII_URL_TOKEN": "tok_made_up_0123456789",
}

EMAIL, NAME, PHONE, ADDRESS, CARD_LAST4, URL_TOKEN = (os.environ.get(name) or value for name, value in DEFAULTS.items())
if "@" not in EMAIL:
    pytest.exit("TEST_PII_EMAIL must be an email address.", returncode=4)

EMAIL_LOCAL, EMAIL_DOMAIN = EMAIL.split("@", 1)
MASKED_EMAIL = f"{EMAIL_LOCAL[:1]}***@{EMAIL_DOMAIN}"  # how a masking tool should show EMAIL
