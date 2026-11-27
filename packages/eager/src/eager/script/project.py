"""Project configuration parser for game.toml."""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

__all__ = [
    "ProjectConfig",
]


def _parse_extension_map(raw: Any) -> dict[str, str]:
    """Normalize a list or mapping of extension symbols from game.toml into {name: doc}."""
    if isinstance(raw, list):
        return {str(item).strip(): "" for item in raw if isinstance(item, str) and item.strip()}
    if isinstance(raw, dict):
        return {str(k).strip(): str(v) for k, v in raw.items() if str(k).strip()}
    return {}


@dataclass
class ProjectConfig:
    """Settings defined in game.toml."""

    title: str = "Untitled Project"
    version: str = "0.1.0"
    author: str = "Anonymous"
    entry_script: str = "main.es"
    virtual_width: int = 1920
    virtual_height: int = 1080
    scene_backgrounds: dict[str, tuple[str, str, float]] = field(default_factory=dict)
    scale_mode: str = "letterbox"
    custom_hooks: dict[str, str] = field(default_factory=dict)
    computed_vars: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, toml_path: Path) -> ProjectConfig:
        """Load and parse game.toml configuration file."""
        if not toml_path.exists():
            logger.debug("Project config %s not found; using defaults", toml_path)
            return cls()
        logger.debug("Loading project config from %s", toml_path)
        with open(toml_path, "rb") as f:
            data = tomllib.load(f)

        game_data = data.get("game", {})
        window_data = data.get("window", {})
        pres_section = data.get("presentation", {}) or data.get("stage", {})

        scene_bgs: dict[str, tuple[str, str, float]] = {}
        scenes_sec = data.get("scenes", {})
        if isinstance(scenes_sec, dict):
            for sc_id, s_data in scenes_sec.items():
                if isinstance(s_data, dict) and "background" in s_data:
                    bg_asset = str(s_data["background"])
                    trans = str(s_data.get("transition", "crossfade"))
                    dur = float(s_data.get("duration", 0.5))
                    scene_bgs[str(sc_id)] = (bg_asset, trans, dur)
                elif isinstance(s_data, str):
                    scene_bgs[str(sc_id)] = (s_data, "crossfade", 0.5)

        ext_data = data.get("extensions", {})
        if not isinstance(ext_data, dict):
            ext_data = {}

        return cls(
            title=game_data.get("title", "Untitled Project"),
            version=game_data.get("version", "0.1.0"),
            author=game_data.get("author", "Anonymous"),
            entry_script=game_data.get("entry_script", "main.es"),
            virtual_width=int(window_data.get("width", 1920)),
            virtual_height=int(window_data.get("height", 1080)),
            scene_backgrounds=scene_bgs,
            scale_mode=str(window_data.get("scale_mode") or pres_section.get("scale_mode", "letterbox")),
            custom_hooks=_parse_extension_map(ext_data.get("custom_hooks")),
            computed_vars=_parse_extension_map(ext_data.get("computed_vars")),
        )
