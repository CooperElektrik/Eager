"""Tests for PygletAudioBackend."""

from __future__ import annotations

import wave
from pathlib import Path

import pytest


def _create_dummy_wav(
    path: Path,
    *,
    channels: int = 2,
    duration_sec: float = 0.5,
    sample_rate: int = 44100,
) -> Path:
    """Create a short dummy valid WAV file."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        num_frames = int(duration_sec * sample_rate)
        wf.writeframes(b"\x00" * (num_frames * channels * 2))
    return path


def test_pyglet_audio_backend(tmp_path: Path) -> None:
    pytest.importorskip("pyglet")
    from eager.backends.audio.pyglet import PygletAudioBackend

    wav_path = str(_create_dummy_wav(tmp_path / "test.wav"))
    backend = PygletAudioBackend()
    try:
        backend.play("music", wav_path, loop=True, volume=0.8, loop_start=0.1, loop_end=0.4)
        assert backend.is_playing("music")

        backend.set_volume("music", 0.5)
        backend.update(0.1)

        backend.pause("music")
        backend.resume("music")

        backend.stop("music")
        assert not backend.is_playing("music")
    finally:
        backend.shutdown()


def test_pyglet_audio_backend_static_source_caching(tmp_path: Path) -> None:
    """Verify short sound effects (sfx) cache StaticSource instances."""
    pytest.importorskip("pyglet")
    from eager.backends.audio.pyglet import PygletAudioBackend

    audio_dir = tmp_path / "audio"
    audio_dir.mkdir(parents=True)
    wav_file = _create_dummy_wav(audio_dir / "sfx.wav", channels=1, duration_sec=0.1)

    backend = PygletAudioBackend()
    try:
        backend.play("sfx", str(wav_file), loop=False)
        assert str(wav_file) in backend._static_sources
        cached_source = backend._static_sources[str(wav_file)]

        # Second play of the same sfx should reuse the cached source
        backend.play("sfx", str(wav_file), loop=False)
        assert backend._static_sources[str(wav_file)] is cached_source
    finally:
        backend.shutdown()
        assert len(backend._static_sources) == 0
