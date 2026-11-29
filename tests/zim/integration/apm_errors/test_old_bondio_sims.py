# Integration: apm_errors against real prod Kibana APM (read-only), for "Usage frozen on my old Bondio eSIM".
import re

import pytest

from app.core.langgraph.tools.apm_tool import apm_errors
from app.services import kibana_apm as apm
from tests.zim.integration.conftest import call, show

LONG_DIGITS = re.compile(r"\b\d{12,}\b")  # an unmasked ICCID would be a standalone long digit run


def test_old_bondio_sims():
    """Ticket: "My older Bondio eSIM's usage hasn't changed for days." Bondio answers 410 GONE for Tau SIMs issued before
    June 2025, and zim-provider-connector keeps polling them."""
    out = call(apm_errors, minutes=10080)
    by_service = {s["service"]: s for s in out["services"]}
    assert set(by_service) == {"zim-api", "zim-provider-connector", "zim-timeseries"}
    assert not [s for s in out["services"] if "error" in s], out  # every service answered
    groups = by_service["zim-provider-connector"]["error_groups"]
    gone = [g for g in groups if "410" in (g["message"] or "") and "Tau" in (g["message"] or "")]
    assert gone and sum(g["occurrences"] for g in gone) >= 150, "no Bondio 410 errors: old SIMs fixed or replaced?"
    assert all(g["link"] and f"/errors/{g['group_id']}?" in g["link"] for g in gone)
    assert not LONG_DIGITS.search(str(out)), "an unmasked ICCID reached the tool output"
    show("apm_errors: old Bondio SIMs", [
        f"{len(gone)} group(s), {sum(g['occurrences'] for g in gone)} errors in 7 days, last {gone[0]['last_seen']}",
        f"{gone[0]['type']}: {gone[0]['message'][:110]}", f"culprit {gone[0]['culprit']}", gone[0]["link"],
        "support fix: usage won't update on these SIMs; offer a replacement eSIM"])


def test_one_users_failed_requests():
    """The same tool for one user: their failed zim-api requests per route, by Cognito sub. The user is discovered (a real
    one with a failed login in the last 7 days), never hardcoded."""
    start, stop = apm.window(10080)
    body = apm.get("transaction_samples", {**apm.time_params(start, stop, "http.response.status_code : 401 and user.name : *"),
                                           "transactionName": "POST /users/session", "transactionType": "request"},
                   service="zim-api")
    sub = None
    for sample in (body.get("traceSamples") or [])[:10]:
        doc = apm.get("transaction", {"start": apm.iso(start), "end": apm.iso(stop)}, transaction_id=sample["transactionId"])
        sub = ((doc.get("transaction", doc).get("user") or {}).get("name"))
        if sub and apm.SUB_RE.match(sub):
            break
    if not sub:
        pytest.skip("no user with a failed login in the last 7 days")
    mine = call(apm_errors, minutes=10080, user_sub=sub)
    labels = set(mine["status_meanings"])
    assert labels == {"5xx", "401", "403", "other 4xx", "404"}
    assert mine["failed_requests"] and all(r["status"] in labels and r["count"] >= 1 for r in mine["failed_requests"])
    assert any(r["route"] == "POST /users/session" and r["status"] == "401" for r in mine["failed_requests"])
    assert mine["activity"]["requests"] >= sum(r["count"] for r in mine["failed_requests"]) * 0.5  # failures are part of activity
    show("apm_errors: one user's failed requests", [
        f"user {sub[:8]}…: {mine['activity']['requests']} requests on {mine['activity']['routes']} routes in 7 days",
        *(f"{r['count']}x {r['status']} {r['route']}: {mine['status_meanings'][r['status']]}" for r in mine["failed_requests"][:6])])
