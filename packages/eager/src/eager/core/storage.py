"""Filesystem storage, JSON codec, persistent data, preferences, unlocks, and i18n."""

from __future__ import annotations

import collections.abc
import copy
import json
import logging
import math
import os
import shutil
import sys
from dataclasses import asdict, dataclass, fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any, TypeVar, cast

from eager.core.types import StorageError

__all__ = [
    "EMPTY_PNG_1X1",
    "PersistentData",
    "Preferences",
    "TranslationTable",
    "UnlockRegistry",
    "atomic_write_json",
    "backup_corrupt_file",
    "dc_from_dict",
    "dc_to_dict",
    "get_default_save_dir",
    "list_available_locales",
    "load_locale_table",
    "safe_read_json",
    "safe_resolve",
]
logger = logging.getLogger(__name__)
_T = TypeVar("_T")
EMPTY_PNG_1X1: bytes = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _dc_val(val: Any) -> Any:
    if isinstance(val, Enum):
        return val.value
    if hasattr(val, "to_dict"):
        return val.to_dict()
    if isinstance(val, dict):
        return {k: _dc_val(v) for k, v in val.items()}
    if isinstance(val, tuple):
        return [_dc_val(x) for x in val]
    if isinstance(val, list):
        return copy.deepcopy(val)
    return val


def dc_to_dict(obj: Any) -> dict[str, Any]:
    """Serialize a dataclass instance to a JSON-safe dict, preserving nested to_dict()."""
    return {
        f.name: _dc_val(getattr(obj, f.name))
        for f in fields(obj)
        if not f.name.startswith("_")
    }


def dc_from_dict(cls: type[_T], data: dict[str, Any]) -> _T:
    """Deserialize a dataclass instance from a dict using field defaults."""
    if not isinstance(data, dict):
        raise TypeError(f"{cls.__name__} data must be a dict, got {type(data).__name__}")
    assert is_dataclass(cls)
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        if f.name in data:
            val = data[f.name]
            kwargs[f.name] = copy.deepcopy(val) if isinstance(val, (dict, list)) else val
    return cls(**kwargs)


def backup_corrupt_file(file_path: Path, *, overwrite: bool = True) -> None:
    """Safely copy a corrupted file to ``<path>.corrupt.bak``."""
    try:
        if file_path.is_file():
            bak_path = file_path.with_name(file_path.name + ".corrupt.bak")
            if overwrite or not bak_path.exists():
                shutil.copy2(file_path, bak_path)
    except OSError:
        pass


def safe_resolve(
    base: Path, rel: str, exc_cls: type[Exception] = ValueError, label: str = ""
) -> Path:
    """Resolve *rel* under *base*, raising *exc_cls* on path traversal."""
    base_res = base.resolve()
    target = (base_res / rel).resolve()
    if not target.is_relative_to(base_res):
        raise exc_cls(f"{f'{label}: ' if label else ''}Path traversal detected: {rel!r}")
    return target


def get_default_save_dir(game_name: str = "default") -> Path:
    """Return platform-standard save data directory."""
    if xdg := os.environ.get("XDG_DATA_HOME"):
        base = Path(xdg)
    elif sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path.home() / ".local" / "share"
    eager_root = (base / "eager").resolve()
    if not game_name or game_name in (".", "..") or "/" in game_name or "\\" in game_name:
        raise StorageError(f"Invalid game_name for save directory: {game_name!r}")
    save_dir = safe_resolve(eager_root, game_name, StorageError, "save directory")
    if save_dir == eager_root:
        raise StorageError(f"Path traversal detected in save directory: {game_name!r}")
    save_dir.mkdir(parents=True, exist_ok=True)
    return save_dir


