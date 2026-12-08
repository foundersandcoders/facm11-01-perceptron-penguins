# Tests _account_evidence: one account's lookup, its read-only calls, retries, and every per-account error message.
import json

import stripe

from .conftest import ADDRESS, CARD_LAST4, CHARGE, CUSTOMER, EMAIL, INVOICE, NAME, PHONE, SUBSCRIPTION, URL_TOKEN, full_account


def test_full_evidence_for_one_customer(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {**full_account()})})
    out = mod._account_evidence("zim", "acct_Z", EMAIL)
    assert out["account"] == "zim" and out["account_id"] == "acct_Z"
    [c] = out["customers"]
    assert c["customer"] == {"id": "cus_1", "email": EMAIL, "name": NAME, "phone": PHONE,
                             "created": "2023-11-14T22:13:20+00:00",
                             "delinquent": False, "currency": "gbp",
                             "link": "https://dashboard.stripe.com/acct_Z/customers/cus_1"}
    assert [(s["id"], s["product"]) for s in c["subscriptions"]] == [("sub_1", "Global 10GB")]
    assert [ch["id"] for ch in c["charges"]] == ["ch_1"]
    assert [i["id"] for i in c["invoices"]] == ["in_1"]
    assert "error" not in out and "warnings" not in out


def test_uses_this_accounts_key_with_retries(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", full_account())})
    mod._account_evidence("zim", "acct_Z", "a@b.com")
    assert list(clients) == ["rk_test_z"]
    assert clients["rk_test_z"].max_network_retries == 2  # 429s are retried with backoff


def test_only_list_calls_with_expected_params(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", full_account())})
    mod._account_evidence("zim", "acct_Z", "a@b.com")
    calls = clients["rk_test_z"].calls
    assert calls == [
        ("customers", {"email": "a@b.com", "limit": 10}),
        ("customers.search", {"query": "email:'a@b.com'", "limit": 10}),
        ("subscriptions", {"customer": "cus_1", "status": "all", "limit": 5}),  # no expand: Stripe allows only 4 levels
        ("products", {"ids": ["prod_1"], "limit": 1}),
        ("charges", {"customer": "cus_1", "limit": 10}),
        ("invoices", {"customer": "cus_1", "limit": 10}),
    ]  # FakeResource only has list()/search(): any create/update/delete would have failed


def test_every_link_uses_this_account(mod, stripe_setup):
    data = full_account()
    data["charges"] = [{**data["charges"][0], "disputed": True, "amount_refunded": 500}]
    stripe_setup({"zim": ("acct_Z", "rk_test_z", data)})
    out = json.dumps(mod._account_evidence("zim", "acct_Z", "a@b.com"))
    links = [part.split('"')[0] for part in out.split('"link": "')[1:]]
    assert links and all(link.startswith("https://dashboard.stripe.com/acct_Z/") for link in links)


def test_no_card_address_or_public_invoice_link(mod, stripe_setup):
    # who the customer is comes back (the PII vault tokenises it); cards, addresses and public URLs never do
    data = full_account()
    data["charges"] = [{**data["charges"][0], "disputed": True, "amount_refunded": 500}]
    stripe_setup({"zim": ("acct_Z", "rk_test_z", data)})
    out = json.dumps(mod._account_evidence("zim", "acct_Z", EMAIL))
    for secret in (ADDRESS, CARD_LAST4, URL_TOKEN, "exp_year"):
        assert secret not in out


def test_no_customer_gives_empty_list(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": []})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com") == {"account": "zim", "account_id": "acct_Z", "customers": []}


def test_missing_key_says_which_field_to_add(mod, stripe_setup):
    stripe_setup({"app-web": ("acct_W", None, {})})
    out = mod._account_evidence("app-web", "acct_W", "a@b.com")
    assert out["error"] == "not configured: add STRIPE_API_KEY_APP_WEB to your settings (.env or 1Password)"


def test_revoked_key(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.AuthenticationError("Invalid API Key")})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com")["error"] == "invalid or revoked key for zim"


def test_customers_permission_missing(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.PermissionError("no")})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com")["error"] == "missing Stripe permission for customers"


