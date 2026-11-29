# Five real prod incidents found in Kibana APM (research on 2026-11-29), replayed through our tools as a support agent would.
# Live data: a failure means the situation changed (fixed, worse, or aged out of APM's ~11-day retention), so read the message.
import json
import re

import pytest

from app.core.config import settings
from app.core.langgraph.tools import cognito_lookup_user
from app.core.langgraph.tools.stripe_lookup_customer import find_stripe_evidence
from app.services import kibana_apm as apm
from app.core.langgraph.tools.apm_tool import apm_endpoints, apm_error_detail, apm_errors, apm_service_health
from tests.zim.integration.conftest import call, masked, show, skip_without_kibana

DAY, WEEK = 1440, 10080
# Scenario 1 and 5 replay an incident that has ended: zim-api's push-notification outage, 2026-11-19 to 2026-11-26 06:24Z.
OUTAGE_END = "2026-11-26T06:00:00Z"
OUTAGE_MINUTES = 3 * DAY
LONG_DIGITS = re.compile(r"\b\d{12,}\b")  # an unmasked ICCID/IMSI: a standalone long digit run (not inside a hex trace id)


def groups(out: dict, service: str) -> list[dict]:
    return next(s for s in out["services"] if s["service"] == service).get("error_groups", [])


def endpoint(out: dict, name: str) -> dict | None:
    return next((e for e in out["endpoints"] if e["name"] == name), None)


@pytest.fixture(scope="module")
def outage():
    """The push-notification outage: its error group and one sample, or skip once APM no longer holds that window."""
    skip_without_kibana()  # module fixtures run before the autouse skip
    out = call(apm_errors, service="zim-api", minutes=OUTAGE_MINUTES, end=OUTAGE_END)
    if not groups(out, "zim-api"):
        pytest.skip("the 19-26 Nov outage is past APM retention (~11 days); this scenario can't be replayed any more")
    group = next((g for g in groups(out, "zim-api") if g["type"] == "CredentialsProviderError"), None)
    assert group, "no CredentialsProviderError group in the outage window"
    detail = call(apm_error_detail, service="zim-api", group_id=group["group_id"], minutes=OUTAGE_MINUTES, end=OUTAGE_END)
    return group, detail


def test_1_push_notifications_outage(outage):
    """Ticket: "Many customers can't turn on notifications since the 19th." 500s on PUT /notifications/enable for 7 days,
    because the SNS client in dynamic.service.ts lost its AWS credentials; a process restart on 26 Nov cleared it."""
    group, detail = outage
    assert "dynamic.service.ts" in group["culprit"] and group["occurrences"] > 1000
    assert "notifications/enable" in detail["request"]["transaction"] and detail["request"]["status"] == 500
    assert any("dynamic.service.ts" in (f["file"] or "") for f in detail["stack"])

    worst = call(apm_endpoints, service="zim-api", minutes=OUTAGE_MINUTES, sort="failure_rate", end=OUTAGE_END)
    top = worst["endpoints"][0]
    assert "notifications/enable" in top["name"] and top["failure_rate_pct"] > 30, top

    now = call(apm_errors, service="zim-api", minutes=DAY)
    assert not any(g["type"] == "CredentialsProviderError" for g in groups(now, "zim-api")), \
        "CredentialsProviderError is back in the last 24h: the SNS credentials problem has returned"
    show("1. Push notifications outage", [
        f"{group['type']}: {group['message']} x{group['occurrences']} (3 days to {OUTAGE_END})",
        f"at {detail['stack'][0]['file']}:{detail['stack'][0]['line']} on {detail['request']['transaction']} -> 500",
        f"worst endpoint: {top['name']} failing {top['failure_rate_pct']}%",
        f"error group: {group['link']}", "recovered: none in the last 24h"])


