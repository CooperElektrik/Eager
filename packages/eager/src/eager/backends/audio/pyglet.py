"""Pyglet-based audio playback backend for Eager-Graphics."""

from __future__ import annotations

import logging
import weakref
from collections import OrderedDict
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    import pyglet
    import pyglet.media
except ImportError as err:
    msg = "Pyglet is not installed. Install with 'pip install eager[pyglet]' or 'pip install pyglet'."
    raise ImportError(msg) from err

__all__ = ["PygletAudioBackend"]


class PygletAudioBackend:
    """Pyglet-based audio backend implementing AudioBackend protocol."""

    MAX_STATIC_SOURCES: int = 64

    def __init__(self) -> None:
        self._players: dict[str, pyglet.media.Player] = {}
        self._loop_points: dict[str, tuple[float | None, float | None]] = {}
        self._static_sources: OrderedDict[str, pyglet.media.Source] = OrderedDict()

    def _release_player(self, channel: str, player: pyglet.media.Player) -> None:
        try:
            player.pause()
            player.delete()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to release player on channel %r: %s", channel, exc)

    def _load_source(self, channel: str, path_str: str) -> pyglet.media.Source | None:
        from eager.core.assets import normalize_audio_channel

        if normalize_audio_channel(channel) == "sound" or channel == "ui":
            if (cached := self._static_sources.get(path_str)) is not None:
                self._static_sources.move_to_end(path_str)
                return cached
            try:
                loaded = pyglet.media.load(path_str, streaming=False)
                src = (
                    loaded
                    if isinstance(loaded, pyglet.media.StaticSource)
                    else pyglet.media.StaticSource(loaded)
                )
                if len(self._static_sources) >= self.MAX_STATIC_SOURCES:
                    self._static_sources.popitem(last=False)
                self._static_sources[path_str] = src
                return src
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to load static audio for %r from %r: %s", channel, path_str, exc
                )

        for streaming in (True, False):
            try:
                return pyglet.media.load(path_str, streaming=streaming)
            except Exception as exc:  # noqa: BLE001
                if not streaming:
                    logger.warning(
                        "Failed to load audio for %r from %r: %s", channel, path_str, exc
                    )
        return None

    def play(
        self,
        channel: str,
        asset_path: str | Path,
        *,
        loop: bool = False,
        volume: float = 1.0,
        loop_start: float | None = None,
        loop_end: float | None = None,
    ) -> None:
        """Start playback of an audio asset using Pyglet media player."""
        path_str = str(asset_path)
        self.stop(channel)
        if (source := self._load_source(channel, path_str)) is None:
            return
        try:
            player = pyglet.media.Player()
            player.queue(source)
            player.volume = max(0.0, min(1.0, volume))
            if loop:
                self._loop_points[channel] = (loop_start, loop_end)
                player.loop = loop_start is None and loop_end is None
                if not player.loop:
                    player_ref = weakref.ref(player)
                    static_ref = (
                        weakref.ref(source)
                        if isinstance(source, pyglet.media.StaticSource)
                        else None
                    )

                    backend_ref = weakref.ref(self)

                    @player.event
                    def on_player_eos() -> None:
                        if (active := player_ref()) is None:
                            return
                        if (
                            (backend := backend_ref()) is None
                            or backend._players.get(channel) is not active
                        ):
                            return
                        try:
                            nxt = (
                                static_ref()
                                if static_ref is not None
                                else backend._load_source(channel, path_str)
                            )
                            if nxt is None:
                                return
                            active.queue(nxt)
                            active.seek(loop_start if loop_start is not None else 0.0)
                            active.play()
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Failed to seek/loop on EOS for %r: %s", channel, exc)
            else:
                self._loop_points.pop(channel, None)
                player.loop = False
            self._players[channel] = player
            player.play()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to play audio on %r from %r: %s", channel, path_str, exc)
            self._players.pop(channel, None)
            self._loop_points.pop(channel, None)

    def stop(self, channel: str) -> None:
        if (player := self._players.pop(channel, None)) is not None:
            self._release_player(channel, player)
            self._loop_points.pop(channel, None)

    def set_volume(self, channel: str, volume: float) -> None:
        if (p := self._players.get(channel)) is not None:
            p.volume = max(0.0, min(1.0, volume))

    def pause(self, channel: str) -> None:
        if (p := self._players.get(channel)) is not None:
            p.pause()

    def resume(self, channel: str) -> None:
        if (p := self._players.get(channel)) is not None:
            p.play()

    def is_playing(self, channel: str) -> bool:
        return bool((p := self._players.get(channel)) is not None and p.playing)

    def update(self, dt: float) -> None:
        for ch, player in list(self._players.items()):
            if not player.playing or ch not in self._loop_points:
                continue
            loop_start, loop_end = self._loop_points[ch]
            if loop_end is not None and player.time >= loop_end:
                try:
                    player.seek(loop_start if loop_start is not None else 0.0)
                    player.play()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to seek/loop at loop_end on %r: %s", ch, exc)

    def shutdown(self) -> None:
        for ch, player in list(self._players.items()):
            self._release_player(ch, player)
        self._players.clear()
        self._loop_points.clear()
        self._static_sources.clear()
