"""Swiggy Instamart adapter. Selectors/flow are class constants."""

from __future__ import annotations

import logging
import re

from adapters.base import PlatformAdapter, ProductData

log = logging.getLogger(__name__)


class InstamartAdapter(PlatformAdapter):
    name = "Swiggy Instamart"
    priority = 5

    LOCATION_SELECTORS = {
        "open_location_modal": '[data-testid="address-name-text"], button:has-text("Other"), [aria-label*="location" i]',
        "pincode_input": 'input[placeholder*="Search" i], input[placeholder*="area" i], input[placeholder*="address" i]',
        "first_suggestion": '[data-testid="address-suggestion-item"], [role="option"], div[class*="suggestion"]',
        "confirm_button": 'button:has-text("Confirm"), button:has-text("Continue")',
        "unserviceable_banner": 'text=/not available|not deliverable|unable to serve/i',
    }

    PRODUCT_SELECTORS = {
        "title":  'h1, [data-testid="product-name"], div[class*="ProductTitle"]',
        "price":  '[data-testid="product-price"], div:has-text("₹") >> nth=0',
        "mrp":    '[data-testid="product-mrp"], s:has-text("₹")',
        "rating": '[data-testid="product-rating"], .rating',
        "out_of_stock": 'text=/out of stock|notify|sold out/i',
        "brand":  '[data-testid="product-brand"], .brand',
    }

    LOCATION_STEPS = [
        "open_location_modal",
        "pincode_input",
        "first_suggestion",
        "confirm_button",
    ]

    async def set_location(self, page, address: str, pincode: str) -> bool:
        try:
            await page.goto("https://www.swiggy.com/instamart", wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)
            sels = self.LOCATION_SELECTORS
            try:
                await page.locator(sels["open_location_modal"]).first.click(timeout=5000)
            except Exception:  # noqa: BLE001
                log.debug("instamart: location modal already open / selector missed")

            await page.locator(sels["pincode_input"]).first.fill(address, timeout=5000)
            await page.wait_for_timeout(1800)

            try:
                await page.locator(sels["first_suggestion"]).first.click(timeout=5000)
            except Exception:  # noqa: BLE001
                log.warning("instamart: no suggestion appeared")
                return False

            try:
                await page.locator(sels["confirm_button"]).first.click(timeout=4000)
            except Exception:  # noqa: BLE001
                pass

            await page.wait_for_timeout(1500)
            if await page.locator(sels["unserviceable_banner"]).count() > 0:
                log.info("instamart: pincode %s not serviceable", pincode)
                return False
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("instamart.set_location failed: %s", e)
            return False

    async def fetch_product(self, page, url: str) -> ProductData | None:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_timeout(1800)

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
            oos = await page.locator(sels["out_of_stock"]).count() > 0

            rating_m = re.search(r"\d+(\.\d+)?", rating_txt or "")
            rating = float(rating_m.group(0)) if rating_m else None
            if rating is not None and not (0.0 <= rating <= 5.0):
                rating = None

            return ProductData(
                title=title,
                price_paise=self.rupees_to_paise(price_text),
                mrp_paise=self.rupees_to_paise(mrp_text) if mrp_text else None,
                rating=rating,
                in_stock=not oos,
                url=url,
                platform_name=self.name,
                raw_brand=brand or (title.split()[0] if title.strip() else None),
            )
        except Exception as e:  # noqa: BLE001
            log.warning("instamart.fetch_product(%s) failed: %s", url, e)
            return None
