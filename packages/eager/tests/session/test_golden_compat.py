"""Golden state compatibility test for v2 saves, checkpoints, persistent, and preferences."""

from __future__ import annotations

import json
from pathlib import Path

import eager.script
from eager.session import GameSession

_GOLDEN_SCRIPT = """\
@character alice "Alice"
@default score = 10
@default flag = false

## Start --- start
~ play_bgm theme volume=0.5
~ bg forest
~ show alice happy at center
alice (happy): "Hello, world!"
"""

_GOLDEN_SAVE = {
    "version": 2,
    "metadata": {
        "version": 2,
        "slot_name": "golden_slot",
        "timestamp": "2026-01-01T00:00:00+00:00",
        "scene_id": "start",
        "scene_name": "start",
        "dialogue_snippet": "Hello, world!",
        "playtime_seconds": 42.5,
    },
    "checkpoint": {
        "story": {
            "version": 1,
            "current_scene": "start",
            "beat_index": 3,
            "call_stack": [],
            "variables": {"score": 10, "flag": False},
            "visited_scenes": ["start"],
            "pending_choice_beat": None,
            "next_transition_target": None,
            "just_entered_scene": False,
            "is_ended": False,
            "rng_state": [1234567890123456789, 1442695040888963407],
            "preamble_index": 2,
            "preamble_done": True,
        },
        "visual": {
            "compositor": {
                "stage": {
                    "layers": {
                        "background": {
                            "name": "background",
                            "z_order": 0,
                            "visible": True,
                            "opacity": 1.0,
                            "elements": {
                                "bg_main": {
                                    "element_id": "bg_main",
                                    "state": {
                                        "asset_id": "bg/forest",
                                        "position": {"x": 0.0, "y": 0.0},
                                        "anchor": "top_left",
                                        "opacity": 1.0,
                                        "scale": {"x": 1.0, "y": 1.0},
                                        "rotation": 0.0,
                                        "tint": {"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0},
                                        "visible": True,
                                        "flip_h": False,
                                        "flip_v": False,
                                        "z_index": 0,
                                    },
                                }
                            },
                        },
                    },
                },
                "virtual_width": 1920,
                "virtual_height": 1080,
                "camera": {"x": 0.0, "y": 0.0, "zoom": 1.0},
            },
            "scene_backgrounds": {},
        },
        "audio": {
            "master_volume": 1.0,
            "channel_volumes": {"music": 1.0, "sound": 1.0, "voice": 1.0, "ambient": 1.0},
            "channels": {
                "music": {
                    "name": "music",
                    "current_asset": "theme",
                    "volume": 0.5,
                    "loop": True,
                    "is_playing": True,
                    "is_paused": False,
                    "loop_start": None,
                    "loop_end": None,
                    "serial": 1,
                    "fade_timer": 0.0,
                    "fade_duration": 0.0,
                    "fade_start_vol": 0.0,
                    "fade_target_vol": 0.0,
                    "stop_on_fade_complete": False,
                }
            },
        },
        "backlog_len": 1,
        "ui": {
            "speaker": "Alice",
            "text": "Hello, world!",
            "emotion": "happy",
            "choices": [],
            "nvl_mode": False,
            "nvl_entries": [],
            "text_input": None,
        },
    },
}


def test_golden_v2_save_roundtrip(tmp_path: Path) -> None:
    save_dir = tmp_path / "saves"
    save_dir.mkdir()
    (save_dir / "golden_slot.json").write_text(json.dumps(_GOLDEN_SAVE), encoding="utf-8")
    (save_dir / "persistent.json").write_text(
        json.dumps(
            {"seen_beats": ["start:3"], "unlocked_endings": ["good"], "globals": {"runs": 2}}
        ),
        encoding="utf-8",
    )
    (save_dir / "preferences.json").write_text(
        json.dumps({"text_speed": 60.0, "master_volume": 0.8, "fullscreen": False}),
        encoding="utf-8",
    )

    session = GameSession(eager.script.parse_graph(_GOLDEN_SCRIPT), save_dir=save_dir)
    from eager.session import SaveController

    assert isinstance(session.saves, SaveController)
    assert session.load_game("golden_slot") is True
    assert session.vm.get_variable("score") == 10
    assert session.vm.get_variable("flag") is False
    assert session.vm.save().rng_state == [1234567890123456789, 1442695040888963407]
    bg_items = [item for item in session.compositor.render_list() if item.layer == "background"]
    assert len(bg_items) == 1
    assert bg_items[0].asset_id == "bg/forest"
    assert session.audio.channels["music"].current_asset == "theme"
    assert session.audio.channels["music"].volume == 0.5
    assert session.director.ui_state.text == "Hello, world!"
    assert session.checkpoints.depth >= 1
