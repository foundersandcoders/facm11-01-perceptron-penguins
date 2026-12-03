# Unit tests for app/services/periods.py: every way of naming a period, against a fixed "today", plus clipping and errors.
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.services import periods
from app.services.periods import PeriodError, _norm, _parse

TODAY = date(2026, 12, 3)  # a Thursday


@pytest.mark.parametrize("text, first, last", [
    ("today", "2026-12-03", "2026-12-03"),
    ("yesterday", "2026-12-02", "2026-12-02"),
    ("last 7 days", "2026-11-27", "2026-12-03"),
    ("last_90_days", "2026-09-05", "2026-12-03"),
    ("this week", "2026-11-30", "2026-12-03"),
    ("last week", "2026-11-23", "2026-11-29"),
    ("this_month", "2026-12-01", "2026-12-03"),
    ("last month", "2026-11-01", "2026-11-30"),
    ("this quarter", "2026-10-01", "2026-12-03"),
    ("last quarter", "2026-07-01", "2026-09-30"),
    ("this year", "2026-01-01", "2026-12-03"),
    ("last year", "2025-01-01", "2025-12-31"),
    ("Q1 2026", "2026-01-01", "2026-03-31"),
    ("2026 q4", "2026-10-01", "2026-12-31"),
    ("2026-02", "2026-02-01", "2026-02-28"),
    ("March 2026", "2026-03-01", "2026-03-31"),
    ("feb 2024", "2024-02-01", "2024-02-29"),
    ("2025", "2025-01-01", "2025-12-31"),
    ("2026-01-15", "2026-01-15", "2026-01-15"),
    ("2026-01-01..2026-03-31", "2026-01-01", "2026-03-31"),
    ("2026-01-01 to 2026-03-31", "2026-01-01", "2026-03-31"),
])
def test_every_way_of_naming_a_period(text, first, last):
    assert _parse(_norm(text), TODAY) == (date.fromisoformat(first), date.fromisoformat(last))


def test_last_quarter_in_q1_is_last_years_q4():
    assert _parse("last_quarter", date(2026, 2, 10)) == (date(2025, 10, 1), date(2025, 12, 31))


def test_end_never_goes_past_today():
    today = datetime.now(ZoneInfo("Europe/London")).date()
    first, last = periods.period_dates(str(today.year))
    assert first == date(today.year, 1, 1) and last == today


def test_future_and_unknown_periods_are_errors():
    with pytest.raises(PeriodError, match="hasn't started"):
        periods.period_dates("3000")
    with pytest.raises(PeriodError, match="couldn't understand"):
        periods.period_dates("decade")
    with pytest.raises(PeriodError, match="YYYY-MM-DD"):
        periods.period_dates("2026-01-01..soon")
    with pytest.raises(PeriodError, match="no month"):
        periods.period_dates("2026-13")


def test_label_tidies_the_words():
    assert periods.label("Q1 2026") == "q1_2026" and periods.label(None) == "today"
