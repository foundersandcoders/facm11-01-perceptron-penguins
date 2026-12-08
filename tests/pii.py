# Fake personal test data, shared by every tool's tests; loaded from 1Password by ./test.sh so no names or emails live in the repo.
import os

import pytest

# Fields of the 1Password item "Incident-Trawlers-TestData" (Employee vault). Change values there; the tests adapt.
PII_FIELDS = ["TEST_PII_EMAIL", "TEST_PII_NAME", "TEST_PII_PHONE", "TEST_PII_ADDRESS", "TEST_PII_CARD_LAST4",
              "TEST_PII_URL_TOKEN"]

_missing = [f for f in PII_FIELDS if not os.environ.get(f)]
if _missing:
    pytest.exit(f"Test data missing: {', '.join(_missing)}. Run ./test.sh, which loads it from 1Password "
                "(Employee/Incident-Trawlers-TestData).", returncode=4)

EMAIL, NAME, PHONE, ADDRESS, CARD_LAST4, URL_TOKEN = (os.environ[f] for f in PII_FIELDS)
if "@" not in EMAIL:
    pytest.exit("TEST_PII_EMAIL in 1Password must be an email address.", returncode=4)

EMAIL_LOCAL, EMAIL_DOMAIN = EMAIL.split("@", 1)
MASKED_EMAIL = f"{EMAIL_LOCAL[:1]}***@{EMAIL_DOMAIN}"  # how a masking tool should show EMAIL
