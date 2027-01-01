"""Playstyles that still work in matches but are shown to players NOWHERE: not on card images, rcview, rcdata or
rcplaystyles. rcplaystyles only says that some cards carry a hidden playstyle.

Default: CheatCode, Genius and Overdrive (Overdrive always follows CheatCode). Change it with /playstylehide (owner); saved in hidden_playstyles.json.
After a change, run /refreshcards so the card pictures are redrawn.
"""
from __future__ import annotations

import json
from pathlib import Path

_FILE = Path(__file__).with_name("hidden_playstyles.json")
DEFAULT = {"CheatCode", "Genius"}
FOLLOWS = {"overdrive": "cheatcode"}      # hidden whenever the other one is hidden


def _load() -> set[str]:
    try:
        return set(json.loads(_FILE.read_text()))
    except Exception:
        return set(DEFAULT)


HIDDEN: set[str] = _load()


def is_hidden(name) -> bool:
    low, n = {h.lower() for h in HIDDEN}, str(name or "").strip().lower()
    return n in low or FOLLOWS.get(n) in low


def visible(names) -> list:
    """The names without the hidden ones (for everything a player can see)."""
    return [n for n in names or [] if not is_hidden(n)]


def set_hidden(name: str, hide: bool) -> set[str]:
    if hide:
        HIDDEN.add(name)
    else:
        HIDDEN.discard(name)
    _FILE.write_text(json.dumps(sorted(HIDDEN)))
    return HIDDEN
