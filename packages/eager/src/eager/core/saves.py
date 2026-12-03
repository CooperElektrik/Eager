"""Save file metadata, save slots, quicksaves, autosaves, and SaveManager."""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from eager.core.state import Checkpoint
from eager.core.storage import atomic_write_json, backup_corrupt_file, dc_to_dict, safe_read_json
from eager.core.types import StorageError

__all__ = ["SaveData", "SaveManager", "SaveMetadata"]
logger = logging.getLogger(__name__)


def _opt_str(val: object) -> str | None:
    return val if isinstance(val, str) or val is None else str(val)


def _require_dict(val: object, label: str) -> dict[str, Any]:
    if not isinstance(val, dict):
        raise TypeError(f"{label} must be a dict, got {type(val).__name__}")
    return val


@dataclass(frozen=True, slots=True)
class SaveMetadata:
    """Metadata displayed on save/load slot buttons and inspect views."""

    CURRENT_VERSION: ClassVar[int] = 2
    slot_name: str
    timestamp: str
    scene_id: str | None
    scene_name: str | None
    dialogue_snippet: str | None
    playtime_seconds: float = 0.0
    version: int = 2

    def to_dict(self) -> dict[str, Any]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SaveMetadata:
        _require_dict(data, "SaveMetadata data")
        pt, ver = data.get("playtime_seconds", 0.0), data.get("version", 2)
        return cls(
            slot_name=_opt_str(data.get("slot_name", "")) or "",
            timestamp=_opt_str(data.get("timestamp", "")) or "",
            scene_id=_opt_str(data.get("scene_id")),
            scene_name=_opt_str(data.get("scene_name")),
            dialogue_snippet=_opt_str(data.get("dialogue_snippet")),
            playtime_seconds=float(0.0 if pt is None else pt),
            version=int(2 if ver is None else ver),
        )

    @property
    def playtime_formatted(self) -> str:
        """Format playtime in seconds to HH:MM:SS (or MM:SS if under an hour)."""
        hours, rem = divmod(int(self.playtime_seconds), 3600)
        mins, secs = divmod(rem, 60)
        return f"{hours:02d}:{mins:02d}:{secs:02d}" if hours > 0 else f"{mins:02d}:{secs:02d}"


@dataclass(frozen=True, slots=True)
class SaveData:
    """Complete save file container wrapping metadata and checkpoint."""

    CURRENT_VERSION: ClassVar[int] = 2
    metadata: SaveMetadata
    checkpoint: Checkpoint
    version: int = 2

    def to_dict(self) -> dict[str, Any]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SaveData:
        _require_dict(data, "SaveData data")
        ver = data.get("version", 1)
        meta_raw = _require_dict(data.get("metadata", {}), "SaveData 'metadata'")
        cp_raw = _require_dict(data.get("checkpoint"), "SaveData 'checkpoint'")
        return cls(
            metadata=SaveMetadata.from_dict(meta_raw),
            checkpoint=Checkpoint.from_dict(cp_raw),
            version=int(1 if ver is None else ver),
        )


