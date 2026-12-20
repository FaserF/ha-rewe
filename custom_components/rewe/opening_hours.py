"""Thin re-export of centralized opening-hours evaluator from faserf-ha-templates."""

from faserf_ha_templates.opening_hours import (
    DEFAULT_OPENING_HOURS_CONFIG,
    OpeningHoursConfig,
    compute_live_business_hours_status,
    compute_live_opening_status,
)

__all__ = [
    "DEFAULT_OPENING_HOURS_CONFIG",
    "OpeningHoursConfig",
    "compute_live_business_hours_status",
    "compute_live_opening_status",
]
