"""Tests for the grocery-list parser using a fake LLM client.

Run with: ``python -m tests.test_parser`` from ``grocery-bot/``.
No external API calls, no pytest.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running as a script from project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.parser import (  # noqa: E402
    GroceryParser,
    ParsedItem,
    ParserError,
    build_clarification_message,
)


class FakeLLM:
    """Returns canned responses in order."""

    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if not self._replies:
            raise AssertionError("FakeLLM out of replies")
        return self._replies.pop(0)


def _items_json(items: list[dict]) -> str:
    return json.dumps(items)


def test_parses_unambiguous_list() -> None:
    canned = _items_json(
        [
            {
                "raw_text": "amul taaza toned milk 500ml",
                "name": "toned milk",
                "brand": "amul taaza",
                "quantity_value": 500,
                "quantity_unit": "ml",
                "is_ambiguous": False,
                "clarification_question": None,
            },
            {
                "raw_text": "eggs",
                "name": "eggs",
                "brand": None,
                "quantity_value": None,
                "quantity_unit": None,
                "is_ambiguous": False,
                "clarification_question": None,
            },
        ]
    )
    parser = GroceryParser(FakeLLM([canned]))
    items = parser.parse("amul taaza toned milk 500ml, eggs")
    assert len(items) == 2
    assert items[0].name == "toned milk"
    assert items[0].brand == "amul taaza"
    assert items[0].quantity_value == 500
    assert items[0].quantity_unit == "ml"
    assert items[1].is_ambiguous is False


def test_flags_ambiguous_items() -> None:
    canned = _items_json(
        [
            {
                "raw_text": "milk",
                "name": "milk",
                "brand": None,
                "quantity_value": None,
                "quantity_unit": None,
                "is_ambiguous": True,
                "clarification_question": "toned, full cream, or skimmed?",
            }
        ]
    )
    parser = GroceryParser(FakeLLM([canned]))
    items = parser.parse("milk")
    assert items[0].is_ambiguous is True
    msg = build_clarification_message(items)
    assert "milk" in msg
    assert "toned" in msg


def test_strips_code_fences() -> None:
    canned = "```json\n" + _items_json([{
        "raw_text": "bread", "name": "bread", "brand": None,
        "quantity_value": None, "quantity_unit": None,
        "is_ambiguous": False, "clarification_question": None,
    }]) + "\n```"
    parser = GroceryParser(FakeLLM([canned]))
    items = parser.parse("bread")
    assert len(items) == 1
    assert items[0].name == "bread"


def test_retries_once_then_fails() -> None:
    parser = GroceryParser(FakeLLM(["garbage", "still garbage"]))
    try:
        parser.parse("milk")
    except ParserError:
        pass
    else:
        raise AssertionError("expected ParserError")


def test_clarification_pass_forces_unambiguous() -> None:
    # Even if the LLM (incorrectly) returns is_ambiguous=true on the 2nd pass,
    # the parser must override it.
    canned = _items_json(
        [
            {
                "raw_text": "milk",
                "name": "toned milk",
                "brand": "amul",
                "quantity_value": 500,
                "quantity_unit": "ml",
                "is_ambiguous": True,
                "clarification_question": "still ambiguous?",
            }
        ]
    )
    parser = GroceryParser(FakeLLM([canned]))
    items = parser.parse("milk", clarification_reply="amul toned 500ml")
    assert items[0].is_ambiguous is False
    assert items[0].clarification_question is None


def test_signature_stable() -> None:
    a = ParsedItem("milk 500ml", "milk", "amul", 500, "ml", False, None)
    b = ParsedItem("milk 500ml", "Milk", "AMUL", 500, "ml", False, None)
    assert a.signature() == b.signature()


def main() -> None:
    test_parses_unambiguous_list()
    test_flags_ambiguous_items()
    test_strips_code_fences()
    test_retries_once_then_fails()
    test_clarification_pass_forces_unambiguous()
    test_signature_stable()
    print("test_parser: OK")


if __name__ == "__main__":
    main()