def _fsync_dir(dir_path: Path) -> None:
    """Flush directory metadata to disk on POSIX filesystems."""
    if os.name != "posix":
        return
    try:
        fd = os.open(dir_path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_json(file_path: Path, data: object) -> None:
    """Write JSON data atomically using a temporary file in the same directory."""
    temp_path: Path | None = None
    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = file_path.with_suffix(file_path.suffix + ".tmp")
        try:
            text = json.dumps(data, indent=2)
        except (TypeError, ValueError) as err:
            raise StorageError(f"Failed to serialize data to JSON for {file_path}: {err}") from err
        with temp_path.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        temp_path.replace(file_path)
        _fsync_dir(file_path.parent)
        logger.debug("Atomically wrote JSON to %s", file_path)
    except OSError as err:
        if not isinstance(err, StorageError):
            raise StorageError(f"I/O error writing JSON to {file_path}: {err}") from err
        raise
    finally:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def safe_read_json(
    file_path: Path, default: object = None, *, backup_corrupt: bool = False
) -> object:
    """Read JSON file safely, returning default if missing or corrupted."""
    if not file_path.exists():
        logger.debug("JSON file not found: %s (returning default)", file_path)
        return default
    try:
        return cast(object, json.loads(file_path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        logger.warning("Failed to read JSON file %s (returning default)", file_path, exc_info=True)
        if backup_corrupt:
            backup_corrupt_file(file_path)
        return default


class PersistentData(collections.abc.MutableMapping[str, Any]):
    """Persistent game state that survives playthroughs and saves."""

    def __init__(self, file_path: Path | None = None) -> None:
        self._file_path, self._data = file_path, {}
        if self._file_path is not None and self._file_path.exists():
            self.load()

    def load(self) -> None:
        """Load persistent data from disk."""
        if self._file_path is None:
            return
        if isinstance(
            loaded := safe_read_json(self._file_path, default=None, backup_corrupt=True), dict
        ):
            self._data = loaded
        else:
            if self._file_path.exists():
                backup_corrupt_file(self._file_path, overwrite=False)
            self._data = {}

    def save(self) -> None:
        """Save persistent data to disk atomically."""
        if self._file_path is not None:
            atomic_write_json(self._file_path, self._data)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self._data[key] = value

    def __delitem__(self, key: str) -> None:
        del self._data[key]

    def __iter__(self) -> collections.abc.Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        try:
            data = object.__getattribute__(self, "_data")
        except AttributeError:
            raise AttributeError(name) from None
        if name in data:
            return data[name]
        raise AttributeError(name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name.startswith("_"):
            super().__setattr__(name, value)
        else:
            self._data[name] = value

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)


@dataclass
class Preferences:
    """User configurable visual novel engine preferences."""

    text_speed: float = 50.0
    auto_forward_time: float = 3.0
    master_volume: float = 1.0
    music_volume: float = 0.8
    sfx_volume: float = 1.0
    voice_volume: float = 1.0
    ambient_volume: float = 0.8
    skip_unseen: bool = False
    autosave_enabled: bool = True
    fullscreen: bool = False
    locale: str = "en"
    font_scale: float = 1.0
    high_contrast: bool = False

    @classmethod
    def load(cls, file_path: Path) -> Preferences:
        """Load preferences from disk, filling in missing or invalid fields with defaults."""
        if not isinstance(data := safe_read_json(file_path, default={}), dict):
            return cls()
        defaults, kwargs = cls(), {}
        for f in fields(cls):
            if f.name not in data:
                continue
            val, dv = data[f.name], getattr(defaults, f.name)
            if isinstance(dv, bool) and isinstance(val, bool):
                kwargs[f.name] = val
            elif isinstance(dv, str) and isinstance(val, str) and val.strip():
                kwargs[f.name] = val.strip()
            elif (
                isinstance(dv, float)
                and isinstance(val, (int, float))
                and not isinstance(val, bool)
                and math.isfinite(float(val))
            ):
                kwargs[f.name] = float(val)
        return cls(**kwargs)

    def save(self, file_path: Path) -> None:
        """Save preferences atomically to disk."""
        atomic_write_json(file_path, asdict(self))


_KEY_CGS, _KEY_TRACKS, _KEY_SCENES, _KEY_ACHIEVEMENTS = (
    "unlocked_cgs",
    "unlocked_tracks",
    "unlocked_scenes",
    "achievements",
)


class UnlockRegistry:
    """Structured wrapper around :class:`PersistentData` for gallery & achievement unlocks."""

    def __init__(self, persistent: PersistentData) -> None:
        self._persistent = persistent

    def _get_list(self, key: str) -> list[str]:
        raw = self._persistent.get(key)
        return [str(item) for item in raw if isinstance(item, str)] if isinstance(raw, list) else []

    def _unlock(self, key: str, item_id: str) -> bool:
        clean = item_id.strip()
        if not clean or clean in (items := self._get_list(key)):
            return False
        items.append(clean)
        self._persistent[key] = items
        self._persistent.save()
        return True

    def unlock_cg(self, cg_id: str) -> bool:
        return self._unlock(_KEY_CGS, cg_id)

    def unlock_track(self, track_id: str) -> bool:
        return self._unlock(_KEY_TRACKS, track_id)

    def unlock_scene(self, scene_id: str) -> bool:
        return self._unlock(_KEY_SCENES, scene_id)

    def unlock_achievement(self, achievement_id: str) -> bool:
        return self._unlock(_KEY_ACHIEVEMENTS, achievement_id)

    @property
    def unlocked_cgs(self) -> tuple[str, ...]:
        return tuple(self._get_list(_KEY_CGS))

    @property
    def unlocked_tracks(self) -> tuple[str, ...]:
        return tuple(self._get_list(_KEY_TRACKS))

    @property
    def unlocked_scenes(self) -> tuple[str, ...]:
        return tuple(self._get_list(_KEY_SCENES))

    @property
    def achievements(self) -> tuple[str, ...]:
        return tuple(self._get_list(_KEY_ACHIEVEMENTS))

    def is_cg_unlocked(self, cg_id: str) -> bool:
        return cg_id in self._get_list(_KEY_CGS)

    def is_track_unlocked(self, track_id: str) -> bool:
        return track_id in self._get_list(_KEY_TRACKS)

    def is_scene_unlocked(self, scene_id: str) -> bool:
        return scene_id in self._get_list(_KEY_SCENES)

    def has_achievement(self, achievement_id: str) -> bool:
        return achievement_id in self._get_list(_KEY_ACHIEVEMENTS)


class TranslationTable:
    """In-memory mapping of source strings (or IDs) to localized strings."""

    def __init__(self, locale: str = "en", entries: dict[str, str] | None = None) -> None:
        self.locale, self._entries = locale, dict(entries) if entries else {}

    def translate(self, text: str, *, key: str | None = None) -> str:
        """Return localized text by explicit key or source string, falling back to ``text``."""
        return (
            self._entries[key]
            if key is not None and key in self._entries
            else self._entries.get(text, text)
        )

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key: str) -> bool:
        return key in self._entries


def load_locale_table(locales_dir: Path | None, locale: str) -> TranslationTable:
    """Load ``<locales_dir>/<locale>.json`` if present, returning an empty table on miss."""
    if locales_dir is None or not locale or not (path := locales_dir / f"{locale}.json").is_file():
        return TranslationTable(locale=locale or "en")
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Failed to load locale file %s: %s", path, exc)
        return TranslationTable(locale=locale)
    if not isinstance(raw, dict):
        logger.warning("Locale file %s must contain a JSON object", path)
        return TranslationTable(locale=locale)
    return TranslationTable(
        locale=locale,
        entries={
            str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)
        },
    )


def list_available_locales(locales_dir: Path | None) -> list[str]:
    """Return sorted locale codes discovered in ``locales_dir`` (always includes ``'en'``)."""
    locales: set[str] = {"en"}
    if locales_dir is not None and locales_dir.is_dir():
        locales.update(p.stem for p in locales_dir.glob("*.json") if p.stem)
    return sorted(locales)
