"""Unit tests for pipeline.cart."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adapters.base import ProductData  # noqa: E402
from pipeline.cart import aggregate  # noqa: E402


def _pd(platform: str, price_rupees: float, in_stock: bool = True) -> ProductData:
    return ProductData(
        title="x", price_paise=int(round(price_rupees * 100)),
        mrp_paise=None, rating=None, in_stock=in_stock,
        url="https://x", platform_name=platform, raw_brand=None,
    )


PLATFORMS = ["Zepto", "Blinkit", "Swiggy Instamart"]


def test_picks_cheapest_full_cart() -> None:
    items = ["milk", "bread"]
    per_item = [
        {"Zepto": _pd("Zepto", 25), "Blinkit": _pd("Blinkit", 27), "Swiggy Instamart": _pd("Swiggy Instamart", 30)},
        {"Zepto": _pd("Zepto", 40), "Blinkit": _pd("Blinkit", 42), "Swiggy Instamart": _pd("Swiggy Instamart", 41)},
    ]
    s = aggregate(items, per_item, PLATFORMS)
    assert s.cheapest_platform == "Zepto"
    assert s.cheapest_total_paise == int(round((25 + 40) * 100))
    assert s.missing_items_alternate == []


def test_cheapest_with_missing_items() -> None:
    # Zepto has milk cheap but lacks bread. Blinkit has both. Spec allows
    # Zepto to still win on totals as long as it's cheapest on what it carries.
    items = ["milk", "bread"]
    per_item = [
        {"Zepto": _pd("Zepto", 10), "Blinkit": _pd("Blinkit", 50), "Swiggy Instamart": _pd("Swiggy Instamart", 60)},
        {"Zepto": None, "Blinkit": _pd("Blinkit", 40), "Swiggy Instamart": _pd("Swiggy Instamart", 45)},
    ]
    s = aggregate(items, per_item, PLATFORMS)
    assert s.cheapest_platform == "Zepto"
    assert s.cheapest_total_paise == 1000
    assert s.missing_items_alternate == [("bread", "Blinkit", 4000)]


def test_ties_use_platform_priority() -> None:
    # Both Zepto and Blinkit cart to ₹50. Zepto priority 2 < Blinkit 6.
    items = ["milk"]
    per_item = [
        {"Zepto": _pd("Zepto", 50), "Blinkit": _pd("Blinkit", 50), "Swiggy Instamart": _pd("Swiggy Instamart", 60)},
    ]
    s = aggregate(items, per_item, PLATFORMS)
    assert s.cheapest_platform == "Zepto"


def test_out_of_stock_excluded_from_cart() -> None:
    items = ["milk", "bread"]
    per_item = [
        {"Zepto": _pd("Zepto", 5, in_stock=False),
         "Blinkit": _pd("Blinkit", 30),
         "Swiggy Instamart": _pd("Swiggy Instamart", 40)},
        {"Zepto": _pd("Zepto", 50),
         "Blinkit": _pd("Blinkit", 60),
         "Swiggy Instamart": _pd("Swiggy Instamart", 55)},
    ]
    s = aggregate(items, per_item, PLATFORMS)
    # Zepto would be cheaper overall if milk counted, but it's OOS.
    # Zepto only has bread in-stock @ 50, Blinkit total = 90, Instamart = 95.
    assert s.cheapest_platform == "Zepto"
    assert s.cheapest_total_paise == 5000
    assert s.missing_items_alternate == [("milk", "Blinkit", 3000)]


def test_no_in_stock_anywhere() -> None:
    items = ["milk"]
    per_item = [{"Zepto": None, "Blinkit": None, "Swiggy Instamart": None}]
    s = aggregate(items, per_item, PLATFORMS)
    assert s.cheapest_platform is None
    assert s.cheapest_total_paise == 0


def main() -> None:
    test_picks_cheapest_full_cart()
    test_cheapest_with_missing_items()
    test_ties_use_platform_priority()
    test_out_of_stock_excluded_from_cart()
    test_no_in_stock_anywhere()
    print("test_cart: OK")


if __name__ == "__main__":
    main()
