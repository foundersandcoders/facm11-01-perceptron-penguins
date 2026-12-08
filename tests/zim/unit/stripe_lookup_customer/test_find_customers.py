# Tests _find_customers: case-insensitive email match (list is case-sensitive, so search fills the gap), merged without duplicates.
import stripe

from .conftest import EMAIL, FakeClient


def test_search_finds_customer_stored_with_different_case(mod):
    # Stripe stored the email with a capital first letter; support typed lowercase. list misses it, search finds it.
    stored = EMAIL[:1].upper() + EMAIL[1:]
    client = FakeClient("rk_test", {"customers": [], "customers.search": [{"id": "cus_1", "email": stored}]})
    assert [c["id"] for c in mod._find_customers(client, EMAIL.lower())] == ["cus_1"]


def test_merges_list_and_search_without_duplicates(mod):
    client = FakeClient("rk_test", {
        "customers": [{"id": "cus_1"}, {"id": "cus_2"}],
        "customers.search": [{"id": "cus_2"}, {"id": "cus_3"}],
    })
    assert [c["id"] for c in mod._find_customers(client, "a@b.com")] == ["cus_1", "cus_2", "cus_3"]


def test_results_are_plain_dicts(mod):
    client = FakeClient("rk_test", {"customers.search": [{"id": "cus_1"}]})
    assert type(mod._find_customers(client, "a@b.com")[0]) is dict


def test_search_unavailable_falls_back_to_list(mod):
    err = stripe.InvalidRequestError("Search is not available", "query")
    client = FakeClient("rk_test", {"customers": [{"id": "cus_1"}], "customers.search": err})
    assert [c["id"] for c in mod._find_customers(client, "a@b.com")] == ["cus_1"]


def test_search_permission_error_is_not_swallowed(mod):
    client = FakeClient("rk_test", {"customers.search": stripe.PermissionError("no")})
    try:
        mod._find_customers(client, "a@b.com")
        raise AssertionError("expected PermissionError")
    except stripe.PermissionError:
        pass


def test_quotes_in_email_are_escaped(mod):
    client = FakeClient("rk_test", {})
    mod._find_customers(client, "o'neil@b.com")
    assert client.calls[1] == ("customers.search", {"query": "email:'o\\'neil@b.com'", "limit": 10})


def test_caps_at_max_customers(mod):
    many = [{"id": f"cus_{i}"} for i in range(15)]
    client = FakeClient("rk_test", {"customers.search": many})
    assert len(mod._find_customers(client, EMAIL)) == mod.MAX_CUSTOMERS == 10


def test_backslash_in_email_is_escaped(mod):
    client = FakeClient("rk_test", {})
    mod._find_customers(client, "a\\b@c.com")
    assert client.calls[1][1]["query"] == "email:'a\\\\b@c.com'"


def test_list_results_win_when_capped(mod):
    client = FakeClient("rk_test", {"customers": [{"id": f"cus_{i}"} for i in range(10)],
                                    "customers.search": [{"id": "cus_x"}]})
    assert [c["id"] for c in mod._find_customers(client, "a@b.com")] == [f"cus_{i}" for i in range(10)]
