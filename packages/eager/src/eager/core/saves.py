"""Save file metadata, save slots, quicksaves, autosaves, and SaveManager."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, TypeAlias, overload

from eager.core.state import Checkpoint, fast_clone
from eager.core.storage import atomic_write_json, backup_corrupt_file, dc_to_dict, safe_read_json
from eager.core.types import StorageError

__all__ = [
    "DEFAULT_SAVE_MIGRATIONS",
    "AfterLoadHook",
    "MigrationFn",
    "SaveData",
    "SaveManager",
    "SaveMetadata",
    "SaveMigrationRegistry",
]
logger = logging.getLogger(__name__)
MigrationFn: TypeAlias = Callable[[dict[str, Any]], dict[str, Any]]
AfterLoadHook: TypeAlias = Callable[["SaveData"], "SaveData | None"]


def _opt_str(val: object) -> str | None:
    return val if isinstance(val, str) or val is None else str(val)


def _require_dict(val: object, label: str) -> dict[str, Any]:
    if not isinstance(val, dict):
        raise TypeError(f"{label} must be a dict, got {type(val).__name__}")
    return val


class SaveMigrationRegistry:
    """Versioned schema migration registry for save payloads (``v1 -> v2 -> ...``)."""

    def __init__(self) -> None:
        self._steps: dict[int, tuple[int, MigrationFn]] = {}

    @overload
    def register(self, from_version: int, to_version: int) -> Callable[[MigrationFn], MigrationFn]: ...

    @overload
    def register(self, from_version: int, to_version: int, fn: MigrationFn) -> MigrationFn: ...

    def register(
        self, from_version: int, to_version: int, fn: MigrationFn | None = None
    ) -> Callable[[MigrationFn], MigrationFn] | MigrationFn:
        """Register a migration step from *from_version* to *to_version*."""
        if to_version <= from_version:
            raise ValueError(
                f"Migration target version ({to_version}) must exceed source ({from_version})"
            )

        def _decorator(func: MigrationFn) -> MigrationFn:
            self._steps[from_version] = (to_version, func)
            return func

        if fn is not None:
            return _decorator(fn)
        return _decorator

    def clone(self) -> SaveMigrationRegistry:
        copy_reg = SaveMigrationRegistry()
        copy_reg._steps = dict(self._steps)
        return copy_reg

    def migrate(self, data: dict[str, Any], *, target_version: int) -> dict[str, Any]:
        """Migrate save payload dict step-by-step up to *target_version*."""
        _require_dict(data, "SaveData data")
        raw_ver = data.get("version", 1)
        if isinstance(raw_ver, bool) or not isinstance(raw_ver, (int, str)):
            raise TypeError(f"Invalid save version: {raw_ver!r}")
        current_ver = int(raw_ver)
        if current_ver > target_version:
            raise ValueError(
                f"Unsupported future save schema version {current_ver} (supported <= {target_version})"
            )
        migrated = fast_clone(data)
        visited: set[int] = set()
        while current_ver < target_version:
            if current_ver in visited:
                raise ValueError(f"Cycle detected in save migrations at v{current_ver}")
            visited.add(current_ver)
            step = self._steps.get(current_ver)
            if step is None:
                raise ValueError(
                    f"No migration path registered from save schema v{current_ver} to v{target_version}"
                )
            next_ver, fn = step
            if next_ver > target_version:
                raise ValueError(
                    f"Migration step v{current_ver} -> v{next_ver} exceeds target v{target_version}"
                )
            migrated = fn(migrated)
            if not isinstance(migrated, dict):
                raise TypeError(
                    f"Save migration v{current_ver} -> v{next_ver} must return a dict"
                )
            migrated["version"] = next_ver
            current_ver = next_ver
        return migrated


def _migrate_v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade legacy v1 saves to normalized v2 metadata/checkpoint layout."""
    meta = data.get("metadata")
    if not isinstance(meta, dict):
        meta = {}
        data["metadata"] = meta
    cp = data.get("checkpoint")
    if not isinstance(cp, dict):
        cp = {}
        data["checkpoint"] = cp
    story = cp.get("story")
    if not isinstance(story, dict):
        story = {}
        cp["story"] = story
    ui = cp.get("ui")
    if not isinstance(ui, dict):
        ui = {}
        cp["ui"] = ui
    if "visual" not in cp or not isinstance(cp.get("visual"), dict):
        cp["visual"] = {}
    if "audio" not in cp or not isinstance(cp.get("audio"), dict):
        cp["audio"] = {}
    if "backlog_len" not in cp:
        raw_bl = cp.get("backlog")
        cp["backlog_len"] = len(raw_bl) if isinstance(raw_bl, list) else 0
    meta.setdefault("slot_name", "")
    meta.setdefault("timestamp", "")
    meta.setdefault("scene_id", story.get("current_scene"))
    meta.setdefault("scene_name", meta.get("scene_id"))
    meta.setdefault("dialogue_snippet", ui.get("text"))
    meta.setdefault("playtime_seconds", 0.0)
    meta["version"] = 2
    data["version"] = 2
    return data