def test_2_slow_plans_and_checkout():
    """Ticket: "The plans screen takes forever, and after paying the app sits on 'Activating your eSIM'." No errors, just
    latency: GET /plans (findForRegionID's big join, per-account cache) and GET /orders/validate (a 10 s polling loop)."""
    busiest = call(apm_endpoints, service="zim-api", minutes=WEEK, sort="throughput")
    slowest = call(apm_endpoints, service="zim-api", minutes=WEEK, sort="latency")
    plans = endpoint(busiest, "GET /plans")  # a top-traffic endpoint
    validate = endpoint(slowest, "GET /orders/validate/:orderID")  # low traffic, but among the slowest
    assert plans and plans["p95_latency_ms"] > 2000 and plans["throughput_per_min"] > 0.3, plans
    assert validate and 4000 < validate["p95_latency_ms"] < 15000, validate  # the loop caps it at ~10 s
    assert plans["failure_rate_pct"] < 5 and validate["failure_rate_pct"] < 5  # slow, not failing

    show("2. Slow plans screen and checkout", [
        f"GET /plans p95 {plans['p95_latency_ms']} ms at {plans['throughput_per_min']}/min ({plans['link']})",
        f"GET /orders/validate p95 {validate['p95_latency_ms']} ms ({validate['link']})",
        "both under 5% failures: slow but never 'failing', so error alerts never fire"])


def test_3_usage_not_updating():
    """Ticket: "My data usage hasn't changed for days." zim-timeseries asks zim-api for each subscription update; ~95% of
    those lookups 404 (ICCIDs sent as providerSubscriptionID), and zim-timeseries mislogs the 404 as 'User is null'."""
    ts = call(apm_errors, service="zim-timeseries", minutes=DAY)
    user_null = [g for g in groups(ts, "zim-timeseries") if (g["message"] or "").startswith("User is null for Subscription ID")]
    assert user_null and sum(g["occurrences"] for g in user_null) >= 500, user_null
    assert all("fetchSubInfo" in (g["culprit"] or "") for g in user_null)

    api = call(apm_errors, service="zim-api", minutes=DAY)
    not_found = [g for g in groups(api, "zim-api") if "m2m.service.ts" in (g["culprit"] or "")
                 and "Subscription not found" in (g["message"] or "")]
    assert not_found and sum(g["occurrences"] for g in not_found) >= 500, not_found

    detail = call(apm_error_detail, service="zim-timeseries", group_id=user_null[0]["group_id"], minutes=DAY)
    assert detail["request"]["transaction"] == "SQS /subscription/update"
    assert any("fetchSubInfo" in (f["function"] or "") for f in detail["stack"])

    handlers = call(apm_endpoints, service="zim-timeseries", minutes=DAY, sort="throughput", transaction_type="custom")
    update = endpoint(handlers, "SQS /subscription/update")
    assert update and update["throughput_per_min"] > 5, update

    for out in (ts, api, detail):  # these messages carry ICCIDs: the tools must mask them
        assert not LONG_DIGITS.search(str(out)), "an unmasked long numeric id (ICCID?) reached the tool output"
    show("3. Data usage not updating", [
        f"zim-timeseries 'User is null…' x{sum(g['occurrences'] for g in user_null)}/24h in {len(user_null)} group(s), "
        f"e.g. {user_null[0]['message']}",
        f"zim-api m2m 'Subscription not found' x{sum(g['occurrences'] for g in not_found)}/24h",
        f"handler SQS /subscription/update at {update['throughput_per_min']}/min",
        f"top frame {detail['stack'][0]['file']}:{detail['stack'][0]['line']}", f"error group: {user_null[0]['link']}"])


