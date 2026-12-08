# Helpers the mixpanel_* tools share: turning Mixpanel's {"series", "values"} answers into totals and daily series.
from app.services import mixpanel as mp


def event_totals(p: dict, names: list[str], start, stop) -> dict[str, dict[str, int]]:
    """Daily counts for many events in one or two /events calls (no environment filter: that endpoint can't take one)."""
    out: dict[str, dict[str, int]] = {}
    for i in range(0, len(names), 50):  # keep each query's URL short
        body = mp.call("events", p, {"event": names[i:i + 50], "type": "general", "unit": "day",
                                     "from_date": start.isoformat(), "to_date": stop.isoformat()})
        for name, series in (body.get("data", {}).get("values") or {}).items():
            out[name] = {day: int(n or 0) for day, n in series.items()}
    return out


def event_names(p: dict) -> list[str]:
    return list(mp.call("events_names", p, {"type": "general", "limit": 255}, cache_seconds=mp.NAMES_CACHE_SECONDS))


def change(now: int, before: int) -> str:
    if before == 0:
        return "new" if now else "none"
    return f"{(now - before) / before * 100:+.0f}%"


def time_note(p: dict) -> str:
    return f"days are in the project's time zone ({p['tz']}); today is partial"
