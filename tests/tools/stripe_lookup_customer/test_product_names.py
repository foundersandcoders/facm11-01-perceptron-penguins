# Tests _product_ids / _product_names: plan names come from one products.list call, since Stripe can't expand 5 levels deep.
import copy

import stripe

from .conftest import SUBSCRIPTION, FakeClient


def _sub(product):
    s = copy.deepcopy(SUBSCRIPTION)
    s["items"]["data"][0]["price"]["product"] = product
    return s


def test_unique_ids_in_order(mod):
    subs = [_sub("prod_1"), _sub("prod_2"), _sub("prod_1")]
    assert mod._product_ids(subs) == ["prod_1", "prod_2"]


def test_skips_expanded_and_empty(mod):
    empty = copy.deepcopy(SUBSCRIPTION)
    empty["items"]["data"] = []
    assert mod._product_ids([_sub({"id": "prod_1", "name": "X"}), empty]) == []


def test_one_call_for_all_names(mod):
    client = FakeClient("rk_test", {"products": [{"id": "prod_1", "name": "Global 10GB"}, {"id": "prod_2", "name": "EU 5GB"}]})
    names = mod._product_names(client, [], [_sub("prod_1"), _sub("prod_2")])
    assert names == {"prod_1": "Global 10GB", "prod_2": "EU 5GB"}
    assert client.calls == [("products", {"ids": ["prod_1", "prod_2"], "limit": 2})]


def test_no_subscriptions_no_call(mod):
    client = FakeClient("rk_test", {})
    assert mod._product_names(client, [], []) == {}
    assert client.calls == []


def test_products_permission_missing_is_a_warning(mod):
    warnings: list[str] = []
    client = FakeClient("rk_test", {"products": stripe.PermissionError("no")})
    assert mod._product_names(client, warnings, [_sub("prod_1")]) == {}
    assert warnings == ["missing Stripe permission for products"]
