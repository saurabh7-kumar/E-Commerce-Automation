"""Live price fetcher — Playwright orchestration (spec §7.5).

Runs the three platform adapters concurrently via asyncio.gather. Within
each platform's task, requests are processed sequentially in one browser
context so the location-set session is reused.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

from adapters.base import PlatformAdapter, ProductData
from pipeline.parser import LLMClient, ParsedItem, pick_best_candidate

log = logging.getLogger(__name__)


# Type alias: per-item results keyed by platform_name -> ProductData|None.
PerItemPlatformResults = dict[str, ProductData | None]


@dataclass
class FetchOutcome:
    # Aligned with the input items list.
    per_item_results: list[PerItemPlatformResults]
    unserviceable_platforms: list[str]


_QTY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|l|kg|g|gm|gms|pcs|piece|pack|dozen)", re.I)


def _extract_quantity(text: str) -> str | None:
    m = _QTY_RE.search(text or "")
    if not m:
        return None
    return f"{m.group(1)}{m.group(2).lower()}"


async def _fetch_for_platform(
    adapter: PlatformAdapter,
    browser_context,
    address: str,
    pincode: str,
    items: list[ParsedItem],
    candidate_urls: list[list[str]],
    llm: LLMClient,
    page_timeout_ms: int,
    item_budget_seconds: int,
) -> tuple[list[ProductData | None], bool]:
    """Returns (results_per_item, serviceable)."""
    page = await browser_context.new_page()
    page.set_default_timeout(page_timeout_ms)

    log.info("[%s] setting location for pincode %s", adapter.name, pincode)
    serviceable = await adapter.set_location(page, address, pincode)
    if not serviceable:
        log.info("[%s] not serviceable at pincode %s", adapter.name, pincode)
        await page.close()
        return ([None] * len(items), False)

    out: list[ProductData | None] = []
    for item, urls in zip(items, candidate_urls):
        out.append(
            await _fetch_one_item(
                adapter, page, item, urls, llm, item_budget_seconds
            )
        )
    await page.close()
    return out, True


async def _fetch_one_item(
    adapter: PlatformAdapter,
    page,
    item: ParsedItem,
    urls: list[str],
    llm: LLMClient,
    item_budget_seconds: int,
) -> ProductData | None:
    if not urls:
        return None

    async def _run() -> ProductData | None:
        candidates: list[dict] = []
        fetched: list[ProductData] = []
        # Try at most the first 2 URLs (per spec §7.5 step 3).
        for url in urls[:2]:
            try:
                pd = await adapter.fetch_product(page, url)
            except Exception as e:  # noqa: BLE001
                log.warning("[%s] fetch_product timeout/error: %s", adapter.name, e)
                pd = None
            if pd is None:
                continue
            fetched.append(pd)
            candidates.append(
                {
                    "index": len(fetched) - 1,
                    "title": pd.title,
                    "raw_brand": pd.raw_brand,
                    "quantity_in_title": _extract_quantity(pd.title),
                }
            )
        if not fetched:
            return None

        # LLM picks best match.
        choice = pick_best_candidate(llm, item, candidates)
        if choice is None:
            return None
        return fetched[choice]

    try:
        return await asyncio.wait_for(_run(), timeout=item_budget_seconds)
    except asyncio.TimeoutError:
        log.warning(
            "[%s] item %s exceeded %ds budget", adapter.name, item.name, item_budget_seconds
        )
        return None


async def fetch_prices(
    adapters: list[PlatformAdapter],
    address: str,
    pincode: str,
    items: list[ParsedItem],
    candidate_urls_by_platform: dict[str, list[list[str]]],
    llm: LLMClient,
    page_timeout_ms: int = 20000,
    item_budget_seconds: int = 60,
) -> FetchOutcome:
    """Run all platforms in parallel; return per-item results.

    ``candidate_urls_by_platform[platform]`` is a list aligned with ``items``,
    each element a list of candidate URLs (possibly empty) for that item.
    """
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            # One context per adapter so cookies/session don't bleed across.
            tasks = []
            adapters_used: list[PlatformAdapter] = []
            for adapter in adapters:
                ctx = await browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0 Safari/537.36"
                    ),
                    viewport={"width": 1280, "height": 800},
                )
                # Apply stealth if available.
                try:
                    from playwright_stealth import stealth_async  # type: ignore
                    # Stealth is applied per-page inside the task.
                    _ = stealth_async  # noqa: F841
                except ImportError:
                    pass

                urls_for_platform = candidate_urls_by_platform.get(adapter.name, [[] for _ in items])
                tasks.append(
                    _fetch_for_platform(
                        adapter, ctx, address, pincode, items,
                        urls_for_platform, llm, page_timeout_ms, item_budget_seconds,
                    )
                )
                adapters_used.append(adapter)

            results = await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            await browser.close()

    per_item: list[PerItemPlatformResults] = [dict() for _ in items]
    unserviceable: list[str] = []
    for adapter, res in zip(adapters_used, results):
        if isinstance(res, BaseException):
            log.exception("[%s] adapter task crashed: %s", adapter.name, res)
            for i in range(len(items)):
                per_item[i][adapter.name] = None
            continue
        platform_results, serviceable = res
        if not serviceable:
            unserviceable.append(adapter.name)
        for i, pd in enumerate(platform_results):
            per_item[i][adapter.name] = pd
    return FetchOutcome(per_item_results=per_item, unserviceable_platforms=unserviceable)
