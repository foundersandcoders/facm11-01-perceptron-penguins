# Tests the no-real-services guard in tests/conftest.py: keys are gone and the network is blocked, unless a test opts in.
import os
import socket

import pytest

from app.core.config import settings
from tests.guard import RealServiceBlocked


def test_keys_are_blanked():
    assert settings.anthropic_api_key == "" and settings.langsmith_api_key == ""
    assert not any(name.startswith("ANTHROPIC_") for name in os.environ)


def test_network_is_blocked():
    with pytest.raises(RealServiceBlocked, match="network"):
        socket.create_connection(("example.com", 443), timeout=1)


@pytest.mark.integration
def test_marked_tests_skip_the_guard():
    assert socket.create_connection.__name__ == "create_connection"  # the real function, not the stand-in
