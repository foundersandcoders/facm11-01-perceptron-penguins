# Helpers for keeping tests off real services: tests/conftest.py uses them for the network, and a workflow's own tests use them for its clients.


class RealServiceBlocked(Exception):
    """A test tried to reach a real service or key."""


def blocked(what: str):
    """A stand-in that fails loudly, to monkeypatch over a real client call.

    In tests/<workflow>/conftest.py, e.g.: monkeypatch.setattr(stripe, "StripeClient", blocked("Stripe (StripeClient)")).
    """

    def fail(*args, **kwargs):
        raise RealServiceBlocked(f"tests must not reach {what}; use a fake")

    return fail
