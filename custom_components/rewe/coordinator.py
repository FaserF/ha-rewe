"""Data Update Coordinator for the REWE Discounts integration.

Fetches weekly offer data from REWE's mobile API via the `rewerse` library,
which handles mTLS authentication using client certificates bundled with this
integration (extracted from the REWE Android APK).

Anti-ban strategies (ported from ha-kadermanager):
- Random jitter delay (5–30 s) before each request
- Domain-wide asyncio.Lock to serialise concurrent fetches
- Exponential backoff on 403/429 (2 h per failure, max 24 h)
- Restart-resistance: last_success persisted via HA Storage
- Rotates User-Agent for curl_cffi impersonation
"""

from __future__ import annotations

import asyncio
import inspect
import io
import logging
import os
import random
import re
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import storage
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

REWE_LATEST_ZIP_URL = (
    "https://github.com/FaserF/ha-rewe/releases/latest/download/rewe.zip"
)

from .api import ReweAPIClient
from .const import (
    ATTR_BASE_PRICE,
    ATTR_CATEGORY,
    ATTR_DISCOUNT_PRICE,
    ATTR_DISCOUNT_TITLE,
    ATTR_PICTURE,
    ATTR_VALID_DATE,
    CERT_RELATIVE_PATH,
    CONF_AUTO_ACTIVATE_COUPONS,
    CONF_CARD_NUMBER,
    CONF_MARKET_ID,
    CONF_PRODUCT_FILTERS,
    CONF_REFRESH_TOKEN,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    ISSUE_ID_CONNECTION,
    ISSUE_ID_NO_CERTS,
    KEY_RELATIVE_PATH,
    MIN_UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

_SUPPORTS_ISSUE_CONFIG_ENTRY_ID = (
    "config_entry_id" in inspect.signature(ir.async_create_issue).parameters
)


def _dispatch_on_loop(hass: HomeAssistant, fn: Any) -> None:
    """Invoke ``fn`` immediately on the event loop or schedule thread-safely."""
    loop = getattr(hass, "loop", None)
    loop_thread_id = getattr(loop, "_thread_id", None) if loop is not None else None
    if loop is None or (
        loop_thread_id is not None and threading.get_ident() == loop_thread_id
    ):
        fn()
        return
    if hasattr(loop, "call_soon_threadsafe"):
        loop.call_soon_threadsafe(fn)
    else:
        hass.add_job(fn)


def _async_create_issue(
    hass: HomeAssistant,
    domain: str,
    issue_id: str,
    *,
    config_entry_id: str | None = None,
    **kwargs: Any,
) -> None:
    """Create a repair issue thread-safely, compatible with HA <2026.12 and 2026.12+."""
    if _SUPPORTS_ISSUE_CONFIG_ENTRY_ID and config_entry_id is not None:
        kwargs["config_entry_id"] = config_entry_id
    _dispatch_on_loop(
        hass,
        lambda: ir.async_create_issue(hass, domain, issue_id, **kwargs),
    )


def _async_delete_issue(hass: HomeAssistant, domain: str, issue_id: str) -> None:
    """Delete a repair issue thread-safely."""
    _dispatch_on_loop(hass, lambda: ir.async_delete_issue(hass, domain, issue_id))


# curl_cffi impersonation profiles to rotate for anti-fingerprinting
_IMPERSONATE_PROFILES = [
    "chrome",
    "chrome110",
    "chrome120",
    "chrome124",
    "edge99",
    "edge101",
]


class ReweDataUpdateCoordinator(DataUpdateCoordinator):
    """Manage fetching REWE offer data from the mobile API."""

    config_entry: config_entries.ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: config_entries.ConfigEntry) -> None:
        config = {**entry.data, **entry.options}
        self.market_id: str = config[CONF_MARKET_ID]
        self.card_number: str | None = config.get(CONF_CARD_NUMBER)
        self.user_token: str | None = config.get(CONF_REFRESH_TOKEN)
        self.auto_activate_coupons: bool = config.get(CONF_AUTO_ACTIVATE_COUPONS, False)
        self.product_filters: list[str] = config.get(CONF_PRODUCT_FILTERS, [])
        self.config_entry = entry

        self.account_key = f"account_de_{self.market_id}"
        self.account_configuration_url = "https://www.rewe.de/service/rewe-bonus/"

        # Anti-ban state
        self._backoff_until: datetime | None = None
        self._consecutive_failures: int = 0
        self._last_success: datetime | None = None
        self._issue_created: bool = False
        self._force_update: bool = False
        self._cookies: dict[str, str] = dict(entry.data.get("cookies", {}))

        # HA persistent storage for restart-resistance
        self.store: storage.Store = storage.Store(hass, 1, f"{DOMAIN}_{self.market_id}")

        # Cert paths (bundled with the integration)
        component_dir = Path(__file__).parent
        self._cert_path = str(component_dir / CERT_RELATIVE_PATH)
        self._key_path = str(component_dir / KEY_RELATIVE_PATH)

        interval_hours = max(
            MIN_UPDATE_INTERVAL,
            config.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
        if interval_hours < MIN_UPDATE_INTERVAL:
            _LOGGER.warning(
                "Update interval %d h is below minimum %d h; enforcing minimum",
                interval_hours,
                MIN_UPDATE_INTERVAL,
            )
            interval_hours = MIN_UPDATE_INTERVAL
        interval_minutes = interval_hours * 60

        _LOGGER.debug(
            "Initializing REWE update coordinator for market %s (interval: %d h)",
            self.market_id,
            interval_hours,
        )

        # Construct configuration URL dynamically
        city = entry.data.get("city")
        street = entry.data.get("street")
        name = entry.data.get("name", "REWE Markt")

        if city and street:

            def _slugify(text: str) -> str:
                text = text.lower()
                text = (
                    text.replace("\u00e4", "ae")
                    .replace("\u00f6", "oe")
                    .replace("\u00fc", "ue")
                    .replace("\u00df", "ss")
                )
                text = re.sub(r"[^a-z0-9\s-]", "", text)
                text = re.sub(r"[\s-]+", "-", text)
                return text.strip("-")

            city_slug = _slugify(city)
            name_slug = _slugify(name)
            street_slug = _slugify(street)
            self.configuration_url = f"https://www.rewe.de/angebote/{city_slug}/{self.market_id}/{name_slug}-{street_slug}/"
        else:
            self.configuration_url = (
                f"https://www.rewe.de/angebote/?marketId={self.market_id}"
            )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"REWE {self.market_id}",
            update_interval=timedelta(minutes=interval_minutes),
        )

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    @property
    def is_data_valid(self) -> bool:
        """Return True if cached data is still valid for the current week (until Sunday 23:59:59)."""
        if not self.data:
            return False

        now = dt_util.now()
        current_monday = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if self._last_success and self._last_success >= current_monday:
            return True

        valid_until = self.data.get("valid_until")
        if valid_until:
            try:
                val_date = dt_util.parse_date(str(valid_until).split("T")[0])
                if val_date and val_date >= now.date():
                    return True
            except Exception:  # noqa: BLE001
                pass

        return False

    async def async_load_cache(self) -> None:
        """Load cached data from HA storage (restart-resistance)."""
        _LOGGER.debug(
            "Attempting to load cached REWE data for market %s", self.market_id
        )
        cache = await self.store.async_load()
        if cache:
            # Load stored cookies if present
            if "cookies" in cache and isinstance(cache["cookies"], dict):
                self._cookies = cache["cookies"]

            # Validate cache schema – discard stale cache if mandatory keys are missing.
            # This handles cases where data-key renames would otherwise serve zeros.
            required_keys = {
                "discounts",
                "bonus_discounts",
                "valid_until",
                "market_details",
                "recalls",
                "service_portfolio",
                "recipe_hub",
                "regular_products_by_filter",
            }
            if not required_keys.issubset(cache.keys()):
                _LOGGER.info(
                    "REWE cache for market %s is outdated (missing keys: %s) – discarding",
                    self.market_id,
                    required_keys - cache.keys(),
                )
                await self.store.async_remove()
                return

            # Check if all current product filters are present in cached regular_products_by_filter
            cached_filters = set(cache.get("regular_products_by_filter", {}).keys())
            current_configured_filters = {
                f.strip() for f in self.product_filters if f.strip()
            }
            if not current_configured_filters.issubset(cached_filters):
                _LOGGER.info(
                    "REWE cache missing newly configured filters (%s) – triggering refresh",
                    current_configured_filters - cached_filters,
                )
                self._force_update = True

            _LOGGER.debug(
                "Successfully loaded cached REWE data for market %s", self.market_id
            )
            self.data = cache
            if "last_success" in cache:
                try:
                    self._last_success = dt_util.parse_datetime(cache["last_success"])
                    _LOGGER.debug(
                        "Loaded last success timestamp from cache: %s",
                        self._last_success,
                    )
                except (ValueError, TypeError):
                    self._last_success = None
        else:
            _LOGGER.debug("No cached REWE data found for market %s", self.market_id)

    # ------------------------------------------------------------------
    # Core update loop
    # ------------------------------------------------------------------

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch new offer data – called by DataUpdateCoordinator on schedule."""
        _LOGGER.debug(
            "Starting REWE update cycle for market %s (force_update=%s)",
            self.market_id,
            self._force_update,
        )

        # Backoff guard
        if (
            not self._force_update
            and self._backoff_until
            and dt_util.now() < self._backoff_until
        ):
            _LOGGER.debug(
                "Skipping REWE update for market %s – backoff active until %s",
                self.market_id,
                self._backoff_until,
            )
            raise UpdateFailed(
                f"REWE API update blocked by backoff until {self._backoff_until}"
            )

        # Restart-resistance: skip if last fetch was very recent
        if not self._force_update and self._last_success is not None:
            time_since = dt_util.now() - self._last_success
            effective_interval = self.update_interval or timedelta(
                hours=DEFAULT_UPDATE_INTERVAL
            )
            if time_since < (effective_interval - timedelta(minutes=5)):
                _LOGGER.info(
                    "Skipping REWE update for market %s: last success was %d min ago "
                    "(interval %d min)",
                    self.market_id,
                    int(time_since.total_seconds() / 60),
                    int(effective_interval.total_seconds() / 60),
                )
                return self.data

        try:
            # Domain-wide lock: prevents multiple REWE entries from hitting the
            # API simultaneously (e.g., after HA reboot).
            domain_data = self.hass.data.setdefault(DOMAIN, {})
            fetch_lock: asyncio.Lock = domain_data.setdefault(
                "fetch_lock", asyncio.Lock()
            )

            _LOGGER.debug(
                "REWE market %s: requesting domain-wide fetch lock",
                self.market_id,
            )
            async with fetch_lock:
                _LOGGER.debug(
                    "REWE market %s: acquired domain-wide fetch lock",
                    self.market_id,
                )
                is_first_fetch = self._last_success is None
                if not self._force_update and not is_first_fetch:
                    jitter = random.uniform(5.0, 30.0)
                    _LOGGER.debug(
                        "REWE market %s: waiting %.1f s jitter before fetch to prevent rate limits",
                        self.market_id,
                        jitter,
                    )
                    await asyncio.sleep(jitter)
                elif is_first_fetch:
                    _LOGGER.debug(
                        "REWE market %s: first fetch – skipping jitter",
                        self.market_id,
                    )
                else:
                    _LOGGER.info(
                        "REWE market %s: forced update, skipping jitter",
                        self.market_id,
                    )
                    self._force_update = False

                _LOGGER.debug(
                    "REWE market %s: initiating API call via executor job",
                    self.market_id,
                )
                await self._async_ensure_certs()
                async with asyncio.timeout(90):
                    existing_cookies = self._cookies
                    data, new_cookies = await self.hass.async_add_executor_job(
                        self._fetch_offers_sync, existing_cookies
                    )

            _LOGGER.debug(
                "REWE market %s: fetch completed, updating success metadata",
                self.market_id,
            )
            self._last_success = dt_util.now()
            self._consecutive_failures = 0
            self._cookies = new_cookies
            data["last_success"] = self._last_success.isoformat()
            data["cookies"] = new_cookies
            await self.store.async_save(data)

            # Clear any active repair issue (always delete so issues persisted across restarts clear on recovery)
            _async_delete_issue(self.hass, DOMAIN, ISSUE_ID_CONNECTION)
            self._issue_created = False

            return data

        except Exception as err:
            self._consecutive_failures += 1
            _LOGGER.warning(
                "REWE market %s: fetch attempt failed (consecutive failures: %d). Error: %s",
                self.market_id,
                self._consecutive_failures,
                err,
            )

            # Raise a HA Repair issue if we haven't succeeded in 24 h
            if (
                self._last_success
                and (dt_util.now() - self._last_success) > timedelta(hours=24)
                and not self._issue_created
            ):
                _LOGGER.warning(
                    "REWE market %s: creating connection repair issue as no updates succeeded in 24 hours",
                    self.market_id,
                )
                _async_create_issue(
                    self.hass,
                    DOMAIN,
                    ISSUE_ID_CONNECTION,
                    config_entry_id=self.config_entry.entry_id
                    if self.config_entry
                    else None,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="connection_error",
                    learn_more_url="https://github.com/FaserF/ha-rewe/issues",
                )
                self._issue_created = True

            # Exponential backoff on rate-limit / blocked responses
            status = getattr(err, "status", None)
            err_str = str(err).lower()
            if status in (403, 429) or "403" in err_str or "429" in err_str:
                backoff_hours = min(24, self._consecutive_failures * 2)
                self._backoff_until = dt_util.now() + timedelta(hours=backoff_hours)
                _LOGGER.error(
                    "REWE market %s: rate-limited / blocked. Backing off %d h.",
                    self.market_id,
                    backoff_hours,
                )
            else:
                backoff_minutes = min(240, self._consecutive_failures * 30)
                self._backoff_until = dt_util.now() + timedelta(minutes=backoff_minutes)
                _LOGGER.error(
                    "REWE market %s: fetch error (failure #%d). Backing off %d min. "
                    "Error: %s",
                    self.market_id,
                    self._consecutive_failures,
                    backoff_minutes,
                    err,
                )

            raise UpdateFailed(
                f"Error fetching REWE offers for market {self.market_id}: {err}"
            ) from err

    # ------------------------------------------------------------------
    # Synchronous fetch (runs in executor thread)
    # ------------------------------------------------------------------

    async def _async_ensure_certs(self) -> None:
        """Auto-download mTLS certs from the latest GitHub release zip if missing."""
        if os.path.exists(self._cert_path) and os.path.exists(self._key_path):
            return
        _LOGGER.info(
            "REWE market %s: local mTLS certs missing; attempting download from latest release",
            self.market_id,
        )
        try:
            session = async_get_clientsession(self.hass)
            async with asyncio.timeout(20):
                async with session.get(REWE_LATEST_ZIP_URL) as resp:
                    if resp.status != 200:
                        _LOGGER.warning(
                            "REWE cert bootstrap download returned HTTP %s", resp.status
                        )
                        return
                    payload = await resp.read()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.warning("REWE cert bootstrap download failed: %s", err)
            return

        def _extract(raw: bytes) -> bool:
            target_dir = Path(self._cert_path).parent
            target_dir.mkdir(parents=True, exist_ok=True)
            extracted_cert = False
            extracted_key = False
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                names = set(zf.namelist())
                if "certs/client.pem" in names:
                    Path(self._cert_path).write_bytes(zf.read("certs/client.pem"))
                    extracted_cert = True
                for key_cand in ("certs/client.key", "certs/private.pem"):
                    if key_cand in names:
                        Path(self._key_path).write_bytes(zf.read(key_cand))
                        extracted_key = True
                        break
            return extracted_cert and extracted_key

        try:
            ok = await self.hass.async_add_executor_job(_extract, payload)
        except (zipfile.BadZipFile, OSError) as err:
            _LOGGER.warning("REWE cert bootstrap extraction failed: %s", err)
            return
        if ok:
            _LOGGER.info(
                "REWE market %s: bootstrapped mTLS certs from latest release",
                self.market_id,
            )
        else:
            _LOGGER.warning(
                "REWE market %s: latest release archive did not contain certs/client.pem & certs/client.key",
                self.market_id,
            )

    def _fetch_offers_sync(
        self, cookies: dict[str, str]
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Fetch and parse REWE offers using ReweAPIClient + mTLS certs."""
        _LOGGER.debug(
            "REWE market %s: starting synchronous fetch sequence", self.market_id
        )
        self._check_certs()

        try:
            _LOGGER.debug(
                "REWE market %s: initializing ReweAPIClient with cert_path=%s, key_path=%s",
                self.market_id,
                self._cert_path,
                self._key_path,
            )
            client = ReweAPIClient(
                cert_path=self._cert_path,
                key_path=self._key_path,
                cookies=cookies,
            )
            raw = client.get_discounts(self.market_id)

            # Fetch market details (opening hours, address, name)
            try:
                market_details = client.get_market_details(self.market_id)
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning(
                    "Could not fetch market details for market %s: %s",
                    self.market_id,
                    e,
                )
                market_details = {}

            zip_code = self.config_entry.data.get("zipCode")
            if not zip_code and market_details:
                zip_code = market_details.get("zipCode")

            # Fetch active recalls
            try:
                recalls = client.get_recalls()
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("Could not fetch REWE recalls: %s", e)
                recalls = []

            # Fetch service portfolio
            service_portfolio = {}
            if zip_code:
                try:
                    service_portfolio = client.get_service_portfolio(str(zip_code))
                except Exception as e:  # noqa: BLE001
                    _LOGGER.warning("Could not fetch service portfolio: %s", e)

            # Fetch recipe of the day
            try:
                recipe_hub = client.get_recipe_hub()
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("Could not fetch recipe hub: %s", e)
                recipe_hub = {}

            # Fetch regular products for product filters if configured
            regular_products_by_filter: dict[str, list[dict[str, Any]]] = {}
            for pfilter in self.product_filters:
                if pfilter.strip():
                    try:
                        p_results = client.search_products(
                            pfilter.strip(), self.market_id, str(zip_code or "")
                        )
                        parsed_prods: list[dict[str, Any]] = []
                        for prod in p_results:
                            listing = prod.get("listing", {})
                            price_cents = listing.get("currentRetailPrice")
                            price_formatted = (
                                f"{price_cents / 100:.2f} €".replace(".", ",")
                                if price_cents is not None
                                else ""
                            )
                            parsed_prods.append(
                                {
                                    ATTR_DISCOUNT_TITLE: prod.get("title", ""),
                                    ATTR_DISCOUNT_PRICE: price_formatted,
                                    ATTR_BASE_PRICE: listing.get("grammage", ""),
                                    ATTR_PICTURE: prod.get("imageURL"),
                                    ATTR_VALID_DATE: None,
                                    ATTR_CATEGORY: "Reguläres Sortiment",
                                    "is_regular_price": True,
                                }
                            )
                        regular_products_by_filter[pfilter.strip()] = parsed_prods
                    except Exception as e:  # noqa: BLE001
                        _LOGGER.warning("Could not search product '%s': %s", pfilter, e)

        except Exception as exc:
            raise RuntimeError(
                f"ReweAPIClient.get_discounts failed for market {self.market_id}: {exc}"
            ) from exc

        parsed = self._parse_discounts(raw)
        parsed["market_details"] = market_details
        parsed["recalls"] = recalls
        parsed["service_portfolio"] = service_portfolio
        parsed["recipe_hub"] = recipe_hub
        parsed["regular_products_by_filter"] = regular_products_by_filter
        parsed.setdefault("coupons", [])
        parsed.setdefault("last_receipt", {})
        cookies = client.cookies if isinstance(client.cookies, dict) else {}
        return parsed, cookies

    def _check_certs(self) -> None:
        """Raise a clear error if cert files are missing."""
        _LOGGER.debug(
            "REWE market %s: checking certificate presence at paths: cert=%s, key=%s",
            self.market_id,
            self._cert_path,
            self._key_path,
        )
        missing = []
        if not os.path.exists(self._cert_path):
            missing.append(self._cert_path)
        if not os.path.exists(self._key_path):
            missing.append(self._key_path)

        if missing:
            _LOGGER.error(
                "REWE market %s: missing certificate files: %s",
                self.market_id,
                missing,
            )
            # Create a HA Repair issue
            try:

                @callback
                def _create_issue() -> None:
                    _async_create_issue(
                        self.hass,
                        DOMAIN,
                        ISSUE_ID_NO_CERTS,
                        config_entry_id=self.config_entry.entry_id
                        if self.config_entry
                        else None,
                        is_fixable=False,
                        severity=ir.IssueSeverity.ERROR,
                        translation_key="missing_certificates",
                        learn_more_url="https://github.com/FaserF/ha-rewe#certificates",
                    )

                self.hass.add_job(_create_issue)
            except Exception as e:  # noqa: BLE001
                _LOGGER.error(
                    "Failed to create missing certificate repair issue: %s", e
                )

            raise RuntimeError(
                f"REWE mTLS certificate files not found: {missing}. "
                "Please reinstall the integration from HACS to get the latest "
                "certificate bundle, or see the README for manual extraction steps."
            )

        # Clear any stale missing_certificates repair once both files are present
        _async_delete_issue(self.hass, DOMAIN, ISSUE_ID_NO_CERTS)

    # ------------------------------------------------------------------
    # Data parsing
    # ------------------------------------------------------------------

    def _parse_discounts(self, raw: dict | list) -> dict[str, Any]:
        """Parse the rewerse get_discounts response into HA-friendly format."""
        discounts: list[dict[str, Any]] = []
        bonus_discounts: list[dict[str, Any]] = []
        offers_valid_date: str | None = None
        next_discounts: list[dict[str, Any]] = []
        next_bonus_discounts: list[dict[str, Any]] = []
        next_valid_date: str | None = None

        if isinstance(raw, dict):
            # Parse current week
            until_ts = raw.get("untilDate") or raw.get("validUntil")
            if until_ts:
                offers_valid_date = self._parse_date_field(until_ts)
            categories = raw.get("categories", [])
            discounts = self._parse_categories(
                categories, offers_valid_date, include_bonus=False
            )
            bonus_discounts = self._parse_categories(
                categories, offers_valid_date, include_bonus=True
            )

            # Parse next week if available
            next_until_ts = raw.get("next_validUntil")
            if next_until_ts:
                next_valid_date = self._parse_date_field(next_until_ts)
            next_categories = raw.get("next_categories", [])
            next_discounts = self._parse_categories(
                next_categories, next_valid_date, include_bonus=False
            )
            next_bonus_discounts = self._parse_categories(
                next_categories, next_valid_date, include_bonus=True
            )
        elif isinstance(raw, list):
            discounts = self._parse_categories(raw, None, include_bonus=False)
            bonus_discounts = self._parse_categories(raw, None, include_bonus=True)

        _LOGGER.debug(
            "REWE market %s: parsed %d current offers (%d bonus), %d next offers (%d bonus)",
            self.market_id,
            len(discounts),
            len(bonus_discounts),
            len(next_discounts),
            len(next_bonus_discounts),
        )

        return {
            "discounts": discounts,
            "bonus_discounts": bonus_discounts,
            "valid_until": offers_valid_date,
            "next_discounts": next_discounts,
            "next_bonus_discounts": next_bonus_discounts,
            "next_valid_until": next_valid_date,
            "market_id": self.market_id,
        }

    def _parse_date_field(self, value: Any) -> str | None:
        """Parse timestamp/string into YYYY-MM-DD string."""
        if isinstance(value, (int, float)):
            try:
                return time.strftime("%Y-%m-%d", time.localtime(value / 1000))
            except Exception:  # noqa: BLE001
                return None
        if isinstance(value, str):
            if "-" in value:
                return value.split("T")[0]
            try:
                return time.strftime("%Y-%m-%d", time.localtime(int(value) / 1000))
            except Exception:  # noqa: BLE001
                return None
        return None

    def _parse_categories(
        self,
        categories: list,
        offers_valid_date: str | None,
        include_bonus: bool = False,
    ) -> list[dict[str, Any]]:
        """Parse categories into a list of offers.

        REWE Bonus offers are NOT in a dedicated category – they live across all
        categories and are identified by the presence of a ``loyaltyBonus`` field
        on the individual offer object.
        """

        def _clean(s: str) -> str:
            return s.replace("\n", " ").replace("\u2028", " ").strip()

        discounts: list[dict[str, Any]] = []
        for category in categories:
            cat_title = category.get("title", "Unbekannt")

            for item in category.get("offers", []):
                try:
                    is_bonus = bool(item.get("loyaltyBonus"))
                    if is_bonus != include_bonus:
                        continue

                    # Skip banner / decorative elements (e.g. cellType == 'MOOD')
                    if item.get("cellType") == "MOOD":
                        continue

                    # Check for nested 'product' object schema (used in some markets e.g. REWE Center)
                    prod_obj = (
                        item.get("product")
                        if isinstance(item.get("product"), dict)
                        else None
                    )

                    raw_title = (
                        (prod_obj.get("title") if prod_obj else None)
                        or item.get("title")
                        or ""
                    )
                    raw_subtitle = item.get("subtitle") or ""

                    title = _clean(str(raw_title))
                    subtitle = _clean(str(raw_subtitle))

                    # REWE API variant: title empty, product info is in subtitle.
                    # Swap so that the product name ends up in ATTR_DISCOUNT_TITLE.
                    if not title and subtitle:
                        title, subtitle = subtitle, title

                    # Skip empty items where neither title nor subtitle exist
                    if not title:
                        continue

                    price_data = item.get("priceData", {})
                    price = ""
                    if isinstance(price_data, dict):
                        # Try multiple known price field names
                        price = (
                            price_data.get("price")
                            or price_data.get("formattedPrice")
                            or price_data.get("regularPrice")
                            or ""
                        )
                    elif price_data:
                        price = str(price_data)

                    # Check nested product listing for currentRetailPrice in cents (e.g. 699 -> "6,99 €")
                    if not price and prod_obj:
                        listing = prod_obj.get("listing") or {}
                        raw_cents = listing.get("currentRetailPrice")
                        if isinstance(raw_cents, (int, float)) and raw_cents > 0:
                            price = f"{raw_cents / 100:.2f} €".replace(".", ",")

                    # REWE API variant: price may also live at top-level "price" key
                    if not price:
                        top_price = item.get("price")
                        if isinstance(top_price, (int, float)):
                            price = f"{top_price / 100:.2f} €".replace(".", ",")
                        elif top_price:
                            price = str(top_price)

                    # Per-offer valid date (fallback to global)
                    item_valid = offers_valid_date
                    item_until = item.get("validUntil") or item.get("untilDate")
                    if item_until:
                        item_valid = self._parse_date_field(item_until)

                    # Images: check item.images, item.imageURL, and prod_obj.imageURL
                    images = item.get("images", [])
                    image_url = None
                    if images and isinstance(images, list):
                        image_url = images[0]
                    elif item.get("imageURL"):
                        image_url = item.get("imageURL")
                    elif prod_obj and prod_obj.get("imageURL"):
                        image_url = prod_obj.get("imageURL")

                    # REWE Bonus points / cents
                    loyalty = item.get("loyaltyBonus") or (
                        prod_obj.get("listing", {}).get("loyaltyBonus")
                        if prod_obj
                        else None
                    )
                    loyalty_value: int | None = None
                    loyalty_type: str | None = None
                    if isinstance(loyalty, dict):
                        loyalty_value = loyalty.get("bonusValue")
                        loyalty_type = loyalty.get("bonusType")

                    entry: dict[str, Any] = {
                        ATTR_DISCOUNT_TITLE: title,
                        ATTR_DISCOUNT_PRICE: price,
                        ATTR_BASE_PRICE: subtitle,
                        ATTR_PICTURE: image_url,
                        ATTR_VALID_DATE: item_valid,
                        ATTR_CATEGORY: cat_title,
                    }
                    if loyalty_value is not None:
                        entry["loyalty_bonus_value"] = loyalty_value
                        entry["loyalty_bonus_type"] = loyalty_type

                    discounts.append(entry)
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.debug("Skipping malformed offer item: %s – %s", item, exc)
        return discounts