def test_4_bondio_old_sims_and_cdr_cron():
    """Ticket: "Usage frozen on my older Bondio eSIM" and "Bondio usage records missing since the 19th." Bondio answers
    410 GONE for Tau SIMs older than June 2025 (we keep polling them), and the daily CDR cron calls Bondio without a date."""
    out = call(apm_errors, service="zim-provider-connector", minutes=WEEK)
    found = groups(out, "zim-provider-connector")
    gone = [g for g in found if "410" in (g["message"] or "") and "Tau" in (g["message"] or "")]
    assert gone and sum(g["occurrences"] for g in gone) >= 150, gone
    cdr = [g for g in found if "date should not be empty" in (g["message"] or "")]
    assert cdr and 3 <= sum(g["occurrences"] for g in cdr) <= 14, cdr  # once a day

    detail = call(apm_error_detail, service="zim-provider-connector", group_id=gone[0]["group_id"], minutes=WEEK)
    assert any("bondio.service.ts" in (f["file"] or "") for f in detail["stack"])

    jobs = call(apm_endpoints, service="zim-provider-connector", minutes=WEEK, sort="failure_rate", transaction_type="cli")
    cron = endpoint(jobs, "bondio.fetchAndDispatchCDR")
    assert cron and cron["failure_rate_pct"] >= 90, cron
    assert not LONG_DIGITS.search(str(out) + str(detail))
    show("4. Bondio: old SIMs and daily CDR import", [
        f"410 Tau SIMs x{sum(g['occurrences'] for g in gone)}/7d, e.g. {gone[0]['message'][:90]}",
        f"CDR cron: {cdr[0]['message'][:80]} x{sum(g['occurrences'] for g in cdr)}/7d, "
        f"bondio.fetchAndDispatchCDR failing {cron['failure_rate_pct']}%",
        f"top frame {detail['stack'][0]['file']}:{detail['stack'][0]['line']}", f"error group: {gone[0]['link']}"])


def test_5_one_customer_cant_enable_notifications(outage):
    """Ticket from one customer: "Notifications won't turn on." Start from their Cognito sub (taken from a real outage
    sample, never hardcoded) and check their own requests, as support would after cognito_lookup_user."""
    _, detail = outage
    sub = detail["user_sub"]
    assert sub, "the outage sample has no user (zim-api should record the Cognito sub on the transaction)"

    mine = call(apm_errors, minutes=OUTAGE_MINUTES, user_sub=sub, end=OUTAGE_END)
    failed = [r for r in mine["failed_requests"] if "notifications/enable" in r["route"] and r["status"] == "5xx"]
    assert failed and failed[0]["count"] >= 1, mine

    theirs = call(apm_endpoints, service="zim-api", minutes=OUTAGE_MINUTES, sort="failure_rate", user_sub=sub,
                  end=OUTAGE_END)
    enable = next(e for e in theirs["endpoints"] if "notifications/enable" in e["name"])
    assert enable["failure_rate_pct"] > 0

    health = call(apm_service_health, minutes=OUTAGE_MINUTES, compare=None, end=OUTAGE_END)
    api = next(s for s in health["services"] if s["service"] == "zim-api")
    assert isinstance(api["now"], dict) and api["now"]["failure_rate_pct"] > 0
    show("5. One customer can't enable notifications", [
        f"user {sub[:8]}…: {failed[0]['count']} x 5xx on {failed[0]['route']} ({failed[0]['link']})",
        f"their failure rate on that route: {enable['failure_rate_pct']}%",
        f"zim-api overall failure rate in the window: {api['now']['failure_rate_pct']}%",
        "support fix: our outage (19-26 Nov), now fixed; reopen the app and toggle notifications"])


def _blocked_user_sub() -> str | None:
    """A user who got a 401 on login despite a valid token (APM recorded their sub), found in the last 7 days."""
    start, stop = apm.window(WEEK)
    kuery = "http.response.status_code : 401 and user.name : *"
    body = apm.get("transaction_samples", {**apm.time_params(start, stop, kuery), "transactionName": "POST /users/session",
                                           "transactionType": "request"}, service="zim-api")
    for sample in (body.get("traceSamples") or [])[:20]:
        doc = apm.get("transaction", {"start": apm.iso(start), "end": apm.iso(stop)},  # rejects environment/kuery
                      transaction_id=sample["transactionId"])
        doc = doc.get("transaction", doc)
        sub = (doc.get("user") or {}).get("name")
        if sub and apm.SUB_RE.match(sub):
            return sub
    return None


