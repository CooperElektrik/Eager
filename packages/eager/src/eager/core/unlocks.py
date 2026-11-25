"""Persistent unlock registry for CGs, music tracks, scenes, and achievements."""

from __future__ import annotations

from eager.core.persistent import PersistentData

__all__ = [
    "UnlockRegistry",
]

_KEY_CGS = "unlocked_cgs"
_KEY_TRACKS = "unlocked_tracks"
_KEY_SCENES = "unlocked_scenes"
_KEY_ACHIEVEMENTS = "achievements"


class UnlockRegistry:
    """Structured wrapper around :class:`PersistentData` for gallery & achievement unlocks."""

    def __init__(self, persistent: PersistentData) -> None:
        self._persistent = persistent

    def _get_list(self, key: str) -> list[str]:
        raw = self._persistent.get(key)
        if not isinstance(raw, list):
            return []
        return [str(item) for item in raw if isinstance(item, str)]

    def _unlock(self, key: str, item_id: str) -> bool:
        clean = item_id.strip()
        if not clean:
            return False
        items = self._get_list(key)
        if clean in items:
            return False
        items.append(clean)
        self._persistent[key] = items
        self._persistent.save()
        return True

    def unlock_cg(self, cg_id: str) -> bool:
        """Unlock a CG entry by ID; returns True if newly unlocked."""
        return self._unlock(_KEY_CGS, cg_id)

    def unlock_track(self, track_id: str) -> bool:
        """Unlock a music track by ID; returns True if newly unlocked."""
        return self._unlock(_KEY_TRACKS, track_id)

    def unlock_scene(self, scene_id: str) -> bool:
        """Unlock a scene for Scene Replay; returns True if newly unlocked."""
        return self._unlock(_KEY_SCENES, scene_id)

    def unlock_achievement(self, achievement_id: str) -> bool:
        """Unlock an achievement by ID; returns True if newly unlocked."""
        return self._unlock(_KEY_ACHIEVEMENTS, achievement_id)

    @property
    def unlocked_cgs(self) -> tuple[str, ...]:
        """Return all unlocked CG IDs in unlock order."""
        return tuple(self._get_list(_KEY_CGS))

    @property
    def unlocked_tracks(self) -> tuple[str, ...]:
        """Return all unlocked music track IDs in unlock order."""
        return tuple(self._get_list(_KEY_TRACKS))

    @property
    def unlocked_scenes(self) -> tuple[str, ...]:
        """Return all unlocked scene IDs in unlock order."""
        return tuple(self._get_list(_KEY_SCENES))

    @property
    def achievements(self) -> tuple[str, ...]:
        """Return all unlocked achievement IDs in unlock order."""
        return tuple(self._get_list(_KEY_ACHIEVEMENTS))

    def is_cg_unlocked(self, cg_id: str) -> bool:
        """Return True if ``cg_id`` is unlocked."""
        return cg_id in self._get_list(_KEY_CGS)

    def is_track_unlocked(self, track_id: str) -> bool:
        """Return True if ``track_id`` is unlocked."""
        return track_id in self._get_list(_KEY_TRACKS)

    def is_scene_unlocked(self, scene_id: str) -> bool:
        """Return True if ``scene_id`` is unlocked."""
        return scene_id in self._get_list(_KEY_SCENES)

    def has_achievement(self, achievement_id: str) -> bool:
        """Return True if ``achievement_id`` is unlocked."""
        return achievement_id in self._get_list(_KEY_ACHIEVEMENTS)
