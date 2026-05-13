"""Adapter framework — abstract base class + shared data types.

Per spec §7.4: every concrete adapter exposes selectors and pincode-set
flow steps as CLASS CONSTANTS, never hardcoded inside methods. This makes
it possible to patch a platform's UI redesign without touching logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


# ---------------------------------------------------------------------------
# Platform priority order — spec §7.6 rule 4. Phase 1 only ships 3 adapters
# but the full table is encoded so v1.1 adapters slot in mechanically.
# ---------------------------------------------------------------------------

PLATFORM_PRIORITY: dict[str, int] = {
    "Amazon Now":       1,
    "Zepto":            2,
    "Flipkart Minutes": 3,
    "BigBasket":        4,
    "Swiggy Instamart": 5,
    "Blinkit":          6,
}


@dataclass
class ProductData:
    """Result of fetching a single product page."""

    title: str
    price_paise: int
    mrp_paise: int | None
    rating: float | None
    in_stock: bool
    url: str
    platform_name: str
    raw_brand: str | None

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "price_paise": self.price_paise,
            "mrp_paise": self.mrp_paise,
            "rating": self.rating,
            "in_stock": self.in_stock,
            "url": self.url,
            "platform_name": self.platform_name,
            "raw_brand": self.raw_brand,
        }


class PlatformAdapter(ABC):
    """Base class for every platform adapter.

    Subclasses MUST define these class constants:

    - ``name``                — display name (matches PLATFORM_PRIORITY)
    - ``priority``            — fixed tie-break priority (see PLATFORM_PRIORITY)
    - ``LOCATION_SELECTORS``  — CSS / XPath selectors used by set_location
    - ``PRODUCT_SELECTORS``   — CSS / XPath selectors used by fetch_product
    """

    name: str = ""
    priority: int = 99
    LOCATION_SELECTORS: dict[str, str] = {}
    PRODUCT_SELECTORS: dict[str, str] = {}

    # ---- public API ----------------------------------------------------

    @abstractmethod
    async def set_location(self, page, address: str, pincode: str) -> bool:
        """Configure the page session to deliver to ``pincode``.

        Returns True on success, False if the pincode is not serviceable.
        """

    @abstractmethod
    async def fetch_product(self, page, url: str) -> ProductData | None:
        """Load a product URL and return parsed ProductData (or None on miss)."""

    # ---- helpers shared by subclasses ----------------------------------

    @staticmethod
    def rupees_to_paise(value) -> int:
        """Convert a rupee value (float/str like '₹ 1,234.50') to integer paise."""
        if value is None:
            return 0
        if isinstance(value, (int, float)):
            return int(round(float(value) * 100))
        s = str(value)
        # Strip currency symbol, commas, whitespace.
        s = (
            s.replace("₹", "")
             .replace("Rs.", "")
             .replace("Rs", "")
             .replace("INR", "")
             .replace(",", "")
             .strip()
        )
        try:
            return int(round(float(s) * 100))
        except ValueError:
            return 0
