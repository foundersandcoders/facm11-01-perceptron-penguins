# Unit tests for the Mixpanel client's helpers: prod filter, dates, failure detection, promo-code grouping, safe properties, links.
from datetime import date, timedelta

from app.services import mixpanel as mp
from tests.zim.unit.mixpanel_fakes import DISTINCT_ID


def _p(**kw):
    return {"name": "x", "id": 1, "workspace": 9, "tz": "Europe/London", "env": "Environment", **kw}


def test_prod_where_drops_each_non_prod_value():
    where = mp.prod_where(_p())
    for value in mp.NON_PROD:
        assert f'properties["Environment"] != "{value}"' in where
    assert " and " in where and "==" not in where  # unset environment still counts as prod (B2B)


def test_no_prod_filter_without_an_environment_property():
    assert mp.prod_where(_p(env=None)) is None


def test_dates_cover_days_including_today():
    start, stop = mp.dates(_p(), 7)
    assert (stop - start).days == 6
    prev_start, prev_stop = mp.dates(_p(), 7, offset_days=7)
    assert prev_stop == start - timedelta(days=1) and (prev_stop - prev_start).days == 6
    assert isinstance(start, date)


def test_failure_events():
    for name in ("Purchase Failed", "User Registration Failed", "Purchase Canceled", "Purchase Failed / Cancelled",
                 "Referral Redeem Rejected", "Payment Error", "Request timed out"):
        assert mp.is_failure(name), name
    for name in ("Invite to Login Declined", "plan_cancellation_feedback_submitted", "Login", "Purchase Completed",
                 "Cancel Plan"):
        assert not mp.is_failure(name), name


def test_promo_code_events_collapse_and_never_show_the_code():
    groups = mp.group_event_names(["DISCOUNT_PURCHASE_ALICE", "DISCOUNT_PURCHASE_ZIM5", "Login"])
    assert groups == {"DISCOUNT_PURCHASE_<code>": ["DISCOUNT_PURCHASE_ALICE", "DISCOUNT_PURCHASE_ZIM5"],
                      "Login": ["Login"]}
    assert mp.group_label("discount_purchase_bob") == "discount_purchase_<code>"


def test_event_names_are_masked():
    assert "@" not in mp.group_label("Login a@b.com").replace("***@", "")
    assert mp.group_label("Login a@b.com") == "Login a***@b.com"


def test_safe_props_keep_only_the_allow_list():
    props = {"App Version": "4.3.1", "Platform": "iOS", "provider": "bondio", "$email": "a@b.com", "$city": "Leeds",
             "$name": "Someone", "discount_code": "ALICE", "$distinct_id": DISTINCT_ID, "$device_id": "dev",
             "$os": "", "plan_name": None}
    assert mp.safe_props(props) == {"App Version": "4.3.1", "Platform": "iOS", "provider": "bondio"}


def test_links(mixpanel_setup):
    mixpanel_setup({})
    p = mp.project("zim_app")
    assert mp.lexicon_link(p) == "https://mixpanel.test/project/111/view/11/app/lexicon"
    assert mp.profile_link(p, DISTINCT_ID) == f"https://mixpanel.test/project/111/view/11/app/profile#distinct_id={DISTINCT_ID}"
    assert mp.lexicon_link(mp.project("softbank_webapp")) == "https://mixpanel.test/project/333/app/lexicon"