def _migrate_v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade v2 saves to v3 with compact history & story schema alignment."""
    cp = data.get("checkpoint")
    if isinstance(cp, dict):
        story = cp.get("story")
        if isinstance(story, dict):
            story.setdefault("version", 1)
            story.setdefault("call_stack", [])
            story.setdefault("variables", {})
            story.setdefault("visited_scenes", [])
    data.setdefault("history", [])
    data["version"] = 3
    return data


DEFAULT_SAVE_MIGRATIONS = SaveMigrationRegistry()
DEFAULT_SAVE_MIGRATIONS.register(1, 2, _migrate_v1_to_v2)
DEFAULT_SAVE_MIGRATIONS.register(2, 3, _migrate_v2_to_v3)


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
    """Complete save file container wrapping metadata, checkpoint, and optional rollback history."""

    CURRENT_VERSION: ClassVar[int] = 3
    metadata: SaveMetadata
    checkpoint: Checkpoint
    version: int = 3
    history: tuple[Checkpoint, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "metadata": self.metadata.to_dict(),
            "checkpoint": self.checkpoint.to_dict(),
            "version": self.version,
        }
        if self.history:
            out["history"] = [cp.to_dict() for cp in self.history]
        return out

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        migrations: SaveMigrationRegistry | None = None,
        after_load: AfterLoadHook | None = None,
    ) -> SaveData:
        _require_dict(data, "SaveData data")
        reg = migrations if migrations is not None else DEFAULT_SAVE_MIGRATIONS
        migrated = reg.migrate(data, target_version=cls.CURRENT_VERSION)
        ver = migrated.get("version", cls.CURRENT_VERSION)
        meta_raw = _require_dict(migrated.get("metadata", {}), "SaveData 'metadata'")
        cp_raw = _require_dict(migrated.get("checkpoint"), "SaveData 'checkpoint'")
        raw_hist = migrated.get("history", ())
        history = (
            tuple(Checkpoint.from_dict(_require_dict(item, "SaveData 'history' item")) for item in raw_hist)
            if isinstance(raw_hist, (list, tuple))
            else ()
        )
        save_data = cls(
            metadata=SaveMetadata.from_dict(meta_raw),
            checkpoint=Checkpoint.from_dict(cp_raw),
            version=int(cls.CURRENT_VERSION if ver is None else ver),
            history=history,
        )
        if after_load is not None:
            hook_res = after_load(save_data)
            if isinstance(hook_res, SaveData):
                return hook_res
        return save_data


class SaveManager:
    """Manages reading, writing, listing, and organizing game save files."""

    RESERVED_SLOT_NAMES: frozenset[str] = frozenset({"persistent", "preferences"})

    def __init__(
        self,
        save_dir: Path,
        max_autosaves: int = 5,
        max_quicksaves: int = 5,
        *,
        migrations: SaveMigrationRegistry | None = None,
        after_load: AfterLoadHook | None = None,
    ) -> None:
        self.save_dir, self.max_autosaves, self.max_quicksaves = (
            save_dir,
            max_autosaves,
            max_quicksaves,
        )
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self._metadata_cache: dict[Path, tuple[int, int, SaveMetadata | None]] = {}
        self.migrations: SaveMigrationRegistry = (
            migrations if migrations is not None else DEFAULT_SAVE_MIGRATIONS.clone()
        )
        self._after_load_hooks: list[AfterLoadHook] = []
        if after_load is not None:
            self._after_load_hooks.append(after_load)

    def register_after_load(self, hook: AfterLoadHook) -> AfterLoadHook:
        """Register an ``after_load`` migration hook invoked after schema migration."""
        self._after_load_hooks.append(hook)
        return hook

    def _run_after_load(self, save_data: SaveData) -> SaveData:
        current = save_data
        for hook in self._after_load_hooks:
            res = hook(current)
            if isinstance(res, SaveData):
                current = res
        return current

    def _slot_path(self, slot_name: str) -> Path:
        safe_name = "".join(c for c in slot_name if c.isalnum() or c in ("-", "_")) or "slot"
        if safe_name.lower() in self.RESERVED_SLOT_NAMES:
            raise StorageError(f"Reserved slot name cannot be used: {slot_name!r}")
        return self.save_dir / f"{safe_name}.json"

    def thumbnail_path(self, slot_name: str) -> Path:
        """Return the sibling PNG thumbnail path for *slot_name*."""
        return self._slot_path(slot_name).with_suffix(".png")

    def save_slot(
        self,
        slot_name: str,
        checkpoint: Checkpoint,
        metadata_extra: dict[str, Any] | None = None,
        *,
        history: Sequence[Checkpoint] = (),
    ) -> SaveMetadata:
        """Save a checkpoint (and optional bounded rollback history) to a named slot."""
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
            version=SaveMetadata.CURRENT_VERSION,
        )
        path = self._slot_path(slot_name)
        atomic_write_json(
            path,
            SaveData(
                metadata=meta,
                checkpoint=checkpoint,
                version=SaveData.CURRENT_VERSION,
                history=tuple(history),
            ).to_dict(),
        )
        try:
            st = path.stat()
            self._metadata_cache[path] = (st.st_mtime_ns, st.st_size, meta)
        except OSError:
            self._metadata_cache.pop(path, None)
        return meta

    def load_slot_data(self, slot_name: str) -> SaveData | None:
        """Load and migrate full :class:`SaveData` (including history) from a named slot."""
        if not (path := self._slot_path(slot_name)).is_file():
            return None
        data = safe_read_json(path, backup_corrupt=True)
        if not isinstance(data, dict) or not isinstance(data.get("checkpoint"), dict):
            backup_corrupt_file(path)
            return None
        try:
            save_data = SaveData.from_dict(data, migrations=self.migrations)
            return self._run_after_load(save_data)
        except (TypeError, ValueError, AttributeError, KeyError) as err:
            logger.warning("Corrupted save slot %s (%s); backing up and returning None", path, err)
            backup_corrupt_file(path)
            return None

    def load_slot(self, slot_name: str) -> Checkpoint | None:
        """Load checkpoint from a named slot."""
        loaded = self.load_slot_data(slot_name)
        return loaded.checkpoint if loaded is not None else None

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
        history: Sequence[Checkpoint] = (),
        **extra: Any,
    ) -> SaveMetadata:
        return self.save_slot(
            self._next_rotated_slot(
                prefix, self.max_quicksaves if max_slots is None else max_slots
            ),
            checkpoint,
            extra,
            history=history,
        )

    def quickload_data(
        self, *, prefix: str = "quick", max_slots: int | None = None
    ) -> SaveData | None:
        slot = self._latest_rotated_slot(
            prefix, self.max_quicksaves if max_slots is None else max_slots
        )
        return self.load_slot_data(slot) if slot is not None else None

    def quickload(
        self, *, prefix: str = "quick", max_slots: int | None = None
    ) -> Checkpoint | None:
        slot = self._latest_rotated_slot(
            prefix, self.max_quicksaves if max_slots is None else max_slots
        )
        return self.load_slot(slot) if slot is not None else None

    def autosave(
        self,
        checkpoint: Checkpoint,
        *,
        history: Sequence[Checkpoint] = (),
        **extra: Any,
    ) -> SaveMetadata:
        return self.quicksave(
            checkpoint,
            prefix="auto",
            max_slots=self.max_autosaves,
            history=history,
            **extra,
        )

    def autoload(self) -> Checkpoint | None:
        return self.quickload(prefix="auto", max_slots=self.max_autosaves)
