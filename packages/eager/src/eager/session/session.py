"""Unified game session controller and checkpoint manager for Eager visual novels."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from eager.core.dispatcher import EventDispatcher
from eager.core.events import (
    AppendEvent,
    ChoicePromptEvent,
    DialogueEvent,
    FreshBoxEvent,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
    StoryEvent,
    TextInputPromptEvent,
)
from eager.core.i18n import TranslationTable, list_available_locales, load_locale_table
from eager.core.input import InputAction, Keymap
from eager.core.persistent import PersistentData
from eager.core.preferences import Preferences
from eager.core.saves import SaveManager
from eager.core.state import Checkpoint, CheckpointHistory
from eager.core.storage import get_default_save_dir
from eager.core.unlocks import UnlockRegistry

if TYPE_CHECKING:
    from eager.script.graph import SceneGraph
    from eager.stage.compositor import StageCompositor
    from eager.stage.director import StageDirector
    from eager.ui.components import UIOverlay
    from eager.ui.screens.screen import ScreenManager

from eager.script.graph import to_graph
from eager.script.includes import resolve_includes
from eager.script.parser import parse, slugify
from eager.session._session_bootstrap import (
    create_default_screens,
    create_default_stage,
    create_default_ui,
    register_graph_characters,
    register_scene_backgrounds,
)
from eager.session._session_input import handle_input as _route_input
from eager.session._session_input import handle_quick_action as _route_quick_action
from eager.session._session_saves import (
    capture_checkpoint,
    restore_checkpoint,
)
from eager.session._session_saves import (
    load_game as _load_game,
)
from eager.session._session_saves import (
    quickload as _quickload,
)
from eager.session._session_saves import (
    quicksave as _quicksave,
)
from eager.session._session_saves import (
    rollback as _rollback,
)
from eager.session._session_saves import (
    save_game as _save_game,
)
from eager.session._session_saves import (
    take_screenshot as _take_screenshot,
)
from eager.vm.runtime import StoryVM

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
    """Backend-agnostic controller that coordinates narrative execution, compositor,
    director, audio, input handling, and checkpoints.
    """

    INTERACTION_TYPES = frozenset({
        "dialogue",
        "narration",
        "append",
        "fresh_box",
        "choice_prompt",
        "text_input_prompt",
        "story_end",
    })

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
        self.script_path = Path(project_or_script) if isinstance(project_or_script, (str, Path)) else None
        self.backend = backend
        self.asset_dir = Path(asset_dir) if asset_dir is not None else None
        self._custom_save_dir = Path(save_dir) if save_dir is not None else None
        if config is not None:
            if virtual_width == 1920 and hasattr(config, "virtual_width") and config.virtual_width:
                virtual_width = config.virtual_width
            if virtual_height == 1080 and hasattr(config, "virtual_height") and config.virtual_height:
                virtual_height = config.virtual_height
        self.virtual_width = virtual_width
        self.virtual_height = virtual_height
        self.config: Any = config
        if renderer is None and (headless or backend == "null"):
            from eager.backends.renderers.null import NullRenderBackend

            renderer = NullRenderBackend()
        self.renderer: Any = renderer
        self._last_renderer: Any = None
        self._playtime: float = 0.0

        # Parse scene graph via @include from entry script
        if isinstance(project_or_script, (str, Path)):
            target = Path(project_or_script)
            if target.is_dir():
                entry_name = getattr(config, "entry_script", None) or "main.es"
                project_root = target.resolve()
                target = (project_root / entry_name).resolve()
                if not target.is_relative_to(project_root):
                    raise ValueError(f"Path traversal detected in entry_script: {entry_name!r}")
            self.script_path = target
            items = parse(target.read_text(encoding="utf-8"))
            self.graph: SceneGraph = to_graph(
                resolve_includes(items, base_dir=target.parent, visited={target.resolve()})
            )
        elif hasattr(project_or_script, "graph"):
            self.graph = cast("SceneGraph", project_or_script.graph)
        else:
            self.graph = cast("SceneGraph", project_or_script)

        from eager.core.audio import AudioMixer

        # Persistent state, preferences, and saves
        resolved_save_dir = (
            self._custom_save_dir
            if self._custom_save_dir is not None
            else get_default_save_dir(_resolve_save_game_id(config, self.script_path))
        )
        self.persistent = PersistentData(resolved_save_dir / "persistent.json")
        raw_seen = self.persistent.get("seen_beats")
        self._seen_beats_set: set[str] = (
            {str(item) for item in raw_seen} if isinstance(raw_seen, (list, set, tuple)) else set()
        )
        self._persistent_dirty: bool = False
        self.preferences = Preferences.load(resolved_save_dir / "preferences.json")
        self.save_manager = SaveManager(resolved_save_dir)
        self.unlocks = UnlockRegistry(self.persistent)
        self.locales_dir: Path | None = None
        if self.asset_dir is not None:
            cand_loc = self.asset_dir.parent / "locales"
            if cand_loc.is_dir():
                self.locales_dir = cand_loc
            elif (self.asset_dir / "locales").is_dir():
                self.locales_dir = self.asset_dir / "locales"
        elif self.script_path is not None and (self.script_path.parent / "locales").is_dir():
            self.locales_dir = self.script_path.parent / "locales"
        self.translations: TranslationTable = load_locale_table(
            self.locales_dir, getattr(self.preferences, "locale", "en")
        )
        self.active_text_input: TextInputPromptEvent | None = None
        self.text_input_buffer: str = ""
        self._choice_timeout_remaining: float | None = None
        self._choice_timeout_total: float | None = None
        self._suspended: bool = False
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
            self.vm = StoryVM(
                self.graph,
                persistent=self.persistent,
            )
        self.vm.translate_fn = self.translations.translate
        self.dispatcher = EventDispatcher()
        if audio_backend is None and (headless or backend == "null"):
            from eager.core.audio import NullAudioBackend

            audio_backend = NullAudioBackend()
        self.audio = AudioMixer(backend=audio_backend, asset_dir=self.asset_dir)
        self.apply_preferences()

        if stage is not None:
            self.stage: StageDirector | Any = stage
        else:
            self.stage = create_default_stage(
                virtual_width=virtual_width,
                virtual_height=virtual_height,
                audio=self.audio,
                skip_mode_cb=lambda: self.skip_mode,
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
        if ui is not None:
            self.ui: UIOverlay | Any = ui
        else:
            self.ui = create_default_ui(width=1280, height=720)
        self.overlay: UIOverlay | Any = self.ui

        # Screens
        if screens is not None:
            self.screens: ScreenManager | Any = screens
        else:
            self.screens = create_default_screens(config, self)

        from eager.core.backlog import Backlog

        self.backlog = Backlog(max_entries=200)

        # State flags
        self.mode: str = "game"  # "title", "game", "menu", "ended"
        self._cli_args: Any = None
        self.skip_mode: bool = False
        self._skip_timer: float = 0.0
        self.skip_interval: float = 0.03
        self.auto_mode: bool = False
        self.auto_timer: float = 0.0
        self.ui_hidden: bool = False
        self.is_finished: bool = False
        self.active_choice_prompt: ChoicePromptEvent | None = None
        self.text_reveal: Any | None = None

        self._last_event: StoryEvent | None = None
        self._last_beat_key: str | None = None
        self._current_beat_previously_seen: bool = False
        self._lifecycle_listeners: list[Any] = []

    def add_lifecycle_listener(self, listener: Any) -> None:
        """Register a host environment listener for lifecycle requests (fullscreen, quit)."""
        if listener not in self._lifecycle_listeners:
            self._lifecycle_listeners.append(listener)

    def remove_lifecycle_listener(self, listener: Any) -> None:
        """Unregister a host environment lifecycle listener."""
        if listener in self._lifecycle_listeners:
            self._lifecycle_listeners.remove(listener)

    def request_fullscreen(self) -> None:
        """Notify registered host listeners to toggle fullscreen."""
        prev_fs = bool(getattr(self.preferences, "fullscreen", False))
        listeners = list(self._lifecycle_listeners)
        toggled_ok = True
        for listener in listeners:
            if listener.on_request_fullscreen() is False or getattr(
                listener, "_fullscreen_toggle_failed", False
            ):
                toggled_ok = False
        if (
            not listeners
            and hasattr(self.renderer, "toggle_fullscreen")
            and self.renderer.toggle_fullscreen() is False
        ):
            toggled_ok = False
        # Only flip preference here if toggle succeeded and no host listener/renderer already toggled it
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
        """Autosave if enabled and notify registered host listeners to terminate."""
        self._flush_persistent()
        if getattr(self.preferences, "autosave_enabled", True) and self.has_started:
            cp = self.checkpoints.get_latest() or self._capture_checkpoint()
            self.save_manager.autosave(cp, playtime_seconds=self._playtime)
        if not self._lifecycle_listeners:
            return False
        for listener in list(self._lifecycle_listeners):
            listener.on_request_quit()
        return True

    def notify_state_restored(self) -> None:
        """Notify registered host listeners that session state was restored."""
        for listener in list(self._lifecycle_listeners):
            if hasattr(listener, "on_state_restored"):
                listener.on_state_restored()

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
        """Persist current preferences to preferences.json in save directory."""
        self.preferences.save(self.save_manager.save_dir / "preferences.json")

    def play_voice(self, voice_path: str) -> None:
        """Replay a voice clip on the voice channel."""
        self.audio.play("voice", str(voice_path), loop=False)

    def play_audio(self, channel: str, track: str) -> None:
        """Play an audio track on a specified channel."""
        self.audio.play(channel, track)

    def pause_audio(self, channel: str | None = None) -> None:
        """Pause playback on a specific channel, or all channels if channel is None."""
        if channel is None:
            if hasattr(self.audio, "pause_all"):
                self.audio.pause_all()
            else:
                for c in list(self.audio.channels):
                    self.audio.pause(c)
        else:
            self.audio.pause(channel)

    def resume_audio(self, channel: str | None = None) -> None:
        """Resume playback on a specific channel, or all channels if channel is None."""
        if channel is None:
            if hasattr(self.audio, "resume_all"):
                self.audio.resume_all()
            else:
                for c in list(self.audio.channels):
                    self.audio.resume(c)
        else:
            self.audio.resume(channel)

    def _capture_checkpoint(self) -> Checkpoint:
        """Generate a unified checkpoint of the current session state."""
        return capture_checkpoint(self)

    def _restore_checkpoint(self, checkpoint: Checkpoint) -> None:
        """Restore full session state from a checkpoint."""
        restore_checkpoint(self, checkpoint)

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
        self.text_reveal = TextReveal(fmt, chars_per_second=cps, initial_visible_chars=initial_visible_chars)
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
        """True if narrative stepping is cooperatively suspended by a Python hook."""
        return self._suspended

    @property
    def suspend_reason(self) -> str | None:
        """Optional reason string passed to :meth:`suspend`."""
        return self._suspend_reason

    def suspend(self, reason: str | None = None) -> None:
        """Cooperatively pause VM stepping at the current hook until :meth:`resume` is called."""
        self._suspended = True
        self._suspend_reason = reason
        self.skip_mode = False
        self.auto_mode = False

    def _assign_hook_result(self, var_name: str, value: Any) -> None:
        if not (_HOOK_RESULT_IDENT_RE.match(var_name) or _HOOK_RESULT_PERSISTENT_RE.match(var_name)):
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
        """Step the VM forward until the next interactive event, dispatching all
        intermediate events, and record a checkpoint at the new interaction point.
        """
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
            event = self._translate_event(event)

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
                    self._setup_text_reveal(self.director.ui_state.text, initial_visible_chars=initial_chars)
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
        self.active_choice_prompt = None
        self._choice_timeout_remaining = None
        self._choice_timeout_total = None
        self._suspended = False
        self._suspend_reason = None
        self._pending_hook_result_var = None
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

    def _translate_event(self, event: StoryEvent) -> StoryEvent:
        """Apply active TranslationTable to user-facing narrative event text."""
        if len(self.translations) == 0:
            return event
        from dataclasses import replace as dc_replace

        if isinstance(event, (DialogueEvent, AppendEvent, FreshBoxEvent, NarrationEvent)):
            translated = self.translations.translate(event.text)
            if translated != event.text:
                return dc_replace(event, text=translated)
        elif isinstance(event, ChoicePromptEvent):
            new_opts = tuple(
                dc_replace(opt, text=self.translations.translate(opt.text))
                for opt in event.options
            )
            return dc_replace(event, options=new_opts)
        elif isinstance(event, TextInputPromptEvent):
            translated_prompt = self.translations.translate(event.prompt)
            if translated_prompt != event.prompt:
                return dc_replace(event, prompt=translated_prompt)
        return event

    def _on_video_hook(self, asset_id: str, skippable: bool) -> None:
        renderer = self.renderer or getattr(self, "_last_renderer", None)
        if renderer is not None and hasattr(renderer, "play_video"):
            renderer.play_video(asset_id, skippable=skippable)

    def replay_scene(self, scene_id: str) -> StoryEvent | None:
        """Jump directly to an unlocked scene for Scene Replay."""
        if self.screens is not None:
            self.screens.hide_all(self)
        self.mode = "game"
        self.is_finished = False
        self.active_choice_prompt = None
        self.active_text_input = None
        self._choice_timeout_remaining = None
        self._choice_timeout_total = None
        self._suspended = False
        self._suspend_reason = None
        self._pending_hook_result_var = None
        if hasattr(self.stage, "clear_stage"):
            self.stage.clear_stage()
        self.vm.jump(scene_id)
        return self.advance()

    def save_game(self, slot_name: str) -> Any:
        """Save current checkpoint to named slot, capturing a thumbnail screenshot."""
        return _save_game(self, slot_name)

    def load_game(self, slot_name: str) -> bool:
        """Load game from named slot."""
        return _load_game(self, slot_name)

    def delete_save_slot(self, slot_name: str) -> bool:
        """Delete saved game in named slot."""
        return self.save_manager.delete_slot(slot_name)

    def quicksave(self) -> Any:
        """Quicksave current checkpoint."""
        return _quicksave(self)

    def quickload(self) -> bool:
        """Quickload from quicksave slot."""
        return _quickload(self)

    @property
    def can_rollback(self) -> bool:
        """True if there is at least one previous checkpoint to restore."""
        return self.checkpoints.can_rollback

    def rollback(self) -> bool:
        """Roll back to the previous interactive checkpoint."""
        return _rollback(self)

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
        self.is_finished = False
        self.mode = "game"
        self._playtime = 0.0
        self.skip_mode = False
        self._skip_timer = 0.0
        self.auto_mode = False
        self.auto_timer = 0.0
        self.active_choice_prompt = None
        self.text_reveal = None
        self._last_event = None
        self._last_beat_key = None
        self._current_beat_previously_seen = False
        self._suspended = False
        self._suspend_reason = None
        self._pending_hook_result_var = None

        if hasattr(self.screens, "hide"):
            self.screens.hide(self)

        return self.advance()

    def return_to_title(self) -> bool:
        """Halt story execution and return to the main TitleScreen."""
        logger.info("Returning to title screen")
        self._flush_persistent()
        self.audio.stop_all()
        self.skip_mode = False
        self._skip_timer = 0.0
        self.auto_mode = False
        self.mode = "title"
        self._suspended = False
        self._suspend_reason = None
        self._pending_hook_result_var = None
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
        if renderer is not None and hasattr(renderer, "is_video_playing") and renderer.is_video_playing() is True:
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
                    if not getattr(self.preferences, "skip_unseen", False) and not self._current_beat_previously_seen:
                        self.skip_mode = False
                        break

                    self.advance()
                    if not getattr(self.preferences, "skip_unseen", False) and not self._current_beat_previously_seen:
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
                timeout_ratio = max(0.0, self._choice_timeout_remaining / self._choice_timeout_total)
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
        self,
        target_path: str | Path | None = None,
        renderer: Any = None,
        **kwargs: Any,
    ) -> Path:
        """Capture the current frame and save a timestamped PNG to save_dir / 'screenshots'."""
        return _take_screenshot(self, target_path=target_path, renderer=renderer, **kwargs)

    def _handle_quick_action(self, action_name: str) -> Any:
        return _route_quick_action(self, action_name)

    def handle_input(self, action: InputAction, **payload: Any) -> Any:
        """Process semantic InputAction events."""
        return _route_input(self, action, **payload)
