"""Grocery-list message parser and ambiguity clarifier.

The parser wraps an LLM behind ``LLMClient`` so the model is swappable
without touching pipeline code (spec §7.1). The default implementation
uses Gemini 1.5 Flash via ``google-generativeai``.

Output per item is the strict JSON schema described in the spec:
    raw_text, name, brand, quantity_value, quantity_unit,
    is_ambiguous, clarification_question
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, asdict
from typing import Protocol

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM client interface
# ---------------------------------------------------------------------------


class LLMClient(Protocol):
    """Minimal interface every LLM provider must satisfy."""

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Return the model's text output (no streaming)."""
        ...


class GeminiClient:
    """Concrete LLMClient backed by Google Gemini."""

    def __init__(self, api_key: str, model: str = "gemini-1.5-flash") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is empty — set it in .env")
        # Lazy import so unit tests don't require the package.
        import google.generativeai as genai

        genai.configure(api_key=api_key)
        self._model = genai.GenerativeModel(model)

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        combined = f"{system_prompt}\n\n---\n\n{user_prompt}"
        resp = self._model.generate_content(combined)
        # Gemini returns a candidates list; .text concatenates.
        return (resp.text or "").strip()


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class ParsedItem:
    raw_text: str
    name: str
    brand: str | None
    quantity_value: float | None
    quantity_unit: str | None
    is_ambiguous: bool
    clarification_question: str | None

    @classmethod
    def from_dict(cls, d: dict) -> "ParsedItem":
        return cls(
            raw_text=str(d.get("raw_text", "")),
            name=str(d.get("name", "")).strip(),
            brand=(d.get("brand") or None),
            quantity_value=_as_float(d.get("quantity_value")),
            quantity_unit=(d.get("quantity_unit") or None),
            is_ambiguous=bool(d.get("is_ambiguous", False)),
            clarification_question=(d.get("clarification_question") or None),
        )

    def signature(self) -> str:
        """Stable cache key combining name + brand + quantity."""
        parts = [
            self.name.lower().strip(),
            (self.brand or "").lower().strip(),
            str(self.quantity_value) if self.quantity_value is not None else "",
            (self.quantity_unit or "").lower().strip(),
        ]
        return "|".join(parts)

    def to_dict(self) -> dict:
        return asdict(self)


