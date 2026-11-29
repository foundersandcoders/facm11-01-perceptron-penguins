# Tests _id: an expandable Stripe field may be an id string or an expanded object; we always want the id.


def test_string_id_returned_as_is(mod):
    assert mod._id("in_1") == "in_1"


def test_expanded_object_gives_its_id(mod):
    assert mod._id({"id": "in_1", "amount_due": 100}) == "in_1"


def test_none_stays_none(mod):
    assert mod._id(None) is None
