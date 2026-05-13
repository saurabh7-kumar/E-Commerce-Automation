"""Product URL discovery via DuckDuckGo + SQLite cache (spec §7.3)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Iterable

from pipeline.parser import ParsedItem
from storage.db import Database

log = logging.getLogger(__name__)


# Per-platform DDG site filter + URL regex used to drop listing/category pages.
@dataclass(frozen=True)
class _PlatformSearch:
    name: str
    site_filter: str
    fallback_site_filter: str | None = None


PLATFORM_SEARCH: dict[str, _PlatformSearch] = {
    "zepto":     _PlatformSearch("zepto",     "site:zeptonow.com"),
    "blinkit":   _PlatformSearch("blinkit",   "site:blinkit.com"),
    "instamart": _PlatformSearch(
        "instamart",
        "site:swiggy.com/instamart",
        fallback_site_filter="site:instamart.swiggy.com",
    ),
}

# Reject URLs whose path is clearly a category/listing/search page.
_BAD_PATH_HINTS = re.compile(r"/category/|/categories/|/search|/c/|/cn/|/cat/")


def _is_product_url(url: str) -> bool:
    """Coarse heuristic: keep URLs that look like a specific product page."""
    if _BAD_PATH_HINTS.search(url):
        return False
    # require some slug after the host (not just the bare domain or root).
    after_host = re.sub(r"^https?://[^/]+", "", url)
    return len(after_host.strip("/")) >= 4


def build_query(platform: str, item: ParsedItem) -> str:
    cfg = PLATFORM_SEARCH[platform]
    quantity = ""
    if item.quantity_value is not None:
        # Avoid trailing ".0" on integer quantities.
        qv = item.quantity_value
        qv_str = str(int(qv)) if float(qv).is_integer() else str(qv)
        quantity = f"{qv_str}{(item.quantity_unit or '').strip()}"
    parts = [cfg.site_filter, f'"{item.name}"']
    if item.brand:
        parts.append(f'"{item.brand}"')
    if quantity:
        parts.append(quantity)
    return " ".join(parts)


def _ddg_search(query: str, max_results: int = 5) -> list[dict]:
    """Run a DuckDuckGo text search. Returns organic results only."""
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        log.error("duckduckgo-search not installed")
        return []
    out: list[dict] = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                # DDGS results don't carry an 'ad' flag in current versions;
                # they're organic by default. We still filter via URL.
                href = r.get("href") or r.get("url")
                if not href:
                    continue
                out.append({"href": href, "title": r.get("title", "")})
    except Exception as e:  # noqa: BLE001
        log.warning("DDG search failed for %r: %s", query, e)
    return out


def discover(
    db: Database,
    item: ParsedItem,
    platforms: Iterable[str],
    ttl_days: int,
) -> dict[str, list[str]]:
    """Return ``{platform: [candidate_urls...]}`` for the given item.

    Cache hits short-circuit DDG. On cache miss we run the search and store
    up to 3 product URLs per platform.
    """
    sig = item.signature()
    results: dict[str, list[str]] = {}
    for platform in platforms:
        cached = db.get_discovery(sig, platform, ttl_days)
        if cached is not None:
            log.debug("discovery cache hit for %s/%s", platform, sig)
            results[platform] = cached
            continue

        query = build_query(platform, item)
        hits = _ddg_search(query)
        urls = [h["href"] for h in hits if _is_product_url(h["href"])][:3]

        # Instamart fallback domain.
        if not urls and PLATFORM_SEARCH[platform].fallback_site_filter:
            fallback_query = query.replace(
                PLATFORM_SEARCH[platform].site_filter,
                PLATFORM_SEARCH[platform].fallback_site_filter,
                1,
            )
            hits = _ddg_search(fallback_query)
            urls = [h["href"] for h in hits if _is_product_url(h["href"])][:3]

        if urls:
            db.set_discovery(sig, platform, urls)
        results[platform] = urls
        log.info("discovered %d url(s) for %s on %s", len(urls), item.name, platform)
    return results