class SaveManager:
    """Manages reading, writing, listing, and organizing game save files."""

    RESERVED_SLOT_NAMES: frozenset[str] = frozenset({"persistent", "preferences"})

    def __init__(self, save_dir: Path, max_autosaves: int = 5, max_quicksaves: int = 5) -> None:
        self.save_dir, self.max_autosaves, self.max_quicksaves = (
            save_dir,
            max_autosaves,
            max_quicksaves,
        )
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self._metadata_cache: dict[Path, tuple[int, int, SaveMetadata | None]] = {}

    def _slot_path(self, slot_name: str) -> Path:
        safe_name = "".join(c for c in slot_name if c.isalnum() or c in ("-", "_")) or "slot"
        if safe_name.lower() in self.RESERVED_SLOT_NAMES:
            raise StorageError(f"Reserved slot name cannot be used: {slot_name!r}")
        return self.save_dir / f"{safe_name}.json"

    def thumbnail_path(self, slot_name: str) -> Path:
        """Return the sibling PNG thumbnail path for *slot_name*."""
        return self._slot_path(slot_name).with_suffix(".png")

    def save_slot(
        self, slot_name: str, checkpoint: Checkpoint, metadata_extra: dict[str, Any] | None = None
    ) -> SaveMetadata:
        """Save a checkpoint to a named slot."""
        scene_id, snippet, extra = (
            checkpoint.story.get("current_scene"),
            checkpoint.ui.get("text"),
            metadata_extra or {},
        )
        meta = SaveMetadata(
            slot_name=slot_name,
            timestamp=datetime.datetime.now(datetime.UTC).isoformat(),
            scene_id=scene_id,
            scene_name=extra.get("scene_name", scene_id),
            dialogue_snippet=snippet[:100] if snippet else None,
            playtime_seconds=float(extra.get("playtime_seconds", 0.0)),
            version=SaveData.CURRENT_VERSION,
        )
        path = self._slot_path(slot_name)
        atomic_write_json(
            path,
            SaveData(
                metadata=meta, checkpoint=checkpoint, version=SaveData.CURRENT_VERSION
            ).to_dict(),
        )
        try:
            st = path.stat()
            self._metadata_cache[path] = (st.st_mtime_ns, st.st_size, meta)
        except OSError:
            self._metadata_cache.pop(path, None)
        return meta

    def load_slot(self, slot_name: str) -> Checkpoint | None:
        """Load checkpoint from a named slot."""
        if not (path := self._slot_path(slot_name)).is_file():
            return None
        data = safe_read_json(path, backup_corrupt=True)
        if not isinstance(data, dict) or not isinstance(data.get("checkpoint"), dict):
            backup_corrupt_file(path)
            return None
        try:
            return SaveData.from_dict(data).checkpoint
        except (TypeError, ValueError, AttributeError, KeyError) as err:
            logger.warning("Corrupted save slot %s (%s); backing up and returning None", path, err)
            backup_corrupt_file(path)
            return None

    def get_slot_metadata(self, slot_name: str) -> SaveMetadata | None:
        """Inspect metadata for a slot without parsing full checkpoint."""
        path = self._slot_path(slot_name)
        try:
            st = path.stat()
        except OSError:
            self._metadata_cache.pop(path, None)
            return None
        cached = self._metadata_cache.get(path)
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        data = safe_read_json(path)
        meta: SaveMetadata | None = None
        if isinstance(data, dict) and isinstance(meta_data := data.get("metadata"), dict):
            try:
                meta = SaveMetadata.from_dict(meta_data)
            except (TypeError, ValueError, AttributeError, KeyError):
                meta = None
        self._metadata_cache[path] = (st.st_mtime_ns, st.st_size, meta)
        return meta

    def delete_slot(self, slot_name: str) -> bool:
        if (path := self._slot_path(slot_name)).exists():
            path.unlink()
            self._metadata_cache.pop(path, None)
            thumb = self.thumbnail_path(slot_name)
            if thumb.exists():
                thumb.unlink()
            return True
        return False

    def list_slots(self) -> list[SaveMetadata]:
        """List metadata for all existing save files, sorted newest to oldest."""
        slots = [
            meta
            for p in self.save_dir.glob("*.json")
            if p.name not in ("persistent.json", "preferences.json")
            and (meta := self.get_slot_metadata(p.stem)) is not None
        ]
        slots.sort(key=lambda s: s.timestamp, reverse=True)
        return slots

    def _slot_sort_key(self, slot_name: str) -> tuple[str, int]:
        path = self._slot_path(slot_name)
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            return ("", 0)
        meta = self.get_slot_metadata(slot_name)
        return (meta.timestamp if meta and meta.timestamp else "", mtime)

    def _next_rotated_slot(self, prefix: str, max_count: int) -> str:
        slots = [f"{prefix}_{i}" for i in range(1, max(1, max_count) + 1)]
        return next(
            (s for s in slots if not self._slot_path(s).exists()),
            min(slots, key=self._slot_sort_key),
        )

    def _latest_rotated_slot(self, prefix: str, max_count: int) -> str | None:
        existing = [
            s
            for i in range(1, max(1, max_count) + 1)
            if self._slot_path(s := f"{prefix}_{i}").exists()
        ]
        if self._slot_path(prefix).exists():
            existing.append(prefix)
        return max(existing, key=self._slot_sort_key) if existing else None

    def quicksave(
        self,
        checkpoint: Checkpoint,
        *,
        prefix: str = "quick",
        max_slots: int | None = None,
        **extra: Any,
    ) -> SaveMetadata:
        return self.save_slot(
            self._next_rotated_slot(
                prefix, self.max_quicksaves if max_slots is None else max_slots
            ),
            checkpoint,
            extra,
        )

    def quickload(
        self, *, prefix: str = "quick", max_slots: int | None = None
    ) -> Checkpoint | None:
        slot = self._latest_rotated_slot(
            prefix, self.max_quicksaves if max_slots is None else max_slots
        )
        return self.load_slot(slot) if slot is not None else None

    def autosave(self, checkpoint: Checkpoint, **extra: Any) -> SaveMetadata:
        return self.quicksave(checkpoint, prefix="auto", max_slots=self.max_autosaves, **extra)

    def autoload(self) -> Checkpoint | None:
        return self.quickload(prefix="auto", max_slots=self.max_autosaves)
