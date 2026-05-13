"""Main entry point.

Starts the Node WhatsApp sidecar as a child process, then runs the Python
orchestrator that:
  - polls the sidecar for inbound messages
  - drives the state machine (waiting-for-address / waiting-for-clarification)
  - runs the comparison pipeline
  - posts the final reply back through the sidecar
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from adapters import ALL_ADAPTERS
from config import Config, configure_logging
from pipeline.cart import aggregate
from pipeline.discovery import discover
from pipeline.fetcher import fetch_prices
from pipeline.formatter import format_response
from pipeline.parser import (
    GeminiClient,
    GroceryParser,
    LLMClient,
    ParsedItem,
    ParserError,
    build_clarification_message,
)
from pipeline.ranker import rank_item
from storage.db import Database

log = logging.getLogger("bot")

PINCODE_RE = re.compile(r"\b(\d{6})\b")


# ---------------------------------------------------------------------------
# Per-user (single user) conversation state machine
# ---------------------------------------------------------------------------


@dataclass
class ConversationState:
    awaiting_address: bool = False
    awaiting_clarification: bool = False
    pending_message: str | None = None
    pending_items: list[ParsedItem] = field(default_factory=list)

    def clear_clarification(self) -> None:
        self.awaiting_clarification = False
        self.pending_message = None
        self.pending_items = []


# ---------------------------------------------------------------------------
# Bridge HTTP client
# ---------------------------------------------------------------------------


class BridgeClient:
    def __init__(self, host: str, port: int) -> None:
        self.base = f"http://{host}:{port}"
        self._client = httpx.Client(timeout=15.0)

    def health(self) -> bool:
        try:
            r = self._client.get(f"{self.base}/health")
            r.raise_for_status()
            return bool(r.json().get("ready"))
        except Exception:  # noqa: BLE001
            return False

    def poll(self) -> list[dict]:
        r = self._client.get(f"{self.base}/poll")
        r.raise_for_status()
        return r.json().get("messages", [])

    def send(self, to: str, text: str) -> None:
        r = self._client.post(f"{self.base}/send", json={"to": to, "text": text})
        if r.status_code != 200:
            log.warning("send failed (%s): %s", r.status_code, r.text)


# ---------------------------------------------------------------------------
# Sidecar process management
# ---------------------------------------------------------------------------


def spawn_sidecar(host: str, port: int) -> subprocess.Popen:
    """Run `node whatsapp_bridge/index.js` as a child process."""
    node_cmd = shutil.which("node")
    if not node_cmd:
        sys.stderr.write(
            "ERROR: 'node' not found in PATH. Install Node.js LTS from https://nodejs.org\n"
        )
        sys.exit(1)

    bridge_dir = Path(__file__).parent / "whatsapp_bridge"
    if not (bridge_dir / "node_modules").exists():
        sys.stderr.write(
            f"ERROR: WhatsApp bridge dependencies not installed.\n"
            f"Run: cd {bridge_dir} && npm install\n"
        )
        sys.exit(1)

    env = os.environ.copy()
    env["BRIDGE_HOST"] = host
    env["BRIDGE_PORT"] = str(port)

    log.info("starting WhatsApp sidecar (node)...")
    proc = subprocess.Popen(
        [node_cmd, "index.js"],
        cwd=str(bridge_dir),
        env=env,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    return proc


# ---------------------------------------------------------------------------
# Command handling
# ---------------------------------------------------------------------------


def _extract_pincode(text: str) -> str | None:
    m = PINCODE_RE.search(text or "")
    return m.group(1) if m else None


def handle_address_command(arg: str, db: Database, state: ConversationState) -> str:
    state.clear_clarification()
    state.awaiting_address = False
    if not arg.strip():
        # /address with no argument: show current.
        stored = db.get_address()
        if not stored:
            return "No address saved yet. Send: /address <your full address with 6-digit pincode>"
        addr, pin = stored
        return f"Current address: {addr}\nPincode: {pin}"
    pin = _extract_pincode(arg)
    if not pin:
        return "Couldn't find a 6-digit pincode in your address. Please include it."
    db.set_address(arg.strip(), pin)
    return f"Saved. Pincode: {pin}. Use /address to view or replace."


def handle_help() -> str:
    return (
        "*Grocery Price Bot — how to use*\n"
        "Send a comma-separated grocery list (max 5 items).\n"
        "Example: _milk 500ml, bread, eggs, atta 5kg, biscuits_\n"
        "\n"
        "Commands:\n"
        "/address <addr> — set delivery address (must include 6-digit pincode)\n"
        "/address — show currently saved address\n"
        "/clear — cancel a pending clarification\n"
        "/help — this message"
    )


# ---------------------------------------------------------------------------
# Comparison pipeline run
# ---------------------------------------------------------------------------


async def run_comparison(
    items: list[ParsedItem],
    db: Database,
    cfg: Config,
    llm: LLMClient,
) -> tuple[list[str], list, list, str]:
    """Returns (final_message_chunks, ranked_per_item, summary, pincode)."""
    addr_pin = db.get_address()
    if not addr_pin:
        return (
            ["Address missing — send /address <full address with pincode>."],
            [], None, "",
        )
    address, pincode = addr_pin

    # Discovery (per platform per item).
    platforms = ["zepto", "blinkit", "instamart"]
    candidate_urls_by_item: dict[str, list[list[str]]] = {p: [] for p in platforms}
    for item in items:
        per = discover(db, item, platforms, ttl_days=cfg.discovery_ttl_days)
        for plat in platforms:
            candidate_urls_by_item[plat].append(per.get(plat, []))

    # Live fetch.
    adapters = [a() for a in ALL_ADAPTERS]
    # Map platform.name -> candidate URLs aligned with items.
    plat_lookup = {"zepto": "Zepto", "blinkit": "Blinkit", "instamart": "Swiggy Instamart"}
    cand_by_platform_name = {plat_lookup[k]: v for k, v in candidate_urls_by_item.items()}

    outcome = await fetch_prices(
        adapters=adapters,
        address=address,
        pincode=pincode,
        items=items,
        candidate_urls_by_platform=cand_by_platform_name,
        llm=llm,
        page_timeout_ms=cfg.page_timeout_ms,
        item_budget_seconds=cfg.item_budget_seconds,
    )

    # Rank per item.
    ranked_per_item = []
    for by_platform in outcome.per_item_results:
        live = [pd for pd in by_platform.values() if pd is not None]
        ranked_per_item.append(rank_item(live))

    # Cart aggregate.
    item_labels = [item.name + (
        f" {int(item.quantity_value)}{item.quantity_unit}"
        if item.quantity_value and item.quantity_unit else ""
    ) for item in items]
    platform_names = list(cand_by_platform_name.keys())
    summary = aggregate(item_labels, outcome.per_item_results, platform_names)

    chunks = format_response(
        pincode=pincode,
        item_labels=item_labels,
        ranked_per_item=ranked_per_item,
        cart_summary=summary,
        unserviceable_platforms=outcome.unserviceable_platforms,
    )
    return chunks, ranked_per_item, summary, pincode


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


async def handle_text_message(
    msg: dict,
    state: ConversationState,
    db: Database,
    bridge: BridgeClient,
    cfg: Config,
    parser: GroceryParser,
    llm: LLMClient,
) -> None:
    sender = msg["from"]
    raw = (msg.get("body") or "").strip()
    if msg.get("isMedia") or not raw:
        bridge.send(sender, "I can only read text grocery lists right now.")
        return

    # Command dispatch.
    lowered = raw.lower()
    if lowered.startswith("/help"):
        bridge.send(sender, handle_help())
        return
    if lowered.startswith("/clear"):
        state.clear_clarification()
        state.awaiting_address = False
        bridge.send(sender, "Cleared. Send a new grocery list any time.")
        return
    if lowered.startswith("/address"):
        arg = raw[len("/address"):].strip()
        bridge.send(sender, handle_address_command(arg, db, state))
        return

    # State: waiting for address.
    if state.awaiting_address or db.get_address() is None:
        pin = _extract_pincode(raw)
        if not pin:
            if not state.awaiting_address:
                bridge.send(
                    sender,
                    "Hi! Before we start, please send your delivery address — must include 6-digit pincode.",
                )
                state.awaiting_address = True
            else:
                bridge.send(
                    sender,
                    "Couldn't find a 6-digit pincode in your address. Please include it.",
                )
            return
        db.set_address(raw, pin)
        state.awaiting_address = False
        bridge.send(
            sender,
            f"Saved. Pincode: {pin}. You can change anytime with `/address <new address>`.",
        )
        return

    # State: waiting for clarification reply.
    if state.awaiting_clarification:
        try:
            items = parser.parse(state.pending_message or raw, clarification_reply=raw)
        except ParserError:
            bridge.send(sender, "Couldn't understand the list. Try again with comma-separated items.")
            state.clear_clarification()
            return
        except Exception as e:  # noqa: BLE001
            log.exception("LLM error in clarification: %s", e)
            bridge.send(sender, "Service hiccup. Try again in a minute.")
            state.clear_clarification()
            return
        state.clear_clarification()
        await _continue_with_parsed_items(sender, items, db, bridge, cfg, llm)
        return

    # Default: grocery list.
    try:
        items = parser.parse(raw)
    except ParserError:
        bridge.send(sender, "Couldn't understand the list. Try again with comma-separated items.")
        return
    except Exception as e:  # noqa: BLE001
        log.exception("LLM error in initial parse: %s", e)
        bridge.send(sender, "Service hiccup. Try again in a minute.")
        return

    if len(items) > cfg.max_items:
        bridge.send(
            sender,
            f"Max {cfg.max_items} items per request. You sent {len(items)}. Please split and resend.",
        )
        return

    if any(it.is_ambiguous for it in items):
        question = build_clarification_message(items)
        state.awaiting_clarification = True
        state.pending_message = raw
        state.pending_items = items
        bridge.send(sender, question)
        return

    await _continue_with_parsed_items(sender, items, db, bridge, cfg, llm)


async def _continue_with_parsed_items(
    sender: str,
    items: list[ParsedItem],
    db: Database,
    bridge: BridgeClient,
    cfg: Config,
    llm: LLMClient,
) -> None:
    if len(items) > cfg.max_items:
        bridge.send(
            sender,
            f"Max {cfg.max_items} items per request. You sent {len(items)}. Please split and resend.",
        )
        return
    addr_pin = db.get_address()
    if not addr_pin:
        bridge.send(sender, "Address missing — send /address <full address with pincode>.")
        return
    _, pincode = addr_pin
    bridge.send(
        sender,
        f"Got it. Comparing prices on Zepto, Blinkit, Instamart for delivery to {pincode}. This takes 1–2 mins.",
    )

    parser_obj = GroceryParser(llm)  # not used here but kept for future
    _ = parser_obj
    try:
        chunks, ranked_per_item, summary, pin = await run_comparison(items, db, cfg, llm)
    except Exception as e:  # noqa: BLE001
        log.exception("comparison failed: %s", e)
        bridge.send(sender, "Service hiccup. Try again in a minute.")
        return

    for chunk in chunks:
        bridge.send(sender, chunk)

    # Log query.
    try:
        db.log_query(
            raw_message=";".join(it.raw_text for it in items),
            parsed_items=[it.to_dict() for it in items],
            result={"pincode": pin, "messages": chunks},
        )
    except Exception:  # noqa: BLE001
        log.exception("query log failed")


async def main_async() -> None:
    cfg = Config.from_env()
    configure_logging(cfg.log_level)
    db = Database(cfg.db_path)
    db.prune_old_logs(90)

    if not cfg.gemini_api_key:
        sys.stderr.write("ERROR: GEMINI_API_KEY missing. Copy .env.example to .env and fill it in.\n")
        sys.exit(1)

    sidecar = spawn_sidecar(cfg.bridge_host, cfg.bridge_port)
    bridge = BridgeClient(cfg.bridge_host, cfg.bridge_port)

    def _terminate(_sig, _frame):
        log.info("shutting down...")
        try:
            sidecar.terminate()
        except Exception:  # noqa: BLE001
            pass
        sys.exit(0)

    signal.signal(signal.SIGINT, _terminate)
    signal.signal(signal.SIGTERM, _terminate)

    # Wait for sidecar ready.
    log.info("waiting for WhatsApp sidecar to be ready (scan QR if shown)...")
    for _ in range(180):  # up to ~3 minutes
        if bridge.health():
            break
        await asyncio.sleep(1)
    else:
        log.error("sidecar never became ready; exiting")
        sidecar.terminate()
        sys.exit(1)
    log.info("sidecar ready. Listening for WhatsApp messages.")

    state = ConversationState()
    llm = GeminiClient(cfg.gemini_api_key, cfg.gemini_model)
    parser = GroceryParser(llm)

    while True:
        try:
            messages = bridge.poll()
        except Exception as e:  # noqa: BLE001
            log.warning("poll failed: %s", e)
            await asyncio.sleep(2)
            continue
        for msg in messages:
            try:
                await handle_text_message(msg, state, db, bridge, cfg, parser, llm)
            except Exception as e:  # noqa: BLE001
                log.exception("unhandled error in message handler: %s", e)
                try:
                    bridge.send(msg["from"], "Service hiccup. Try again in a minute.")
                except Exception:  # noqa: BLE001
                    pass
        await asyncio.sleep(1)


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
