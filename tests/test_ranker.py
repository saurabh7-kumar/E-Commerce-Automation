"""Unit tests for pipeline.ranker."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adapters.base import ProductData  # noqa: E402
from pipeline.ranker import rank_item  # noqa: E402


def _pd(
    platform: str,
    price_rupees: float,
    rating: float | None,
    in_stock: bool = True,
    brand: str | None = "BrandX",
    title: str | None = None,
) -> ProductData:
    return ProductData(
        title=title or f"{brand or ''} item",
        price_paise=int(round(price_rupees * 100)),
        mrp_paise=None,
        rating=rating,
        in_stock=in_stock,
        url=f"https://{platform.lower().replace(' ', '')}.example/p",
        platform_name=platform,
        raw_brand=brand,
    )


def test_excludes_out_of_stock() -> None:
    results = [
        _pd("Zepto", 27, 4.5),
        _pd("Blinkit", 25, 4.5, in_stock=False),
        _pd("Swiggy Instamart", 29, 4.4),
    ]
    ranked = rank_item(results)
    platforms = [r.product.platform_name for r in ranked]
    assert "Blinkit" not in platforms
    assert ranked[0].product.platform_name == "Zepto"  # cheapest in-stock


def test_lowest_price_first() -> None:
    results = [
        _pd("Zepto", 30, 4.5),
        _pd("Blinkit", 25, 4.0),
        _pd("Swiggy Instamart", 28, 4.5),
    ]
    ranked = rank_item(results)
    assert ranked[0].product.platform_name == "Blinkit"


def test_rating_breaks_price_tie() -> None:
    results = [
        _pd("Zepto", 25, 4.5),
        _pd("Blinkit", 25, 4.7),
    ]
    ranked = rank_item(results)
    assert ranked[0].product.platform_name == "Blinkit"


def test_priority_breaks_price_and_rating_tie() -> None:
    # Zepto (priority 2) beats Swiggy Instamart (5) beats Blinkit (6).
    results = [
        _pd("Blinkit", 25, 4.5),
        _pd("Zepto", 25, 4.5),
        _pd("Swiggy Instamart", 25, 4.5),
    ]
    ranked = rank_item(results)
    order = [r.product.platform_name for r in ranked]
    assert order == ["Zepto", "Swiggy Instamart", "Blinkit"]


def test_missing_rating_with_brand_match() -> None:
    # Blinkit is missing a rating but shares brand with Zepto → treated as equivalent.
    # Same brand, same price → priority decides. Zepto (2) < Blinkit (6).
    results = [
        _pd("Zepto", 25, 4.5, brand="Amul"),
        _pd("Blinkit", 25, None, brand="Amul"),
    ]
    ranked = rank_item(results)
    assert ranked[0].product.platform_name == "Zepto"
    assert ranked[1].product.platform_name == "Blinkit"


def test_missing_rating_no_brand_match_pushed_to_last() -> None:
    # Even though "Blinkit" is cheaper, no brand match → pushed last.
    results = [
        _pd("Zepto", 30, 4.5, brand="Amul"),
        _pd("Blinkit", 20, None, brand="GenericX"),
        _pd("Swiggy Instamart", 35, 4.0, brand="Mother Dairy"),
    ]
    ranked = rank_item(results)
    order = [r.product.platform_name for r in ranked]
    # Two known-rating entries first (by price): Zepto (30), Instamart (35).
    # Blinkit (unknown brand) pushed to last regardless of cheaper price.
    assert order[-1] == "Blinkit"
    assert order[0] == "Zepto"


def test_limited_availability_flag() -> None:
    results = [
        _pd("Zepto", 27, 4.5),
        _pd("Blinkit", 28, 4.3, in_stock=False),
    ]
    ranked = rank_item(results)
    assert len(ranked) == 1
    assert ranked[0].limited is True


def test_empty_when_all_out_of_stock() -> None:
    results = [
        _pd("Zepto", 27, 4.5, in_stock=False),
        _pd("Blinkit", 28, 4.3, in_stock=False),
    ]
    assert rank_item(results) == []


def main() -> None:
    test_excludes_out_of_stock()
    test_lowest_price_first()
    test_rating_breaks_price_tie()
    test_priority_breaks_price_and_rating_tie()
    test_missing_rating_with_brand_match()
    test_missing_rating_no_brand_match_pushed_to_last()
    test_limited_availability_flag()
    test_empty_when_all_out_of_stock()
    print("test_ranker: OK")


if __name__ == "__main__":
    main()
