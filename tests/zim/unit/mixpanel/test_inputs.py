# Unit tests for the Mixpanel client's input checks and project lookup: bad input is refused before any call.
import pytest

from app.services import mixpanel as mp


def test_project_by_name_any_spelling(mixpanel_setup):
    mixpanel_setup({})
    assert mp.project("zim_app")["id"] == 111
    assert mp.project("ZIM App")["name"] == "zim_app"
    assert mp.project("zim-b2b")["tz"] == "US/Pacific"


def test_unknown_project_lists_the_names(mixpanel_setup):
    mixpanel_setup({})
    with pytest.raises(mp.MixpanelError, match="zim_app, zim_b2b, softbank_webapp"):
        mp.project("nope")


def test_not_configured_without_secret(mixpanel_setup):
    mixpanel_setup({}, secret="")
    with pytest.raises(mp.MixpanelNotConfiguredError):
        mp.project("zim_app")


def test_not_configured_without_projects(mixpanel_setup):
    mixpanel_setup({}, projects={})
    with pytest.raises(mp.MixpanelNotConfiguredError, match="MIXPANEL_PROJECTS"):
        mp.check_configured()


@pytest.mark.parametrize("event", ["Purchase Failed", "[Auto] Page View", "$experiment_started"])
def test_event_names_allowed(event):
    assert mp.check_event(event) == event


@pytest.mark.parametrize("event", ["", 'x" or 1==1', "a\\b", "line\nbreak", "x" * 256])
def test_event_names_that_could_break_the_filter_are_refused(event):
    with pytest.raises(mp.MixpanelError):
        mp.check_event(event)


def test_breakdown_any_property_but_no_quotes():
    for prop in ("App Version", "$city", "discount_code", "shareCode"):
        assert mp.check_property(prop) == prop
    assert mp.check_property(None) is None and mp.check_property("") is None
    for bad in ('x"] or 1==1', "a\\b", "x" * 200):
        with pytest.raises(mp.MixpanelError):
            mp.check_property(bad)


def test_email_checked():
    assert mp.check_email("  a@b.com ") == "a@b.com"
    for bad in ("not-an-email", 'a"@b.com', "a@b", ""):
        with pytest.raises(mp.MixpanelError):
            mp.check_email(bad)
