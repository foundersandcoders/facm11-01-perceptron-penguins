# Live check against the real Claude API: runs the default workflow end to end. Opt-in (`uv run pytest -m live`) because it costs tokens.
import pytest

from app.core.config import settings
from app.workflows import WORKFLOWS

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not settings.anthropic_api_key, reason="needs ANTHROPIC_API_KEY in .env"),
]


async def test_default_finds_the_divide_bug():
    result = await WORKFLOWS["default"].execute()

    assert result.status == "succeeded", result.error
    report = result.output
    assert (report["passed"], report["failed"]) == (3, 1)
    [failure] = report["failures"]
    assert failure["test"] == "test_divide"
    assert failure["file"].endswith("calculator.py")
    assert failure["line"] in (None, 11)  # 11 is the real line; a guess (the first live run said 8) fails
    assert result.usage.steps >= 3 and result.usage.input_tokens > 0
