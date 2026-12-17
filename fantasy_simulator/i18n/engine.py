"""
i18n/engine.py - Minimal localization helpers for CLI and generated narrative text.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Iterator

from .ja import TEXT_JA, TERMS_JA
from .en import TEXT_EN, TERMS_EN


_LOCALE = "en"
_SCOPED_LOCALE: ContextVar[str | None] = ContextVar("fantasy_simulator_locale", default=None)

_TEXT: Dict[str, Dict[str, str]] = {
    "ja": TEXT_JA,
    "en": TEXT_EN,
}

_TERMS: Dict[str, Dict[str, str]] = {
    "ja": TERMS_JA,
    "en": TERMS_EN,
}


def set_locale(locale: str) -> str:
    """Set the active locale, or the process default outside a locale scope."""
    global _LOCALE
    resolved = locale if locale in _TEXT else "en"
    if _SCOPED_LOCALE.get() is None:
        _LOCALE = resolved
    else:
        _SCOPED_LOCALE.set(resolved)
    return resolved


def get_locale() -> str:
    """Return this context's locale, falling back to the legacy process default."""
    return _SCOPED_LOCALE.get() or _LOCALE


def normalize_locale(locale: str | None) -> str:
    if locale is None:
        return get_locale()
    return locale if locale in _TEXT else "en"


@contextmanager
def use_locale(locale: str) -> Iterator[str]:
    """Use an explicit display locale in this context until the block exits."""
    resolved = normalize_locale(locale)
    token = _SCOPED_LOCALE.set(resolved)
    try:
        yield resolved
    finally:
        _SCOPED_LOCALE.reset(token)


def tr_for_locale(locale: str | None, key: str, **kwargs: object) -> str:
    resolved_locale = normalize_locale(locale)
    table = _TEXT.get(resolved_locale, _TEXT["en"])
    fallback = _TEXT["en"]
    template = table.get(key, fallback.get(key, key))
    return template.format(**kwargs)


def tr_term_for_locale(locale: str | None, term: str) -> str:
    table = _TERMS.get(normalize_locale(locale), {})
    return table.get(term, term)


def tr(key: str, **kwargs: object) -> str:
    return tr_for_locale(None, key, **kwargs)


def tr_term(term: str) -> str:
    return tr_term_for_locale(None, term)
