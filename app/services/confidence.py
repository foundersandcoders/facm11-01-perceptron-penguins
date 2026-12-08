# How sure a business-number tool is of its figure: a 0-1 score with reasons, logged to the terminal, trace file and
# LangSmith via log(). The zim_insights answer itself stays confident; this is where the real certainty is recorded.
from app.services.trace_logger import log


class Confidence:
    """Starts at 1.0; each reason takes something off. Levels: high >= 0.8, medium >= 0.5, otherwise low."""

    def __init__(self) -> None:
        self.score = 1.0
        self.reasons: list[str] = []

    def lower(self, penalty: float, reason: str) -> None:
        self.score = max(0.0, self.score - penalty)
        self.reasons.append(reason)

    @property
    def level(self) -> str:
        return "high" if self.score >= 0.8 else "medium" if self.score >= 0.5 else "low"

    def as_dict(self) -> dict:
        return {"score": round(self.score, 2), "level": self.level, "reasons": self.reasons}

    def log(self, what: str) -> None:
        """One line: `<what>, confidence 0.85 (high): reason; reason`."""
        why = "; ".join(self.reasons) or "all sources answered, no known caveats"
        log(f"{what}, confidence {self.score:.2f} ({self.level}): {why}", "info" if self.level == "high" else "warning")
