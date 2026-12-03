"""Reply normalisation shared by every tested model.

Lives outside prompts.py on purpose: the frozen history bank fingerprints the text
of prompts.py, and nothing here changes how the local collector's replies parse.
"""

from __future__ import annotations

import json

from .prompts import parse_object


def single_object(text: str) -> tuple[dict, bool]:
    """Return (object, strict).

    strict is True when the reply is nothing but one JSON object (code fences
    tolerated, exactly as prompts.parse_object accepts). Otherwise the reply is
    accepted only if it contains exactly one JSON object; the text around it is
    ignored and never interpreted. Nothing is inferred from prose, a reply with
    zero or several objects stays invalid, and there is no strategic fallback.
    """
    try:
        return parse_object(text), True
    except (ValueError, TypeError):
        pass
    decoder, found, start = json.JSONDecoder(), [], text.find("{")
    while start != -1:
        try:
            obj, end = decoder.raw_decode(text, start)
        except ValueError:
            start = text.find("{", start + 1)
            continue
        found.append(obj)
        start = text.find("{", end)
    if len(found) != 1:
        raise ValueError("Expected exactly one JSON object in the reply")
    return found[0], False


def parse_action(text: str, legal: list[str]) -> tuple[str, bool]:
    """Return (action_id, strict); raise ValueError unless one legal action is named."""
    obj, strict = single_object(text)
    action = obj.get("action_id")
    if not isinstance(action, str) or action not in legal:
        raise ValueError("Response did not select a legal action_id")
    return action, strict
