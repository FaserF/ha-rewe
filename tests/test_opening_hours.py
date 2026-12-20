"""Tests for live REWE market opening-hours evaluation."""

from datetime import datetime

from custom_components.rewe.opening_hours import compute_live_opening_status

_ZORNEDING_HOURS = [
    {"days": "Mo - Sa", "hours": "07:00 - 20:00"},
    {"days": "24.12.", "hours": "07:00 - 14:00"},
    {"days": "25.12.", "hours": "geschlossen"},
    {"days": "26.12.", "hours": "geschlossen"},
]

_STALE_OPEN = {
    "openState": "OPEN",
    "statusText": "Geöffnet",
    "infoText": "bis 20:00 Uhr",
}


def test_sunday_closed_overrides_stale_open() -> None:
    """Sunday must report closed even if cached openingStatus says OPEN."""
    status = compute_live_opening_status(
        _ZORNEDING_HOURS,
        datetime(2026, 12, 20, 18, 39),  # Sunday
        fallback_status=_STALE_OPEN,
    )
    assert status == {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": "bis Mo. 07:00 Uhr",
    }


def test_weekday_open_and_boundaries() -> None:
    """Check before open, at open, during open, and at closing time."""
    assert compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 21, 6, 59)
    ) == {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": "bis 07:00 Uhr",
    }
    assert compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 21, 7, 0)
    ) == {
        "open_state": "OPEN",
        "status_text": "Geöffnet",
        "info_text": "bis 20:00 Uhr",
    }
    assert compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 21, 20, 0)
    ) == {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": "bis Di. 07:00 Uhr",
    }


def test_saturday_after_closing_points_to_monday() -> None:
    """Saturday evening skips Sunday and points to Monday morning."""
    status = compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 19, 20, 30)
    )
    assert status == {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": "bis Mo. 07:00 Uhr",
    }


def test_holiday_overrides_and_skipping_closed_days() -> None:
    """Christmas Eve closes at 14:00 and skips closed Dec 25/26 and Sunday Dec 27."""
    assert compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 24, 10, 0)
    ) == {
        "open_state": "OPEN",
        "status_text": "Geöffnet",
        "info_text": "bis 14:00 Uhr",
    }
    assert compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 24, 14, 5)
    ) == {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": "bis Mo. 07:00 Uhr",
    }
    assert compute_live_opening_status(
        _ZORNEDING_HOURS, datetime(2026, 12, 25, 10, 0)
    ) == {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": "bis Mo. 07:00 Uhr",
    }


def test_overnight_closing_at_midnight() -> None:
    """Support markets open until 00:00 (24:00)."""
    hours = [{"days": "Mo - Sa", "hours": "07:00 - 00:00"}]
    assert compute_live_opening_status(hours, datetime(2026, 12, 21, 23, 30)) == {
        "open_state": "OPEN",
        "status_text": "Geöffnet",
        "info_text": "bis 24:00 Uhr",
    }


def test_fallback_when_opening_info_missing_or_unparseable() -> None:
    """Fall back to cached openingStatus when openingInfo cannot be parsed."""
    assert compute_live_opening_status(
        [], datetime(2026, 12, 20, 18, 39), fallback_status=_STALE_OPEN
    ) == {
        "open_state": "OPEN",
        "status_text": "Geöffnet",
        "info_text": "bis 20:00 Uhr",
    }
    assert compute_live_opening_status(
        [{"days": "unknown", "hours": "tbd"}],
        datetime(2026, 12, 20, 18, 39),
        fallback_status=_STALE_OPEN,
    ) == {
        "open_state": "OPEN",
        "status_text": "Geöffnet",
        "info_text": "bis 20:00 Uhr",
    }
