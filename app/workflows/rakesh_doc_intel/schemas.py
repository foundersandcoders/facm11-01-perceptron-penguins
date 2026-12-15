"""Fields accepted when a classified document becomes processed."""
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)


class LineItem(Extraction):
    description: str
    amount: Decimal = Field(decimal_places=2)


class Invoice(Extraction):
    invoice_number: str
    vendor: str
    amount: Decimal = Field(ge=0, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period: str | None = None
    due_date: date | None = None
    line_items: list[LineItem] = Field(default_factory=list)


class Incident(Extraction):
    id: str
    severity: str
    started_at: datetime | None = None
    resolved_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0)
    affected_service: str | None = None
    vendor: str | None = None
    root_cause: str | None = None
    impact: str | None = None

    @model_validator(mode="after")
    def check_duration(self):
        if self.started_at and self.resolved_at:
            if bool(self.started_at.tzinfo) != bool(self.resolved_at.tzinfo):
                raise ValueError("Use consistent time zones")
            seconds = (self.resolved_at - self.started_at).total_seconds()
            if seconds < 0 or (self.duration_minutes is not None and self.duration_minutes * 60 != seconds):
                raise ValueError("Check incident timestamps and duration")
            if seconds % 60 == 0:
                self.duration_minutes = int(seconds // 60)
        return self


class Contract(Extraction):
    parties: list[str] = Field(min_length=1)
    effective_date: date | None = None
    end_date: date | None = None
    sla_terms: str | None = None
    service_credits: str | None = None
    notice_periods: str | None = None


class Log(Extraction):
    service: str
    time_range: str | None = None
    error_count: int = Field(ge=0)
    first_error_at: datetime | None = None
    last_error_at: datetime | None = None
    top_errors: list[str] = Field(default_factory=list)


SCHEMAS = {"invoice": Invoice, "incident": Incident, "contract": Contract, "log": Log}
