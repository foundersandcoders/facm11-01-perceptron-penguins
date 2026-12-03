# Tests _subscription: picks status, plan, amount, period and cancellation fields, from new and old API shapes.
import copy

from .conftest import SUBSCRIPTION


def test_maps_fields_and_link(mod):
    out = mod._subscription("acct_Z", copy.deepcopy(SUBSCRIPTION), {"prod_1": "Global 10GB"})
    assert out == {
        "id": "sub_1",
        "status": "past_due",
        "product": "Global 10GB",
        "amount": 1299,
        "currency": "gbp",
        "interval": "month",
        "current_period_start": "2023-11-14T22:13:20+00:00",
        "current_period_end": "2023-12-14T22:13:20+00:00",
        "cancel_at_period_end": False,
        "cancel_at": None,
        "canceled_at": None,
        "ended_at": None,
        "cancellation_reason": None,
        "latest_invoice": "in_1",
        "link": "https://dashboard.stripe.com/acct_Z/subscriptions/sub_1",
    }


def test_product_name_unknown_gives_product_id(mod):
    assert mod._subscription("acct_Z", copy.deepcopy(SUBSCRIPTION))["product"] == "prod_1"


def test_expanded_product_object_gives_its_name(mod):
    sub = copy.deepcopy(SUBSCRIPTION)
    sub["items"]["data"][0]["price"]["product"] = {"id": "prod_1", "name": "Global 10GB"}
    assert mod._subscription("acct_Z", sub)["product"] == "Global 10GB"


def test_older_api_period_on_subscription(mod):
    sub = copy.deepcopy(SUBSCRIPTION)
    item = sub["items"]["data"][0]
    del item["current_period_start"], item["current_period_end"]
    sub["current_period_start"], sub["current_period_end"] = 1600000000, 1602592000
    out = mod._subscription("acct_Z", sub)
    assert out["current_period_start"] == "2020-09-13T12:26:40+00:00"
    assert out["current_period_end"] is not None


def test_no_items(mod):
    sub = copy.deepcopy(SUBSCRIPTION)
    sub["items"]["data"] = []
    out = mod._subscription("acct_Z", sub)
    assert out["product"] is None and out["amount"] is None and out["interval"] is None


def test_expanded_latest_invoice_gives_id(mod):
    sub = copy.deepcopy(SUBSCRIPTION)
    sub["latest_invoice"] = {"id": "in_9", "amount_due": 5}
    assert mod._subscription("acct_Z", sub)["latest_invoice"] == "in_9"


def test_cancelled(mod):
    sub = {**copy.deepcopy(SUBSCRIPTION), "status": "canceled", "canceled_at": 1700000000, "cancel_at_period_end": True}
    out = mod._subscription("acct_Z", sub)
    assert out["status"] == "canceled" and out["canceled_at"] == "2023-11-14T22:13:20+00:00" and out["cancel_at_period_end"]


def test_multi_item_subscription_reports_first_item(mod):
    s = copy.deepcopy(SUBSCRIPTION)
    second = copy.deepcopy(s["items"]["data"][0])
    second["price"].update(product="prod_2", unit_amount=500)
    s["items"]["data"].append(second)
    out = mod._subscription("acct_Z", s, {"prod_1": "Global 10GB", "prod_2": "Extra"})
    assert out["product"] == "Global 10GB" and out["amount"] == 1299  # only the first item is reported


def test_one_off_price_has_no_interval(mod):
    s = copy.deepcopy(SUBSCRIPTION)
    s["items"]["data"][0]["price"]["recurring"] = None
    out = mod._subscription("acct_Z", s)
    assert out["interval"] is None and out["amount"] == 1299


def test_scheduled_cancel(mod):
    sub = {**copy.deepcopy(SUBSCRIPTION), "status": "active", "cancel_at_period_end": True, "cancel_at": 1702592000,
           "cancellation_details": {"reason": "cancellation_requested", "comment": None, "feedback": None}}
    out = mod._subscription("acct_Z", sub)
    assert out["cancel_at"] == "2023-12-14T22:13:20+00:00" and out["cancellation_reason"] == "cancellation_requested"
    assert out["ended_at"] is None


def test_ended_by_failed_payment(mod):
    sub = {**copy.deepcopy(SUBSCRIPTION), "status": "canceled", "canceled_at": 1700000000, "ended_at": 1700000000,
           "cancellation_details": {"reason": "payment_failed"}}
    out = mod._subscription("acct_Z", sub)
    assert out["cancellation_reason"] == "payment_failed" and out["ended_at"] == "2023-11-14T22:13:20+00:00"


def test_no_cancellation_details_on_old_api(mod):
    sub = copy.deepcopy(SUBSCRIPTION)
    sub.pop("cancellation_details", None)
    sub["cancellation_details"] = None
    assert mod._subscription("acct_Z", sub)["cancellation_reason"] is None
