> [!WARNING]
> **Deprecated / Replaced by [Grocery Hub (`FaserF/ha-grocery-deals`)](https://github.com/FaserF/ha-grocery-deals)**
>
> All standalone supermarket integrations (`ha-aldi`, `ha-edeka`, `ha-lidl`, `ha-norma`, `ha-penny`, `ha-rewe`) are being consolidated into **[FaserF/ha-grocery-deals](https://github.com/FaserF/ha-grocery-deals)** (Grocery Hub).
> Future bug fixes, API updates, and new features will be implemented **exclusively** in Grocery Hub. Please migrate to `FaserF/ha-grocery-deals` and open new issues or feature requests there.

<!-- readme:header-start -->
<!-- ha-marketplace:exclude-start -->
<p align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=03a9f4&height=200&section=header&text=REWE%20Discounts&fontSize=44&fontColor=ffffff&fontAlignY=40&desc=Rewe%20Discounts%20Homeassistant%20Integration&descAlignY=68&descSize=18" alt="REWE Discounts Banner" width="100%">
</p>
<!-- ha-marketplace:exclude-end -->

# REWE Discounts

<!-- ha-marketplace:exclude-start -->
[![CI](https://github.com/FaserF/ha-rewe/actions/workflows/ci.yml/badge.svg)](https://github.com/FaserF/ha-rewe/actions/workflows/ci.yml)
[![Downloads (Current release)](https://img.shields.io/github/downloads/FaserF/ha-rewe/latest/rewe.zip?label=Downloads%20(Current%20release)&style=flat-square)](https://github.com/FaserF/ha-rewe/releases)
[![GitHub Release](https://img.shields.io/github/v/release/FaserF/ha-rewe?style=flat-square)](https://github.com/FaserF/ha-rewe/releases)
[![License](https://img.shields.io/github/license/FaserF/ha-rewe.svg?style=flat-square)](LICENSE)
[![Home Assistant Marketplace (fka HACS)](https://img.shields.io/badge/HA-Marketplace-blue.svg?style=flat-square)](https://my.home-assistant.io/redirect/marketplace_repository/?repository=FaserF/ha-rewe&category=integration)
[![Add to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=rewe)
[![Documentation](https://img.shields.io/badge/docs-Astro_Starlight-blue.svg?style=flat-square)](https://faserf.github.io/ha-rewe/)
<!-- ha-marketplace:exclude-end -->

Rewe Discounts Homeassistant Integration

## 🧭 Quick Links

| | | | |
| :--- | :--- | :--- | :--- |
| [📖 Docs](https://faserf.github.io/ha-rewe/) | [✨ Features](#-features) | [📦 Installation](#-installation) | [🐛 Issues](https://github.com/FaserF/ha-rewe/issues) |
| [🏠 All HA Projects](https://fabiseitz.de/ha) | [🤝 Contributing](#-contributing) | [❤️ Support](#-support-this-project) | [📄 License](#-license) |
<!-- readme:header-end -->

<!-- readme:docs-start -->
## 📖 Documentation & Guides

> Browse the interactive documentation UI at **[https://faserf.github.io/ha-rewe/](https://faserf.github.io/ha-rewe/)** — featuring full-text search, dark/light mode, configuration guides, and FAQ.

[🛡️ Security](https://faserf.github.io/ha-rewe/security/)
<!-- readme:docs-end -->

<!-- readme:custom-start -->
---

## ✨ Features

- **🛒 Detailed Offers Sensors**:
  - **Offers**: Current week's discounted items count, with attributes detailing titles, base prices, active discount prices, categories, and direct links to product images.
  - **Offers Preview**: Next week's upcoming deals.
  - **Market Status**: Store opening hours, address, and live open/closed status.
  - **Product Recalls**: Active safety recalls for REWE products.
  - **Product Filters**: Custom sensors for tracking specific product searches and their regular shelf prices.
- **⭐ REWE Bonus Point Tracking**:
  - **REWE Bonus**: Displays the count of items in the current week that yield loyalty points/cashback. Attributes list detailed bonus values and types (e.g. points/cents).
  - **REWE Bonus Preview**: Upcoming deals next week that will yield bonus points.
- **🚚 Delivery & Pickup Binary Sensors**:
  - **Delivery Available**: Binary sensor showing if REWE delivery service is supported at your ZIP code (disabled by default).
  - **Pickup Available**: Binary sensor showing if in-store pickup service is supported at your ZIP code (disabled by default).
- **📸 REWE Loyalty Card QR Code Entity (`image`)**:
  - A dynamic 400x400 PNG QR Code entity rendering your REWE Bonus barcode number for scanning directly at the checkout.
- **📱 Dedicated REWE Account Device**:
  - Grouped under a dedicated **REWE Account (DE)** device with direct link to your REWE Bonus web portal. Includes an **Activate All Coupons** button entity.

> [!WARNING]
> **eBons (receipts), Coupons, and Recipe of the Day are currently NOT supported / limited.**
>
> - **eBons & Coupons**: REWE's personal data endpoints (`/api/v1/ebons`, `/api/v1/coupons`) require a proprietary OAuth2 token issued exclusively by the official REWE iOS/Android app — the web session cookie (`rstp`) does **not** grant access to these endpoints.
> - **Recipe of the Day**: REWE's mobile API endpoint for recipes (`/api/v3/recipe-hub`) is protected by strict Akamai bot protection / WAF rules (returning 403 Forbidden). The **Recipe of the Day** sensor is disabled by default and will show `Keine Kassenbons` / `Kein Rezept verfügbar`.

<!-- -->

> [!NOTE]
> **Looking for PENNY (REWE Group)?**
> PENNY operates on separate mobile API endpoints and has its own dedicated integration: **[FaserF/ha-penny](https://github.com/FaserF/ha-penny)** (also aggregated alongside REWE in **[FaserF/ha-grocery-deals](https://github.com/FaserF/ha-grocery-deals)**).

<!-- -->

> [!NOTE]
> **Offers Preview** and **REWE Bonus Preview** show `0` items during the week (Sunday through Friday) and only populate starting on **Saturdays**, because REWE publishes next week's offers and bonus discounts only on Saturdays.

- **🛡️ Rate-Limiting & Anti-Ban Protections**:
  - **First-Fetch Optimisation**: Skips jitter sleep on initial setup so first refresh completes instantly.
  - **Lock Queueing**: A domain-wide lock ensures concurrent updates (e.g., after a reboot) run sequentially.
  - **Random Jitter**: Introduces a 5–30 second delay between requests.
  - **Restart-Resistance**: Saves parsed data to HA storage cache to survive restarts without hitting the API.
  - **Exponential Backoff**: Backs off for up to 24 hours on 403 or 429 errors.
- **⚙️ Device-Based Grouping**:
  - All sensors and button entities are automatically grouped under a main REWE Market device.
  - **Market Visit Button**: The device registry provides a dynamic configuration URL that takes you straight to your specific market's offers page (e.g., `/angebote/zorneding/440421/...`).
- **🎛️ Manual Force Update**:
  - A **Force Update** button entity allows manually triggering an API update on demand (disabled by default to avoid accidental triggers).
- **🔍 Diagnostic Downloads**:
  - Full support for Home Assistant UI Diagnostics. Download complete configurations with API keys, cert paths, and session tokens automatically redacted.

## 🔌 Recommended Hardware & Ecosystem Links

| Device / Service | Integration Use Case | Link |
| :--- | :--- | :--- |
| **Home Assistant Green & Official Hardware** | Recommended hardware foundation for local Home Assistant integrations | [Official Device Page →](https://fabiseitz.de/go/ha-hardware) |
| **Home Assistant Connect ZBT-1 (Zigbee / Thread)** | Local Zigbee2MQTT, ZHA & Matter-over-Thread wireless mesh | [Official Device Page →](https://fabiseitz.de/go/ha-zigbee) |

<!-- ha-marketplace:exclude-start -->
## ⚙️ Configuration

1. Navigate to **Settings > Devices & Services** in Home Assistant.
2. Click **Add Integration** and search for **REWE Discounts**.

3. Enter your ZIP code or city name to search for nearby REWE markets.
4. Select your specific market from the dropdown list.
5. Submit to create the device and entities.

## 🔐 REWE Bonus & Account Login *(optional)*

Connecting your REWE customer account currently enables **one** additional feature:

- **📸 REWE Bonus Loyalty Card QR Code**: Displays a live, scannable QR Code entity on your Home Assistant dashboard for scanning at the store checkout.

> [!WARNING]
> **Current Limitations — eBons & Coupons**
>
> Despite simulating the official REWE Mobile App via mTLS client certificates, REWE's personal data endpoints are protected by a second layer of authentication:
>
> - **eBons (receipts)** (`/api/v1/ebons`) and **Coupons** (`/api/v1/coupons`) require a proprietary, user-specific OAuth2 token that is only issued by the official REWE iOS/Android App — it is **not** the `rstp` web session cookie.
> - The mTLS certificates bundled with this integration only authenticate the *client app identity*, not the *logged-in user*.
> - Until a compatible token exchange endpoint is discovered, the `Activated Coupons`, `Available Coupons`, and `Last Receipt` sensors will always show `0 items` / `Keine Kassenbons`.

Without account credentials, the integration operates in public mode and fetches weekly offers and market details.

---

### Option 1: Loyalty Card Barcode Only *(simplest — 10 seconds)*

If you only want the **Checkout QR Code**:

1. Open the official **REWE App** or check your physical **REWE Bonus Card**.
2. Copy the **13-digit barcode number** (under the barcode on your physical card or in the app under *REWE Bonus*).
3. In Home Assistant, go to **Settings > Devices & Services > REWE Discounts > Options**.
4. Select **Configure REWE Bonus / Customer Account**.
5. Paste your barcode number into **REWE Bonus Card Barcode Number**.
6. Submit. A new **Loyalty Card QR Code (`image`)** entity appears under the **REWE Account (DE)** device.

---

### Option 2: Session Token *(currently no additional benefit)*

A Session Token field exists in the integration for future use. At this time it does **not** unlock eBons or Coupons (see limitation above). You can skip this step.

<details>
<summary>How to extract the <code>rstp</code> cookie anyway (for future use / debugging)</summary>

1. Open [www.rewe.de](https://www.rewe.de) in your browser and log in.
2. Press **F12** → **Application** tab (Chrome/Edge) or **Storage** tab (Firefox).
3. Under **Cookies** → `https://www.rewe.de`, find the cookie named **`rstp`**.
4. Copy its full value (`eyJ...`) and paste it as Session Token in Home Assistant.

</details>

---

## 🛠️ Options Flow & Account Features

You can easily configure or update the integration at any time:

1. Go to **Settings > Devices & Services > REWE Discounts**.
2. Click **Configure** (Options).
3. Choose an action:
   - **⚙️ Save settings**: Update update interval (1–24 hours) and configure **Product Search Filters** (tracking regular assortment prices).
   - **💳 Configure REWE Bonus / Customer Account**: Add or update your Loyalty Card number, Session Token, or Auto-Activation preference.
   - **🚪 Log out / Remove Account Data**: Clears account credentials and removes the Account Device.

## 🃏 Lovelace Cards

The community has built dedicated cards to display REWE discounts beautifully in your dashboard.

### Custom Discounts Card

A dedicated Lovelace card maintained by the community:

---

## 🧑‍💻 Development

### Ruff Linter

Ensure formatting and import order matches:

```bash
ruff check . --fix
```

### Type Checking

Ensure all files pass strict type checking:

```bash
mypy .
```

## 💖 Credits & Acknowledgements

This integration relies on reverse-engineering work and community research from the following projects:

- **[ByteSizedMarius/rewerse-engineering](https://github.com/ByteSizedMarius/rewerse-engineering)**: For mapping out the REWE mobile API and providing Go/Python wrappers.
- **[foo-git/rewe-discounts](https://github.com/foo-git/rewe-discounts)**: For GraphQL endpoint structures and headers.
- **[torbenpfohl/rewe-discounts](https://github.com/torbenpfohl/rewe-discounts)**: For certificate extraction documentation.
<!-- readme:custom-end -->

<!-- readme:install-start -->
<!-- ha-marketplace:exclude-start -->
## 📦 Installation

### Home Assistant Marketplace (fka HACS) (Recommended)

1. Open **Home Assistant Marketplace** (or **HACS**) in Home Assistant.
2. Search for **ha-rewe** (or add `https://github.com/FaserF/ha-rewe` as a custom repository).
3. Download the integration and restart Home Assistant.
4. Add the integration via **Settings → Devices & Services → Add Integration** (`rewe`).

> 💡 **Browse all FaserF Home Assistant integrations & add-ons:** [https://fabiseitz.de/ha](https://fabiseitz.de/ha)

<!-- ha-marketplace:exclude-end -->
<!-- readme:install-end -->

<!-- readme:support-start -->
## ❤️ Support This Project

> I maintain this project in my **free time** — bug hunting, new features, and testing on real hardware. Every donation helps keep open-source projects independent and 100% free.

<div align="center">

[![GitHub Sponsors](https://img.shields.io/badge/Sponsor%20on-GitHub-%23EA4AAA?style=for-the-badge&logo=github-sponsors&logoColor=white)](https://github.com/sponsors/FaserF)&nbsp;&nbsp;
[![PayPal](https://img.shields.io/badge/Donate%20via-PayPal-%2300457C?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/FaserF)

</div>

More sponsorship options: [https://github.com/sponsors/FaserF](https://github.com/sponsors/FaserF)
<!-- readme:support-end -->

<!-- readme:footer-start -->
## 🤖 Autonomous Agent Commands

Interact with `faserf-hermes-agent[bot]` in issues and pull requests:

- `@faserf-hermes-agent review` — Request an on-demand automated code review.
- `@faserf-hermes-agent resolve` — Request autonomous investigation and bugfix PR generation.
- `@faserf-hermes-agent help` — Display supported commands and capabilities.

## 🤝 Contributing

Contributions, issues, and feature requests are welcome via the [issues page](https://github.com/FaserF/ha-rewe/issues).

## 📄 License

Distributed under the [MIT License](LICENSE).
<!-- readme:footer-end -->
