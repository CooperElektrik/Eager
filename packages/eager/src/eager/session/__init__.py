"""Unified game session controller and checkpoint manager for Eager visual novels."""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Callable
from dataclasses import replace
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
)
from eager.core.saves import SaveManager
from eager.core.state import Checkpoint, CheckpointHistory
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
from eager.session.input_router import InputRouter
from eager.session.pacing import PlaybackPacer

if TYPE_CHECKING:
    from eager.core.hooks import HookArgs
    from eager.core.state import Backlog, UIState
    from eager.script.graph import SceneGraph
    from eager.stage.compositor import StageCompositor
    from eager.stage.controllers import AudioController, DialogueController, StageController
    from eager.stage.director import StageDirector
    from eager.ui.components import UIOverlay
    from eager.ui.screens import ScreenManager

from eager.script.ast import resolve_project_entry
from eager.script.graph import to_graph
from eager.script.includes import load_graph_with_cache, parse_file
from eager.script.parser import slugify
from eager.session.saves import SaveController
from eager.ui.theme import DEFAULT_THEME, HIGH_CONTRAST_THEME, ThemeSpec
from eager.vm.runtime import StoryRuntimeError, StoryVM

logger = logging.getLogger(__name__)

__all__ = [
    "GameSession",
    "SaveController",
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
    """Backend-agnostic controller that coordinates narrative execution, the stage compositor, UI/dialogue state, pacing, input routing, screens, and save/checkpoint persistence for one playthrough."""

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
        saved_rollback_limit: int = 20,
        config: Any = None,
        save_dir: str | Path | None = None,
        stage: StageDirector | Any | None = None,
        ui: UIOverlay | Any | None = None,
        screens: ScreenManager | Any | None = None,
        headless: bool = False,
        renderer: Any = None,
        rng_seed: int | None = None,
    ) -> None:
        self.script_path = (
            Path(project_or_script) if isinstance(project_or_script, (str, Path)) else None
        )
        self.backend = backend
        self.asset_dir = Path(asset_dir) if asset_dir is not None else None
        self._custom_save_dir = Path(save_dir) if save_dir is not None else None
        self._rng_seed = rng_seed
        # Resolve the project entry (and its game.toml) up front so a bare
        # GameSession(path) honours [window]/[scenes]/[game] settings instead
        # of silently discarding the loaded ProjectConfig. An explicitly
        # passed config takes precedence and is returned unchanged.
        resolved_target: Path | None = None
        if isinstance(project_or_script, (str, Path)):
            resolved_target, loaded_config = resolve_project_entry(
                Path(project_or_script), config=config
            )
            if config is None:
                config = loaded_config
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
            from eager.backends.renderers.null import NullRenderer

            renderer = NullRenderer()
        self.renderer: Any = renderer
        self._last_renderer: Any = None
        self._playtime: float = 0.0
        if isinstance(project_or_script, (str, Path)):
            assert resolved_target is not None  # resolved above
            target = resolved_target
            self.script_path = target
            # First load may use a validated .es.ir.json cache beside the
            # script (hash-checked, parse fallback); reload bypasses it.
            self.graph: SceneGraph = load_graph_with_cache(target)
        elif hasattr(project_or_script, "graph"):
            self.graph = cast("SceneGraph", project_or_script.graph)
        else:
            self.graph = cast("SceneGraph", project_or_script)
        from eager.core.audio import AudioMixer

        resolved_save_dir = self._custom_save_dir or get_default_save_dir(
            _resolve_save_game_id(config, self.script_path)
        )
        self.persistent = PersistentData(resolved_save_dir / "persistent.json")
        raw_seen = self.persistent.get("seen_beats")
        seen_beats_set: set[str] = (
            {str(item) for item in raw_seen} if isinstance(raw_seen, (list, set, tuple)) else set()
        )
        self._persistent_dirty = False
        self.pacer = PlaybackPacer(seen_beats=seen_beats_set)
        self.input_router = InputRouter(self)
        self.preferences = Preferences.load(resolved_save_dir / "preferences.json")
        self.save_manager = SaveManager(resolved_save_dir)
        self.unlocks = UnlockRegistry(self.persistent)
        self.locales_dir: Path | None = None
        if self.asset_dir is not None:
            cand = self.asset_dir.parent / "locales"
            if cand.is_dir():
                self.locales_dir = cand
            elif (self.asset_dir / "locales").is_dir():
                self.locales_dir = self.asset_dir / "locales"
        if self.locales_dir is None and self.script_path is not None:
            script_locales = self.script_path.parent / "locales"
            if script_locales.is_dir():
                self.locales_dir = script_locales
        self.translations: TranslationTable = load_locale_table(
            self.locales_dir, getattr(self.preferences, "locale", "en")
        )
        self._suspended = False
        self._suspend_reason: str | None = None
        self._suspend_allow_save: bool = False
        self._pending_hook_result_var: str | None = None
        self._computed_vars: dict[str, Callable[[], Any]] = {}
        self._video_paused_channels: list[str] = []
        self._tts_callback: Callable[[str], None] | None = None
        theme_cfg = getattr(config, "theme", None) if config is not None else None
        self._base_theme: ThemeSpec = (
            ThemeSpec.from_dict(theme_cfg) if isinstance(theme_cfg, dict) and theme_cfg else DEFAULT_THEME
        )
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
            self.vm = StoryVM(self.graph, rng_seed=self._rng_seed, persistent=self.persistent)
        self.vm.translate_fn = self.translations.translate
        self.dispatcher = EventDispatcher()
        if audio_backend is None and (headless or backend == "null"):
            from eager.core.audio import NullAudioBackend

            audio_backend = NullAudioBackend()
        elif audio_backend is None and backend == "pyglet":
            # backend="pyglet" must select real audio, not silently fall
            # through to NullAudioBackend inside AudioMixer. The renderer is
            # deliberately NOT created here: PygletPlayer owns the windowed
            # renderer and draw() adopts it on first use (an eagerly created
            # windowless renderer would steal video/screenshot calls).
            try:
                from eager.backends.audio.pyglet import PygletAudioBackend

                audio_backend = PygletAudioBackend()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to initialize PygletAudioBackend, falling back to NullAudioBackend: %s",
                    exc,
                )
                from eager.core.audio import NullAudioBackend

                audio_backend = NullAudioBackend()
        self.audio = AudioMixer(backend=audio_backend, asset_dir=self.asset_dir)
        self.apply_preferences()
        self.director: StageDirector | Any = (
            stage
            if stage is not None
            else create_default_stage(
                virtual_width=virtual_width,
                virtual_height=virtual_height,
                audio=self.audio,
                skip_mode_cb=lambda: self.pacer.skip_mode,
                get_text_speed=lambda: float(getattr(self.preferences, "text_speed", 50.0)),
            )
        )
        self.compositor: StageCompositor | Any = getattr(self.director, "compositor", None)
        self.director.unlocks = self.unlocks
        if hasattr(self.director, "stage_ctrl"):
            self.stage_ctrl: StageController | Any = self.director.stage_ctrl
            self.stage_ctrl.on_video = self._on_video_hook
        else:
            custom_stage: Any = self.director
            self.stage_ctrl = custom_stage
            custom_stage.video_cb = self._on_video_hook
        self.audio_ctrl: AudioController | None = getattr(self.director, "audio_ctrl", None)
        if hasattr(self.director, "dialogue_ctrl"):
            self.dialogue: DialogueController = self.director.dialogue_ctrl
            self.dialogue.get_text_speed = lambda: float(
                getattr(self.preferences, "text_speed", 50.0)
            )
            self.dialogue.is_skip_active = lambda: self.pacer.skip_mode
            self._has_director_dialogue = True
        else:
            from eager.stage.compositor import StageCompositor
            from eager.stage.controllers import (
                AudioController,
                DialogueController,
                StageController,
            )

            self.dialogue = DialogueController(
                StageController(StageCompositor()),
                AudioController(self.audio),
                ui_state=getattr(self.director, "ui_state", None),
                get_text_speed=lambda: float(getattr(self.preferences, "text_speed", 50.0)),
                is_skip_active=lambda: self.pacer.skip_mode,
            )
            self._has_director_dialogue = False
        self.pacer.dialogue = self.dialogue
        self.director.bind(self.dispatcher)
        register_scene_backgrounds(self.stage_ctrl, config)
        register_graph_characters(self.stage_ctrl, self.graph)
        self.checkpoints = CheckpointHistory(
            max_history=rollback_limit,
            max_saved_history=saved_rollback_limit,
        )
        if hasattr(self.director, "on_preload") and getattr(self.director, "on_preload", None) is None:
            self.director.on_preload = self._preload_visual_asset
        self.keymap = Keymap()
        self.overlay: UIOverlay | Any = (
            ui if ui is not None else create_default_ui(width=1280, height=720)
        )
        self.screens: ScreenManager | Any = (
            screens if screens is not None else create_default_screens(config, self)
        )
        self.saves = SaveController(self)
        self.mode: str = "game"
        self.ui_hidden = self.is_finished = False
        self.debug_overlay: bool = False
        self._fps: float = 0.0
        self._last_event: StoryEvent | None = None
        self._on_quit = self._on_fullscreen = None
        self.apply_preferences()

    @property
    def ui_state(self) -> UIState:
        """Current dialogue/choice UI state managed by :attr:`dialogue`."""
        return self.dialogue.ui_state

    @ui_state.setter
    def ui_state(self, value: UIState) -> None:
        self.dialogue.ui_state = value

    @property
    def backlog(self) -> Backlog:
        """Dialogue backlog managed by :attr:`dialogue`."""
        return self.dialogue.backlog

    @backlog.setter
    def backlog(self, value: Backlog) -> None:
        self.dialogue.backlog = value

    @property
    def active_choice_prompt(self) -> ChoicePromptEvent | None:
        """Currently active choice prompt managed by :attr:`dialogue`."""
        return self.dialogue.active_choice_prompt

    @active_choice_prompt.setter
    def active_choice_prompt(self, value: ChoicePromptEvent | None) -> None:
        self.dialogue.active_choice_prompt = value

    @property
    def active_text_input(self) -> TextInputPromptEvent | None:
        """Currently active text-input prompt managed by :attr:`dialogue`."""
        return self.dialogue.active_text_input

    @active_text_input.setter
    def active_text_input(self, value: TextInputPromptEvent | None) -> None:
        self.dialogue.active_text_input = value

    @property
    def text_input_buffer(self) -> str:
        """Current text-input buffer managed by :attr:`dialogue`."""
        return self.dialogue.text_input_buffer

    @text_input_buffer.setter
    def text_input_buffer(self, value: str) -> None:
        self.dialogue.text_input_buffer = value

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

    def _preload_visual_asset(self, asset_id: str) -> None:
        r = self.renderer or self._last_renderer
        if r is None:
            return
        if hasattr(r, "preload"):
            r.preload(asset_id)
        elif (resolver := getattr(r, "asset_resolver", None)) is not None and hasattr(
            resolver, "get_texture"
        ):
            resolver.get_texture(asset_id)

    def register_after_load(self, hook: Callable[..., Any]) -> Callable[..., Any]:
        """Register an ``after_load`` migration hook invoked after loading a save slot."""
        return self.saves.register_after_load(hook)

    def request_quit(self) -> bool:
        """Autosave if enabled and invoke the host quit callback."""
        self._flush_persistent()
        if getattr(self.preferences, "autosave_enabled", True) and self.has_started:
            cp = self.checkpoints.get_latest() or self._capture_checkpoint()
            disk_cp = (
                replace(cp, backlog=self.dialogue.backlog.to_list()) if cp.backlog is None else cp
            )
            self.save_manager.autosave(
                disk_cp,
                history=self.checkpoints.export_saved_history(exclude_latest=True),
                playtime_seconds=self._playtime,
            )
        if self._on_quit is None:
            return False
        self._on_quit()
        return True

    @property
    def has_started(self) -> bool:
        """True if a story event was dispatched or a checkpoint was restored in this session."""
        return self._last_event is not None

    @property
    def playtime(self) -> float:
        """Accumulated session playtime in seconds."""
        return self._playtime

    def apply_preferences(self) -> None:
        """Apply current preferences to audio mixer and screen theme."""
        self.audio.set_master_volume(self.preferences.master_volume)
        self.audio.set_channel_volume("music", self.preferences.music_volume)
        self.audio.set_channel_volume("sound", self.preferences.sfx_volume)
        self.audio.set_channel_volume("voice", self.preferences.voice_volume)
        self.audio.set_channel_volume("ambient", getattr(self.preferences, "ambient_volume", 0.8))
        screens = getattr(self, "screens", None)
        if screens is not None and hasattr(screens, "set_theme"):
            active_theme = (
                HIGH_CONTRAST_THEME
                if getattr(self.preferences, "high_contrast", False)
                else self._base_theme
            )
            screens.set_theme(
                active_theme, font_scale=float(getattr(self.preferences, "font_scale", 1.0))
            )

    def set_tts_callback(self, callback: Callable[[str], None] | None) -> None:
        """Register (or clear) a self-voicing / TTS callback for dialogue and choices."""
        self._tts_callback = callback

    def speak(self, text: str) -> None:
        """Forward *text* to the registered TTS callback, if any."""
        if self._tts_callback is None or not text:
            return
        try:
            self._tts_callback(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("TTS callback error: %s", exc)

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
        else:
            getattr(self.audio, f"{op}_all")()

    def _reset_transient_state(
        self,
        *,
        clear_playback: bool = False,
        mode: str | None = None,
        is_finished: bool | None = None,
    ) -> None:
        """Reset transient interaction/suspension state (and optionally playback/mode)."""
        self.dialogue.clear_prompts()
        self._suspended = False
        self._suspend_reason = None
        self._suspend_allow_save = False
        self._pending_hook_result_var = None
        self.pacer.reset_transient(clear_playback=clear_playback)
        if mode is not None:
            self.mode = mode
        if is_finished is not None:
            self.is_finished = is_finished

    def _sync_fallback_dialogue(self, event: StoryEvent, prev_text: str | None) -> None:
        """Fallback dialogue sync when a custom mock stage without DialogueController is injected."""
        if isinstance(event, DialogueEvent):
            self.dialogue.backlog.add(event.speaker, event.text, voice=event.voice, emotion=event.emotion)
            self.dialogue.setup_text_reveal(event.text)
        elif isinstance(event, (NarrationEvent, FreshBoxEvent)):
            self.dialogue.backlog.add(None, event.text)
            self.dialogue.setup_text_reveal(event.text)
        elif isinstance(event, AppendEvent):
            from eager.core.text import parse_text_tags

            initial_chars = len(parse_text_tags(prev_text).plain_text) if prev_text else 0
            self.dialogue.backlog.append_to_last(event.text)
            self.dialogue.setup_text_reveal(self.dialogue.ui_state.text, initial_visible_chars=initial_chars)
        elif isinstance(event, ChoicePromptEvent):
            self.dialogue.handle_choice_prompt_event(event)
        elif isinstance(event, TextInputPromptEvent):
            self.dialogue.handle_text_input_prompt_event(event)
        elif isinstance(event, StoryEndEvent):
            self.dialogue.text_reveal = None

    @property
    def is_suspended(self) -> bool:
        return self._suspended

    @property
    def suspend_reason(self) -> str | None:
        return self._suspend_reason

    @property
    def can_save(self) -> bool:
        """True if saving is currently allowed (not suspended, or suspended with ``allow_save=True``)."""
        return (not self._suspended) or self._suspend_allow_save

    def suspend(self, reason: str | None = None, *, allow_save: bool = False) -> None:
        """Cooperatively pause VM stepping at the current hook until :meth:`resume` is called."""
        self._suspended = True
        self._suspend_reason = reason
        self._suspend_allow_save = allow_save
        self.pacer.skip_mode = False
        self.pacer.auto_mode = False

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
        self._suspend_allow_save = False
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
    ) -> Callable[[HookArgs], None]:
        """Register a Python hook handler with optional HookArgs parsing and ``into=<var>`` binding."""
        from eager.core.hooks import parse_hook_args

        def _wrapped(args: HookArgs) -> None:
            into_var = args.get_str("into")
            target_var = into_var or result_var
            if parse_args:
                parsed = (
                    args if parse_contextual else parse_hook_args(args.raw, parse_contextual=False)
                )
                ret = handler(parsed)
            else:
                ret = handler(args.raw)
            if self._suspended:
                if target_var:
                    self._pending_hook_result_var = target_var
            elif ret is not None and target_var:
                self._assign_hook_result(target_var, ret)

        self.dispatcher.on_hook(hook_name)(_wrapped)
        return _wrapped

    def advance(self) -> StoryEvent | None:
        """Step the VM forward until the next interactive event, dispatching all intermediate events, and return that interactive event (or ``None`` when suspended/finished)."""
        if self._suspended:
            return None
        if self.is_finished or self.vm.is_ended:
            self.is_finished = True
            self.mode = "ended"
            return None

        if self.dialogue.active_text_input is not None:
            return self.dialogue.active_text_input
        if self.dialogue.active_choice_prompt is not None:
            return self.dialogue.active_choice_prompt

        if self.compositor is not None:
            self.compositor.finish_animations()
        else:
            self.director.finish_animations()

        self.pacer.auto_timer = 0.0
        entered_new_scene = False

        while not self.vm.is_ended:
            event = self.vm.step()
            if event is None:
                self.is_finished = True
                self.mode = "ended"
                break

            if isinstance(event, SceneEnterEvent):
                entered_new_scene = True

            prev_text = None if self._has_director_dialogue else self.dialogue.ui_state.text

            self.dispatcher.dispatch(event)
            self._last_event = event
            if self._suspended:
                return event

            if not self._has_director_dialogue:
                self._sync_fallback_dialogue(event, prev_text)

            if isinstance(event, SceneExitEvent):
                self._flush_persistent()

            if event.type in self.INTERACTION_TYPES:
                # Record (scene_id, beat_index) into persistent seen_beats for interactive beats
                scene_id = self.vm.current_scene_id
                if scene_id is not None:
                    beat_key = f"{scene_id}:{self.vm.beat_index}"
                    if self.pacer.mark_beat_seen(beat_key):
                        seen_beats = self.persistent.get("seen_beats")
                        if not isinstance(seen_beats, list):
                            seen_beats = list(self.pacer._seen_beats_set)
                            self.persistent["seen_beats"] = seen_beats
                        if beat_key not in seen_beats:
                            seen_beats.append(beat_key)
                        self._persistent_dirty = True
                else:
                    self.pacer.sync_beat_seen(None)

                if isinstance(event, DialogueEvent):
                    self.speak(f"{event.speaker}: {event.text}" if event.speaker else event.text)
                elif isinstance(event, ChoicePromptEvent):
                    self.pacer.sync_choice_timeout(event)
                    if self.overlay is not None:
                        self.overlay.set_choice_options(event.options)
                    opts_text = ", ".join(opt.text for opt in event.options if opt.enabled)
                    if opts_text:
                        self.speak(f"Choices: {opts_text}")
                elif isinstance(event, StoryEndEvent):
                    self.is_finished = True
                    self.mode = "ended"
                    self._flush_persistent()

                cp = self._capture_checkpoint()
                self.checkpoints.push(cp)
                if hasattr(self.director, "predict"):
                    self.director.predict(
                        self.graph,
                        self.vm.current_scene_id,
                        self.vm.beat_index,
                        checkpoints=self.checkpoints,
                    )
                if (
                    (entered_new_scene or isinstance(event, StoryEndEvent))
                    and getattr(self.preferences, "autosave_enabled", True)
                    and not self.pacer.skip_mode
                ):
                    disk_cp = replace(cp, backlog=self.dialogue.backlog.to_list())
                    self.save_manager.autosave(
                        disk_cp,
                        history=self.checkpoints.export_saved_history(exclude_latest=True),
                        playtime_seconds=self._playtime,
                    )
                return event

        if self.vm.is_ended:
            self.is_finished = True
            self.mode = "ended"
            self._flush_persistent()
            cp = self._capture_checkpoint()
            self.checkpoints.push(cp)
            if getattr(self.preferences, "autosave_enabled", True) and not self.pacer.skip_mode:
                disk_cp = replace(cp, backlog=self.dialogue.backlog.to_list())
                self.save_manager.autosave(
                    disk_cp,
                    history=self.checkpoints.export_saved_history(exclude_latest=True),
                    playtime_seconds=self._playtime,
                )

        return None

    def choose(self, choice: int | str) -> StoryEvent | None:
        """Make a branching choice and advance to the next interactive point."""
        if self._suspended:
            return None
        prompt = self.dialogue.active_choice_prompt
        if prompt is None:
            return None

        chosen_index: int | None = None
        if isinstance(choice, int):
            if not (0 <= choice < len(prompt.options)) or not prompt.options[choice].enabled:
                return None
            chosen_index = choice
        else:
            for opt in prompt.options:
                if opt.target == choice or opt.text == choice:
                    if not opt.enabled:
                        return None
                    chosen_index = opt.index
                    break

        if prompt.locked:
            if prompt.roll_forward_index is None or chosen_index != prompt.roll_forward_index:
                return None
            if self.can_roll_forward:
                self.roll_forward()
                # restore_checkpoint() re-derives _last_event from the
                # restored state; prefer the live prompt (the event
                # advance() would return without stepping the VM past the
                # restored checkpoint) over that synced snapshot.
                if self.dialogue.active_choice_prompt is not None:
                    return self.dialogue.active_choice_prompt
                if self.dialogue.active_text_input is not None:
                    return self.dialogue.active_text_input
                return self._last_event

        if chosen_index is not None:
            self.checkpoints.record_choice(chosen_index)
        self.vm.choose(choice)
        self._reset_transient_state()
        return self.advance()

    def submit_text_input(self, value: str | None = None) -> StoryEvent | None:
        """Submit player text for the active @input prompt and advance."""
        if self._suspended:
            return None
        if self.dialogue.active_text_input is None:
            return None
        val = self.dialogue.text_input_buffer if value is None else value
        self.vm.submit_text_input(val)
        self.dialogue.active_text_input = None
        self.dialogue.text_input_buffer = ""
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
        if (
            renderer is not None
            and hasattr(renderer, "play_video")
            and renderer.play_video(asset_id, skippable=skippable)
        ):
                for ch in ("music", "ambient"):
                    if self.audio.is_playing(ch):
                        self.audio.pause(ch)
                        if ch not in self._video_paused_channels:
                            self._video_paused_channels.append(ch)

    def replay_scene(self, scene_id: str, *, advance: bool = True) -> StoryEvent | None:
        """Jump directly to *scene_id* for Scene Replay.

        This method does not check unlock state (``UnlockRegistry.is_scene_unlocked``);
        callers that gate replay on unlocks must check themselves beforehand. The Extras
        screen only lists scenes from ``unlocks.unlocked_scenes``.

        With ``advance=False`` the session is left positioned at the scene's
        first beat without stepping (the caller's loop/player init advance
        lands on it, so the first beat is not consumed unseen).
        """
        if self._suspended:
            logger.warning("replay_scene(%r) ignored while session is suspended", scene_id)
            return None
        # Validate before clearing any state: a bad id must leave the live
        # story/stage/dialogue untouched (vm.jump also validates, but only
        # after this method has already cleared everything).
        if scene_id not in self.graph.nodes:
            raise StoryRuntimeError(f"Unknown scene {scene_id!r} for replay")
        if self.screens is not None:
            self.screens.hide_all(self)
        self._reset_transient_state(mode="game", is_finished=False)
        if hasattr(self.stage_ctrl, "clear_stage"):
            self.stage_ctrl.clear_stage()
        if not self._has_director_dialogue:
            self.director.clear_stage()
        self.dialogue.clear_state()
        self.vm.jump(scene_id)
        return self.advance() if advance else None

    def _capture_checkpoint(self) -> Checkpoint:
        return self.saves.capture_checkpoint()

    def _restore_checkpoint(self, checkpoint: Checkpoint) -> None:
        self.saves.restore_checkpoint(checkpoint)

    def _save_metadata(self) -> dict[str, Any]:
        return self.saves.save_metadata()

    def _restore_slot(self, slot_name: str, cp: Checkpoint | None, meta: Any) -> bool:
        return self.saves.restore_slot(slot_name, cp, meta)

    def _capture_slot_thumbnail(self, slot_name: str) -> None:
        self.saves.capture_slot_thumbnail(slot_name)

    def save_game(self, slot_name: str) -> Any:
        """Save current checkpoint to named slot, capturing a thumbnail screenshot.

        Refused (returns ``None``) while suspended: suspend state is not part
        of the checkpoint schema, so saving mid-suspension would silently
        lose the pending hook result.
        """
        if self._suspended and not self._suspend_allow_save:
            logger.warning("save_game(%r) refused while session is suspended", slot_name)
            return None
        return self.saves.save_game(slot_name)

    def load_game(self, slot_name: str) -> bool:
        """Load game from named slot."""
        if self._suspended:
            logger.warning("load_game(%r) refused while session is suspended", slot_name)
            return False
        return self.saves.load_game(slot_name)

    def delete_save_slot(self, slot_name: str) -> bool:
        """Delete saved game in named slot."""
        return self.saves.delete_save_slot(slot_name)

    def quicksave(self) -> Any:
        """Quicksave current checkpoint."""
        if self._suspended and not self._suspend_allow_save:
            logger.warning("quicksave() refused while session is suspended")
            return None
        return self.saves.quicksave()

    def quickload(self) -> bool:
        """Quickload from quicksave slot."""
        if self._suspended:
            logger.warning("quickload() refused while session is suspended")
            return False
        return self.saves.quickload()

    @property
    def can_rollback(self) -> bool:
        """True if there is at least one previous checkpoint to restore."""
        return self.saves.can_rollback

    @property
    def can_roll_forward(self) -> bool:
        """True if there is at least one rolled-back checkpoint to redo."""
        return self.saves.can_roll_forward

    def rollback(self) -> bool:
        """Roll back to the previous interactive checkpoint."""
        if self._suspended:
            return False
        return self.saves.rollback()

    def roll_forward(self) -> bool:
        """Roll forward (redo) to the next checkpoint after a rollback."""
        if self._suspended:
            return False
        return self.saves.roll_forward()

    def rollback_to_backlog_index(self, entry_index: int) -> bool:
        """Roll back to the checkpoint corresponding to *entry_index* in the backlog."""
        if self._suspended:
            return False
        return self.saves.rollback_to_backlog_index(entry_index)

    def reload_script(self) -> bool:
        """Hot-reload the screenplay script and clear renderer/wrap caches."""
        if self.script_path is None or not self.script_path.is_file():
            if self.overlay is not None:
                self.overlay.show_toast("Reload unavailable (no script file)", 2.0)
            return False
        try:
            new_graph = to_graph(parse_file(self.script_path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Hot-reload failed for %s: %s", self.script_path, exc)
            if self.overlay is not None:
                self.overlay.show_toast(f"Reload failed: {exc}", 3.0)
            return False

        from eager.core.text import clear_wrap_cache

        clear_wrap_cache()
        for r in (self.renderer, self._last_renderer):
            if r is not None and hasattr(r, "clear_cache"):
                r.clear_cache()

        self.graph = new_graph
        self.vm.graph = new_graph
        register_graph_characters(self.stage_ctrl, new_graph)

        latest = self.checkpoints.get_latest()
        if latest is not None:
            scene_id = latest.story.get("current_scene")
            if scene_id and scene_id in new_graph.nodes:
                node = new_graph.nodes[scene_id]
                story_copy = dict(latest.story)
                # beat_index indexes flattened IR instructions, not AST body
                # items (an @if body item compiles to several instructions).
                max_beat = len(getattr(node, "instructions", ()))
                if int(story_copy.get("beat_index", 0)) > max_beat:
                    story_copy["beat_index"] = max_beat
                cp = Checkpoint(
                    story=story_copy,
                    visual=latest.visual,
                    audio=latest.audio,
                    backlog_len=latest.backlog_len,
                    ui=latest.ui,
                    backlog=latest.backlog,
                    rollback_guard=latest.rollback_guard,
                    roll_forward_index=latest.roll_forward_index,
                    backlog_cursor=latest.backlog_cursor,
                    backlog_edit_depth=latest.backlog_edit_depth,
                )
                self._restore_checkpoint(cp)
            else:
                self.restart_story()

        if self.overlay is not None:
            self.overlay.show_toast("Script & Assets Reloaded", 2.0)
        return True

    def restart_story(self) -> StoryEvent | None:
        """Reset the session to the beginning of the screenplay and advance the initial beat."""
        logger.info("Restarting story session")
        self.vm = StoryVM(
            self.graph,
            rng_seed=self._rng_seed,
            persistent=self.persistent,
            computed_vars=self._computed_vars,
        )
        self.vm.translate_fn = self.translations.translate
        if hasattr(self.stage_ctrl, "clear_stage"):
            self.stage_ctrl.clear_stage()
        if not self._has_director_dialogue:
            self.director.clear_stage()
        self.dialogue.clear_state(clear_backlog=True)
        self.audio.stop_all()

        self.checkpoints.clear()
        self._playtime = 0.0
        self._last_event = None
        self.pacer._last_beat_key = None
        self.pacer._current_beat_previously_seen = False
        self._reset_transient_state(clear_playback=True, mode="game", is_finished=False)

        if self.screens is not None:
            # Restart returns to the game, it does not go "back" to whatever
            # screen preceded the current one: close, don't hide/pop.
            close = getattr(self.screens, "close", None)
            if callable(close):
                close(self)
            else:
                self.screens.hide(self)

        return self.advance()

    def return_to_title(self) -> bool:
        """Halt story execution and return to the main TitleScreen."""
        logger.info("Returning to title screen")
        self._flush_persistent()
        self.audio.stop_all()
        self._reset_transient_state(clear_playback=True, mode="title")
        if self.screens is not None:
            self.screens.hide_all(self)
            return bool(self.screens.show("title", self))
        return False

    def is_current_beat_read(self) -> bool:
        """Return True if the current beat was already seen in a previous playthrough."""
        return self.pacer._current_beat_previously_seen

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
        if self._video_paused_channels:
            for ch in self._video_paused_channels:
                self.audio.resume(ch)
            self._video_paused_channels.clear()

        if safe_dt > 0.0:
            self._playtime += safe_dt
            inst_fps = 1.0 / safe_dt
            self._fps = inst_fps if self._fps <= 0.0 else (self._fps * 0.9 + inst_fps * 0.1)

        if self.compositor is not None:
            self.compositor.step(safe_dt)
        else:
            self.director.step(safe_dt)
        self.pacer.update_timers(safe_dt, self)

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
        if self.pacer.skip_mode:
            status_badge = "SKIP >>"
        elif self.pacer.auto_mode:
            status_badge = "AUTO >"
        elif self.can_roll_forward:
            status_badge = "ROLLBACK"

        debug_lines: list[str] | None = None
        if self.debug_overlay:
            scene_id = self.vm.current_scene_id or "-"
            beat_idx = self.vm.beat_index
            elems = (
                sum(len(layer.elements) for layer in self.compositor.stage.layers.values())
                if self.compositor is not None
                else 0
            )
            tweens = (
                self.compositor.timeline.active_count
                if self.compositor is not None
                else 0
            )
            debug_lines = [
                f"Scene: {scene_id}  Beat: {beat_idx}",
                f"FPS: {self._fps:.1f}  Stage: {elems}  Tweens: {tweens}",
                f"History: {self.checkpoints.depth}  Redo: {self.checkpoints.redo_depth}",
            ]

        transform = getattr(ui_backend, "_current_transform", None)
        bounds = transform.dest_rect if transform is not None else None

        if not self.ui_hidden:
            is_read = self.is_current_beat_read()
            self.overlay.set_viewport(width, height, bounds=bounds)
            timeout_ratio: float | None = None
            choice_prompt = self.dialogue.active_choice_prompt
            text_input = self.dialogue.active_text_input
            if (
                choice_prompt is not None
                and self.pacer._choice_timeout_remaining is not None
                and self.pacer._choice_timeout_total
            ):
                timeout_ratio = max(
                    0.0, self.pacer._choice_timeout_remaining / self.pacer._choice_timeout_total
                )
            self.overlay.draw(
                ui_backend,
                self.dialogue.ui_state,
                choice_prompt,
                is_finished=self.is_finished,
                show_quick_menu=True,
                status_badge=status_badge,
                is_read=is_read,
                choice_timeout_ratio=timeout_ratio,
                text_input_prompt=text_input.prompt if text_input else None,
                text_input_value=self.dialogue.text_input_buffer,
                debug_lines=debug_lines,
                auto_progress=self.pacer.auto_progress(self),
            )

        if include_screens and self.screens.active_screen:
            self.screens.set_viewport(width, height, bounds=bounds)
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

    def handle_input(self, action: InputAction, **payload: Any) -> Any:
        """Process a canonical InputAction routed from a player frontend or test harness."""
        return self.input_router.handle_input(action, **payload)

    def handle_key_press(self, raw_key: str, *, is_shift: bool = False) -> bool:
        """Resolve a raw key string through the session Keymap and handle the action."""
        return self.input_router.handle_key_press(raw_key, is_shift=is_shift)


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


