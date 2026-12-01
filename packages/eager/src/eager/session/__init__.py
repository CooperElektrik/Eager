"""Unified game session controller and checkpoint manager for Eager visual novels."""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from eager.core.events import (
    AppendEvent,
    ChoicePromptEvent,
    DialogueEvent,
    EventDispatcher,
    FreshBoxEvent,
    InputAction,
    Keymap,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
    StoryEvent,
    TextInputPromptEvent,
    normalize_keysym,
)
from eager.core.saves import SaveManager
from eager.core.state import Checkpoint, CheckpointHistory, StorySnapshot
from eager.core.storage import (
    EMPTY_PNG_1X1,
    PersistentData,
    Preferences,
    TranslationTable,
    UnlockRegistry,
    get_default_save_dir,
    list_available_locales,
    load_locale_table,
)
from eager.core.types import CHARACTER_KNOWN_KEYS

if TYPE_CHECKING:
    from eager.script.graph import SceneGraph
    from eager.stage.compositor import StageCompositor
    from eager.stage.director import StageDirector
    from eager.ui.components import UIOverlay
    from eager.ui.screens import ScreenManager

from eager.script.ast import resolve_project_entry
from eager.script.graph import to_graph
from eager.script.includes import parse_file
from eager.script.parser import slugify
from eager.vm.runtime import StoryRuntimeError, StoryVM

logger = logging.getLogger(__name__)

__all__ = [
    "GameSession",
]

_UNSET: Final[object] = object()
_HOOK_RESULT_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_HOOK_RESULT_PERSISTENT_RE = re.compile(r"^persistent\.[A-Za-z][A-Za-z0-9_]*$")


def _resolve_save_game_id(config: Any, script_path: Path | None) -> str:
    """Derive a per-project save folder name from config title or project directory."""
    title = getattr(config, "title", None)
    if isinstance(title, str) and title.strip():
        slug = slugify(title)
        if slug:
            return slug
    if script_path is not None:
        entry_script = getattr(config, "entry_script", None)
        if script_path.name == "main.es" or entry_script == "main.es":
            parent_slug = slugify(script_path.parent.resolve().name)
            if parent_slug:
                return parent_slug
        return slugify(script_path.stem) or "default"
    return "default"


