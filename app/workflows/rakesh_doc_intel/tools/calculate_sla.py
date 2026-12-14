from calendar import monthrange
from decimal import Decimal, ROUND_HALF_UP

from langchain_core.tools import tool


@tool
def calculate_sla(year: int, month: int, downtime_minutes: int, hosting_fee: Decimal) -> str:
    """Apply NimbusHost MSA 5.1–5.3 only. Supply eligible non-overlapping downtime
    for one calendar month and the managed hosting fee excluding support and taxes."""
    if not (1 <= month <= 12 and 1 <= year <= 9999):
        return "Error: Invalid calendar month"
    total = monthrange(year, month)[1] * 1440
    if not 0 <= downtime_minutes <= total or not 0 <= hosting_fee <= 10**15:
        return "Error: Invalid downtime or fee"
    # Compare exact integers before rounding the uptime for display.
    lost = downtime_minutes * 1000
    rate = 25 if lost > 5 * total else 10 if lost > total else 0
    credit = (hosting_fee * rate / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    uptime = Decimal(total - downtime_minutes) * 100 / total
    return (f"Downtime {downtime_minutes}/{total} minutes; uptime {uptime:.5f}%; "
            f"potential credit {hosting_fee} × {rate}% = {credit:.2f}")
