"""Playstyles that still work in matches but are NOT drawn on card images (badge + name).

Default: CheatCode and Genius. Change it with /playstylehide (owner); saved in hidden_playstyles.json.
After a change, run /refreshcards so the card pictures are redrawn.
"""
from __future__ import annotations

import json
from pathlib import Path

_FILE = Path(__file__).with_name("hidden_playstyles.json")
DEFAULT = {"CheatCode", "Genius"}


def _load() -> set[str]:
    try:
        return set(json.loads(_FILE.read_text()))
    except Exception:
        return set(DEFAULT)


HIDDEN: set[str] = _load()


def is_hidden(name) -> bool:
    return str(name or "").strip().lower() in {h.lower() for h in HIDDEN}


def set_hidden(name: str, hide: bool) -> set[str]:
    if hide:
        HIDDEN.add(name)
    else:
        HIDDEN.discard(name)
    _FILE.write_text(json.dumps(sorted(HIDDEN)))
    return HIDDEN