class GameSession:
    """Backend-agnostic controller that coordinates narrative execution, compositor,"""

    INTERACTION_TYPES = frozenset(
        {
            "dialogue",
            "narration",
            "append",
            "fresh_box",
            "choice_prompt",
            "text_input_prompt",
            "story_end",
        }
    )

    def __init__(
        self,
        project_or_script: str | Path | Any,
        *,
        backend: str = "null",
        audio_backend: Any = None,
        asset_dir: str | Path | None = None,
        virtual_width: int = 1920,
        virtual_height: int = 1080,
        rollback_limit: int = 100,
        config: Any = None,
        save_dir: str | Path | None = None,
        stage: StageDirector | Any | None = None,
        ui: UIOverlay | Any | None = None,
        screens: ScreenManager | Any | None = None,
        headless: bool = False,
        renderer: Any = None,
    ) -> None:
        self.script_path = (
            Path(project_or_script) if isinstance(project_or_script, (str, Path)) else None
        )
        self.backend = backend
        self.asset_dir = Path(asset_dir) if asset_dir is not None else None
        self._custom_save_dir = Path(save_dir) if save_dir is not None else None
        if config is not None:
            virtual_width = (
                getattr(config, "virtual_width", None) or virtual_width
                if virtual_width == 1920
                else virtual_width
            )
            virtual_height = (
                getattr(config, "virtual_height", None) or virtual_height
                if virtual_height == 1080
                else virtual_height
            )
        self.virtual_width, self.virtual_height, self.config = virtual_width, virtual_height, config
        if renderer is None and (headless or backend == "null"):
            from eager.backends.renderers.null import NullRenderBackend

            renderer = NullRenderBackend()
        self.renderer: Any = renderer
        self._last_renderer: Any = None
        self._playtime: float = 0.0
        if isinstance(project_or_script, (str, Path)):
            target, _ = resolve_project_entry(Path(project_or_script), config=config)
            self.script_path = target
            self.graph: SceneGraph = to_graph(parse_file(target))
        elif hasattr(project_or_script, "graph"):
            self.graph = cast("SceneGraph", project_or_script.graph)
        else:
            self.graph = cast("SceneGraph", project_or_script)
        from eager.core.audio import AudioMixer
        from eager.core.state import Backlog

        resolved_save_dir = self._custom_save_dir or get_default_save_dir(
            _resolve_save_game_id(config, self.script_path)
        )
        self.persistent = PersistentData(resolved_save_dir / "persistent.json")
        raw_seen = self.persistent.get("seen_beats")
        self._seen_beats_set: set[str] = (
            {str(item) for item in raw_seen} if isinstance(raw_seen, (list, set, tuple)) else set()
        )
        self._persistent_dirty = False
        self.preferences = Preferences.load(resolved_save_dir / "preferences.json")
        self.save_manager = SaveManager(resolved_save_dir)
        self.unlocks = UnlockRegistry(self.persistent)
        self.locales_dir: Path | None = None
        if self.asset_dir is not None:
            cand = self.asset_dir.parent / "locales"
            self.locales_dir = (
                cand
                if cand.is_dir()
                else (self.asset_dir / "locales" if (self.asset_dir / "locales").is_dir() else None)
            )
        elif self.script_path is not None and (self.script_path.parent / "locales").is_dir():
            self.locales_dir = self.script_path.parent / "locales"
        self.translations: TranslationTable = load_locale_table(
            self.locales_dir, getattr(self.preferences, "locale", "en")
        )
        self.active_text_input: TextInputPromptEvent | None = None
        self.text_input_buffer: str = ""
        self._choice_timeout_remaining: float | None = None
        self._choice_timeout_total: float | None = None
        self._suspended = False
        self._suspend_reason: str | None = None
        self._pending_hook_result_var: str | None = None
        self._computed_vars: dict[str, Callable[[], Any]] = {}
        logger.debug(
            "Initialized GameSession (backend=%r, save_dir=%s, asset_dir=%s)",
            self.backend,
            resolved_save_dir,
            self.asset_dir,
        )
        if isinstance(project_or_script, StoryVM):
            self.vm = project_or_script
            self.vm.set_variable("persistent", self.persistent)
        else:
            self.vm = StoryVM(self.graph, persistent=self.persistent)
        self.vm.translate_fn = self.translations.translate
        self.dispatcher = EventDispatcher()
        if audio_backend is None and (headless or backend == "null"):
            from eager.core.audio import NullAudioBackend

            audio_backend = NullAudioBackend()
        self.audio = AudioMixer(backend=audio_backend, asset_dir=self.asset_dir)
        self.apply_preferences()
        self.stage: StageDirector | Any = (
            stage
            if stage is not None
            else create_default_stage(
                virtual_width=virtual_width,
                virtual_height=virtual_height,
                audio=self.audio,
                skip_mode_cb=lambda: self.skip_mode,
            )
        )
        self.director: StageDirector | Any = self.stage
        self.compositor: StageCompositor | Any = getattr(self.stage, "compositor", None)
        if hasattr(self.stage, "unlocks"):
            self.stage.unlocks = self.unlocks
        if hasattr(self.stage, "video_cb"):
            self.stage.video_cb = self._on_video_hook
        self.stage.bind(self.dispatcher)
        register_scene_backgrounds(self.director, config)
        register_graph_characters(self.director, self.graph)
        self.checkpoints = CheckpointHistory(max_history=rollback_limit)
        self.keymap = Keymap()
        self.ui: UIOverlay | Any = (
            ui if ui is not None else create_default_ui(width=1280, height=720)
        )
        self.overlay: UIOverlay | Any = self.ui
        self.screens: ScreenManager | Any = (
            screens if screens is not None else create_default_screens(config, self)
        )
        self.backlog = Backlog(max_entries=200)
        self.mode: str = "game"
        self.skip_mode = self.auto_mode = self.ui_hidden = self.is_finished = False
        self._skip_timer = self.auto_timer = 0.0
        self.skip_interval: float = 0.03
        self.active_choice_prompt: ChoicePromptEvent | None = None
        self.text_reveal: Any | None = None
        self._last_event: StoryEvent | None = None
        self._last_beat_key: str | None = None
        self._current_beat_previously_seen = False
        self._on_quit = self._on_fullscreen = None

    def set_window_hooks(self, *, on_quit: Any = None, on_fullscreen: Any = None) -> None:
        """Register host window callbacks for quit and fullscreen requests."""
        self._on_quit = on_quit
        self._on_fullscreen = on_fullscreen

    def request_fullscreen(self) -> None:
        """Invoke the host fullscreen callback or renderer fallback."""
        prev_fs = bool(getattr(self.preferences, "fullscreen", False))
        toggled_ok = True
        if self._on_fullscreen is not None:
            if self._on_fullscreen() is False:
                toggled_ok = False
        elif (
            hasattr(self.renderer, "toggle_fullscreen")
            and self.renderer.toggle_fullscreen() is False
        ):
            toggled_ok = False
        if toggled_ok and bool(getattr(self.preferences, "fullscreen", False)) == prev_fs:
            self.preferences.fullscreen = not prev_fs
            self.save_preferences()

    def _flush_persistent(self) -> None:
        """Persist dirty persistent data (e.g. seen_beats, _seen_scenes) to disk."""
        vm_dirty = bool(getattr(self.vm, "_persistent_dirty", False))
        if self._persistent_dirty or vm_dirty:
            self.persistent.save()
            self._persistent_dirty = False
            if vm_dirty:
                self.vm._persistent_dirty = False

    def request_quit(self) -> bool:
        """Autosave if enabled and invoke the host quit callback."""
        self._flush_persistent()
        if getattr(self.preferences, "autosave_enabled", True) and self.has_started:
            cp = self.checkpoints.get_latest() or self._capture_checkpoint()
            self.save_manager.autosave(cp, playtime_seconds=self._playtime)
        if self._on_quit is None:
            return False
        self._on_quit()
        return True

    @property
    def has_started(self) -> bool:
        """True if at least one story event has been dispatched in this session."""
        return self._last_event is not None

    @property
    def playtime(self) -> float:
        """Accumulated session playtime in seconds."""
        return self._playtime

    def apply_preferences(self) -> None:
        """Apply current preferences to audio mixer."""
        self.audio.set_master_volume(self.preferences.master_volume)
        self.audio.set_channel_volume("music", self.preferences.music_volume)
        self.audio.set_channel_volume("sound", self.preferences.sfx_volume)
        self.audio.set_channel_volume("voice", self.preferences.voice_volume)
        self.audio.set_channel_volume("ambient", getattr(self.preferences, "ambient_volume", 0.8))

    def save_preferences(self) -> None:
        self.preferences.save(self.save_manager.save_dir / "preferences.json")

    def play_voice(self, voice_path: str) -> None:
        self.audio.play("voice", str(voice_path), loop=False)

    def play_audio(self, channel: str, track: str) -> None:
        self.audio.play(channel, track)

    def pause_audio(self, channel: str | None = None) -> None:
        self._audio_op("pause", channel)

    def resume_audio(self, channel: str | None = None) -> None:
        self._audio_op("resume", channel)

    def _audio_op(self, op: str, channel: str | None) -> None:
        if channel is not None:
            getattr(self.audio, op)(channel)
        elif callable(all_fn := getattr(self.audio, f"{op}_all", None)):
            all_fn()
        else:
            fn = getattr(self.audio, op)
            for c in list(self.audio.channels):
                fn(c)

    def _reset_transient_state(
        self,
        *,
        clear_playback: bool = False,
        mode: str | None = None,
        is_finished: bool | None = None,
    ) -> None:
        """Reset transient interaction/suspension state (and optionally playback/mode)."""
        self.active_choice_prompt = None
        self._choice_timeout_remaining = None
        self._choice_timeout_total = None
        self.active_text_input = None
        self.text_input_buffer = ""
        self.text_reveal = None
        self._suspended = False
        self._suspend_reason = None
        self._pending_hook_result_var = None
        if clear_playback:
            self.skip_mode = False
            self._skip_timer = 0.0
            self.auto_mode = False
            self.auto_timer = 0.0
        if mode is not None:
            self.mode = mode
        if is_finished is not None:
            self.is_finished = is_finished

    def _setup_text_reveal(self, text: str, initial_visible_chars: int = 0) -> None:
        """Initialize typewriter text reveal based on user preferences."""
        if self.skip_mode or not text:
            self.text_reveal = None
            self.director.ui_state.visible_chars = None
            return

        cps = float(getattr(self.preferences, "text_speed", 50.0))
        if cps <= 0.0:
            self.text_reveal = None
            self.director.ui_state.visible_chars = None
            return

        from eager.core.text import TextReveal, parse_text_tags

        fmt = parse_text_tags(text)
        self.text_reveal = TextReveal(
            fmt, chars_per_second=cps, initial_visible_chars=initial_visible_chars
        )
        if self.text_reveal.is_complete:
            self.director.ui_state.visible_chars = None
        else:
            self.director.ui_state.visible_chars = int(self.text_reveal.visible_chars)

    def _record_backlog_event(self, event: StoryEvent) -> None:
        """Append dialogue, narration, or append events to the session backlog."""
        if isinstance(event, DialogueEvent):
            self.backlog.add(event.speaker, event.text, voice=event.voice, emotion=event.emotion)
        elif isinstance(event, (NarrationEvent, FreshBoxEvent)):
            self.backlog.add(None, event.text)
        elif isinstance(event, AppendEvent):
            self.backlog.append_to_last(event.text)

    @property
    def is_suspended(self) -> bool:
        return self._suspended

    @property
    def suspend_reason(self) -> str | None:
        return self._suspend_reason

    def suspend(self, reason: str | None = None) -> None:
        """Cooperatively pause VM stepping at the current hook until :meth:`resume` is called."""
        self._suspended = True
        self._suspend_reason = reason
        self.skip_mode = False
        self.auto_mode = False

    def _assign_hook_result(self, var_name: str, value: Any) -> None:
        if not (
            _HOOK_RESULT_IDENT_RE.match(var_name) or _HOOK_RESULT_PERSISTENT_RE.match(var_name)
        ):
            raise ValueError(f"Invalid hook result target variable {var_name!r}")
        self.vm.set_variable(var_name, value)

    def resume(self, *, result: Any = _UNSET, advance: bool = True) -> StoryEvent | None:
        """Resume narrative stepping after :meth:`suspend`, optionally writing a hook result."""
        target_var = self._pending_hook_result_var
        self._suspended = False
        self._suspend_reason = None
        self._pending_hook_result_var = None
        if result is not _UNSET and target_var is not None:
            self._assign_hook_result(target_var, result)
        if advance:
            return self.advance()
        return None

    def bind_computed(self, name: str, getter: Callable[[], Any]) -> None:
        """Register a read-only computed variable getter on the VM (persists across restarts)."""
        self.vm.bind_computed(name, getter)
        self._computed_vars[name] = getter

    def unbind_computed(self, name: str) -> None:
        """Unregister a previously bound computed variable getter."""
        self.vm.unbind_computed(name)
        self._computed_vars.pop(name, None)

    def register_hook(
        self,
        hook_name: str,
        handler: Callable[..., Any],
        *,
        parse_args: bool = False,
        parse_contextual: bool = False,
        result_var: str | None = None,
    ) -> Callable[[str], None]:
        """Register a Python hook handler with optional HookArgs parsing and ``into=<var>`` binding."""
        from eager.script.hooks import parse_hook_args

        def _wrapped(raw_args: str) -> None:
            parsed = (
                parse_hook_args(raw_args, parse_contextual=parse_contextual)
                if (parse_args or "into=" in raw_args)
                else None
            )
            into_var = parsed.get_str("into") if parsed is not None else None
            target_var = into_var or result_var
            ret = handler(parsed) if parse_args else handler(raw_args)
            if self._suspended:
                if target_var:
                    self._pending_hook_result_var = target_var
            elif ret is not None and target_var:
                self._assign_hook_result(target_var, ret)

        self.dispatcher.on_hook(hook_name)(_wrapped)
        return _wrapped

    def advance(self) -> StoryEvent | None:
        """Step the VM forward until the next interactive event, dispatching all"""
        if self._suspended:
            return None
        if self.is_finished or self.vm.is_ended:
            self.is_finished = True
            self.mode = "ended"
            return None

        if self.active_text_input is not None:
            return self.active_text_input
        if self.active_choice_prompt is not None:
            return self.active_choice_prompt

        if hasattr(self.stage, "finish_animations"):
            self.stage.finish_animations()

        self.auto_timer = 0.0
        entered_new_scene = False

        while not self.vm.is_ended:
            event = self.vm.step()
            if event is None:
                self.is_finished = True
                self.mode = "ended"
                break

            if isinstance(event, SceneEnterEvent):
                entered_new_scene = True

            prev_text = self.director.ui_state.text if event.type == "append" else None

            self.dispatcher.dispatch(event)
            self._last_event = event
            if self._suspended:
                return event

            self._record_backlog_event(event)

            if isinstance(event, SceneExitEvent):
                self._flush_persistent()

            if event.type in self.INTERACTION_TYPES:
                # Record (scene_id, beat_index) into persistent seen_beats for interactive beats
                scene_id = self.vm.current_scene_id
                if scene_id is not None:
                    beat_key = f"{scene_id}:{self.vm.beat_index}"
                    self._last_beat_key = beat_key
                    seen_beats = self.persistent.get("seen_beats")
                    if not isinstance(seen_beats, list):
                        seen_beats = list(self._seen_beats_set)
                        self.persistent["seen_beats"] = seen_beats
                    self._current_beat_previously_seen = beat_key in self._seen_beats_set
                    if not self._current_beat_previously_seen:
                        self._seen_beats_set.add(beat_key)
                        seen_beats.append(beat_key)
                        self._persistent_dirty = True
                else:
                    self._last_beat_key = None
                    self._current_beat_previously_seen = False

                if event.type in ("dialogue", "narration", "fresh_box"):
                    self._setup_text_reveal(getattr(event, "text", ""))
                elif event.type == "append":
                    initial_chars = 0
                    if prev_text:
                        from eager.core.text import parse_text_tags

                        initial_chars = len(parse_text_tags(prev_text).plain_text)
                    self._setup_text_reveal(
                        self.director.ui_state.text, initial_visible_chars=initial_chars
                    )
                elif event.type in ("choice_prompt", "story_end"):
                    self.text_reveal = None
                    self.director.ui_state.visible_chars = None

                if isinstance(event, ChoicePromptEvent):
                    self.active_choice_prompt = event
                    self._choice_timeout_remaining = event.timeout
                    self._choice_timeout_total = event.timeout
                    if hasattr(self.overlay, "set_choice_options"):
                        self.overlay.set_choice_options(event.options)
                elif isinstance(event, TextInputPromptEvent):
                    self.active_text_input = event
                    self.text_input_buffer = event.default
                    self.text_reveal = None
                    self.director.ui_state.visible_chars = None
                elif isinstance(event, StoryEndEvent):
                    self.is_finished = True
                    self.mode = "ended"
                    self._flush_persistent()

                cp = self._capture_checkpoint()
                self.checkpoints.push(cp)
                if (
                    (entered_new_scene or isinstance(event, StoryEndEvent))
                    and getattr(self.preferences, "autosave_enabled", True)
                    and not self.skip_mode
                ):
                    self.save_manager.autosave(cp, playtime_seconds=self._playtime)
                return event

        if self.vm.is_ended:
            self.is_finished = True
            self.mode = "ended"
            self._flush_persistent()
            cp = self._capture_checkpoint()
            self.checkpoints.push(cp)
            if getattr(self.preferences, "autosave_enabled", True) and not self.skip_mode:
                self.save_manager.autosave(cp, playtime_seconds=self._playtime)

        return None

    def choose(self, choice: int | str) -> StoryEvent | None:
        """Make a branching choice and advance to the next interactive point."""
        if self.active_choice_prompt is None:
            return None

        if isinstance(choice, int):
            if (
                0 <= choice < len(self.active_choice_prompt.options)
                and not self.active_choice_prompt.options[choice].enabled
            ):
                return None
        else:
            for opt in self.active_choice_prompt.options:
                if (opt.target == choice or opt.text == choice) and not opt.enabled:
                    return None

        self.vm.choose(choice)
        self._reset_transient_state()
        return self.advance()

    def submit_text_input(self, value: str | None = None) -> StoryEvent | None:
        """Submit player text for the active @input prompt and advance."""
        if self.active_text_input is None:
            return None
        val = self.text_input_buffer if value is None else value
        self.vm.submit_text_input(val)
        self.active_text_input = None
        self.text_input_buffer = ""
        return self.advance()

    def available_locales(self) -> list[str]:
        """Return sorted locale codes available for this project."""
        return list_available_locales(self.locales_dir)

    def set_locale(self, locale: str) -> None:
        """Switch active localization table and persist preference."""
        self.preferences.locale = locale
        self.save_preferences()
        self.translations = load_locale_table(self.locales_dir, locale)
        self.vm.translate_fn = self.translations.translate

    def _on_video_hook(self, asset_id: str, skippable: bool) -> None:
        renderer = self.renderer or getattr(self, "_last_renderer", None)
        if renderer is not None and hasattr(renderer, "play_video"):
            renderer.play_video(asset_id, skippable=skippable)

    def replay_scene(self, scene_id: str) -> StoryEvent | None:
        """Jump directly to an unlocked scene for Scene Replay."""
        if self.screens is not None:
            self.screens.hide_all(self)
        self._reset_transient_state(mode="game", is_finished=False)
        if hasattr(self.stage, "clear_stage"):
            self.stage.clear_stage()
        self.vm.jump(scene_id)
        return self.advance()

    def _capture_checkpoint(self) -> Checkpoint:
        try:
            visual_state = self.director.save_visual_state(include_ui=False)
        except TypeError:
            visual_state = self.director.save_visual_state()
            if isinstance(visual_state, dict) and "ui_state" in visual_state:
                visual_state = {k: v for k, v in visual_state.items() if k != "ui_state"}
        return Checkpoint(
            story=self.vm.save().to_dict(),
            visual=visual_state,
            audio=self.audio.save_state(),
            backlog_len=len(self.backlog),
            ui=self.director.save_ui_state(),
            backlog=self.backlog.to_list(),
        )

    def _restore_checkpoint(self, checkpoint: Checkpoint) -> None:
        self.vm.load(StorySnapshot.from_dict(checkpoint.story))
        self.director.load_visual_state(checkpoint.visual)
        self.audio.load_state(checkpoint.audio)
        self.apply_preferences()
        self.director.restore_ui_state(checkpoint.ui)
        self.director.ui_state.visible_chars = None
        self._reset_transient_state()
        if checkpoint.backlog is not None:
            from eager.core.state import Backlog

            self.backlog = Backlog.from_list(
                checkpoint.backlog, max_entries=self.backlog.max_entries
            )
        elif len(self.backlog.entries) > checkpoint.backlog_len:
            self.backlog.entries = self.backlog.entries[: checkpoint.backlog_len]
        self.active_choice_prompt = self.vm.pending_choice
        self._choice_timeout_remaining = (
            self.active_choice_prompt.timeout if self.active_choice_prompt is not None else None
        )
        self._choice_timeout_total = self._choice_timeout_remaining
        self.active_text_input = getattr(self.vm, "pending_text_input", None)
        self.text_input_buffer = (
            self.active_text_input.default if self.active_text_input is not None else ""
        )
        self.is_finished = self.vm.is_ended
        self.mode = "ended" if self.is_finished else "game"
        scene_id = self.vm.current_scene_id
        if scene_id is not None:
            beat_key = f"{scene_id}:{self.vm.beat_index}"
            self._last_beat_key = beat_key
            self._current_beat_previously_seen = beat_key in self._seen_beats_set
        else:
            self._last_beat_key = None
            self._current_beat_previously_seen = False

    def _save_metadata(self) -> dict[str, Any]:
        scene_id = self.vm.current_scene_id
        node = self.vm.graph.nodes.get(scene_id) if scene_id is not None else None
        return {
            "playtime_seconds": self._playtime,
            "scene_name": node.display_name if node is not None else "",
        }

    def _restore_slot(self, slot_name: str, cp: Checkpoint | None, meta: Any) -> bool:
        if cp is None:
            logger.debug("Load failed: slot %r not found or empty", slot_name)
            return False
        prev_playtime = self._playtime
        try:
            self._restore_checkpoint(cp)
        except (StoryRuntimeError, KeyError, ValueError) as exc:
            logger.warning("Failed to restore save slot %r: %s", slot_name, exc)
            self._playtime = prev_playtime
            return False
        logger.info("Loaded game from slot %r", slot_name)
        if meta is not None:
            self._playtime = meta.playtime_seconds
        self.checkpoints.clear()
        self.checkpoints.push(cp)
        return True

    def save_game(self, slot_name: str) -> Any:
        """Save current checkpoint to named slot, capturing a thumbnail screenshot."""
        logger.info("Saving game to slot %r", slot_name)
        return self.save_manager.save_slot(
            slot_name, self._capture_checkpoint(), metadata_extra=self._save_metadata()
        )

    def load_game(self, slot_name: str) -> bool:
        """Load game from named slot."""
        return self._restore_slot(
            slot_name,
            self.save_manager.load_slot(slot_name),
            self.save_manager.get_slot_metadata(slot_name),
        )

    def delete_save_slot(self, slot_name: str) -> bool:
        """Delete saved game in named slot."""
        return self.save_manager.delete_slot(slot_name)

    def quicksave(self) -> Any:
        """Quicksave current checkpoint."""
        result = self.save_manager.quicksave(self._capture_checkpoint(), **self._save_metadata())
        if hasattr(self.overlay, "show_toast"):
            self.overlay.show_toast("Saved to quickslot", 2.0)
        return result

    def quickload(self) -> bool:
        """Quickload from quicksave slot."""
        slot = self.save_manager._latest_rotated_slot("quick", self.save_manager.max_quicksaves)
        meta = self.save_manager.get_slot_metadata(slot) if slot is not None else None
        ok = self._restore_slot(slot or "quick", self.save_manager.quickload(), meta)
        if ok and hasattr(self.overlay, "show_toast"):
            self.overlay.show_toast("Loaded quickslot", 2.0)
        return ok

    @property
    def can_rollback(self) -> bool:
        """True if there is at least one previous checkpoint to restore."""
        return self.checkpoints.can_rollback

    def rollback(self) -> bool:
        """Roll back to the previous interactive checkpoint."""
        if not self.checkpoints.can_rollback:
            return False
        logger.debug("Rolling back to previous checkpoint")
        self.checkpoints.pop()
        prev = self.checkpoints.get_latest()
        if prev is None:
            return False
        self._restore_checkpoint(prev)
        return True

    def restart_story(self) -> StoryEvent | None:
        """Reset the session to the beginning of the screenplay and advance the initial beat."""
        logger.info("Restarting story session")
        self.vm = StoryVM(
            self.graph,
            persistent=self.persistent,
            computed_vars=self._computed_vars,
        )
        self.vm.translate_fn = self.translations.translate
        if hasattr(self.stage, "clear_stage"):
            self.stage.clear_stage()
        self.audio.stop_all()

        self.checkpoints.clear()
        self.backlog.clear()
        self._playtime = 0.0
        self._last_event = None
        self._last_beat_key = None
        self._current_beat_previously_seen = False
        self._reset_transient_state(clear_playback=True, mode="game", is_finished=False)

        if hasattr(self.screens, "hide"):
            self.screens.hide(self)

        return self.advance()

    def return_to_title(self) -> bool:
        """Halt story execution and return to the main TitleScreen."""
        logger.info("Returning to title screen")
        self._flush_persistent()
        self.audio.stop_all()
        self._reset_transient_state(clear_playback=True, mode="title")
        if hasattr(self.screens, "hide_all"):
            self.screens.hide_all(self)
        if hasattr(self.screens, "show"):
            return bool(self.screens.show("title", self))
        return False

    def is_current_beat_read(self) -> bool:
        """Return True if the current beat was already seen in a previous playthrough."""
        return self._current_beat_previously_seen

    def update(self, dt: float) -> None:
        """Update animation timelines, compositor, audio, typewriter reveal, timers, and playtime."""
        safe_dt = max(0.0, dt)
        self.audio.update(safe_dt)

        if bool(getattr(self.screens, "is_active", False)) or self.mode == "title":
            if bool(getattr(self.screens, "is_active", False)):
                update_screens = getattr(self.screens, "update", None)
                if callable(update_screens):
                    update_screens(safe_dt, self)
            return

        renderer = self.renderer or getattr(self, "_last_renderer", None)
        if (
            renderer is not None
            and hasattr(renderer, "is_video_playing")
            and renderer.is_video_playing() is True
        ):
            return

        if safe_dt > 0.0:
            self._playtime += safe_dt

        self.director.step(safe_dt)

        if self.active_choice_prompt is not None and self._choice_timeout_remaining is not None:
            self._choice_timeout_remaining -= safe_dt
            if self._choice_timeout_remaining <= 0.0:
                opts = self.active_choice_prompt.options
                def_idx = self.active_choice_prompt.default_index
                chosen = None
                if 0 <= def_idx < len(opts) and opts[def_idx].enabled:
                    chosen = def_idx
                else:
                    for i, opt in enumerate(opts):
                        if opt.enabled:
                            chosen = i
                            break
                if chosen is not None:
                    self.choose(chosen)
                return

        if self.text_reveal is not None and not self.text_reveal.is_complete:
            self.text_reveal.update(safe_dt)
            if self.text_reveal.is_complete:
                self.director.ui_state.visible_chars = None
            else:
                self.director.ui_state.visible_chars = int(self.text_reveal.visible_chars)

        if hasattr(self.overlay, "update_toast"):
            self.overlay.update_toast(safe_dt)

        if self.skip_mode and not self.is_finished:
            if self.text_reveal is not None:
                self.text_reveal.complete_immediately()
                self.director.ui_state.visible_chars = None
            if self.active_choice_prompt is not None:
                self.skip_mode = False
            else:
                self._skip_timer += safe_dt
                step_interval = getattr(self, "skip_interval", 0.03)
                if step_interval <= 0.0:
                    step_interval = 0.001
                max_skip_per_frame = 32
                advances = 0
                while (
                    self.skip_mode
                    and not self._suspended
                    and not self.is_finished
                    and self.active_choice_prompt is None
                    and self.active_text_input is None
                    and self._skip_timer >= step_interval
                    and advances < max_skip_per_frame
                ):
                    self._skip_timer -= step_interval
                    advances += 1
                    if (
                        not getattr(self.preferences, "skip_unseen", False)
                        and not self._current_beat_previously_seen
                    ):
                        self.skip_mode = False
                        break

                    self.advance()
                    if (
                        not getattr(self.preferences, "skip_unseen", False)
                        and not self._current_beat_previously_seen
                    ):
                        self.skip_mode = False
                        break
                if advances >= max_skip_per_frame and self._skip_timer >= step_interval:
                    self._skip_timer = step_interval * 0.5
        elif (
            self.auto_mode
            and not self._suspended
            and not self.is_finished
            and self.active_choice_prompt is None
            and self.active_text_input is None
        ):
            reveal_done = self.text_reveal is None or self.text_reveal.is_complete
            voice_playing = self.audio.is_playing("voice")
            if reveal_done and not voice_playing:
                self.auto_timer += safe_dt
                base_time = float(getattr(self.preferences, "auto_forward_time", 3.0))
                cur_text = self.director.ui_state.text or ""
                extra_pause = min(2.0, len(cur_text) * 0.02)
                threshold = base_time + extra_pause
                if self.auto_timer >= threshold:
                    self.auto_timer = 0.0
                    if self.text_reveal is not None:
                        self.text_reveal.complete_immediately()
                        self.director.ui_state.visible_chars = None
                    self.advance()

    def draw(
        self,
        ui_backend: Any,
        width: int,
        height: int,
        *,
        include_screens: bool = True,
    ) -> None:
        """Draw the stage compositor and UI chrome through the given renderer / backend."""
        self._last_renderer = ui_backend
        if self.renderer is None:
            self.renderer = ui_backend

        if self.compositor is not None and hasattr(ui_backend, "render_compositor"):
            ui_backend.render_compositor(self.compositor, width, height)
        elif hasattr(ui_backend, "begin_frame"):
            ui_backend.begin_frame()

        status_badge: str | None = None
        if self.skip_mode:
            status_badge = "SKIP >>"
        elif self.auto_mode:
            status_badge = "AUTO >"

        if not self.ui_hidden:
            is_read = self.is_current_beat_read()
            self.overlay.set_viewport(width, height)
            timeout_ratio: float | None = None
            if (
                self.active_choice_prompt is not None
                and self._choice_timeout_remaining is not None
                and self._choice_timeout_total
            ):
                timeout_ratio = max(
                    0.0, self._choice_timeout_remaining / self._choice_timeout_total
                )
            self.overlay.draw(
                ui_backend,
                self.director.ui_state,
                self.active_choice_prompt,
                is_finished=self.is_finished,
                show_quick_menu=True,
                status_badge=status_badge,
                is_read=is_read,
                choice_timeout_ratio=timeout_ratio,
                text_input_prompt=self.active_text_input.prompt if self.active_text_input else None,
                text_input_value=self.text_input_buffer,
            )

        if include_screens and self.screens.active_screen:
            self.screens.set_viewport(width, height)
            self.screens.draw(ui_backend, width, height)

        if hasattr(ui_backend, "flush_ui"):
            ui_backend.flush_ui()

    def take_screenshot(
        self, target_path: str | Path | None = None, renderer: Any = None, **kwargs: Any
    ) -> Path:
        """Capture the current frame and save a timestamped PNG to save_dir / 'screenshots'."""
        r = renderer or self.renderer or self._last_renderer
        screenshot_dir = self.save_manager.save_dir / "screenshots"
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        if target_path is None:
            now = datetime.datetime.now(datetime.UTC)
            resolved_path = screenshot_dir / f"screenshot_{now.strftime('%Y%m%d_%H%M%S')}.png"
            if resolved_path.exists():
                resolved_path = (
                    screenshot_dir / f"screenshot_{now.strftime('%Y%m%d_%H%M%S_%f')}.png"
                )
        else:
            resolved_path = Path(target_path)
        if r is not None and hasattr(r, "save_frame"):
            r.save_frame(resolved_path, **kwargs)
        else:
            resolved_path.write_bytes(EMPTY_PNG_1X1)
        return resolved_path

    def _toggle_attr(self, attr: str) -> bool:
        val = not getattr(self, attr)
        setattr(self, attr, val)
        return val

    def _handle_quick_action(self, action_name: str) -> Any:
        dispatch: dict[str, Callable[[], Any]] = {
            "log": lambda: self.screens.show("history", self),
            "skip": lambda: self._toggle_attr("skip_mode"),
            "auto": lambda: self._toggle_attr("auto_mode"),
            "save": lambda: self.screens.show("save", self),
            "load": lambda: self.screens.show("load", self),
            "quicksave": self.quicksave,
            "quickload": self.quickload,
            "prefs": lambda: self.screens.show("preferences", self),
        }
        fn = dispatch.get(action_name)
        return fn() if fn is not None else None

    def _complete_text_reveal(self) -> bool:
        if self.text_reveal is None or self.text_reveal.is_complete:
            return False
        self.text_reveal.complete_immediately()
        self.director.ui_state.visible_chars = None
        if hasattr(self.overlay, "complete_dialogue_reveal"):
            self.overlay.complete_dialogue_reveal(show_arrow=(self.active_choice_prompt is None))
        return True

    def _handle_screen_input(self, action: InputAction, payload: dict[str, Any]) -> Any:
        if action == InputAction.QUIT:
            return self.request_quit()
        if action == InputAction.SKIP_RELEASE:
            self.skip_mode = False
            return True
        if action in (InputAction.GAME_MENU, InputAction.CANCEL):
            if hasattr(self.screens, "cancel"):
                return self.screens.cancel(self)
            self.screens.hide(self)
            return True
        active = self.screens.active_screen
        if action == InputAction.SCROLL:
            dy = float(payload.get("dy", 0.0))
            fn = getattr(active, "scroll_up" if dy > 0 else "scroll_down", None)
            if dy != 0 and callable(fn):
                fn()
                return True
        if action in (InputAction.ROLLBACK, InputAction.NAV_UP):
            if callable(fn := getattr(active, "scroll_up", None)):
                fn()
                return True
            if hasattr(self.screens, "handle_key"):
                return self.screens.handle_key("nav_up", self)
        if action == InputAction.NAV_DOWN:
            if callable(fn := getattr(active, "scroll_down", None)):
                fn()
                return True
            if hasattr(self.screens, "handle_key"):
                return self.screens.handle_key("nav_down", self)
        nav_key = {
            InputAction.NAV_LEFT: "left",
            InputAction.NAV_RIGHT: "right",
            InputAction.CONFIRM: "confirm",
        }.get(action)
        if nav_key and hasattr(self.screens, "handle_key"):
            return self.screens.handle_key(nav_key, self)
        if action == InputAction.POINTER_RELEASE:
            fn = getattr(self.screens, "handle_mouse_release", None)
            return (
                fn(float(payload.get("x", 0.0)), float(payload.get("y", 0.0)))
                if callable(fn)
                else False
            )
        if action == InputAction.POINTER_CLICK:
            return self.screens.handle_mouse_click(payload.get("x", 0.0), payload.get("y", 0.0))
        if action == InputAction.POINTER_MOVE:
            return bool(
                self.screens.handle_mouse_move(payload.get("x", 0.0), payload.get("y", 0.0))
            )
        if action == InputAction.SCREENSHOT:
            return self.take_screenshot(**payload)
        if hasattr(self.screens, "handle_key"):
            return self.screens.handle_key(payload.get("key") or str(action.value), self)
        return None

    def _handle_choice_nav_input(self, action: InputAction) -> tuple[bool, Any]:
        if self.active_choice_prompt is None:
            return False, None
        opts = self.active_choice_prompt.options
        enabled = [i for i, opt in enumerate(opts) if opt.enabled]
        cur = (
            self.overlay.get_selected_choice()
            if hasattr(self.overlay, "get_selected_choice")
            else None
        )
        if action in (InputAction.NAV_UP, InputAction.NAV_DOWN) and enabled:
            step = -1 if action == InputAction.NAV_UP else 1
            new_idx = (
                enabled[(enabled.index(cur) + step) % len(enabled)]
                if cur in enabled
                else enabled[-1 if step < 0 else 0]
            )
            if hasattr(self.overlay, "set_selected_choice"):
                self.overlay.set_selected_choice(new_idx)
            return True, True
        if action in (InputAction.ADVANCE, InputAction.CONFIRM) and cur is not None:
            if hasattr(self.overlay, "set_selected_choice"):
                self.overlay.set_selected_choice(None)
            return True, (self.choose(cur) if 0 <= cur < len(opts) and opts[cur].enabled else False)
        return False, None

    def _handle_pointer_click(self, x: float, y: float) -> Any:
        if self.ui_hidden:
            self.ui_hidden = False
            return True
        if qa := self.overlay.hit_test_quick_action(x, y):
            return self._handle_quick_action(qa)
        if self.active_choice_prompt is not None:
            idx = self.overlay.hit_test_choice(x, y)
            return self.choose(idx) if idx is not None else None
        if self._complete_text_reveal():
            return True
        if self.is_finished:
            return self.return_to_title()
        if not getattr(self, "is_suspended", False) and self.active_choice_prompt is None:
            return self.advance()
        return None

    def _handle_pointer_move(self, x: float, y: float) -> bool:
        if self.ui_hidden:
            return False
        changed = False
        if self.active_choice_prompt is not None:
            idx = self.overlay.hit_test_choice(x, y)
            cur = (
                self.overlay.get_selected_choice()
                if hasattr(self.overlay, "get_selected_choice")
                else None
            )
            if cur != idx:
                if hasattr(self.overlay, "set_selected_choice"):
                    self.overlay.set_selected_choice(idx)
                changed = True
        qa = self.overlay.hit_test_quick_action(x, y)
        cur_qa = (
            self.overlay.get_hovered_quick_action()
            if hasattr(self.overlay, "get_hovered_quick_action")
            else None
        )
        if cur_qa != qa:
            if hasattr(self.overlay, "set_hovered_quick_action"):
                self.overlay.set_hovered_quick_action(qa)
            changed = True
        return changed

    def handle_input(self, action: InputAction, **payload: Any) -> Any:
        """Process semantic InputAction events."""
        if self.screens.is_active:
            return self._handle_screen_input(action, payload)
        renderer = self.renderer or getattr(self, "_last_renderer", None)
        if (
            renderer is not None
            and hasattr(renderer, "is_video_playing")
            and renderer.is_video_playing() is True
        ):
            if action in (
                InputAction.ADVANCE,
                InputAction.CONFIRM,
                InputAction.POINTER_CLICK,
                InputAction.CANCEL,
            ) and getattr(renderer, "is_video_skippable", True):
                renderer.stop_video()
            return True
        if getattr(self, "active_text_input", None) is not None:
            if action == InputAction.CONFIRM:
                return self.submit_text_input()
            if action == InputAction.TEXT_BACKSPACE or str(payload.get("key", "")) == "backspace":
                self.text_input_buffer = self.text_input_buffer[:-1]
                return True
            text_char = payload.get("text")
            if (
                (action == InputAction.TEXT_CHAR or text_char is not None)
                and isinstance(text_char, str)
                and text_char
                and text_char.isprintable()
            ):
                max_len = self.active_text_input.max_length if self.active_text_input else 32
                if len(self.text_input_buffer) < max_len:
                    self.text_input_buffer += text_char
                return True
            if action not in (InputAction.QUIT, InputAction.GAME_MENU):
                return True
        if action == InputAction.SCROLL:
            return self.rollback() if float(payload.get("dy", 0.0)) > 0 else None
        if self.active_choice_prompt is not None and self.active_choice_prompt.options:
            handled, result = self._handle_choice_nav_input(action)
            if handled:
                return result
        if action in (InputAction.ADVANCE, InputAction.CONFIRM):
            if self._complete_text_reveal():
                return True
            if self.is_finished:
                return self.return_to_title()
            if not getattr(self, "is_suspended", False) and self.active_choice_prompt is None:
                return self.advance()
            return None
        if action in (InputAction.ROLLBACK, InputAction.NAV_LEFT):
            return self.rollback()
        if action == InputAction.CHOOSE:
            idx = payload.get("index")
            return self.choose(idx) if idx is not None else None
        simple: dict[InputAction, Callable[[], Any]] = {
            InputAction.HIDE_UI: lambda: self._toggle_attr("ui_hidden"),
            InputAction.SKIP_TOGGLE: lambda: self._toggle_attr("skip_mode"),
            InputAction.SKIP_HOLD: lambda: setattr(self, "skip_mode", True) or True,
            InputAction.SKIP_RELEASE: lambda: setattr(self, "skip_mode", False) or True,
            InputAction.AUTO_TOGGLE: lambda: self._toggle_attr("auto_mode"),
            InputAction.QUICK_SAVE: self.quicksave,
            InputAction.QUICK_LOAD: self.quickload,
            InputAction.GAME_MENU: lambda: self.screens.show(
                "game_menu"
                if hasattr(self.screens, "screens") and "game_menu" in self.screens.screens
                else "save",
                self,
            ),
            InputAction.HISTORY: lambda: self.screens.show("history", self),
            InputAction.FULLSCREEN: lambda: self.request_fullscreen() or True,
            InputAction.QUIT: self.request_quit,
            InputAction.SCREENSHOT: lambda: self.take_screenshot(**payload),
            InputAction.POINTER_RELEASE: lambda: (
                fn(float(payload.get("x", 0.0)), float(payload.get("y", 0.0)))
                if callable(fn := getattr(self.screens, "handle_mouse_release", None))
                else False
            ),
            InputAction.POINTER_CLICK: lambda: self._handle_pointer_click(
                payload.get("x", 0.0), payload.get("y", 0.0)
            ),
            InputAction.POINTER_MOVE: lambda: self._handle_pointer_move(
                payload.get("x", 0.0), payload.get("y", 0.0)
            ),
        }
        fn = simple.get(action)
        return fn() if fn is not None else None

    def handle_key_press(self, raw_key: str, *, is_shift: bool = False) -> bool:
        """Normalize and route a raw key press."""
        keysym = normalize_keysym(raw_key)
        combo = f"shift+{keysym}" if is_shift else keysym
        screens = getattr(self, "screens", None)
        if (
            screens is not None
            and getattr(screens, "is_active", False) is True
            and screens.handle_key(combo, self) is True
        ):
            return True
        prompt = self.active_choice_prompt
        if (
            prompt is not None
            and keysym in "123456789"
            and (idx := int(keysym) - 1) < len(prompt.options)
        ):
            self.handle_input(InputAction.CHOOSE, index=idx)
            return True
        keymap = getattr(self, "keymap", None)
        action = (keymap.map_key(combo) or keymap.map_key(keysym)) if keymap is not None else None
        if action:
            self.handle_input(action)
            return True
        return False


