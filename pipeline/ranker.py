"""Ranking engine (spec §7.6).

Per item, sort platforms' ProductData results using ordered rules:

1. In-stock first (out-of-stock and not-found excluded from top-3 output).
2. Lowest price first.
3. Higher rating breaks price ties.
4. Fixed platform priority breaks price+rating ties.

Plus the missing-rating handling rule:
- rating is None AND brand matches some rated entry → use that brand's
  effective rating (tie on rating, fall to price).
- rating is None AND no brand match → push to last.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from adapters.base import PLATFORM_PRIORITY, ProductData


@dataclass
class RankedEntry:
    product: ProductData
    rank: int             # 1-indexed within item top-3
    limited: bool         # True if fewer than 3 platforms returned in-stock data


def _brand_key(brand: str | None) -> str:
    return (brand or "").strip().lower()


def _effective_rating(p: ProductData, in_stock: list[ProductData]) -> float | None:
    """Apply the missing-rating brand-match rule.

    Returns the rating to use for sorting (or None if the entry should be
    deprioritised to last).
    """
    if p.rating is not None:
        return p.rating
    my_brand = _brand_key(p.raw_brand)
    if not my_brand:
        return None  # push to last
    for other in in_stock:
        if other is p or other.rating is None:
            continue
        if _brand_key(other.raw_brand) == my_brand:
            # Treat as equivalent to the rated entry's rating.
            return other.rating
    return None  # no brand match → push to last


def rank_item(results: list[ProductData]) -> list[RankedEntry]:
    """Return the in-stock entries ordered per spec §7.6."""
    in_stock = [p for p in results if p.in_stock]
    if not in_stock:
        return []

    # Compute effective ratings once.
    eff = {id(p): _effective_rating(p, in_stock) for p in in_stock}

    def sort_key(p: ProductData):
        r = eff[id(p)]
        # None ratings (no brand match) get pushed to last:
        #   primary bucket: 0 if rating known, 1 if unknown.
        unknown_bucket = 0 if r is not None else 1
        # Negative rating so higher rating sorts first.
        rating_sort = -(r if r is not None else 0.0)
        prio = PLATFORM_PRIORITY.get(p.platform_name, 99)
        return (unknown_bucket, p.price_paise, rating_sort, prio)

    ordered = sorted(in_stock, key=sort_key)
    limited = len(ordered) < 3
    return [RankedEntry(product=p, rank=i + 1, limited=limited)
            for i, p in enumerate(ordered[:3])]
