"""Small romanization feature table; deterministic approximations, not IPA claims."""

from __future__ import annotations

from typing import Mapping, Sequence

from .lexeme import Inventory
from .phonology import build_segment_inventory, tokenize_sequence

# Place, manner and voicing or height, backness and rounding. An unsupported
# spelling remains distinguishable; distance ties are settled by spelling.
_CONSONANTS = {
    "p": (0, 0, 0), "b": (0, 0, 1), "f": (0, 2, 0), "v": (0, 2, 1),
    "m": (0, 3, 1), "w": (0, 4, 1), "th": (1, 2, 0), "dh": (1, 2, 1),
    "t": (2, 0, 0), "d": (2, 0, 1), "s": (2, 2, 0), "z": (2, 2, 1),
    "r": (2, 5, 1), "rh": (2, 5, 0), "l": (2, 4, 1), "n": (2, 3, 1),
    "ch": (3, 1, 0), "sh": (3, 2, 0), "y": (3, 4, 1), "k": (4, 0, 0),
    "c": (4, 0, 0), "g": (4, 0, 1), "gh": (4, 2, 1), "kh": (4, 2, 0),
    "ng": (4, 3, 1), "h": (5, 2, 0), "q": (5, 0, 0), "qu": (4, 1, 0),
}
_VOWELS = {
    "i": (0, 0, 0), "e": (1, 0, 0), "a": (2, 1, 0), "o": (1, 2, 1), "u": (0, 2, 1),
    "ae": (2, 0, 0), "ai": (2, 0, 0), "ei": (1, 0, 0), "ie": (0, 0, 0),
    "ea": (1, 0, 0), "ia": (1, 0, 0), "ou": (1, 2, 1), "oo": (0, 2, 1),
}


def segment_cost(a: str, b: str) -> int:
    if a == b:
        return 0
    for table in (_CONSONANTS, _VOWELS):
        if a in table and b in table:
            return 1 + sum(abs(x - y) for x, y in zip(table[a], table[b]))
    return 8


def distance(a: Sequence[str], b: Sequence[str]) -> float:
    """Normalised phoneme edit distance, not evidence of common ancestry."""
    previous = [8 * i for i in range(len(b) + 1)]
    for i, old in enumerate(a, 1):
        current = [i * 8]
        for j, new in enumerate(b, 1):
            cost = min(segment_cost(old, new), 8)
            current.append(min(previous[j] + 8, current[-1] + 8, previous[j - 1] + cost))
        previous = current
    return previous[-1] / (8 * max(len(a), len(b), 1))


def segments(form: str, inventory: Inventory) -> list[str]:
    return tokenize_sequence(form, build_segment_inventory(inventory.consonants, inventory.vowels))


def adapt(form: str, source: Inventory, target: Inventory, overrides: Mapping[str, str] | None = None) -> str:
    return "".join(new for _, new in adaptation(form, source, target, overrides))


def adaptation(
    form: str, source: Inventory, target: Inventory, overrides: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    """Each correspondence is chosen in the donor's original segmentation."""
    result = []
    for segment in segments(form, source):
        if segment in source.vowels or segment in _VOWELS:
            pool = target.vowels
        else:
            pool = target.consonants
        if overrides and segment in overrides:
            chosen = overrides[segment]
            if chosen not in pool:
                raise ValueError(f"Loan target outside recipient inventory: {chosen}")
        else:
            chosen = min(pool, key=lambda item: (segment_cost(segment, item), item))
        result.append((segment, chosen))
    return result
