"""Pure Python client for REWE Mobile API using curl_cffi and mTLS."""

from __future__ import annotations

import logging
from typing import Any

from curl_cffi import requests

_LOGGER = logging.getLogger(__name__)


class ReweAPIClient:
    """API client that interacts directly with REWE mobile endpoints using mTLS."""

    def __init__(
        self,
        cert_path: str,
        key_path: str,
        cookies: dict[str, str] | None = None,
    ) -> None:
        """Initialize the client with mTLS certificate paths and optional cookies."""
        self.cert_path = cert_path
        self.key_path = key_path
        self.cookies: dict[str, str] = cookies or {}

    def _request(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        suppress_error_log: bool = False,
    ) -> Any:
        """Perform a secure GET request using curl_cffi with mTLS."""
        # User-Agent matching the official REWE Mobile Client
        headers = {
            "User-Agent": "REWE-Mobile-Client/3.17.1.32270 Android/11 Phone/Google_sdk_gphone_x86_64",
            "Accept": "application/json",
            "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
        }

        # Determine static hardcoded endpoint string to avoid any taint flow to logging
        if "service-portfolio" in url:
            log_endpoint = "GET /api/service-portfolio/****"
        elif "stationary-markets/" in url:
            log_endpoint = "GET /api/stationary-markets/{market_id}"
        elif "stationary-markets" in url:
            log_endpoint = "GET /api/stationary-markets"
        elif "recalls" in url:
            log_endpoint = "GET /api/products/recalls"
        elif "recipe-hub" in url:
            log_endpoint = "GET /api/v3/recipe-hub"
        elif "offers" in url:
            log_endpoint = (
                "GET /api/mobile-discounts/v1/stationary/markets/{market_id}/offers"
            )
        else:
            log_endpoint = "GET /api/unknown"

        log_has_params = "yes" if params else "no"

        _LOGGER.debug(
            "Sending GET request: %s (has_params: %s)", log_endpoint, log_has_params
        )
        try:
            response = requests.get(
                url,
                params=params,
                headers=headers,
                cert=(self.cert_path, self.key_path),
                cookies=self.cookies,
                timeout=30.0,
            )
            # Update cookies with any new ones returned in the response
            if response.cookies:
                if hasattr(response.cookies, "get_dict"):
                    self.cookies.update(response.cookies.get_dict())
                else:
                    self.cookies.update(dict(response.cookies))
            _LOGGER.debug(
                "Received response for %s: status_code=%s, content_length=%s",
                log_endpoint,
                response.status_code,
                len(response.content) if response.content else 0,
            )
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            if suppress_error_log:
                _LOGGER.debug("REWE API request failed for %s: %s", log_endpoint, exc)
            else:
                _LOGGER.error("REWE API request failed for %s: %s", log_endpoint, exc)
            raise RuntimeError(f"REWE API request failed: {exc}") from exc

    def market_search(self, query: str) -> list[dict[str, Any]]:
        """Search for REWE markets using ZIP code, city name, or market name."""
        _LOGGER.debug("Searching for market")
        url = "https://mobile-clients-api.rewe.de/api/stationary-markets"
        data = self._request(url, params={"search": query})

        # Return list of found markets
        if isinstance(data, dict):
            # GraphQL structure: data -> marketSearch -> markets
            markets = data.get("data", {}).get("marketSearch", {}).get("markets", [])
            _LOGGER.debug(
                "Market search query '%s' returned %d markets", query, len(markets)
            )
            return markets
        _LOGGER.debug(
            "Market search query '%s' returned empty/invalid response format", query
        )
        return []

    def get_discounts(self, market_id: str) -> dict[str, Any]:
        """Fetch stationary offers (discounts) for the given market ID."""
        _LOGGER.debug("Fetching discounts for market_id: %s", market_id)
        url = f"https://mobile-clients-api.rewe.de/api/stationary-offers/{market_id}"
        data = self._request(url)

        if isinstance(data, dict):
            # GraphQL structure: data -> offers -> current / next
            offers_data = data.get("data", {}).get("offers", {})
            current_week = offers_data.get("current", {})
            categories = current_week.get("categories", [])
            valid_until = current_week.get("untilDate", "")

            next_week = offers_data.get("next", {})
            next_categories = next_week.get("categories", [])
            next_valid_until = next_week.get("untilDate", "")

            # Map to the format returned by the old native library
            parsed_data = {
                "categories": categories,
                "validUntil": valid_until,
                "next_categories": next_categories,
                "next_validUntil": next_valid_until,
            }
            _LOGGER.debug(
                "Discounts parsed successfully for market_id %s: current (%d cats, valid until %s), next (%d cats, valid until %s)",
                market_id,
                len(categories),
                valid_until,
                len(next_categories),
                next_valid_until,
            )
            return parsed_data

        _LOGGER.warning(
            "Discounts request for market_id %s did not return a dictionary", market_id
        )
        return {}

    def get_market_details(self, market_id: str) -> dict[str, Any]:
        """Fetch details (opening hours, address, name) for the given market ID."""
        _LOGGER.debug("Fetching market details for market_id: %s", market_id)
        url = f"https://mobile-clients-api.rewe.de/api/stationary-markets/{market_id}"
        data = self._request(url)

        if isinstance(data, dict):
            return data.get("data", {}).get("market", {})

        _LOGGER.warning(
            "Market details request for market_id %s did not return a dictionary",
            market_id,
        )
        return {}

    def get_recalls(self) -> list[dict[str, Any]]:
        """Fetch active product recalls."""
        _LOGGER.debug("Fetching active product recalls")
        url = "https://mobile-clients-api.rewe.de/api/products/recalls"
        data = self._request(url)

        if isinstance(data, dict):
            return data.get("data", {}).get("productRecalls", {}).get("products", [])

        _LOGGER.warning("Recalls request did not return a dictionary")
        return []

    def get_service_portfolio(self, zip_code: str) -> dict[str, Any]:
        """Fetch service availability for a ZIP code."""
        _LOGGER.debug("Fetching service portfolio")
        url = f"https://mobile-clients-api.rewe.de/api/service-portfolio/{zip_code}"
        data = self._request(url)

        if isinstance(data, dict):
            return data.get("data", {}).get("servicePortfolio", {})

        _LOGGER.warning("Service portfolio request did not return a dictionary")
        return {}

    def get_recipe_hub(self) -> dict[str, Any]:
        """Fetch recipe hub/recipe of the day."""
        _LOGGER.debug("Fetching recipe hub")
        url = "https://mobile-clients-api.rewe.de/api/v3/recipe-hub"
        try:
            data = self._request(url, suppress_error_log=True)
        except Exception as exc:
            _LOGGER.debug("Recipe hub request not available or not authorized: %s", exc)
            return {}

        if isinstance(data, dict):
            return data

        _LOGGER.debug("Recipe hub request did not return a dictionary")
        return {}

    def search_products(
        self, query: str, market_id: str, zip_code: str = ""
    ) -> list[dict[str, Any]]:
        """Search products in REWE catalog for the market (regular prices & offers)."""
        _LOGGER.debug(
            "Searching products for query '%s' at market %s", query, market_id
        )
        url = "https://mobile-clients-api.rewe.de/api/products"
        headers = {
            "User-Agent": "REWE-Mobile-Client/3.17.1.32270 Android/11 Phone/Google_sdk_gphone_x86_64",
            "Accept": "application/json",
            "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
            "rd-service-types": "PICKUP",
            "rd-market-id": market_id,
            "rd-postcode": zip_code or "80331",
        }
        try:
            response = requests.get(
                url,
                params={"query": query},
                headers=headers,
                cert=(self.cert_path, self.key_path),
                cookies=self.cookies,
                timeout=30.0,
            )
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict):
                return data.get("data", {}).get("products", {}).get("products", [])
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Product search failed for '%s': %s", query, exc)
        return []
