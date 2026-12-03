# Every db_tool integration test runs inside a PII vault, like a workflow run: the DB tool refuses to run without one, and
# the report in tests/output/ only ever holds tokens.
import pytest

from app.services.pii_vault import PiiVault, current_vault


@pytest.fixture(autouse=True)
def vault():
    token = current_vault.set(PiiVault())
    yield
    current_vault.reset(token)
