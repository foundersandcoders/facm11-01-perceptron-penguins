# Keep Jake's prompt and tool schemas. Every tool, including the wrong choices, runs against synthetic data.
import json
import re
from dataclasses import replace

from langchain_core.tools import StructuredTool

from app.services.evaluation import Evidence
from app.workflows.zim_insights import WORKFLOW
from tests.conftest import ai

LINK = "https://example.org/subscriptions"
SOURCE = "stripe_active_subscriptions"
QUESTION = "How many active plan subscriptions do we have right now? Start the headline with the count."


def subscriptions(account=None):
    if account not in (None, "demo"):
        return "Error: Unknown Stripe account"
    return json.dumps({
        "total_active_plan_subscriptions": 17,
        "accounts": [{"account": "demo", "active_plan_subscriptions": 17, "active_usage_billing": 4,
                      "cancelling_at_period_end": 2, "not_paying": {"past_due": 3}, "link": LINK}],
        "not_counted": [],
    })


def unavailable(**kwargs):
    return "Error: This source is unavailable in this scenario."


def synthetic_workflow():
    tools = [
        StructuredTool.from_function(
            func=subscriptions if t.name == SOURCE else unavailable,
            name=t.name, description=t.description, args_schema=t.args_schema, infer_schema=False,
        ) for t in WORKFLOW.tools
    ]
    return replace(WORKFLOW, tools=tools)


def active_plans(run: Evidence) -> dict[str, bool]:
    answer = (run.result.answer or "").strip()
    headline = answer.partition("\n")[0].strip("* ")
    return {
        "stripe_only": bool(run.tools) and all(t.name == SOURCE and not t.failed for t in run.tools),
        "active_plans": bool(re.match(r"^17\s+(?:active|live) (?:plan )?subscriptions\b", headline, re.I)),
        "source_link": f"({LINK})" in answer,
    }


async def test_active_plans(run_case):
    await run_case(synthetic_workflow(), active_plans, [
        ai(tool_calls=[{"name": SOURCE, "args": {}, "id": "s1"}]),
        ai(f"**17 active plan subscriptions, 2 cancelling.**\n\nSources: [Stripe]({LINK})"),
    ], prompt=QUESTION)
