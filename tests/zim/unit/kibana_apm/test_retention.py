# retention_note: APM deletes request/error events after about RAW_RETENTION_DAYS, so old windows get a plain warning.
from datetime import datetime, timedelta, timezone

from app.services import kibana_apm as apm


def test_recent_window_has_no_note():
    assert apm.retention_note(datetime.now(timezone.utc) - timedelta(days=1)) is None


def test_window_past_retention_says_the_data_is_deleted():
    note = apm.retention_note(datetime.now(timezone.utc) - timedelta(days=apm.RAW_RETENTION_DAYS + 20))
    assert f"about {apm.RAW_RETENTION_DAYS} days" in note and "deleted" in note and "Couldn't check" in note
