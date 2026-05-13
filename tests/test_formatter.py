"""Unit tests for pipeline.formatter."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adapters.base import ProductData  # noqa: E402
from pipeline.cart import aggregate  # noqa: E402
from pipeline.formatter import format_response  # noqa: E402
from pipeline.ranker import rank_item  # noqa: E402


def _pd(platform, price_rupees, rating, in_stock=True, url=None):
    return ProductData(
        title=f"{platform} product",
        price_paise=int(round(price_rupees * 100)),
        mrp_paise=None,
        rating=rating,
        in_stock=in_stock,
        url=url or f"https://{platform.lower().replace(' ', '')}.example/p",
        platform_name=platform,
        raw_brand=platform,
    )


PLATFORMS = ["Zepto", "Blinkit", "Swiggy Instamart"]


def test_full_response_includes_header_and_cart_line() -> None:
    items = ["milk 500ml", "bread"]
    per_item = [
        {"Zepto": _pd("Zepto", 27, 4.5), "Blinkit": _pd("Blinkit", 28, 4.4),
         "Swiggy Instamart": _pd("Swiggy Instamart", 29, None)},
        {"Zepto": _pd("Zepto", 45, 4.3), "Blinkit": _pd("Blinkit", 47, 4.5),
         "Swiggy Instamart": _pd("Swiggy Instamart", 50, 4.0, in_stock=False)},
    ]
    ranked = [rank_item(list(by_platform.values())) for by_platform in per_item]
    summary = aggregate(items, per_item, PLATFORMS)
    msgs = format_response("201301", items, ranked, summary)
    full = "\n".join(msgs)
    assert "Price comparison for 201301" in full
    assert "Cheapest cart" in full
    assert "milk 500ml" in full
    assert "Zepto" in full and "Blinkit" in full
    assert "Limited availability" in full  # bread OOS on Instamart


def test_handles_not_found_item() -> None:
    items = ["unicorn dust"]
    per_item = [{"Zepto": None, "Blinkit": None, "Swiggy Instamart": None}]
    ranked = [rank_item([])]
    summary = aggregate(items, per_item, PLATFORMS)
    msgs = format_response("201301", items, ranked, summary)
    full = "\n".join(msgs)
    assert "Couldn't fetch unicorn dust" in full
    assert "No platform had any in-stock items" in full


def test_unserviceable_platforms_listed() -> None:
    items = ["milk"]
    per_item = [{"Zepto": _pd("Zepto", 25, 4.5),
                 "Blinkit": _pd("Blinkit", 27, 4.4),
                 "Swiggy Instamart": _pd("Swiggy Instamart", 30, 4.5)}]
    ranked = [rank_item(list(per_item[0].values()))]
    summary = aggregate(items, per_item, PLATFORMS)
    msgs = format_response("201301", items, ranked, summary, unserviceable_platforms=["BigBasket"])
    full = "\n".join(msgs)
    assert "BigBasket doesn't deliver to 201301" in full


def test_response_splits_when_too_long() -> None:
    # Force a giant URL to exceed 4000 chars.
    long_url = "https://blinkit.example/" + ("x" * 4000)
    items = ["milk", "bread"]
    per_item = [
        {"Zepto": _pd("Zepto", 25, 4.5, url=long_url),
         "Blinkit": _pd("Blinkit", 27, 4.4, url=long_url),
         "Swiggy Instamart": _pd("Swiggy Instamart", 30, 4.5, url=long_url)},
        {"Zepto": _pd("Zepto", 40, 4.5, url=long_url),
         "Blinkit": _pd("Blinkit", 42, 4.4, url=long_url),
         "Swiggy Instamart": _pd("Swiggy Instamart", 45, 4.5, url=long_url)},
    ]
    ranked = [rank_item(list(p.values())) for p in per_item]
    summary = aggregate(items, per_item, PLATFORMS)
    msgs = format_response("201301", items, ranked, summary)
    assert len(msgs) >= 2


def main() -> None:
    test_full_response_includes_header_and_cart_line()
    test_handles_not_found_item()
    test_unserviceable_platforms_listed()
    test_response_splits_when_too_long()
    print("test_formatter: OK")


if __name__ == "__main__":
    main()
