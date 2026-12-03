# Unit tests for mixpanel_top_inviters: ranks share codes by friends who joined, matches each to the inviter's profile,
# never returns the codes, and logs its confidence. Names here are made up.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_top_inviters
from app.core.langgraph.tools.mixpanel_tool.mixpanel_top_inviters import top_inviters
from app.services.pii_vault import PII_FIELDS
from tests.zim.unit.mixpanel_fakes import body, series

PROJECTS = {"zim_app": {"id": 111, "workspace": 11, "tz": "Europe/London", "env": "Environment"},
            "sbb_app": {"id": 444, "workspace": None, "tz": "Europe/London", "env": None}}
PEOPLE = {"CODEA": ("Inviter A", "a@b.com"), "CODEB": ("Inviter B", "c@d.com")}


def _segmentation(params):
    if params["event"] == "Referral Redeemed":
        if params["project_id"] == 111:
            return body({"CODEA": series(d01=3), "CODEB": series(d01=1), "undefined": series(d01=9)})
        return body({"CODEB": series(d01=4)})  # SBB friends joined with CODEB's link
    code = params["where"].split('properties["shareCode"] == "')[1].split('"')[0]
    name, email = PEOPLE[code]
    return body({name if "$name" in params["on"] else email: series(d01=1)})


def test_ranks_inviters_across_apps(mixpanel_setup, logged):
    mixpanel_setup({"/api/query/segmentation": _segmentation}, projects=PROJECTS)
    r = top_inviters("last_30_days")
    assert [(x["rank"], x["inviter_name"], x["inviter_email"], x["friends_joined"]) for x in r["top_inviters"]] == [
        (1, "Inviter B", "c@d.com", 5), (2, "Inviter A", "a@b.com", 3)]
    assert r["friends_joined_in_total"] == 8  # "undefined" (no code) isn't anyone's invite
    assert {s["app"] for s in r["sources"]} == {"ZIM App", "SBB App"} and all(s["link"] for s in r["sources"])
    assert r["not_counted"] == [{"app": "AkwaabaSim", "why": "unknown project 'akwaabasim'; use one of: zim_app, sbb_app"}]


def test_share_codes_never_leave_the_tool(mixpanel_setup, logged):
    mixpanel_setup({"/api/query/segmentation": _segmentation}, projects=PROJECTS)
    out = mixpanel_top_inviters.invoke({"period": "this_month"})
    assert "CODEA" not in out and "CODEB" not in out and "shareCode" not in json.loads(out)["how"].split("(")[0]


def test_inviter_fields_are_tokenised_by_the_vault():
    assert PII_FIELDS["inviter_name"] == "NAME" and PII_FIELDS["inviter_email"] == "EMAIL"


def test_unknown_inviter_lowers_confidence(mixpanel_setup, logged):
    def no_profile(params):
        if params["event"] == "Referral Redeemed":
            return body({"CODEA": series(d01=2)})
        return body({})
    mixpanel_setup({"/api/query/segmentation": no_profile}, projects={"zim_app": PROJECTS["zim_app"]})
    r = top_inviters("yesterday", limit=1)
    assert r["top_inviters"] == [{"rank": 1, "inviter_name": None, "inviter_email": None, "friends_joined": 2}]
    assert any("no Mixpanel profile" in why for why in r["confidence"]["reasons"])
    assert logged and "mixpanel_top_inviters yesterday" in logged[0][0]


def test_bad_code_is_not_put_in_a_filter(mixpanel_setup, logged):
    calls = mixpanel_setup({"/api/query/segmentation": lambda params: body({'BAD"CODE': series(d01=1)})},
                           projects={"zim_app": PROJECTS["zim_app"]})
    r = top_inviters("today", limit=1)
    assert r["top_inviters"][0]["inviter_name"] is None
    assert all("BAD" not in (c[2].get("where") or "") for c in calls)


def test_errors_are_text(mixpanel_setup, logged):
    mixpanel_setup({}, projects={"zim_app": PROJECTS["zim_app"]})
    assert mixpanel_top_inviters.invoke({"period": "decade"}).startswith("Error: couldn't understand the period")
