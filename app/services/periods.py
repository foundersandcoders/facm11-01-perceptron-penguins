# Turns a period in words ("today", "Q1 2026", "March 2026", "2026-01-01..2026-03-31") into first and last day, so every
# business-number tool (Mixpanel and Stripe) takes any date range, not a fixed list. Unit tests: tests/zim/unit/periods/.
import calendar
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

EXAMPLES = ('"today", "yesterday", "last_7_days", "last_90_days", "this_week", "last_week", "this_month", "last_month", '
            '"this_quarter", "last_quarter", "this_year", "last_year", "q1_2026", "2026-03" (a month), "march_2026", '
            '"2026" (a year), "2026-01-15" (a day) or "2026-01-01..2026-03-31" (a range)')
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {
    m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}


class PeriodError(ValueError):
    """The period couldn't be understood; the message lists what works."""


def _norm(period: str) -> str:
    text = (period or "today").strip().lower()
    text = re.sub(r"\s*(?:\.\.|→|–|—|\bto\b|\buntil\b)\s*", "..", text)  # ranges: "a to b", "a – b"
    return re.sub(r"[\s,]+", "_", text)


def _quarter(year: int, q: int) -> tuple[date, date]:
    first = date(year, 3 * (q - 1) + 1, 1)
    return first, _month_end(year, 3 * q)


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise PeriodError(f"couldn't read {text!r} as a date (use YYYY-MM-DD)") from None


def _parse(text: str, today: date) -> tuple[date, date]:
    if text == "today":
        return today, today
    if text == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if m := re.fullmatch(r"(?:last|past)_(\d{1,4})_days?", text):
        return today - timedelta(days=int(m.group(1)) - 1), today
    if text == "this_week":
        return today - timedelta(days=today.weekday()), today
    if text == "last_week":
        start = today - timedelta(days=today.weekday() + 7)
        return start, start + timedelta(days=6)
    if text == "this_month":
        return today.replace(day=1), today
    if text == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    q_now = (today.month - 1) // 3 + 1
    if text == "this_quarter":
        return _quarter(today.year, q_now)[0], today
    if text == "last_quarter":
        return _quarter(today.year - 1, 4) if q_now == 1 else _quarter(today.year, q_now - 1)
    if text in ("this_year", "year_to_date", "ytd"):
        return date(today.year, 1, 1), today
    if text == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if m := re.fullmatch(r"q([1-4])_?(\d{4})|(\d{4})_?q([1-4])", text):
        q, year = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        return _quarter(int(year), int(q))
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})", text):
        year, month = int(m.group(1)), int(m.group(2))
        if not 1 <= month <= 12:
            raise PeriodError(f"no month {month}")
        return date(year, month, 1), _month_end(year, month)
    if m := re.fullmatch(r"([a-z]+)_?(\d{4})", text):
        if m.group(1) in MONTHS:
            year, month = int(m.group(2)), MONTHS[m.group(1)]
            return date(year, month, 1), _month_end(year, month)
    if re.fullmatch(r"\d{4}", text):
        return date(int(text), 1, 1), date(int(text), 12, 31)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        day = _day(text)
        return day, day
    if ".." in text:
        start, _, end = text.partition("..")
        return _day(start.strip("_")), _day(end.strip("_"))
    raise PeriodError(f"couldn't understand the period {text!r}; use e.g. {EXAMPLES}")


def period_dates(period: str, tz: str = "Europe/London") -> tuple[date, date]:
    """First and last day (inclusive) of a period in the given time zone. The end never goes past today."""
    today = datetime.now(ZoneInfo(tz)).date()
    start, end = _parse(_norm(period), today)
    end = min(end, today)
    if start > end:
        raise PeriodError(f"the period {period!r} hasn't started yet (today is {today.isoformat()})")
    return start, end


def label(period: str) -> str:
    """The period as given, tidied, for the tool output."""
    return _norm(period)
