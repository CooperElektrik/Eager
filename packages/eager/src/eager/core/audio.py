"""Audio backend protocols, audio mixer, and channel management for Eager."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, ClassVar, Protocol, TypedDict

from eager.core.assets import (
    AUDIO_CHANNEL_ALIASES,
    AssetKind,
    AssetReference,
    normalize_audio_channel,
    resolve_candidate_paths,
    validate_asset_path,
)
from eager.core.types import AudioError

__all__ = ["AudioBackend", "AudioMixer", "AudioMixerSaveState", "ChannelState", "NullAudioBackend"]
logger = logging.getLogger(__name__)


def _as_float(val: object, default: float = 0.0) -> float:
    return float(val) if isinstance(val, (int, float, str)) else default


def _opt_float(val: object) -> float | None:
    return float(val) if val is not None and isinstance(val, (int, float, str)) else None


class AudioMixerSaveState(TypedDict):
    """Serialized state representation of an AudioMixer for saves and checkpoints."""

    master_volume: float
    channel_volumes: dict[str, float]
    channels: dict[str, dict[str, object]]
    serial_counter: int


class AudioBackend(Protocol):
    """Low-level sound/music playback provider."""

    def play(
        self,
        channel: str,
        asset_path: str | Path,
        *,
        loop: bool = False,
        volume: float = 1.0,
        loop_start: float | None = None,
        loop_end: float | None = None,
    ) -> None: ...
    def stop(self, channel: str) -> None: ...
    def set_volume(self, channel: str, volume: float) -> None: ...
    def pause(self, channel: str) -> None: ...
    def resume(self, channel: str) -> None: ...
    def is_playing(self, channel: str) -> bool: ...
    def update(self, dt: float) -> None: ...
    def shutdown(self) -> None: ...


@dataclass
class ChannelState:
    """State tracking for a single audio mixer channel."""

    name: str
    current_asset: str | None = None
    volume: float = 1.0
    loop: bool = False
    is_playing: bool = False
    is_paused: bool = False
    loop_start: float | None = None
    loop_end: float | None = None
    serial: int = 0
    fade_timer: float = 0.0
    fade_duration: float = 0.0
    fade_start_vol: float = 0.0
    fade_target_vol: float = 0.0
    stop_on_fade_complete: bool = False

    def reset_fade(self) -> None:
        self.fade_timer = self.fade_duration = self.fade_start_vol = self.fade_target_vol = 0.0
        self.stop_on_fade_complete = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ChannelState:
        sv, asset = data.get("serial", 0), data.get("current_asset")
        return cls(
            name=str(data["name"]),
            current_asset=str(asset) if asset is not None else None,
            volume=_as_float(data.get("volume", 1.0), 1.0),
            loop=bool(data.get("loop", False)),
            is_playing=bool(data.get("is_playing", False)),
            is_paused=bool(data.get("is_paused", False)),
            loop_start=_opt_float(data.get("loop_start")),
            loop_end=_opt_float(data.get("loop_end")),
            serial=int(sv) if isinstance(sv, (int, str)) else 0,
            fade_timer=_as_float(data.get("fade_timer", 0.0)),
            fade_duration=_as_float(data.get("fade_duration", 0.0)),
            fade_start_vol=_as_float(data.get("fade_start_vol", 0.0)),
            fade_target_vol=_as_float(data.get("fade_target_vol", 0.0)),
            stop_on_fade_complete=bool(data.get("stop_on_fade_complete", False)),
        )


class NullAudioBackend:
    """Headless no-op audio backend recording calls for test inspection."""

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        self._playing_channels: set[str] = set()
        self._paused_channels: set[str] = set()
        self.shutdown_called: bool = False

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
        self.calls.append(("play", channel, str(asset_path), loop, volume, loop_start, loop_end))
        self._paused_channels.discard(channel)
        self._playing_channels.add(channel)

    def stop(self, channel: str) -> None:
        self.calls.append(("stop", channel))
        self._playing_channels.discard(channel)
        self._paused_channels.discard(channel)

    def set_volume(self, channel: str, volume: float) -> None:
        self.calls.append(("set_volume", channel, volume))

    def pause(self, channel: str) -> None:
        self.calls.append(("pause", channel))
        if channel in self._playing_channels:
            self._playing_channels.discard(channel)
            self._paused_channels.add(channel)

    def resume(self, channel: str) -> None:
        self.calls.append(("resume", channel))
        if channel in self._paused_channels:
            self._paused_channels.discard(channel)
            self._playing_channels.add(channel)

    def is_playing(self, channel: str) -> bool:
        return channel in self._playing_channels

    def update(self, dt: float) -> None:
        self.calls.append(("update", dt))

    def shutdown(self) -> None:
        self.shutdown_called = True
        self.calls.append(("shutdown",))


class AudioMixer:
    """Manages audio playback across music, sound, voice, and ambient channels."""

    STANDARD_CHANNELS: tuple[str, ...] = ("music", "sound", "voice", "ambient")
    CHANNEL_ALIASES: ClassVar[dict[str, str]] = AUDIO_CHANNEL_ALIASES

    @classmethod
    def normalize_channel(cls, channel: str) -> str:
        return normalize_audio_channel(channel)

    def __init__(
        self, backend: AudioBackend | None = None, asset_dir: Path | str | None = None
    ) -> None:
        self.backend: AudioBackend = backend if backend is not None else NullAudioBackend()
        self.asset_dir: Path | None = Path(asset_dir) if asset_dir is not None else None
        if backend is None:
            logger.debug("AudioMixer initialized with NullAudioBackend (headless mode)")
        self.channels: dict[str, ChannelState] = {
            n: ChannelState(name=n, loop=(n in ("music", "ambient")))
            for n in self.STANDARD_CHANNELS
        }
        self.master_volume, self.channel_volumes, self._serial_counter = (
            1.0,
            {n: 1.0 for n in self.STANDARD_CHANNELS},
            0,
        )
        self.duck_enabled, self.duck_multiplier, self._duck_level = True, 0.35, 1.0

    def _resolve_asset(self, asset_path: str, channel: str | None = None) -> Path | str:
        norm = asset_path.replace("\\", "/")
        if self.asset_dir is None:
            if (
                Path(asset_path).is_absolute()
                or Path(norm).is_absolute()
                or ".." in Path(norm).parts
            ):
                raise AudioError(f"Path traversal detected in audio asset path: {asset_path}")
            return asset_path
        raw_cand = validate_asset_path(self.asset_dir, asset_path, asset_path, AudioError)
        kind = AssetKind.VOICE if channel == "voice" else AssetKind.AUDIO
        for rel in resolve_candidate_paths(
            AssetReference(kind=kind, identifier=asset_path, channel=channel, line_number=0)
        ):
            if (cand := validate_asset_path(self.asset_dir, rel, asset_path, AudioError)).is_file():
                return cand
        return raw_cand

    def _effective_volume(self, channel: str) -> float:
        chan = self.channels.get(channel)
        vol_key = "music" if channel == "music_xfade" else channel
        duck = self._duck_level if vol_key in ("music", "ambient") and self.duck_enabled else 1.0
        return max(
            0.0,
            min(
                1.0,
                self.master_volume
                * self.channel_volumes.get(vol_key, 1.0)
                * (chan.volume if chan else 1.0)
                * duck,
            ),
        )

    def is_playing(self, channel: str) -> bool:
        chan = self.channels.get(self.normalize_channel(channel))
        return chan is not None and (
            chan.is_playing or (chan.fade_duration > 0.0 and chan.fade_target_vol > 0.0)
        )

    def play(
        self,
        channel: str,
        asset_path: str,
        *,
        loop: bool | None = None,
        fade_in: float = 0.0,
        volume: float | None = None,
        loop_start: float | None = None,
        loop_end: float | None = None,
    ) -> str:
        channel = self.normalize_channel(channel)
        if channel not in self.channels:
            self.channels[channel] = ChannelState(name=channel)
            _ = self.channel_volumes.setdefault(channel, 1.0)
        if channel == "music" and "music_xfade" in self.channels:
            xf = self.channels["music_xfade"]
            if not (xf.stop_on_fade_complete and xf.fade_duration > 0.0):
                self.stop("music_xfade")
        chan = self.channels[channel]
        is_loop = loop if loop is not None else (channel in ("music", "ambient"))
        target_vol = max(0.0, min(1.0, 1.0 if volume is None else volume))
        self._serial_counter += 1
        chan.serial, chan.current_asset, chan.loop = self._serial_counter, asset_path, is_loop
        chan.volume = 0.0 if fade_in > 0.0 else target_vol
        chan.loop_start, chan.loop_end, chan.is_playing, chan.is_paused = (
            loop_start,
            loop_end,
            True,
            False,
        )
        chan.reset_fade()
        chan.fade_duration, chan.fade_target_vol = (
            max(0.0, fade_in),
            (target_vol if fade_in > 0.0 else 0.0),
        )
        self.backend.play(
            channel,
            self._resolve_asset(asset_path, channel=channel),
            loop=is_loop,
            volume=self._effective_volume(channel),
            loop_start=loop_start,
            loop_end=loop_end,
        )
        return channel

    def stop(self, channel: str, *, fade_out: float = 0.0) -> None:
        channel = self.normalize_channel(channel)
        if channel == "music" and "music_xfade" in self.channels:
            self.stop("music_xfade", fade_out=fade_out)
        if (chan := self.channels.get(channel)) is None:
            return
        chan.reset_fade()
        if fade_out > 0.0:
            chan.fade_start_vol, chan.fade_duration, chan.stop_on_fade_complete = (
                chan.volume,
                fade_out,
                True,
            )
        else:
            chan.is_playing = chan.is_paused = False
            chan.current_asset = None
            self.backend.stop(channel)

    def stop_all(self, *, fade_out: float = 0.0) -> None:
        for name in list(self.channels):
            self.stop(name, fade_out=fade_out)

    def pause(self, channel: str) -> None:
        channel = self.normalize_channel(channel)
        if (chan := self.channels.get(channel)) and chan.is_playing:
            chan.is_paused = True
            self.backend.pause(channel)

    def resume(self, channel: str) -> None:
        channel = self.normalize_channel(channel)
        if (chan := self.channels.get(channel)) and chan.is_paused:
            chan.is_paused = False
            self.backend.resume(channel)

    def pause_all(self) -> None:
        for name in list(self.channels):
            self.pause(name)

    def resume_all(self) -> None:
        for name in list(self.channels):
            self.resume(name)

    def set_volume(self, channel: str, volume: float) -> None:
        channel = self.normalize_channel(channel)
        if (chan := self.channels.get(channel)) is not None:
            chan.volume = max(0.0, min(1.0, volume))
            chan.reset_fade()
            self.backend.set_volume(channel, self._effective_volume(channel))

    def crossfade_bgm(
        self,
        asset_path: str,
        *,
        duration: float = 1.0,
        loop: bool = True,
        volume: float | None = None,
        loop_start: float | None = None,
        loop_end: float | None = None,
    ) -> str:
        """Crossfade from the active music track to ``asset_path`` over ``duration`` seconds."""
        dur, music_active, xfade_active = (
            max(0.0, duration),
            self.is_playing("music"),
            self.is_playing("music_xfade"),
        )
        if dur <= 0.0 or (not music_active and not xfade_active):
            self.stop("music_xfade")
            return self.play(
                "music",
                asset_path,
                loop=loop,
                volume=volume,
                loop_start=loop_start,
                loop_end=loop_end,
            )
        out_chan, in_chan = ("music", "music_xfade") if music_active else ("music_xfade", "music")
        self.stop(out_chan, fade_out=dur)
        return self.play(
            in_chan,
            asset_path,
            loop=loop,
            fade_in=dur,
            volume=volume,
            loop_start=loop_start,
            loop_end=loop_end,
        )

    def set_master_volume(self, volume: float) -> None:
        self.master_volume = max(0.0, min(1.0, volume))
        for name in self.channels:
            self.backend.set_volume(name, self._effective_volume(name))

    def set_channel_volume(self, channel: str, volume: float) -> None:
        channel = self.normalize_channel(channel)
        self.channel_volumes[channel] = max(0.0, min(1.0, volume))
        self.backend.set_volume(channel, self._effective_volume(channel))
        if channel == "music" and "music_xfade" in self.channels:
            self.backend.set_volume("music_xfade", self._effective_volume("music_xfade"))

    def update(self, dt: float) -> None:
        target_duck = (
            self.duck_multiplier if (self.duck_enabled and self.is_playing("voice")) else 1.0
        )
        if abs(self._duck_level - target_duck) > 1e-4:
            self._duck_level += (target_duck - self._duck_level) * min(1.0, max(0.0, dt) * 6.0)
            for ducked in ("music", "music_xfade", "ambient"):
                if ducked in self.channels:
                    self.backend.set_volume(ducked, self._effective_volume(ducked))
        for chan in self.channels.values():
            if chan.fade_duration > 0.0 and not chan.is_paused:
                chan.fade_timer += dt
                progress = min(1.0, chan.fade_timer / chan.fade_duration)
                chan.volume = (
                    chan.fade_start_vol + (chan.fade_target_vol - chan.fade_start_vol) * progress
                )
                self.backend.set_volume(chan.name, self._effective_volume(chan.name))
                if progress >= 1.0:
                    chan.fade_duration = 0.0
                    if chan.stop_on_fade_complete:
                        chan.stop_on_fade_complete = chan.is_playing = False
                        chan.current_asset = None
                        self.backend.stop(chan.name)
            if chan.is_playing and not chan.is_paused and not self.backend.is_playing(chan.name):
                chan.is_playing = False
                chan.current_asset = None
        self.backend.update(dt)

    def shutdown(self) -> None:
        logger.debug("Shutting down audio backend %r", type(self.backend).__name__)
        self.backend.shutdown()

    def save_state(self) -> AudioMixerSaveState:
        """Save mixer state for checkpoints and saves, settling active fades."""
        channels_dict: dict[str, dict[str, object]] = {}
        for name, chan in self.channels.items():
            chan_data = chan.to_dict()
            if chan.fade_duration > 0.0:
                if chan.stop_on_fade_complete:
                    chan_data["is_playing"], chan_data["current_asset"], chan_data["volume"] = (
                        False,
                        None,
                        0.0,
                    )
                else:
                    chan_data["volume"] = chan.fade_target_vol
                chan_data.update(
                    {
                        "fade_timer": 0.0,
                        "fade_duration": 0.0,
                        "fade_start_vol": 0.0,
                        "fade_target_vol": 0.0,
                        "stop_on_fade_complete": False,
                    }
                )
            channels_dict[name] = chan_data
        return {
            "master_volume": self.master_volume,
            "channel_volumes": dict(self.channel_volumes),
            "channels": channels_dict,
            "serial_counter": self._serial_counter,
        }

    def load_state(self, state: Mapping[str, Any]) -> None:
        """Restore mixer state from checkpoint."""
        if not state:
            return
        if isinstance(mv := state.get("master_volume", 1.0), (int, float, str)):
            self.master_volume = float(mv)
        if isinstance(raw_cv := state.get("channel_volumes"), Mapping):
            self.channel_volumes = {
                str(k): float(v) for k, v in raw_cv.items() if isinstance(v, (int, float, str))
            }
        if isinstance(sc := state.get("serial_counter", 0), (int, str)):
            self._serial_counter = max(self._serial_counter, int(sc))
        raw_ch = state.get("channels")
        raw_ch_dict: dict[str, Any] = (
            {str(k): v for k, v in raw_ch.items()} if isinstance(raw_ch, Mapping) else {}
        )
        for name, data_obj in raw_ch_dict.items():
            if not isinstance(data_obj, Mapping):
                continue
            data = {str(k): v for k, v in data_obj.items()}
            chan, existing = ChannelState.from_dict(data), self.channels.get(name)
            is_same = (
                existing is not None
                and existing.is_playing
                and chan.is_playing
                and chan.current_asset is not None
                and existing.current_asset == chan.current_asset
                and existing.serial == chan.serial
                and chan.serial > 0
                and self.backend.is_playing(name)
            )
            was_paused = bool(data.get("is_paused", False))
            self.channels[name] = chan
            if is_same and existing is not None:
                self.backend.set_volume(name, self._effective_volume(name))
                if chan.is_paused and not existing.is_paused:
                    self.backend.pause(name)
                elif not chan.is_paused and existing.is_paused:
                    self.backend.resume(name)
            elif chan.is_playing and chan.current_asset:
                self.play(
                    name,
                    chan.current_asset,
                    loop=chan.loop,
                    volume=chan.volume,
                    loop_start=chan.loop_start,
                    loop_end=chan.loop_end,
                )
                if isinstance(so := data.get("serial", 0), (int, str)) and int(so) > 0:
                    chan.serial = int(so)
                if was_paused:
                    self.pause(name)
            else:
                self.stop(name)
        for name in list(self.channels):
            if name not in raw_ch_dict:
                self.stop(name)
