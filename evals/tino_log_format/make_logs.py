# Writes two synthetic logs whose unusual levels only start after line 100,000, from a fixed seed, so the format eval can check that late levels and errors are learned, not just the first lines.
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

START = datetime(2026, 3, 2, 9, 0, 0)
LINES = 110_000
LATE = 100_000  # nothing unusual before this line, so the first 50 lines (or 5,000) show none of it

SOURCES = ["billing.Charge", "billing.Refund", "orders.Router", "auth.Session", "search.Index"]
MESSAGES = ["accepted request in 12 ms", "cache hit for key user:42", "queued job 7 of 9", "heartbeat ok",
            "flushed 128 rows", "renewed session token"]


def late_errors(rng: random.Random) -> list[str]:
    """Standard levels, but ERROR and CRITICAL only appear late: a pattern written from the first lines misses them."""
    out = []
    for i in range(1, LINES + 1):
        level = "WARN" if i % 500 == 0 else "INFO"
        message = rng.choice(MESSAGES)
        if i > LATE and i % 1000 == 0:
            level, message = "CRITICAL", "payment provider unreachable, circuit open"
        elif i > LATE and i % 50 == 0:
            level, message = "ERROR", "charge failed: upstream timeout after 30000 ms"
        time = START + timedelta(milliseconds=400 * i)
        out.append(f"{time:%Y-%m-%dT%H:%M:%S}.{time.microsecond // 1000:03d}Z host-{i % 4:02d} {level:<8} "
                   f"{rng.choice(SOURCES)} {message}")
    return out


def custom_levels(rng: random.Random) -> list[str]:
    """Java-style CONFIG and FINE throughout, and a FAILURE level (no standard name) only late: needs a mapping."""
    out = []
    for i in range(1, LINES + 1):
        level = "CONFIG" if i <= 20 else ("FINE" if i % 10 == 0 else "INFO")
        message = rng.choice(MESSAGES)
        if i > LATE and i % 500 == 0:
            level, message = "SEVERE", "route table corrupt, rebuilding"
        elif i > LATE and i % 50 == 0:
            level, message = "FAILURE", "upstream gateway-2 refused connection"
        time = START + timedelta(milliseconds=400 * i)
        out.append(f"[{time:%d/%b/%Y:%H:%M:%S} +0000] gateway-1 <{level}> {rng.choice(SOURCES)}: {message}")
    return out


def write(folder: Path) -> list[Path]:
    """Write both logs into folder (normally LOG_DIR); same content every time."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, make in (("late_errors.log", late_errors), ("custom_levels.log", custom_levels)):
        path = folder / name
        path.write_text("\n".join(make(random.Random(7))) + "\n", encoding="utf-8", newline="")
        paths.append(path)
    return paths


if __name__ == "__main__":
    for path in write(Path(sys.argv[1] if len(sys.argv) > 1 else "logs")):
        print(path, f"{path.stat().st_size / 1e6:.1f} MB")