def create_default_stage(
    virtual_width: int, virtual_height: int, audio: Any, skip_mode_cb: Any, **kwargs: Any
) -> StageDirector:
    from eager.stage.compositor import StageCompositor
    from eager.stage.director import StageDirector

    return StageDirector(
        StageCompositor(virtual_width=virtual_width, virtual_height=virtual_height),
        audio=audio,
        skip_mode_cb=skip_mode_cb,
        **kwargs,
    )


def create_default_ui(width: int = 1280, height: int = 720) -> UIOverlay:
    from eager.ui.components import UIOverlay

    return UIOverlay(width=width, height=height)


def create_default_screens(config: Any, session: GameSession) -> ScreenManager:
    from eager.ui.screens import (
        ConfirmModalScreen,
        ExtrasScreen,
        GameMenuScreen,
        HistoryScreen,
        PreferencesScreen,
        SaveLoadScreen,
        ScreenManager,
        TitleScreen,
    )

    w = int(getattr(getattr(session, "overlay", None), "width", 1280) or 1280)
    h = int(getattr(getattr(session, "overlay", None), "height", 720) or 720)
    mgr = ScreenManager(viewport_width=w, viewport_height=h)
    mgr.register(
        TitleScreen(
            title=getattr(config, "title", "Eager Visual Novel"),
            viewport_width=w,
            viewport_height=h,
        )
    )
    for cls in (GameMenuScreen, PreferencesScreen, HistoryScreen, ExtrasScreen, ConfirmModalScreen):
        mgr.register(cls(viewport_width=w, viewport_height=h))
    for mode in ("save", "load"):
        mgr.register(SaveLoadScreen(mode, viewport_width=w, viewport_height=h))
    return mgr


