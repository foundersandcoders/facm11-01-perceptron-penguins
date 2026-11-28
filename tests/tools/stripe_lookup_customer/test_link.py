# Tests _link: dashboard links point at the right Stripe account and mode, so evidence opens in the right place.


def test_live_object_with_account(mod):
    assert mod._link("acct_Z", {"livemode": True}, "customers/cus_1") == "https://dashboard.stripe.com/acct_Z/customers/cus_1"


def test_test_mode_object_gets_test_prefix(mod):
    assert mod._link("acct_Z", {"livemode": False}, "customers/cus_1") == "https://dashboard.stripe.com/acct_Z/test/customers/cus_1"


def test_missing_livemode_counts_as_test(mod):
    assert "/test/" in mod._link("acct_Z", {}, "customers/cus_1")


def test_no_account_id_leaves_it_out(mod):
    assert mod._link("", {"livemode": True}, "invoices/in_1") == "https://dashboard.stripe.com/invoices/in_1"
