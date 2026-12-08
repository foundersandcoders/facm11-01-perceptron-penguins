# Tool: who brought in the most new customers through Invite a Friend: Referral Redeemed counted per share code, then each
# top code matched to the inviter who sent it (Referral Invite Sent, by profile name/email). Read-only, prod only.
# The one Mixpanel tool allowed to return people: names and emails are tokenised by the PII vault, share codes never leave
# this file. If you change it, also check app/services/mixpanel.py. Unit tests: tests/zim/unit/mixpanel_top_inviters/.
import json
from datetime import timedelta

from langchain_core.tools import tool

from app.services import mixpanel as mp
from app.services import periods
from app.services import local_config
from app.services.confidence import Confidence

from .mixpanel_metric import app_name

INVITE_LOOKBACK_DAYS = 365  # an invite link can be shared long before a friend uses it
MAX_LIMIT = 10
EMPTY = ("", "undefined", "null", "None")


def _by(p: dict, event: str, start, stop, on: str, where: str | None = None) -> dict[str, int]:
    """Counts of one event split by one property or profile field."""
    filters = " and ".join(f"({w})" for w in (mp.prod_where(p), where) if w) or None
    body = mp.call("segmentation", p, {"event": event, "type": "general", "unit": "day", "from_date": start.isoformat(),
                                       "to_date": stop.isoformat(), "where": filters, "on": on, "limit": 100})
    values = body.get("data", {}).get("values") or {}
    return {str(k): sum(int(n or 0) for n in s.values()) for k, s in values.items() if str(k) not in EMPTY}


def _inviter(p: dict, code: str, stop) -> dict:
    """The profile name (or email) of whoever sent invites with this share code."""
    mp.check_event(code)  # codes go into a filter: no quotes or backslashes
    start = stop - timedelta(days=INVITE_LOOKBACK_DAYS - 1)
    where = f'properties["shareCode"] == "{code}"'
    names = _by(p, "Referral Invite Sent", start, stop, 'user["$name"]', where)
    emails = _by(p, "Referral Invite Sent", start, stop, 'user["$email"]', where)
    name = max(names, key=names.get) if names else None
    email = max(emails, key=emails.get) if emails else None
    return {"inviter_name": name, "inviter_email": email}


def top_inviters(period: str = "last_30_days", limit: int = 5) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    period = periods.label(period or "last_30_days")
    try:
        periods.period_dates(period)  # any range; fails early on one it can't read
    except periods.PeriodError as e:
        raise mp.MixpanelError(str(e)) from None
    referrals = local_config.section("mixpanel_referrals")  # local only: which apps redeem invites, which one sends them
    join_projects, invite_project = referrals.get("join_projects") or [], referrals.get("invite_project")
    if not join_projects or not invite_project:
        raise mp.MixpanelNotConfiguredError("the mixpanel_referrals section of data/zim-config.json is missing")
    conf = Confidence()
    per_code: dict[str, int] = {}
    sources, not_counted = [], []
    for name in join_projects:
        try:
            p = mp.project(name)
            start, stop = mp.period_dates(p, period)
            counts = _by(p, "Referral Redeemed", start, stop, 'properties["shareCode"]')
            for code, n in counts.items():
                per_code[code] = per_code.get(code, 0) + n
            sources.append({"app": app_name(name), "counted": "Referral Redeemed", "count": sum(counts.values()),
                            "from": start.isoformat(), "to": stop.isoformat(), "link": mp.segmentation_link(p)})
        except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
            conf.lower(0.2, f"{app_name(name)}: {e}")
            not_counted.append({"app": app_name(name), "why": str(e)})
    if not sources:
        conf.lower(1.0, "no app answered")
    ranked = sorted(per_code.items(), key=lambda kv: -kv[1])[:limit]
    inviters = []
    if ranked:
        p = mp.project(invite_project)
        _, stop = mp.period_dates(p, period)
        for rank, (code, joined) in enumerate(ranked, 1):
            try:
                who = _inviter(p, code, stop)
            except mp.MixpanelError as e:
                who = {"inviter_name": None, "inviter_email": None}
                conf.lower(0.1, f"inviter #{rank}: {e}")
            if not (who["inviter_name"] or who["inviter_email"]):
                conf.lower(0.1, f"inviter #{rank}: no Mixpanel profile sent that invite in the last {INVITE_LOOKBACK_DAYS} days")
            inviters.append({"rank": rank, **who, "friends_joined": joined})
    if period == "today":
        conf.lower(0.05, "today is still in progress")
    total = sum(per_code.values())
    result = {"period": period, "friends_joined_in_total": total, "top_inviters": inviters, "sources": sources,
              "not_counted": not_counted,
              "how": "friends who joined with each inviter's link (Referral Redeemed), matched to the inviter who sent "
                     "that link (Referral Invite Sent)",
              "confidence": conf.as_dict()}
    top = inviters[0]["friends_joined"] if inviters else 0
    conf.log(f"mixpanel_top_inviters {period}: {len(inviters)} inviters, top brought {top} of {total}")
    return result


@tool
def mixpanel_top_inviters(period: str = "last_30_days", limit: int = 5) -> str:
    """Who brought in the most new customers through Invite a Friend (read-only, production only): each inviter's name,
    email and how many friends joined with their link. period: any range, e.g. "today", "last_30_days", "this_month",
    "Q1 2026", "2026" or "2026-01-01..2026-03-31". Returns JSON with `top_inviters`, `sources` (a link each) and `confidence` (for you only; it's logged,
    never put it in the answer)."""
    try:
        return json.dumps(top_inviters(period, limit), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