def register_scene_backgrounds(director: Any, config: Any) -> None:
    if (
        config is None
        or not getattr(config, "scene_backgrounds", None)
        or not hasattr(director, "register_scene_bg")
    ):
        return
    for sc_id, bg in config.scene_backgrounds.items():
        if isinstance(bg, (tuple, list)) and len(bg) >= 3:
            director.register_scene_bg(
                sc_id, str(bg[0]), transition=str(bg[1]), duration=float(bg[2])
            )
        elif isinstance(bg, (tuple, list)) and len(bg) == 1:
            director.register_scene_bg(sc_id, str(bg[0]))
        elif isinstance(bg, str):
            director.register_scene_bg(sc_id, bg)


def register_graph_characters(director: Any, graph: Any) -> None:
    if not getattr(graph, "characters", None) or not hasattr(director, "register_character"):
        return
    for cid, cinfo in graph.characters.items():
        attrs = cinfo.get("attrs", {}) if isinstance(cinfo, dict) else {}
        name = cinfo.get("name") if isinstance(cinfo, dict) else None
        director.register_character(
            cid,
            name=name,
            asset_prefix=attrs.get("asset_prefix"),
            default_expression=attrs.get("default_expression", "default"),
            default_position=attrs.get("default_position", "center"),
            side_image=attrs.get("side_image"),
            color=attrs.get("color"),
            expressions={k: v for k, v in attrs.items() if k not in CHARACTER_KNOWN_KEYS},
        )


import sys as _sys

_sys.modules.setdefault("eager.session.session", _sys.modules[__name__])