def test_rate_limited_after_retries(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.RateLimitError("Too many requests")})})
    assert "rate limited" in mod._account_evidence("zim", "acct_Z", "a@b.com")["error"]


def test_resource_missing_means_maybe_another_account(mod, stripe_setup):
    err = stripe.InvalidRequestError("No such customer: cus_1", "id", code="resource_missing")
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": err})})
    assert "different Stripe account" in mod._account_evidence("zim", "acct_Z", "a@b.com")["error"]


def test_other_invalid_request(mod, stripe_setup):
    err = stripe.InvalidRequestError("Invalid email", "email", code="parameter_invalid_string")
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": err})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com")["error"].startswith("InvalidRequestError: ")


def test_sub_resource_permission_missing_keeps_customer(mod, stripe_setup):
    data = {**full_account(), "invoices": stripe.PermissionError("no"), "subscriptions": stripe.PermissionError("no")}
    stripe_setup({"zim": ("acct_Z", "rk_test_z", data)})
    out = mod._account_evidence("zim", "acct_Z", "a@b.com")
    assert out["customers"][0]["invoices"] == [] and out["customers"][0]["charges"]
    assert out["warnings"] == ["missing Stripe permission for invoices", "missing Stripe permission for subscriptions"]


def test_stripe_api_error_is_reported_per_account(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.APIError("500 boom")})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com")["error"].startswith("APIError")


def test_error_mid_way_keeps_earlier_customers(mod, stripe_setup):
    def charges(params):
        if params["customer"] == "cus_1":
            return [CHARGE]
        raise stripe.RateLimitError("slow down")
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {**full_account(), "customers": [CUSTOMER, {**CUSTOMER, "id": "cus_2"}],
                                                  "charges": charges})})
    out = mod._account_evidence("zim", "acct_Z", "a@b.com")
    assert "rate limited" in out["error"] and [c["customer"]["id"] for c in out["customers"]] == ["cus_1"]


def test_invalid_request_without_message_or_code(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.InvalidRequestError(None, "email")})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com")["error"] != "InvalidRequestError: None"


def test_customer_without_email(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": [{"id": "cus_3", "livemode": True}]})})
    assert mod._account_evidence("zim", "acct_Z", "a@b.com")["customers"][0]["customer"] == {
        "id": "cus_3", "email": None, "name": None, "phone": None, "created": None, "delinquent": None, "currency": None,
        "link": "https://dashboard.stripe.com/acct_Z/customers/cus_3"}


def test_two_customers_each_looked_up_and_warnings_deduped(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", {**full_account(), "customers": [CUSTOMER, {**CUSTOMER, "id": "cus_2"}],
                                                            "invoices": stripe.PermissionError("no")})})
    out = mod._account_evidence("zim", "acct_Z", "a@b.com")
    assert [c["customer"]["id"] for c in out["customers"]] == ["cus_1", "cus_2"]
    assert out["warnings"] == ["missing Stripe permission for invoices"]
    assert [p["customer"] for n, p in clients["rk_test_z"].calls if n == "charges"] == ["cus_1", "cus_2"]


def test_test_mode_objects_get_test_links(mod, stripe_setup):
    data = {**full_account(), "customers": [{**CUSTOMER, "livemode": False}], "subscriptions": [{**SUBSCRIPTION, "livemode": False}],
            "charges": [{**CHARGE, "livemode": False}], "invoices": [{**INVOICE, "livemode": False}]}
    stripe_setup({"zim": ("acct_Z", "rk_test_z", data)})
    c = mod._account_evidence("zim", "acct_Z", "a@b.com")["customers"][0]
    links = [c["customer"]["link"]] + [x["link"] for k in ("subscriptions", "charges", "invoices") for x in c[k]]
    assert links and all(link.startswith("https://dashboard.stripe.com/acct_Z/test/") for link in links)
