"""Check NOTAM validity at the flight's departure time."""
from datetime import datetime, timezone


def _timestamp(value):
    if not value or not str(value).strip():
        return None
    value = str(value).strip()
    try:
        if value.isdigit():
            return datetime.fromtimestamp(int(value), tz=timezone.utc)
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (ValueError, OverflowError, OSError):
        return None


def notam_applies_at(notam, departure):
    """Unknown dates retain existing behavior; validity is [effective, expiry)."""
    departure = _timestamp(departure)
    if departure is None:
        return True
    effective = _timestamp(notam.findtext('date_effective'))
    expiry = _timestamp(notam.findtext('date_expire'))
    if effective is not None and departure < effective:
        return False
    if expiry is not None and departure >= expiry:
        return False
    return True