def test_6_user_refused_at_login():
    """Ticket: "I can't log back in." Someone got 401 on POST /users/session WITH a valid token (APM recorded their sub),
    so zim-api's guard refused the account itself. Follow it like support would: APM -> Cognito (sub -> email) -> Stripe,
    and REPORT whether a declined charge explains it (zim-api blocks users after some declines, e.g. do_not_honor)
    instead of assuming it. APM counts 401 as success, so only apm_errors(user_sub)'s 401 rows show it."""
    sub = _blocked_user_sub()
    if not sub:
        pytest.skip("nobody refused at login with a valid token in the last 7 days")
    mine = call(apm_errors, minutes=WEEK, user_sub=sub)
    logins = [r for r in mine["failed_requests"] if r["route"] == "POST /users/session" and r["status"] == "401"]
    assert logins and logins[0]["count"] >= 1, mine
    session = endpoint(call(apm_endpoints, service="zim-api", minutes=WEEK, sort="throughput", user_sub=sub),
                       "POST /users/session")
    assert session and session["failure_rate_pct"] == 0, session  # the gap: 401s don't count as failures
    lines = [f"user {sub[:8]}…: {logins[0]['count']} x 401 on POST /users/session, "
             f"{mine['activity']['requests']} requests in 7 days ({logins[0]['link']})",
             f"failure_rate on that route: {session['failure_rate_pct']}% (APM ignores 4xx, so alerts never see it)"]

    if not settings.cognito_pools:  # the rest needs Cognito + Stripe (./integration_test.sh loads both)
        show("6. User refused at login", lines + ["Cognito/Stripe not configured: cause not checked"])
        return
    users = json.loads(out) if (out := cognito_lookup_user.invoke({"query": sub})).startswith("[") else []
    assert not out.startswith("Error:"), out
    if not users:
        lines.append("Cognito: no user for this sub any more (deleted), so Stripe can't be checked by email")
    else:
        user = users[0]
        email = user["attributes"].get("email", "")
        lines.append(f"Cognito: {masked(email) if '@' in email else 'no email'}, status {user['status']}, "
                     f"enabled {user['enabled']}")
        declines = []
        if "@" in email and settings.stripe_accounts:
            for r in find_stripe_evidence(email):
                for c in r.get("customers", []):
                    declines += [f"{r['account']}: {ch['failure_code']} on {ch['created'][:10]} ({ch['link']})"
                                 for ch in c["charges"] if ch.get("status") == "failed"]
        lines.append("Stripe declines: " + ("; ".join(declines) if declines else
                                            "none found, so not explained by a card decline: escalate to developers"))
    show("6. User refused at login", lines + [
        "support fix: if a decline caused the block and it wasn't real fraud, escalate to restore the account"])


def test_7_provider_connector_hides_its_failures():
    """Ticket (engineering): "Connector dashboards say 0% failures but Bondio errors pile up." scheduler.service.ts and
    app.service.ts call setOutcome('success') after the Bondio poll already set 'failure', so handleConsumptionUpdate
    reports ~0% failures while hundreds of errors are captured inside it."""
    errors = call(apm_errors, service="zim-provider-connector", minutes=WEEK)
    gone = [g for g in groups(errors, "zim-provider-connector") if "410" in (g["message"] or "")]
    assert gone, "no Bondio 410 groups: the old-SIM errors stopped"
    detail = call(apm_error_detail, service="zim-provider-connector", group_id=gone[0]["group_id"], minutes=WEEK)
    handler = detail["request"]["transaction"]
    assert handler, detail

    jobs = call(apm_endpoints, service="zim-provider-connector", minutes=WEEK, sort="throughput", transaction_type="cli")
    row = endpoint(jobs, handler) or endpoint(call(apm_endpoints, service="zim-provider-connector", minutes=WEEK,
                                                    sort="failure_rate", transaction_type="cli"), handler)
    assert row, f"{handler} not among the connector's cli transactions"
    errors_in_handler = sum(g["occurrences"] for g in gone)
    assert (row["failure_rate_pct"] or 0) < 1 and errors_in_handler >= 100, \
        f"{handler}: {row['failure_rate_pct']}% failures with {errors_in_handler} errors: the outcome bug may be fixed"
    show("7. Provider-connector hides its failures", [
        f"{handler}: failure_rate {row['failure_rate_pct']}% at {row['throughput_per_min']}/min",
        f"yet {errors_in_handler} Bondio 410 errors captured in it this week",
        "cause: setOutcome('success') overwrites 'failure' (scheduler.service.ts, app.service.ts)"])
