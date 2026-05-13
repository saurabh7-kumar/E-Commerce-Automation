"""Cart aggregator (spec §7.7).

Compute per-platform total over in-stock items, pick cheapest, surface
out-of-stock and not-found splits.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from adapters.base import PLATFORM_PRIORITY, ProductData


@dataclass
class PlatformCart:
    platform_name: str
    in_stock_items: list[tuple[str, ProductData]] = field(default_factory=list)
    out_of_stock_items: list[str] = field(default_factory=list)
    not_found_items: list[str] = field(default_factory=list)

    @property
    def total_paise(self) -> int:
        return sum(p.price_paise for _, p in self.in_stock_items)


@dataclass
class CartSummary:
    carts: dict[str, PlatformCart]
    cheapest_platform: str | None
    cheapest_total_paise: int
    # Items the cheapest platform can't deliver, with the next-cheapest
    # platform that has them in stock (or None).
    missing_items_alternate: list[tuple[str, str | None, int | None]] = field(
        default_factory=list
    )


def build_carts(
    items: list[str],
    per_item_results: list[dict[str, ProductData | None]],
    platforms: list[str],
) -> dict[str, PlatformCart]:
    """``per_item_results[i][platform]`` is a ProductData or None ('not found').

    A ProductData with in_stock=False counts as out-of-stock.
    """
    carts = {plat: PlatformCart(platform_name=plat) for plat in platforms}
    for item_name, by_platform in zip(items, per_item_results):
        for plat in platforms:
            pd = by_platform.get(plat)
            if pd is None:
                carts[plat].not_found_items.append(item_name)
            elif not pd.in_stock:
                carts[plat].out_of_stock_items.append(item_name)
            else:
                carts[plat].in_stock_items.append((item_name, pd))
    return carts


def pick_cheapest(carts: dict[str, PlatformCart]) -> str | None:
    """Apply spec §7.7 tie-break: lowest total → fixed platform priority."""
    eligible = [c for c in carts.values() if c.in_stock_items]
    if not eligible:
        return None
    eligible.sort(
        key=lambda c: (c.total_paise, PLATFORM_PRIORITY.get(c.platform_name, 99))
    )
    return eligible[0].platform_name


def aggregate(
    items: list[str],
    per_item_results: list[dict[str, ProductData | None]],
    platforms: list[str],
) -> CartSummary:
    carts = build_carts(items, per_item_results, platforms)
    cheapest = pick_cheapest(carts)
    summary = CartSummary(
        carts=carts,
        cheapest_platform=cheapest,
        cheapest_total_paise=carts[cheapest].total_paise if cheapest else 0,
    )
    if cheapest:
        # Items the cheapest platform doesn't have — find next-cheapest
        # platform that does, per item.
        missing = (
            carts[cheapest].out_of_stock_items + carts[cheapest].not_found_items
        )
        for item_name in missing:
            best_alt: tuple[str, int] | None = None
            for idx, name in enumerate(items):
                if name != item_name:
                    continue
                by_platform = per_item_results[idx]
                for plat, pd in by_platform.items():
                    if plat == cheapest:
                        continue
                    if pd is None or not pd.in_stock:
                        continue
                    candidate = (plat, pd.price_paise)
                    if best_alt is None or candidate[1] < best_alt[1] or (
                        candidate[1] == best_alt[1]
                        and PLATFORM_PRIORITY.get(plat, 99)
                        < PLATFORM_PRIORITY.get(best_alt[0], 99)
                    ):
                        best_alt = candidate
            summary.missing_items_alternate.append(
                (item_name, best_alt[0] if best_alt else None, best_alt[1] if best_alt else None)
            )
    return summary
