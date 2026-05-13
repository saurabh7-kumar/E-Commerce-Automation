"""Zepto adapter.

NOTE: Quick-commerce sites change their DOM regularly. All selectors and
the location-set step sequence are class constants — patch them here when
Zepto redesigns, no logic changes required.
"""

from __future__ import annotations

import logging
import re

from adapters.base import PlatformAdapter, ProductData

log = logging.getLogger(__name__)


class ZeptoAdapter(PlatformAdapter):
    name = "Zepto"
    priority = 2

    LOCATION_SELECTORS = {
        # Button that opens the address sheet on the home page.
        "open_location_modal": 'button:has-text("Select Location"), [data-testid="address-selector"], button:has-text("Add Address")',
        # Pincode / address input inside the modal.
        "pincode_input": 'input[placeholder*="address" i], input[placeholder*="location" i], input[placeholder*="pincode" i]',
        # First suggestion in the dropdown.
        "first_suggestion": '[role="option"], [data-testid="location-suggestion"], .location-suggestion',
        # Confirm button after a suggestion is selected.
        "confirm_button": 'button:has-text("Confirm Location"), button:has-text("Confirm"), button:has-text("Save")',
        # Banner shown when delivery is not available at the pincode.
        "unserviceable_banner": 'text=/not deliverable|out of service|not available/i',
    }

    PRODUCT_SELECTORS = {
        "title":     'h1, [data-testid="product-name"]',
        "price":     '[data-testid="product-price"], .price, h4:has-text("₹")',
        "mrp":       '[data-testid="product-mrp"], .mrp, span:has-text("₹") >> nth=1',
        "rating":    '[data-testid="product-rating"], .rating',
        "out_of_stock": 'text=/out of stock|notify me|currently unavailable/i',
        "brand":     '[data-testid="product-brand"], .brand',
    }

    # Step sequence for setting location. Kept declarative so it can be
    # reordered or patched without touching method code.
    LOCATION_STEPS = [
        "open_location_modal",
        "pincode_input",
        "first_suggestion",
        "confirm_button",
    ]

    async def set_location(self, page, address: str, pincode: str) -> bool:
        try:
            await page.goto("https://www.zeptonow.com/", wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)

            sels = self.LOCATION_SELECTORS
            # 1. open modal
            try:
                await page.locator(sels["open_location_modal"]).first.click(timeout=5000)
            except Exception:  # noqa: BLE001
                log.debug("zepto: location modal already open or selector missed")

            # 2. type address (Zepto auto-suggests).
            await page.locator(sels["pincode_input"]).first.fill(address, timeout=5000)
            await page.wait_for_timeout(1200)

            # 3. pick first suggestion.
            try:
                await page.locator(sels["first_suggestion"]).first.click(timeout=5000)
            except Exception:  # noqa: BLE001
                log.warning("zepto: no location suggestion appeared")
                return False

            # 4. confirm.
            try:
                await page.locator(sels["confirm_button"]).first.click(timeout=5000)
            except Exception:  # noqa: BLE001
                pass  # some flows auto-confirm

            await page.wait_for_timeout(1500)

            # 5. check unserviceable banner.
            if await page.locator(sels["unserviceable_banner"]).count() > 0:
                log.info("zepto: pincode %s not serviceable", pincode)
                return False
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("zepto.set_location failed: %s", e)
            return False

    async def fetch_product(self, page, url: str) -> ProductData | None:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_timeout(1500)

            sels = self.PRODUCT_SELECTORS

            async def _text(sel: str) -> str:
                try:
                    return (await page.locator(sel).first.inner_text(timeout=3000)).strip()
                except Exception:  # noqa: BLE001
                    return ""

            title = await _text(sels["title"])
            if not title:
                return None

            price_text = await _text(sels["price"])
            mrp_text   = await _text(sels["mrp"])
            rating_txt = await _text(sels["rating"])
            brand      = await _text(sels["brand"])

            out_of_stock = (
                await page.locator(sels["out_of_stock"]).count() > 0
            )

            rating = _parse_rating(rating_txt)

            return ProductData(
                title=title,
                price_paise=self.rupees_to_paise(price_text),
                mrp_paise=self.rupees_to_paise(mrp_text) if mrp_text else None,
                rating=rating,
                in_stock=not out_of_stock,
                url=url,
                platform_name=self.name,
                raw_brand=brand or _brand_from_title(title),
            )
        except Exception as e:  # noqa: BLE001
            log.warning("zepto.fetch_product(%s) failed: %s", url, e)
            return None


def _parse_rating(text: str) -> float | None:
    m = re.search(r"\d+(\.\d+)?", text or "")
    if not m:
        return None
    try:
        val = float(m.group(0))
        if 0.0 <= val <= 5.0:
            return val
    except ValueError:
        pass
    return None


def _brand_from_title(title: str) -> str | None:
    """Best-effort brand extraction from a product title."""
    if not title:
        return None
    return title.split()[0] if title.strip() else None
