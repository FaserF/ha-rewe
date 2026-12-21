"""REWE Discounts sensor platform."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from homeassistant import config_entries
from homeassistant.components.sensor import SensorEntity
from homeassistant.const import ATTR_ATTRIBUTION
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_DISCOUNTS,
    ATTR_VALID_DATE,
    ATTRIBUTION,
    CONF_MARKET_ID,
    DOMAIN,
)
from .coordinator import ReweDataUpdateCoordinator
from .opening_hours import OpeningHoursConfig, compute_live_opening_status

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: config_entries.ConfigEntry,
    async_add_entities: Any,
) -> None:
    """Set up REWE Discounts sensor from a config entry."""
    coordinator: ReweDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    _LOGGER.debug(
        "Setting up REWE Discounts sensors for market %s", coordinator.market_id
    )
    # Set up static sensors
    sensors: list[SensorEntity] = [
        ReweSensor(coordinator),
        ReweNextSensor(coordinator),
        ReweBonusSensor(coordinator),
        ReweNextBonusSensor(coordinator),
        ReweMarketStatusSensor(coordinator),
        ReweRecallsSensor(coordinator),
        ReweRecipeOfTheDaySensor(coordinator),
    ]

    # Set up product filter sensors
    active_slugs = set()
    for product_filter in coordinator.product_filters:
        clean_filter = product_filter.strip()
        if clean_filter:
            sensors.append(ReweProductFilterSensor(coordinator, clean_filter))
            clean_slug = (
                re.sub(r"[^a-zA-Z0-9_]+", "_", clean_filter.lower()).strip("_")
                or "item"
            )
            active_slugs.add(f"rewe_{coordinator.market_id}_filter_{clean_slug}")

    # Reconcile entity registry: purge any filter entities belonging to this entry that are no longer configured
    from homeassistant.helpers import entity_registry as er

    ent_reg = er.async_get(hass)
    entry_entities = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    for ent in entry_entities:
        if (
            ent.domain == "sensor"
            and ent.unique_id.startswith(f"rewe_{coordinator.market_id}_filter_")
            and ent.unique_id not in active_slugs
        ):
            ent_reg.async_remove(ent.entity_id)
            _LOGGER.debug(
                "REWE: Removed stale filter entity %s (unique_id=%s)",
                ent.entity_id,
                ent.unique_id,
            )

    async_add_entities(
        sensors,
        update_before_add=False,
    )

    if coordinator.user_token and coordinator.user_token.strip():
        created_account_entities = hass.data[DOMAIN].setdefault(
            "_created_account_entities", set()
        )
        if coordinator.account_key not in created_account_entities:
            created_account_entities.add(coordinator.account_key)
            async_add_entities(
                [
                    ReweActivatedCouponsSensor(coordinator),
                    ReweAvailableCouponsSensor(coordinator),
                    ReweLastReceiptSensor(coordinator),
                ],
                update_before_add=False,
            )


class ReweSensor(CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity):
    """Represents current REWE weekly offers for a given market."""

    _attr_icon = "mdi:cart-percent"
    _attr_native_unit_of_measurement = "items"
    _attr_has_entity_name = True
    _attr_name = "Offers"
    # The full discounts list can be hundreds of KB – exclude from recorder
    # while keeping it fully available at runtime for Lovelace/automations.
    _unrecorded_attributes = frozenset({ATTR_DISCOUNTS})

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweSensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    @property
    def native_value(self) -> int | None:
        """Return the number of current offers."""
        if not self.coordinator.data:
            return None
        discounts = self.coordinator.data.get("discounts", [])
        return len(discounts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return offer metadata. The full discounts list is excluded from recorder."""
        data = self.coordinator.data or {}
        return {
            CONF_MARKET_ID: self._market_id,
            ATTR_DISCOUNTS: data.get("discounts", []),
            ATTR_VALID_DATE: data.get("valid_until"),
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None


class ReweNextSensor(CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity):
    """Represents upcoming (next week) REWE weekly offers for a given market."""

    _attr_icon = "mdi:calendar-arrow-right"
    _attr_native_unit_of_measurement = "items"
    _attr_has_entity_name = True
    _attr_name = "Offers Preview"
    _unrecorded_attributes = frozenset({ATTR_DISCOUNTS})

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}_next"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweNextSensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    @property
    def native_value(self) -> int | None:
        """Return the number of upcoming offers."""
        if not self.coordinator.data:
            return None
        discounts = self.coordinator.data.get("next_discounts", [])
        return len(discounts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return detailed offer data as attributes."""
        data = self.coordinator.data or {}
        return {
            CONF_MARKET_ID: self._market_id,
            ATTR_DISCOUNTS: data.get("next_discounts", []),
            ATTR_VALID_DATE: data.get("next_valid_until"),
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None


class ReweBonusSensor(CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity):
    """Represents current REWE Bonus offers for a given market."""

    _attr_icon = "mdi:star-circle"
    _attr_native_unit_of_measurement = "items"
    _attr_has_entity_name = True
    _attr_name = "REWE Bonus"
    _unrecorded_attributes = frozenset({ATTR_DISCOUNTS})

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}_bonus"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweBonusSensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    @property
    def native_value(self) -> int | None:
        """Return the number of current REWE Bonus offers."""
        if not self.coordinator.data:
            return None
        discounts = self.coordinator.data.get("bonus_discounts", [])
        return len(discounts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return detailed offer data as attributes."""
        data = self.coordinator.data or {}
        return {
            CONF_MARKET_ID: self._market_id,
            ATTR_DISCOUNTS: data.get("bonus_discounts", []),
            ATTR_VALID_DATE: data.get("valid_until"),
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None


class ReweNextBonusSensor(CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity):
    """Represents upcoming (next week) REWE Bonus offers for a given market."""

    _attr_icon = "mdi:star-circle-outline"
    _attr_native_unit_of_measurement = "items"
    _attr_has_entity_name = True
    _attr_name = "REWE Bonus Preview"
    _unrecorded_attributes = frozenset({ATTR_DISCOUNTS})

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}_bonus_next"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweNextBonusSensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    @property
    def native_value(self) -> int | None:
        """Return the number of upcoming REWE Bonus offers."""
        if not self.coordinator.data:
            return None
        discounts = self.coordinator.data.get("next_bonus_discounts", [])
        return len(discounts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return detailed offer data as attributes."""
        data = self.coordinator.data or {}
        return {
            CONF_MARKET_ID: self._market_id,
            ATTR_DISCOUNTS: data.get("next_bonus_discounts", []),
            ATTR_VALID_DATE: data.get("next_valid_until"),
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None


class ReweMarketStatusSensor(
    CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity
):
    """Represents status (open/closed) and metadata of the local REWE market."""

    _attr_icon = "mdi:store"
    _attr_has_entity_name = True
    _attr_name = "Market Status"

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}_status"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweMarketStatusSensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    def _opening_hours_config(self) -> OpeningHoursConfig:
        """Build configurable opening-hours options from config entry options."""
        opts = self.coordinator.config_entry.options or {}
        return OpeningHoursConfig(
            open_label=str(opts.get("opening_status_open_label") or "Geöffnet"),
            closed_label=str(opts.get("opening_status_closed_label") or "Geschlossen"),
            until_format=str(
                opts.get("opening_status_until_format") or "bis {time} Uhr"
            ),
            until_day_format=str(
                opts.get("opening_status_until_day_format") or "bis {day} {time} Uhr"
            ),
            lookahead_days=int(opts.get("opening_status_lookahead_days") or 14),
            fallback_when_unparseable=bool(
                opts.get("opening_status_fallback_when_unparseable", True)
            ),
        )

    def _compute_opening_status(self) -> dict[str, str | None]:
        """Compute live opening status from openingInfo and current local time."""
        market_details = (self.coordinator.data or {}).get("market_details") or {}
        return compute_live_opening_status(
            market_details.get("openingInfo"),
            dt_util.now(),
            fallback_status=market_details.get("openingStatus"),
            config=self._opening_hours_config(),
        )

    async def async_added_to_hass(self) -> None:
        """Register periodic minute refresh so open/closed updates live."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._handle_time_tick, second=0)
        )

    @callback
    def _handle_time_tick(self, _now: datetime) -> None:
        """Refresh entity state at each minute boundary."""
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        """Return the live opening status text (e.g. Geöffnet / Geschlossen)."""
        if not self.coordinator.data:
            return None
        market_details = self.coordinator.data.get("market_details")
        if not market_details:
            return None
        opening_status = self._compute_opening_status()
        open_state = opening_status.get("open_state")
        status_text = opening_status.get("status_text")
        if open_state == "OPEN":
            return status_text or "Geöffnet"
        if open_state == "CLOSED":
            return status_text or "Geschlossen"
        return status_text

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return detailed market metadata."""
        if not self.coordinator.data:
            return {ATTR_ATTRIBUTION: ATTRIBUTION}

        market_details = self.coordinator.data.get("market_details") or {}
        opening_status = self._compute_opening_status()
        category = market_details.get("category", {})
        service_flags = market_details.get("serviceFlags", {})
        location = market_details.get("location", {})

        content = market_details.get("content", {}) or {}
        services = content.get("services", {}) or {}
        fixed_services = [
            s.get("text") for s in services.get("fixed", []) or [] if s.get("active")
        ]
        editable_services = [
            s.get("text") for s in services.get("editable", []) or [] if s.get("active")
        ]
        all_services = fixed_services + editable_services

        return {
            CONF_MARKET_ID: self._market_id,
            "company_name": market_details.get("companyName"),
            "phone": market_details.get("phone"),
            "street": market_details.get("street"),
            "zip_code": market_details.get("zipCode"),
            "city": market_details.get("city"),
            "latitude": location.get("latitude"),
            "longitude": location.get("longitude"),
            "open_state": opening_status.get("open_state"),
            "info_text": opening_status.get("info_text"),
            "opening_hours": market_details.get("openingInfo", []),
            "market_type": category.get("marketTypeDisplayName"),
            "has_pickup": service_flags.get("hasPickup"),
            "services": all_services,
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None


class ReweRecallsSensor(CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity):
    """Represents current active product recalls."""

    _attr_icon = "mdi:alert-decagram"
    _attr_native_unit_of_measurement = "recalls"
    _attr_has_entity_name = True
    _attr_name = "Product Recalls"

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}_recalls"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweRecallsSensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    @property
    def native_value(self) -> int | None:
        """Return the number of active product recalls."""
        if not self.coordinator.data:
            return None
        recalls = self.coordinator.data.get("recalls", [])
        return len(recalls)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return list of active recalls with product details and reasons."""
        if not self.coordinator.data:
            return {ATTR_ATTRIBUTION: ATTRIBUTION}

        recalls = self.coordinator.data.get("recalls", [])
        formatted_recalls = []
        for r in recalls:
            formatted_recalls.append(
                {
                    "product": r.get("subjectProduct"),
                    "reason": r.get("subjectReason"),
                    "url": r.get("url"),
                }
            )

        return {
            "recalls": formatted_recalls,
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None


class ReweRecipeOfTheDaySensor(
    CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity
):
    """Represents the REWE recipe of the day."""

    _attr_icon = "mdi:silverware-fork-knife"
    _attr_has_entity_name = True
    _attr_name = "Recipe of the Day"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._attr_unique_id = f"rewe_{self._market_id}_recipe_of_the_day"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )
        _LOGGER.debug(
            "Initialized ReweRecipeOfTheDaySensor for market %s (unique_id: %s)",
            self._market_id,
            self._attr_unique_id,
        )

    @property
    def native_value(self) -> str | None:
        """Return the recipe title."""
        if not self.coordinator.data:
            return None
        recipe_hub = self.coordinator.data.get("recipe_hub", {})
        recipe = recipe_hub.get("recipeOfTheDay", {})
        return recipe.get("title") or "Kein Rezept verfügbar"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return recipe details."""
        if not self.coordinator.data:
            return {ATTR_ATTRIBUTION: ATTRIBUTION}

        recipe_hub = self.coordinator.data.get("recipe_hub", {})
        recipe = recipe_hub.get("recipeOfTheDay", {})

        raw = {
            "recipe_id": recipe.get("id"),
            "detail_url": recipe.get("detailUrl"),
            "image_url": recipe.get("imageUrl"),
            "duration": recipe.get("duration"),
            "difficulty_description": recipe.get("difficultyDescription"),
            "difficulty_level": recipe.get("difficultyLevel"),
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }
        return {k: v for k, v in raw.items() if v is not None}

    @property
    def available(self) -> bool:
        """Return True if coordinator has data (recipe may be empty but sensor is available)."""
        return self.coordinator.data is not None


class ReweActivatedCouponsSensor(
    CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity
):
    """Represents activated REWE Bonus coupons."""

    _attr_icon = "mdi:ticket-confirmation"
    _attr_native_unit_of_measurement = "items"
    _attr_has_entity_name = True
    _attr_name = "Activated Coupons"
    _unrecorded_attributes = frozenset({"coupons"})

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._account_key = coordinator.account_key
        self._attr_unique_id = f"rewe_{self._account_key}_activated_coupons"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._account_key)},
            name="REWE Account (DE)",
            manufacturer="REWE",
            model="REWE Customer Account",
            configuration_url=coordinator.account_configuration_url,
        )

    @property
    def _activated_coupons(self) -> list[dict[str, Any]]:
        if not self.coordinator.data:
            return []
        coupons: list[dict[str, Any]] = self.coordinator.data.get("coupons", [])
        return [c for c in coupons if c.get("activated", False)]

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.data:
            return None
        return len(self._activated_coupons)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        coupons = self._activated_coupons
        return {
            "coupons": coupons,
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None and bool(self.coordinator.user_token)


class ReweAvailableCouponsSensor(
    CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity
):
    """Represents available (non-activated) REWE Bonus coupons."""

    _attr_icon = "mdi:ticket-percent"
    _attr_native_unit_of_measurement = "items"
    _attr_has_entity_name = True
    _attr_name = "Available Coupons"
    _unrecorded_attributes = frozenset({"coupons"})

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._account_key = coordinator.account_key
        self._attr_unique_id = f"rewe_{self._account_key}_available_coupons"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._account_key)},
            name="REWE Account (DE)",
            manufacturer="REWE",
            model="REWE Customer Account",
            configuration_url=coordinator.account_configuration_url,
        )

    @property
    def _available_coupons(self) -> list[dict[str, Any]]:
        if not self.coordinator.data:
            return []
        coupons: list[dict[str, Any]] = self.coordinator.data.get("coupons", [])
        return [c for c in coupons if not c.get("activated", False)]

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.data:
            return None
        return len(self._available_coupons)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        coupons = self._available_coupons
        return {
            "coupons": coupons,
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None and bool(self.coordinator.user_token)


class ReweLastReceiptSensor(CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity):
    """Represents the last REWE purchase receipt."""

    _attr_icon = "mdi:receipt"
    _attr_has_entity_name = True
    _attr_name = "Last Receipt"

    def __init__(self, coordinator: ReweDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._account_key = coordinator.account_key
        self._attr_unique_id = f"rewe_{self._account_key}_last_receipt"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._account_key)},
            name="REWE Account (DE)",
            manufacturer="REWE",
            model="REWE Customer Account",
            configuration_url=coordinator.account_configuration_url,
        )

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.data:
            return None
        receipt = self.coordinator.data.get("last_receipt")
        if not receipt:
            return "Keine Kassenbons"
        total = receipt.get("total")
        currency = receipt.get("currency", "EUR")
        return (
            f"{total} {currency}".strip() if total is not None else "Keine Kassenbons"
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        receipt = data.get("last_receipt") or {}
        return {
            "date": receipt.get("date"),
            "store": receipt.get("store"),
            "total": receipt.get("total"),
            "currency": receipt.get("currency"),
            "articles_count": receipt.get("articles_count"),
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None and bool(self.coordinator.user_token)


class ReweProductFilterSensor(
    CoordinatorEntity[ReweDataUpdateCoordinator], SensorEntity
):
    """Represents a filtered product offer/price sensor."""

    _attr_icon = "mdi:tag-search"
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: ReweDataUpdateCoordinator, product_filter: str
    ) -> None:
        """Initialize the product filter sensor."""
        super().__init__(coordinator)
        self._market_id = coordinator.market_id
        self._product_filter = product_filter
        import re

        clean_slug = (
            re.sub(r"[^a-zA-Z0-9_]+", "_", product_filter.lower()).strip("_") or "item"
        )
        self._attr_unique_id = f"rewe_{self._market_id}_filter_{clean_slug}"
        self._attr_name = f"Filter {product_filter}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._market_id)},
            name=coordinator.config_entry.title,
            manufacturer="REWE",
            model="Market Offers",
            entry_type=None,
            configuration_url=coordinator.configuration_url,
        )

    def _get_matching_offers(self) -> list[dict[str, Any]]:
        """Find matching offers across current discounts."""
        if not self.coordinator.data:
            return []
        discounts: list[dict[str, Any]] = self.coordinator.data.get("discounts", [])
        search_terms = self._product_filter.lower().split()
        matches: list[dict[str, Any]] = []

        for offer in discounts:
            title = str(offer.get("product", "")).lower()
            category = str(offer.get("category", "")).lower()
            base_price = str(offer.get("base_price", "")).lower()
            combined = f"{title} {category} {base_price}"
            if all(term in combined for term in search_terms):
                matches.append(offer)

        return matches

    def _get_regular_products(self) -> list[dict[str, Any]]:
        """Return regular product results from catalog search."""
        if not self.coordinator.data:
            return []
        reg_map = self.coordinator.data.get("regular_products_by_filter", {})
        return reg_map.get(self._product_filter, [])

    @property
    def native_value(self) -> str | None:
        """Return the best price (offer or regular catalog price) or status."""
        matches = self._get_matching_offers()
        if matches:
            best_price = matches[0].get("price")
            return str(best_price) if best_price else "Im Angebot"

        regular = self._get_regular_products()
        if regular:
            reg_price = regular[0].get("price")
            return str(reg_price) if reg_price else "Verfügbar"

        return "Nicht im Angebot"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return attributes for matching offers and regular products."""
        matches = self._get_matching_offers()
        regular = self._get_regular_products()
        is_on_sale = len(matches) > 0

        active_match = matches[0] if is_on_sale else (regular[0] if regular else {})

        return {
            "filter": self._product_filter,
            "on_sale": is_on_sale,
            "is_regular_price": not is_on_sale and len(regular) > 0,
            "match_count": len(matches) if is_on_sale else len(regular),
            "best_price": active_match.get("price"),
            "base_price": active_match.get("base_price"),
            "product_title": active_match.get("product"),
            "category": active_match.get("category"),
            "valid_until": active_match.get("valid_until"),
            "picture_link": active_match.get("picture_link"),
            "matches": matches if is_on_sale else regular,
            ATTR_ATTRIBUTION: ATTRIBUTION,
        }

    @property
    def available(self) -> bool:
        """Return True if coordinator has data."""
        return (
            self.coordinator.last_update_success or self.coordinator.is_data_valid
        ) and self.coordinator.data is not None
