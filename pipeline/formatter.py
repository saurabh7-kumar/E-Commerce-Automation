"""Response formatter — composes the single WhatsApp reply (spec §7.8)."""

from __future__ import annotations

from adapters.base import ProductData
from pipeline.cart import CartSummary
from pipeline.ranker import RankedEntry

WHATSAPP_MAX_CHARS = 4000


def _rupees(paise: int) -> str:
    rupees = paise / 100
    if abs(rupees - round(rupees)) < 0.005:
        return f"₹{int(round(rupees))}"
    return f"₹{rupees:.2f}"


def _rating_str(p: ProductData) -> str:
    return f"{p.rating}★" if p.rating is not None else "(no rating)"


def format_item_block(
    index: int,
    item_label: str,
    ranked: list[RankedEntry],
    unserviceable_platforms: list[str] | None = None,
) -> str:
    """Render one item's section."""
    lines = [f"*{index}. {item_label}*"]
    if not ranked:
        lines.append(f"_Couldn't fetch {item_label} on any platform. Skipping._")
        return "\n".join(lines)

    for entry in ranked:
        p = entry.product
        lines.append(
            f"{p.platform_name} — {_rupees(p.price_paise)} | "
            f"{_rating_str(p)} | {p.url}"
        )

    if ranked[0].limited:
        # List platforms that returned but were out of stock or absent.
        missing = []
        present = {e.product.platform_name for e in ranked}
        # Could enrich with unserviceable info if provided.
        for plat in ("Zepto", "Blinkit", "Swiggy Instamart"):
            if plat not in present:
                missing.append(plat)
        if missing:
            lines.append(f"_Limited availability — {', '.join(missing)} out of stock_")
    return "\n".join(lines)


def format_response(
    pincode: str,
    item_labels: list[str],
    ranked_per_item: list[list[RankedEntry]],
    cart_summary: CartSummary,
    unserviceable_platforms: list[str] | None = None,
) -> list[str]:
    """Return a list of WhatsApp messages (split at item boundaries if long)."""
    header = f"*Price comparison for {pincode}*"
    blocks: list[str] = [header]
    for i, (label, ranked) in enumerate(zip(item_labels, ranked_per_item), start=1):
        blocks.append(format_item_block(i, label, ranked))

    divider = "─" * 8
    blocks.append(divider)

    if cart_summary.cheapest_platform:
        blocks.append(
            f"*Cheapest cart: {cart_summary.cheapest_platform} — "
            f"{_rupees(cart_summary.cheapest_total_paise)}*"
        )
        if cart_summary.missing_items_alternate:
            for name, alt, alt_price in cart_summary.missing_items_alternate:
                if alt is None:
                    blocks.append(
                        f"Not on {cart_summary.cheapest_platform}: {name}. "
                        f"Not available on other platforms either."
                    )
                else:
                    blocks.append(
                        f"Not on {cart_summary.cheapest_platform}: {name}. "
                        f"You'd buy that on {alt} ({_rupees(alt_price or 0)})."
                    )
    else:
        blocks.append("_No platform had any in-stock items._")

    if unserviceable_platforms:
        blocks.append("")
        for plat in unserviceable_platforms:
            blocks.append(f"Note: {plat} doesn't deliver to {pincode}.")

    return _split_messages(blocks)


def _split_messages(blocks: list[str]) -> list[str]:
    """Glue blocks into ≤WHATSAPP_MAX_CHARS messages, splitting at item boundaries."""
    messages: list[str] = []
    current = ""
    for block in blocks:
        addition = (block if not current else "\n\n" + block)
        if len(current) + len(addition) > WHATSAPP_MAX_CHARS and current:
            messages.append(current)
            current = block
        else:
            current += addition
    if current:
        messages.append(current)
    return messages
