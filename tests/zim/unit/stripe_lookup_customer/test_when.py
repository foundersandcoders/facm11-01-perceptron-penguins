# Tests _when: Stripe's Unix timestamps become UTC ISO dates; missing ones stay None.


def test_unix_timestamp_to_utc_iso(mod):
    assert mod._when(1700000000) == "2023-11-14T22:13:20+00:00"


def test_none_and_zero_are_none(mod):
    assert mod._when(None) is None
    assert mod._when(0) is None
