# Embedding & Runtime

`GameSession` is the frontend-agnostic controller embedders normally drive: it owns the
`StoryVM`, stage, dialogue/backlog state, screens, pacing, checkpoints, and saves. A
windowed player calls it once per frame; a headless host can drive the same loop without
a renderer. The bare `StoryVM` (below) is the lower-level alternative when you need no
stage/UI/pacing at all.

## GameSession: construction and core loop

```python
from eager.session import GameSession

session = GameSession(
    "path/to/project",        # project dir, entry .es file, SceneGraph, or StoryVM
    backend="null",           # "null" (default) or headless=True installs NullRenderer/NullAudioBackend
    asset_dir="path/to/assets",
    save_dir=None,            # default: platform save dir for the slugified title/project name
    rollback_limit=100,       # in-memory checkpoints kept
    saved_rollback_limit=20,  # checkpoints embedded in save files
)
```

`GameSession(path)` loads a sibling `game.toml` automatically (a directory target's, or a single `.es` file's sibling) and honours its `[window]` dimensions, `[scenes]` backgrounds, and `[game].title` save-dir slug; an explicitly passed `config=` overrides the loaded one. Full constructor parameters (`GameSession.__init__`):

| Parameter | Default | Meaning |
|---|---|---|
| `project_or_script` | *(positional, required)* | Project directory, entry `.es` file, `SceneGraph`, or `StoryVM`. |
| `backend` | `"null"` | `"null"` installs `NullRenderer`/`NullAudioBackend`. `"pyglet"` selects Pyglet audio (falling back to Null audio with a warning if it cannot initialise); the renderer is **not** created here — a windowed player owns it and `draw()` adopts the first renderer it is handed. |
| `audio_backend` | `None` | Explicit audio backend instance; `None` derives one from `backend`/`headless` as above. |
| `asset_dir` | `None` | Asset root override; `None` falls back to the conventional `assets/` location. |
| `virtual_width` / `virtual_height` | `1920` / `1080` | Virtual stage size (overridden by `game.toml` `[window]` when left at the default). |
| `rollback_limit` / `saved_rollback_limit` | `100` / `20` | In-memory checkpoints kept / checkpoints embedded in save files. |
| `config` | `None` | Explicit `ProjectConfig`; wins over the auto-loaded sibling `game.toml`. |
| `save_dir` | `None` | Save directory override; `None` derives `$XDG_DATA_HOME/eager/<slug>/` (else `~/.local/share/...`) — see [Conventions](conventions.md#save-paths-and-slots). |
| `stage` / `ui` / `screens` | `None` | Custom `StageDirector` / `UIOverlay` / `ScreenManager` instances; `None` builds the defaults. |
| `headless` | `False` | `True` installs Null renderer/audio regardless of `backend`. |
| `renderer` | `None` | Explicit renderer; `None` + (`headless` or `backend="null"`) installs `NullRenderer`, otherwise adopted on first `draw()`. |
| `rng_seed` | `None` | Optional seed for the VM's `PCG32` generator (`None` seeds from OS entropy); preserved across `restart_story()`. |

`GameSession(..., rng_seed=42)` forwards the seed to its `StoryVM` (including across `restart_story()`); with `rng_seed=None` (the default), it seeds from OS entropy.

Core loop (works headless; a windowed frontend interleaves `handle_key_press`/`handle_input`,
`update(dt)`, and `draw(...)` calls):

```python
while not session.is_finished:
    event = session.advance()          # step to the next interactive event, dispatching hooks/stage/audio
    if session.is_suspended:
        ...                            # host mini-game/screen is running; call session.resume(...) to continue
    elif session.active_choice_prompt is not None:
        session.choose(0)              # index, target id, or option text; disabled options are refused
    elif session.active_text_input is not None:
        session.submit_text_input("Kai")   # or submit_text_input() to use session.text_input_buffer
session.update(dt)                     # animations, typewriter reveal, pacing timers, audio (also tops up playtime/FPS)
session.draw(renderer, width, height)  # stage compositor + UI overlay + active screen, via your backend
```

Semantics worth knowing:

- `advance()` returns the next interactive event (`DialogueEvent`, `ChoicePromptEvent`,
  `TextInputPromptEvent`, `StoryEndEvent`, …). While a choice or text prompt is active it
  returns that same prompt again without stepping the VM, until you call `choose()` /
  `submit_text_input()`. Suspension is the one exception to its return value: when dispatch
  of an event suspends the session (e.g. a hook calls `suspend()`), that `advance()` call
  returns the triggering event once, and subsequent calls return `None` without stepping
  while suspended; `choose()` / `submit_text_input()` likewise return `None` while
  suspended. It also sets `is_finished` / `mode="ended"` at the story end.
- `active_choice_prompt`, `active_text_input`, and `text_input_buffer` are live properties
  of the dialogue state; `backlog` and `ui_state` expose the same state for custom rendering.
- `update(dt)` is a no-op for story progression while a screen is active (it updates the
  screen instead), and pauses animation timers while video plays.
- `draw(...)` skips the dialogue overlay when `ui_hidden` is set, draws SKIP/AUTO/ROLLBACK
  status badges, and draws the active screen on top.

## Headless StoryVM alternative

`StoryVM` executes a `SceneGraph` with no stage, pacing, or saves:

```python
from eager.core.events import EventDispatcher
from eager.vm.runtime import StoryVM

vm = StoryVM(graph, rng_seed=42, persistent=persistent_data)  # graph from eager.script
dispatcher = EventDispatcher()  # EventDispatcher(strict_hooks=True) raises on unhandled hooks instead of warning
event = dispatcher.run_until_pause(vm)  # step + dispatch until a choice prompt, text-input prompt, or story end
vm.choose(0)                            # or vm.choose("target_id") / vm.choose("option text")
event = vm.step()                       # single-step API; step() re-returns a pending prompt
vm.submit_text_input("Kai")
snapshot = vm.save()                    # StorySnapshot: scene, beat, call stack, variables, RNG state
vm.load(snapshot)
```

## Keybindings

`Keymap.DEFAULT_BINDINGS` (`eager.core.events`) maps backend-neutral key names to
`InputAction`s. Defaults:

| Keys | Action | Keys | Action |
| --- | --- | --- | --- |
| Space, Enter, left-click | Advance | F5 / F9 | Quicksave / Quickload |
| PageUp, Backspace, wheel up | Rollback | S | Screenshot |
| PageDown, wheel down | Roll forward | F, F11 | Fullscreen |
| Ctrl (hold) | Skip while held | Shift+R | Reload script |
| Tab | Toggle skip | F3 | Debug overlay |
| A | Toggle auto-forward | Escape, right-click | Game menu / cancel |
| H | Hide UI | V | History (log) |
| Up / Down arrows | Navigate menus/choices | Q | Quit (autosave-on-quit) |
| Left arrow | Rollback (outside menus/screens) | Right arrow | *(no story action outside menus/screens)* |

Customization (keysyms are normalized, e.g. `return`→`enter`, `num_1`→`1`):

```python
from eager.core.events import InputAction, Keymap

session.keymap.bind("n", InputAction.ADVANCE)
session.keymap.unbind("space")
session.keymap = Keymap({"n": InputAction.ADVANCE})  # copies defaults, then applies overrides
```

`InputRouter` (behind `session.handle_input(action, **payload)` and
`session.handle_key_press(raw_key, is_shift=False)`) applies this precedence:

1. **Active screen first** — scroll/rollback keys scroll the screen instead of the story;
   Escape cancels the screen; Quit and Screenshot still work. (Left/Right also navigate
   *inside* an active screen; outside screens Left rolls back and Right does nothing.)
2. **Playing video** — advance/confirm/click/cancel stops a skippable video; other input is swallowed.
3. **Text input** — typed characters/backspace edit the buffer (`max_length` enforced),
   Enter submits; most other input is swallowed except Quit/Game-menu. Typed characters
   arrive via the player's text-event path (pyglet `on_text` → `TEXT_CHAR`), **not** via
   `handle_key_press`: `handle_key_press` only maps named keysyms (Enter submits,
   Backspace deletes, Escape opens the menu) and swallows the rest while a prompt is active.
4. **Mouse wheel** — `dy > 0` rolls back, `dy < 0` rolls forward.
5. **Choice prompt** — Up/Down cycle enabled options, Advance/Confirm picks the selected
   one, keys **1–9** choose directly, a click hit-tests the option.
6. **Advance** — the first press only completes the typewriter reveal. A click while the
   story is finished returns to the title screen; a click while UI is hidden un-hides it.

## Pacing: auto, skip, timeouts, seen beats

`PlaybackPacer` runs inside `update()`:

- **Auto-forward** (`auto_mode`, key A or QuickMenu): waits until the typewriter reveal is
  done and no voice is playing, then advances after
  `preferences.auto_forward_time + min(2.0, len(text) * 0.02)` seconds (base default 3.0s).
- **Skip** (`skip_mode`, Tab to toggle, Ctrl to hold): completes reveals and advances every
  0.03s (max 32 advances per frame). It stops at choice prompts, and stops on the first
  **unseen** beat unless `preferences.skip_unseen` is set.
- **Choice timeouts**: a `ChoicePromptEvent` with `timeout`/`default_index` counts down in
  `update()`; on expiry the default option is auto-selected (or the first enabled one).
- **Seen beats**: each interactive beat is keyed `"<scene>:<beat>"` and recorded in
  `PersistentData["seen_beats"]`. `session.is_current_beat_read()` reports whether the
  showing beat was seen in an earlier playthrough (also shown as the SKIP button being
  highlighted as already-read in the QuickMenu).

## Saves, preferences, autosave

| Call | Effect |
| --- | --- |
| `save_game(slot)` / `load_game(slot)` | Named slot; thumbnail captured on save |
| `quicksave()` / `quickload()` | Rotating quick slots (latest wins on load) |
| `delete_save_slot(slot)` | Removes the slot file and its thumbnail |
| `save_preferences()` / `apply_preferences()` | Persist preferences / push volumes to the mixer |

`GameSession` delegates all of this to `SaveController` (`eager.session.saves`), which
captures/restores checkpoints, manages rollback, and runs after-load hooks; the on-disk
format itself is `SaveManager` in `eager.core.saves`. Facts embedders rely on:

- **Schema versions**: the outer save payload is written at `SaveData.CURRENT_VERSION` **3**,
  while the embedded slot metadata (`SaveMetadata`) is at version **2** — the two version
  numbers are independent. Loading migrates stepwise via `SaveMigrationRegistry` — v1→v2
  normalizes metadata/checkpoint layout (filling `visual`/`audio`/`backlog_len` defaults),
  v2→v3 adds story-schema defaults and `history`. Future versions are rejected.
- **Atomic writes / corruption**: JSON is written to a temp file in the same directory,
  fsynced, and replaced atomically (`eager.core.storage.atomic_write_json`). Unreadable
  or invalid slot files are copied to `<slot file>.corrupt.bak` and load as "no save".
- **Preferences** (`preferences.json`): `text_speed` (50.0), `auto_forward_time` (3.0),
  `master/music/sfx/voice/ambient_volume` (1.0/0.8/1.0/1.0/0.8), `skip_unseen` (False),
  `autosave_enabled` (True), `fullscreen` (False), `locale` (`"en"`), `font_scale` (1.0),
  `high_contrast` (False). Missing/invalid fields fall back to defaults on load.
- **Autosave**: a rotating `auto` slot is written when a new scene is entered and at the
  story end (unless skipping), and on quit via `request_quit()` when
  `autosave_enabled` and the story has started — including a bounded slice of rollback
  history (`saved_rollback_limit`).

Every named/quicksaved slot also embeds that bounded history, so loading a save restores
rollback history (up to the in-memory limit) instead of starting with an empty stack.

## Rollback, backlog, and checkpoints

- Each interactive beat captures a `Checkpoint` (`story`, `visual`, `audio`, `ui`,
  `backlog_len`, plus rollback-guard/choice metadata) and pushes it to `CheckpointHistory`.
  Story and UI/choice state are restored **together** on rollback/roll-forward/load.
- `rollback()` / `roll_forward()` step through the in-memory history (bounded by
  `rollback_limit`); `can_rollback` / `can_roll_forward` report availability. A checkpoint
  carrying a `block` rollback guard stops rollback; a `fix` guard locks the restored choice
  prompt to the originally chosen option (only that choice, or roll-forward, is accepted).
- `rollback_to_backlog_index(i)` rolls back to the checkpoint whose backlog length matches
  backlog entry `i` (the History screen's click behavior) when no `block` guard intervenes.
- The `Backlog` behind the History screen keeps a cursor/edit stack so rollback restores a
  slice of the visible backlog without discarding redo entries.
- **`PersistentData` is never rolled back.** Unlocks, seen beats, achievements, and any
  `persistent.*` script variables live in `persistent.json` and survive rollback, loads,
  and restarts of the story (`restart_story()`).

## Persistent data, unlocks, and localization

`PersistentData` is a dict-like store persisted atomically to `persistent.json`; script
code reads/writes it as `persistent.<name>`. `UnlockRegistry` (`session.unlocks`) wraps it
for gallery/progress state: `unlock_cg/track/scene/achievement`, `unlocked_cgs/tracks/scenes`,
`achievements`, and `is_cg_unlocked` / `is_track_unlocked` / `is_scene_unlocked` /
`has_achievement`. Script hooks drive it:

```text
~ unlock cg <id>        (~ unlock track|scene|achievement <id> also works)
~ achievement <id>
```

Entering a (non-anonymous) scene also unlocks that scene automatically. The Extras screen
lists exactly these registries; note `session.replay_scene(scene_id)` itself does not check
`is_scene_unlocked` — gating is the caller's job (the Extras screen only lists unlocked scenes).

Localization: `session.set_locale(code)` persists `preferences.locale` and swaps the active
table; `session.available_locales()` lists codes. The locales directory is discovered next
to the assets/script (`<locales>/` beside the asset dir or script). Each locale is a flat
JSON file `<locales>/<code>.json` mapping **source text → translation**:

```json
{ "Good morning.": "おはようございます。" }
```

The VM translates by source text (`translate_fn`, applied via `_interpolate` to dialogue,
narration, **append (`-`) and fresh-box (`/`) text, speaker names, choice text, `@input`
prompts/defaults, and hook strings** before `[variable]` interpolation), falling back to the
source string when a key is missing; `"en"` is always available. Missing/invalid locale files
load as an empty table. Discovery: when `asset_dir` is given, locales are looked up **only**
relative to it (sibling `locales/` of the asset dir, else `<asset_dir>/locales/`) — the
script directory is not consulted in that branch; with no `asset_dir`, `<script_dir>/locales/`
is used.

## Screens and player-facing UI

Built-in screens (title, game menu, save/load, preferences, history, extras, confirm) are
registered by default; embedders may register additional `Screen` subclasses on
`session.screens`. Two ways to leave a screen matter to embedders: `screens.hide(session)`
goes **back** (pops to the previously shown screen), while `screens.close(session)` is
**terminal** (exits the active screen, clears the back-stack, returns to the game surface).
History rollback-to-entry and Game Menu → Resume use `close()`; the Confirm modal's Confirm
button uses `hide()`/back so an underlying Save/Load screen stays open after confirming.
Player-facing behavior:

- **Title** (Escape does not dismiss it): Start Game (restarts if a story already ran),
  Load Game, Preferences, Extras, Quit (confirmed).
- **Game menu** (Escape/right-click; if no `game_menu` screen is registered the fallback is
  the **save** screen): Resume, Save, Load, History, Preferences, Main Menu (confirmed —
  unsaved progress is lost), Quit (confirmed). The QuickMenu has **no** menu action — it
  cannot open the game menu.
- **Save/Load**: Slots (6 per page, 5 pages), Quick, and Auto tabs; each occupied slot shows
  scene name, timestamp, dialogue snippet, and playtime. A thumbnail is shown **only when**
  slot metadata exists and its thumbnail PNG is actually on disk. Overwriting an **occupied**
  slot asks for confirmation (saving to an empty slot does not); deleting (delete-mode
  toggle switches slot clicks to deletion) asks for confirmation, unless no `confirm` screen
  is registered, in which case the deletion proceeds directly.
- **Preferences**: sliders for all volumes, text speed (20–200 cps or Instant), and
  auto-forward time (1–10s); toggles for fullscreen, skip-unseen, autosave, and a language
  cycler over `available_locales()`. Changes apply/save immediately (and again on exit).
- **History**: the dialogue backlog, scrolled to the bottom on open. A `[>]` button (shown
  only on entries that have voice) replays a line's voice (`session.play_voice`); activating
  an entry rolls back to that point in the backlog and closes the screen **only if** the
  rollback succeeds (e.g. no `block` rollback guard intervenes) — a refused rollback leaves
  History open.
- **Extras**: tabs for CG Gallery (click to preview full-size), Music Room (click to play a
  track looping on the music channel; Stop Music button), Scene Replay (jump to an unlocked
  scene), and Achievements — all listing only `UnlockRegistry` entries, paged 12 per page
  (the Achievements pager controls appear once there are more than 12).
- **Confirm modal**: message plus Confirm/Cancel, used behind quit, return-to-title, and
  save overwrite/delete.
- **QuickMenu** (bottom toolbar, also in the dialogue overlay): Log, Skip, Auto, Save, Load,
  Q.Save, Q.Load, Prefs, Menu (opens Game Menu). It **hides while choices are
  showing** (and when the story has ended or no dialogue text is present).
- **TTS / self-voicing**: `session.set_tts_callback(fn)` registers a callback invoked with
  spoken dialogue and choice summaries as `advance()` emits them.
- **Debug overlay**: **F3** toggles an HUD showing scene/beat, FPS, stage element and tween
  counts, and checkpoint history/redo depth. **S** saves a timestamped screenshot PNG to
  `<save_dir>/screenshots/`; **F** or **F11** toggles fullscreen.

## Deterministic RNG

`StoryVM(graph, rng_seed=...)` and `GameSession(project_or_script, rng_seed=...)` seed a PCG32 generator (used by the `random()`/`chance()`
script helpers). Its `[state, inc]` pair is stored in every snapshot/checkpoint
(`rng_state`), so rollback, roll-forward, and save/load restore the exact upcoming random
sequence. With `rng_seed=None` (the default), it is seeded from OS entropy — pass an explicit
`rng_seed` for deterministic runs (also reused on `GameSession.restart_story()`).

## Customization hooks for embedders

These are the Python escape hatches for behavior that cannot be expressed in `.es` /
`game.toml` (mirrors the wiring in `examples/after_the_bell/run_demo.py`):

```python
state = {"club_points": 120}

# Read-only computed variables, readable from expressions and [interpolation];
# unbind_computed(name) removes one. restart_story() rebinds them.
session.bind_computed("club_points", lambda: state["club_points"])

# Custom script hooks (~ roll_check dc=12 ...). Without parse_args the handler gets the
# raw argument string; with parse_args=True it gets HookArgs. A return value is written
# to the script's `into=<var>` target (or result_var=...), including `persistent.<var>`.
session.register_hook("roll_check", lambda args: args.get_int("dc", 10) <= 10, parse_args=True)

def _launch_arcade(_args):
    state["club_points"] -= 20
    session.suspend("arcade")              # this advance() returns the triggering event once; later calls return None without stepping
    session.screens.show("arcade", session)

session.register_hook("arcade_challenge", _launch_arcade, parse_args=True)

# Inside a custom screen's update(dt, session): finish the mini-game, then
# session.resume(result="plushie")  # with an `into=<var>` hook, writes that var, then advances
```

- `register_after_load(hook)` runs a session-level callback after a slot is successfully
  restored (called as `hook()`, `hook(session)`, or `hook(session, metadata)` depending on
  its arity). Separately, `SaveManager`-level after-load hooks run right after schema
  migration during load and may replace the loaded `SaveData`.
- `suspend(reason)` / `resume(result=..., advance=True)` cooperate with the main loop:
  while suspended, `advance()` returns `None` without stepping (the event whose dispatch
  triggered the suspension is returned first), skip/auto are cleared, and a headless host
  must drive the suspending screen itself (e.g. `session.screens.update(dt, session)`)
  until it calls `resume(...)`. If the suspending hook declared an `into`/`result_var`
  target, `resume(result=value)` writes that value to it before advancing.
- **While suspended, save/load/choose/rollback are refused by default** (`session.can_save`
  is `False`): `save_game`/`quicksave` return `None`, `load_game`/`quickload` return `False`,
  and `choose`/`rollback`/`roll_forward`/`rollback_to_backlog_index`/`replay_scene` are no-ops.
  Embedders that manage their own re-entry state via `SaveManager.register_after_load(...)`
  may pass `suspend(reason, allow_save=True)` so `session.can_save` stays `True` and
  `save_game`/`quicksave` remain permitted during suspension.
- `set_window_hooks(on_quit=..., on_fullscreen=...)` must be called by a windowed host for
  Quit to actually close the window: `request_quit()` autosaves and flushes persistent data,
  but if no `on_quit` callback is registered it simply returns `False` and nothing closes.
  `PygletPlayer` wires this for you; a custom embedder loop must do it itself.
- `replay_scene(scene_id)` validates the id **before** clearing any state: an unknown id
  raises `StoryRuntimeError` with the live story/stage/dialogue preserved.
- `reload_script()` (Shift+R) clamps the restored `beat_index` to `len(node.instructions)`
  (the flattened IR), so editing a line inside an `@if` block does not corrupt the position.
