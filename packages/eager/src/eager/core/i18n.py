"""Minimal runtime string-table localization for Eager screenplays and UI."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

__all__ = [
    "TranslationTable",
    "list_available_locales",
    "load_locale_table",
]

logger = logging.getLogger(__name__)


class TranslationTable:
    """In-memory mapping of source strings (or IDs) to localized strings."""

    def __init__(self, locale: str = "en", entries: dict[str, str] | None = None) -> None:
        self.locale: str = locale
        self._entries: dict[str, str] = dict(entries) if entries else {}

    def translate(self, text: str, *, key: str | None = None) -> str:
        """Return localized text by explicit key or source string, falling back to ``text``."""
        if key is not None and key in self._entries:
            return self._entries[key]
        return self._entries.get(text, text)

    def __len__(self) -> int:
        """Return the number of translation entries."""
        return len(self._entries)

    def __contains__(self, key: str) -> bool:
        """Return True if ``key`` has a translation entry."""
        return key in self._entries


def load_locale_table(locales_dir: Path | None, locale: str) -> TranslationTable:
    """Load ``<locales_dir>/<locale>.json`` if present, returning an empty table on miss."""
    if locales_dir is None or not locale:
        return TranslationTable(locale=locale or "en")
    path = locales_dir / f"{locale}.json"
    if not path.is_file():
        return TranslationTable(locale=locale)
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Failed to load locale file %s: %s", path, exc)
        return TranslationTable(locale=locale)
    if not isinstance(raw, dict):
        logger.warning("Locale file %s must contain a JSON object", path)
        return TranslationTable(locale=locale)
    entries = {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
    return TranslationTable(locale=locale, entries=entries)


def list_available_locales(locales_dir: Path | None) -> list[str]:
    """Return sorted locale codes discovered in ``locales_dir`` (always includes ``'en'``)."""
    locales: set[str] = {"en"}
    if locales_dir is not None and locales_dir.is_dir():
        for path in locales_dir.glob("*.json"):
            if path.stem:
                locales.add(path.stem)
    return sorted(locales)
