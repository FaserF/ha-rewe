"""Live opening-hours evaluation for REWE markets."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

_WEEKDAY_MAP: dict[str, int] = {
    "mo": 0,
    "montag": 0,
    "di": 1,
    "dienstag": 1,
    "mi": 2,
    "mittwoch": 2,
    "do": 3,
    "donnerstag": 3,
    "fr": 4,
    "freitag": 4,
    "sa": 5,
    "samstag": 5,
    "so": 6,
    "sonntag": 6,
}

_WEEKDAY_ABBR: tuple[str, ...] = ("Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So.")

_DATE_RE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?\s*$")
_HOURS_RE = re.compile(
    r"^\s*(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})(?:\s*Uhr)?\s*$",
    re.IGNORECASE,
)
_CLOSED_KEYWORDS = ("geschlossen", "closed", "ruhetag")


def _parse_time_range(hours_raw: str) -> tuple[time, time, bool] | None:
    """Parse an hours string like '07:00 - 20:00' or 'geschlossen'.

    Returns (start_time, end_time, closes_next_day) for open ranges, or None for closed.
    """
    text = hours_raw.strip().lower()
    if not text or any(kw in text for kw in _CLOSED_KEYWORDS):
        return None
    match = _HOURS_RE.match(hours_raw)
    if not match:
        return None
    sh, sm, eh, em = (int(g) for g in match.groups())
    if not (0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= em <= 59):
        return None
    closes_next_day = False
    if eh == 24 and em == 0:
        eh = 0
        closes_next_day = True
    elif not (0 <= eh <= 23):
        return None
    start = time(sh, sm)
    end = time(eh, em)
    if not closes_next_day and end <= start:
        closes_next_day = True
    return start, end, closes_next_day


def _parse_weekday_tokens(days_raw: str) -> set[int]:
    """Parse weekday specs such as 'Mo - Sa', 'Mo-Fr', 'So', or 'Mo, Mi, Fr'."""
    weekdays: set[int] = set()
    normalized = days_raw.lower().replace(".", "").replace("–", "-").replace("—", "-")
    for part in normalized.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = [b.strip() for b in token.split("-", 1)]
            if (
                len(bounds) == 2
                and bounds[0] in _WEEKDAY_MAP
                and bounds[1] in _WEEKDAY_MAP
            ):
                start_d = _WEEKDAY_MAP[bounds[0]]
                end_d = _WEEKDAY_MAP[bounds[1]]
                if start_d <= end_d:
                    weekdays.update(range(start_d, end_d + 1))
                else:
                    weekdays.update(range(start_d, 7))
                    weekdays.update(range(0, end_d + 1))
        elif token in _WEEKDAY_MAP:
            weekdays.add(_WEEKDAY_MAP[token])
    return weekdays


def _parse_date_spec(days_raw: str) -> tuple[int, int, int | None] | None:
    """Parse a specific date override such as '24.12.' or '24.12.2026'."""
    match = _DATE_RE.match(days_raw)
    if not match:
        return None
    day = int(match.group(1))
    month = int(match.group(2))
    year_str = match.group(3)
    year: int | None = None
    if year_str is not None:
        year = int(year_str)
        if year < 100:
            year += 2000
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return month, day, year


def _parse_schedule(
    opening_info: list[dict[str, Any]],
) -> tuple[
    dict[int, tuple[time, time, bool] | None],
    dict[tuple[int, int, int | None], tuple[time, time, bool] | None],
    bool,
]:
    """Build weekday and special-date schedules from REWE openingInfo entries."""
    weekday_schedule: dict[int, tuple[time, time, bool] | None] = {}
    date_overrides: dict[
        tuple[int, int, int | None], tuple[time, time, bool] | None
    ] = {}
    parsed_any = False

    for entry in opening_info:
        if not isinstance(entry, dict):
            continue
        days_raw = str(entry.get("days") or "").strip()
        hours_raw = str(entry.get("hours") or "").strip()
        if not days_raw or not hours_raw:
            continue

        is_closed = any(kw in hours_raw.lower() for kw in _CLOSED_KEYWORDS)
        time_range = None if is_closed else _parse_time_range(hours_raw)
        if not is_closed and time_range is None:
            continue

        date_spec = _parse_date_spec(days_raw)
        if date_spec is not None:
            date_overrides[date_spec] = time_range
            parsed_any = True
            continue

        weekdays = _parse_weekday_tokens(days_raw)
        if weekdays:
            for wd in weekdays:
                weekday_schedule[wd] = time_range
            parsed_any = True

    return weekday_schedule, date_overrides, parsed_any


def _hours_for_date(
    target_date: date,
    weekday_schedule: dict[int, tuple[time, time, bool] | None],
    date_overrides: dict[tuple[int, int, int | None], tuple[time, time, bool] | None],
) -> tuple[time, time, bool] | None:
    """Resolve the opening hours for a specific calendar date."""
    exact_key = (target_date.month, target_date.day, target_date.year)
    if exact_key in date_overrides:
        return date_overrides[exact_key]
    recurring_key = (target_date.month, target_date.day, None)
    if recurring_key in date_overrides:
        return date_overrides[recurring_key]
    return weekday_schedule.get(target_date.weekday())


def _format_time(value: time, *, is_midnight_end: bool = False) -> str:
    """Format a time object as HH:MM (with 24:00 for midnight closing)."""
    if is_midnight_end and value == time(0, 0):
        return "24:00"
    return value.strftime("%H:%M")


def compute_live_opening_status(
    opening_info: list[dict[str, Any]] | None,
    now: datetime,
    fallback_status: dict[str, Any] | None = None,
) -> dict[str, str | None]:
    """Compute live open/closed status from REWE openingInfo and current local time.

    Falls back to the API's cached openingStatus only when openingInfo is absent
    or contains no parseable entries.
    """
    fallback = fallback_status or {}
    if not opening_info:
        return {
            "open_state": fallback.get("openState"),
            "status_text": fallback.get("statusText"),
            "info_text": fallback.get("infoText"),
        }

    weekday_schedule, date_overrides, parsed_any = _parse_schedule(opening_info)
    if not parsed_any:
        return {
            "open_state": fallback.get("openState"),
            "status_text": fallback.get("statusText"),
            "info_text": fallback.get("infoText"),
        }

    today = now.date()
    current_time = now.time()

    # Check if still open from an overnight shift that started yesterday.
    prev_hours = _hours_for_date(
        today - timedelta(days=1), weekday_schedule, date_overrides
    )
    if prev_hours is not None and prev_hours[2] and current_time < prev_hours[1]:
        end_str = _format_time(prev_hours[1], is_midnight_end=True)
        return {
            "open_state": "OPEN",
            "status_text": "Geöffnet",
            "info_text": f"bis {end_str} Uhr",
        }

    # Check today's opening hours.
    today_hours = _hours_for_date(today, weekday_schedule, date_overrides)
    if today_hours is not None:
        start, end, closes_next_day = today_hours
        if closes_next_day:
            if current_time >= start:
                end_str = _format_time(end, is_midnight_end=True)
                return {
                    "open_state": "OPEN",
                    "status_text": "Geöffnet",
                    "info_text": f"bis {end_str} Uhr",
                }
        elif start <= current_time < end:
            end_str = _format_time(end)
            return {
                "open_state": "OPEN",
                "status_text": "Geöffnet",
                "info_text": f"bis {end_str} Uhr",
            }
        if current_time < start:
            return {
                "open_state": "CLOSED",
                "status_text": "Geschlossen",
                "info_text": f"bis {_format_time(start)} Uhr",
            }

    # Otherwise find the next opening day within the next 14 days.
    for offset in range(1, 15):
        cand_date = today + timedelta(days=offset)
        cand_hours = _hours_for_date(cand_date, weekday_schedule, date_overrides)
        if cand_hours is not None:
            abbr = _WEEKDAY_ABBR[cand_date.weekday()]
            return {
                "open_state": "CLOSED",
                "status_text": "Geschlossen",
                "info_text": f"bis {abbr} {_format_time(cand_hours[0])} Uhr",
            }

    return {
        "open_state": "CLOSED",
        "status_text": "Geschlossen",
        "info_text": None,
    }