def _as_float(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = """You are a strict JSON-only parser for an Indian grocery shopping bot.

The user sends a free-text grocery list. Extract every distinct item into JSON.

OUTPUT FORMAT (strict): a single JSON array. Every element is an object with EXACTLY these keys:
- raw_text:            (string) the original token/phrase for this item from the user's message
- name:                (string) canonical item name, lower-case, singular, no quantity (e.g. "milk", "atta", "brown bread")
- brand:               (string|null) brand if user specified, else null
- quantity_value:      (number|null) numeric quantity (e.g. 500, 5, 1)
- quantity_unit:       (string|null) one of: ml, l, g, kg, piece, pack, dozen, or null
- is_ambiguous:        (boolean) TRUE only if BOTH: (a) the name commonly maps to >=2 distinct SKU variants, AND (b) no brand and no variant specifier is present.
                       Examples of ambiguous: bare "milk" (toned vs full-cream vs skimmed), bare "bread" (white vs brown vs atta), bare "biscuits".
                       Examples NOT ambiguous: "Amul Taaza toned milk 500ml", "atta 5kg" (default to most-rated brand), "eggs", "bananas".
- clarification_question: (string|null) ONE short line asking the disambiguating question; null if not ambiguous.

RULES:
- Return ONLY the JSON array. No prose, no markdown fences.
- Do NOT invent items the user didn't mention.
- Normalise units (e.g. "kilo"/"kgs" -> "kg", "litre" -> "l", "gms" -> "g").
- If the user already disambiguated an item in a follow-up message merged into the input, set is_ambiguous=false."""


PARSE_RETRY_LIMIT = 1  # spec: retry once, fail on second


class ParserError(Exception):
    """Raised when the LLM output cannot be coerced into the schema."""


class GroceryParser:
    """Parses a free-text grocery list into ``ParsedItem``s."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def parse(self, message: str, clarification_reply: str | None = None) -> list[ParsedItem]:
        """Parse a grocery message.

        If ``clarification_reply`` is provided the LLM is given both the
        original message and the reply, and all items must come back
        ``is_ambiguous=False`` (spec §7.1).
        """
        if clarification_reply:
            user_prompt = (
                f"Original message:\n{message}\n\n"
                f"User clarification:\n{clarification_reply}\n\n"
                "Re-parse the items using the clarifications. "
                "All items MUST be is_ambiguous=false on this pass."
            )
        else:
            user_prompt = f"User message:\n{message}"

        last_err: Exception | None = None
        for attempt in range(PARSE_RETRY_LIMIT + 1):
            raw = self.llm.generate(SYSTEM_PROMPT, user_prompt)
            try:
                items = self._coerce(raw)
                if clarification_reply:
                    # Enforce post-clarification non-ambiguity.
                    for it in items:
                        it.is_ambiguous = False
                        it.clarification_question = None
                return items
            except Exception as e:  # noqa: BLE001
                last_err = e
                log.warning("Parser attempt %d failed: %s", attempt + 1, e)
        raise ParserError(f"LLM output not parseable: {last_err}")

    @staticmethod
    def _coerce(raw: str) -> list[ParsedItem]:
        text = raw.strip()
        # Strip code fences if the model wraps the JSON.
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        # Some models add a leading explanation — try to slice the first [...] block.
        if not text.startswith("["):
            m = re.search(r"\[.*\]", text, re.DOTALL)
            if not m:
                raise ParserError("no JSON array found in LLM output")
            text = m.group(0)
        data = json.loads(text)
        if not isinstance(data, list):
            raise ParserError("LLM output was not a JSON array")
        out: list[ParsedItem] = []
        for entry in data:
            if not isinstance(entry, dict):
                raise ParserError("array element is not an object")
            item = ParsedItem.from_dict(entry)
            if not item.name:
                raise ParserError("item missing required 'name'")
            out.append(item)
        return out


def build_clarification_message(items: list[ParsedItem]) -> str:
    """Combine per-item clarification questions into a single user message."""
    questions = [it for it in items if it.is_ambiguous and it.clarification_question]
    if not questions:
        return ""
    lines = ["For better matches:"]
    for i, it in enumerate(questions, start=1):
        lines.append(f"({i}) {it.name} — {it.clarification_question}")
    return " ".join(lines[:1]) + " " + " ".join(lines[1:])


# ---------------------------------------------------------------------------
# Helper: candidate-matching LLM call (used by fetcher §7.5 step 4)
# ---------------------------------------------------------------------------


CANDIDATE_MATCH_SYSTEM = """You select the best matching product candidate for a user's grocery item.

Inputs:
- target: the user's intended item with name, brand (maybe null), quantity_value, quantity_unit.
- candidates: a JSON array of {index, title, raw_brand, quantity_in_title}.

Return ONLY a JSON object: {"choice": <index integer or null>}.
Choose null if no candidate is a reasonable match.
Prefer exact brand match, then exact quantity match. Reject obviously different products (e.g. cookies when target is biscuits is ok; soap when target is milk is not)."""


def pick_best_candidate(
    llm: LLMClient, target: ParsedItem, candidates: list[dict]
) -> int | None:
    if not candidates:
        return None
    user_prompt = json.dumps(
        {"target": target.to_dict(), "candidates": candidates},
        ensure_ascii=False,
    )
    try:
        raw = llm.generate(CANDIDATE_MATCH_SYSTEM, user_prompt).strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        choice = data.get("choice")
        if choice is None:
            return None
        idx = int(choice)
        if 0 <= idx < len(candidates):
            return idx
    except Exception as e:  # noqa: BLE001
        log.warning("Candidate-match LLM error: %s — defaulting to candidate 0", e)
    # Fallback: first candidate.
    return 0
