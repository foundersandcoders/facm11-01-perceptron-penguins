# Integration: apm_service_health against real prod Kibana APM (read-only), for "Is the backend down right now?".
import pytest

from app.core.langgraph.tools.apm_tool import apm_service_health
from tests.zim.integration.conftest import call, show

SERVICES = ["zim-api", "zim-provider-connector", "zim-timeseries"]
OUTAGE_END = "2026-11-26T06:00:00Z"  # end of zim-api's push-notification outage (19-26 Nov)


def test_is_the_backend_down_right_now():
    """Ticket: "Nothing works in the app, is the backend down?" Support checks every service's last hour against the same
    hour yesterday."""
    out = call(apm_service_health, minutes=60, compare="1d")
    assert out["environment"] == "prod" and [s["service"] for s in out["services"]] == SERVICES
    lines = []
    for s in out["services"]:
        now, before = s["now"], s["1d_earlier"]
        assert isinstance(now, dict), f"{s['service']}: no prod data in the last hour, the service may be down"
        assert now["throughput_per_min"] > 0 and 0 <= now["failure_rate_pct"] <= 100
        assert f"/app/apm/services/{s['service']}/overview?" in s["link"] and "comparisonEnabled=true" in s["link"]
        assert "rangeFrom=20" in s["link"]  # absolute times, so the link shows the same window later
        line = (f"{s['service']}: HTTP {now['throughput_per_min']}/min, {now['avg_latency_ms']} ms, "
                f"{now['failure_rate_pct']}% failing (yesterday: {before if isinstance(before, str) else before['failure_rate_pct']}"
                f"{'' if isinstance(before, str) else '%'})")
        if "background_now" in s:  # queue handlers: the real work of the connector and timeseries
            jobs, jobs_before = s["background_now"], s["background_1d_earlier"]
            assert "error" not in jobs, jobs
            assert jobs["throughput_per_min"] > 0, f"{s['service']}: no {jobs['type']} handlers ran in the last hour: queue stalled?"
            ratio = jobs["throughput_per_min"] / jobs_before["throughput_per_min"] if jobs_before.get("throughput_per_min") else None
            assert ratio is None or ratio > 0.3, f"{s['service']}: queue handlers dropped to {ratio:.0%} of yesterday: stalled?"
            line += (f"; queue handlers ({jobs['type']}) {jobs['throughput_per_min']}/min across {jobs['handlers']} handlers "
                     f"(yesterday {jobs_before.get('throughput_per_min')}/min)")
        lines.append(f"{line} {s['link']}")
    show("apm_service_health: is the backend down?", lines + ["verdict: all services up, queues flowing"])


def test_outage_window_shows_higher_failures():
    """The same tool pointed at the 19-26 Nov outage: zim-api failed more than it does today."""
    outage = call(apm_service_health, minutes=3 * 1440, compare=None, end=OUTAGE_END)
    then = next(s for s in outage["services"] if s["service"] == "zim-api")["now"]
    if not isinstance(then, dict):
        pytest.skip("the 19-26 Nov outage is past APM retention (~11 days)")
    today = next(s for s in call(apm_service_health, minutes=1440, compare=None)["services"] if s["service"] == "zim-api")["now"]
    assert then["failure_rate_pct"] > today["failure_rate_pct"], (then, today)
    show("apm_service_health: outage vs today", [
        f"zim-api failure rate 23-26 Nov: {then['failure_rate_pct']}%, last 24h: {today['failure_rate_pct']}%"])
