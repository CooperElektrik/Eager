# Staging, Visuals & Audio Hooks

Lines starting with `~` send staging, visual effect, and audio commands to the presentation layer (`StageDirector`).

---

## Backgrounds & Scenes

```es
~ bg classroom_day with crossfade duration=1.0
~ bg_clear
~ scene classroom_day with fade duration=0.5
~ scene_bg classroom classroom_day
```

| Hook | Purpose |
|------|---------|
| `~ bg <asset_id> [with <transition>] [duration=<sec>]` | Set the active background. `transition=` is accepted as an alternative to `with`. Default transition is `cut`; `duration=` defaults to `0.5` for non-`cut` transitions and `0.0` for `cut`. |
| `~ bg_clear [with <transition>] [duration=<sec>]` | Clear the current background, with the same `transition=`/default rules as `~ bg`. |
| `~ scene <asset_id> [with <transition>] [duration=<sec>]` | Clear all characters from the stage, then set the background (same arguments as `~ bg`). |
| `~ scene_bg <scene_id> <asset> [with <transition>] [duration=<sec>]` | Register a background to apply automatically when `<scene_id>` is entered. Defaults to `crossfade` over `0.5` seconds. |

---

## Characters

```es
~ show hoshiko smile at center with fade duration=0.6
~ move hoshiko to center_left duration=0.5
~ expr hoshiko surprised
~ hide hoshiko with fade duration=0.4
```

| Hook | Purpose |
|------|---------|
| `~ show <id> [<expression>] [at <pos>] [with <trans>] [duration=<sec>]` | Display a character sprite. Expression may instead be `expression=<expr>` or `emotion=<expr>`. Position may be `at <pos>`, `pos=<pos>`, or `position=<pos>` (falling back to the character's default position, then `center`). Transition may be `with <trans>` or `transition=<trans>`; default `fade`, `duration=` default `0.3`. |
| `~ expr <id> <expression>` | Change a visible character's expression. |
| `~ move <id> [to] <pos> [duration=<sec>] [easing=<func>]` | Animate movement to a position (see Positions below). Target may be given with `to`, `at`, a second positional, `pos=`, or `position=`. `duration=` defaults to `0.5`; `easing=` defaults to `ease_in_out_quad`, and an unknown easing name falls back to that default. |
| `~ hide <id> [with <trans>] [duration=<sec>]` | Remove a character. `transition=` is accepted as an alternative to `with`; defaults to `fade` over `0.3` seconds. |

Additional `~ show` keyword arguments:

| Kwarg | Default | Effect |
|-------|---------|--------|
| `z=` | `0` | Layering order within the character layer. |
| `flip_h=` / `flip_v=` | `false` | Mirror the sprite horizontally / vertically. |
| `scale=` | `1.0` | Uniform scale; overridden per-axis by `scale_x=` / `scale_y=` when given. |
| `rotation=` | `0.0` | Rotation in degrees. |
| `tint=` | white (`#ffffff`) | Tint color, e.g. `tint=#ffcccc`. |

While a character is speaking, other visible characters are dimmed automatically; dimming is restored on narration and scene exit (the host can configure or disable this).

### Positions

Position names resolve in the virtual stage coordinate space:

| Group | Names |
|-------|-------|
| Ground row (`left` at 25% width, stepping to `right` at 75%) | `left`, `center_left`, `center`, `center_right`, `right`, `far_left`, `far_right` |
| Offstage | `offscreen_left`, `offscreen_right`, `offscreen_top`, `offscreen_bottom` |
| Edges | `top_left`, `top_center`, `top_right`, `middle_left`, `middle_center`, `middle_right`, `bottom_left`, `bottom_center`, `bottom_right` |
| Custom / literal | Extra names can be registered by host code (`LayoutResolver.register_position`); a literal `"x,y"` coordinate pair (e.g. `"960,800"`) is also accepted |

An unrecognized position name falls back to `center`.

### Easings

`easing=<name>` (`~ move`, `~ camera`) accepts these 22 names from `eager.core.layout` (`EASING_MAP`): `linear` plus the 21 `ease_*` functions `ease_in_quad`, `ease_out_quad`, `ease_in_out_quad`, `ease_in_cubic`, `ease_out_cubic`, `ease_in_out_cubic`, `ease_in_quart`, `ease_out_quart`, `ease_in_out_quart`, `ease_in_sine`, `ease_out_sine`, `ease_in_out_sine`, `ease_in_expo`, `ease_out_expo`, `ease_in_out_expo`, `ease_in_back`, `ease_out_back`, `ease_in_out_back`, `ease_in_bounce`, `ease_out_bounce`, `ease_in_out_bounce`. Names are normalised (lowercased, `-` → `_`); `None` means `linear`. Unknown names raise `ValueError` in `get_easing` — but the two call sites differ: `~ move` catches that and **falls back** to `ease_in_out_quad`, while `~ camera` does not catch it, so a bad `~camera easing=` propagates as an error. Spell camera easings carefully.

### Anchors (`~ image`)

The `anchor=` kwarg on `~ image` takes an `Anchor` value (`eager.core.types`): `top_left`, `top_center`, `top_right`, `center_left`, `center`, `center_right`, `bottom_left`, `bottom_center`, `bottom_right`, plus the aliases `top` (= `top_center`), `bottom` (= `bottom_center`), `left` (= `center_left`), `right` (= `center_right`), and `middle` (= `center`). Unlike transitions and positions, an unknown anchor **raises** `ValueError`.

### Transitions

Where a hook accepts `with <transition>` (or `transition=`), these values are valid:

| Transition | Effect |
|------------|--------|
| `cut` | Instant change, no animation. |
| `fade` | Opacity fade. |
| `crossfade` | Opacity blend (see note below). |
| `dissolve` | Opacity blend (see note below). |
| `slide_left` / `slide_right` / `slide_up` / `slide_down` | Move in from / out along the named direction. |
| `wipe_left` / `wipe_right` | Reveal by expanding the incoming element (backgrounds). |
| `iris` | Reveal by expanding from the center (backgrounds). |

Semantics differ by target. For backgrounds, `fade`, `crossfade`, and `dissolve` all collapse to an opacity tween on the incoming background, while `wipe_*` and `iris` scale-reveal it. For characters, only the `slide_*` transitions add a position offset; `fade`, `crossfade`, `dissolve`, `wipe_left`, `wipe_right`, and `iris` all behave as a plain opacity fade on `~ show` (on `~ hide`, only `slide_left`/`slide_right` also shift the sprite).

---

## Screen Effects & Overlays

```es
~ fade_in duration=0.8
~ fade_out duration=0.8
~ flash color=#ffffff duration=0.2
~ shake intensity=2.0 duration=0.4
~ image sunset_overlay cg_sunset at center
~ hide_image sunset_overlay
~ camera x=100 y=40 zoom=1.2 duration=0.8
~ camera reset duration=0.5
```

| Hook | Purpose |
|------|---------|
| `~ fade_in [duration=<sec>] [color=#hex]` | Fade the stage in from a color. Defaults: `duration=1.0`, black. |
| `~ fade_out [duration=<sec>] [color=#hex]` | Fade the stage out to a color. Defaults: `duration=1.0`, black. |
| `~ flash [duration=<sec>] [color=#hex]` | Brief full-screen flash. Defaults: `duration=0.15`, white. |
| `~ shake [intensity=<float>] [duration=<sec>]` | Shake the stage. Defaults: `intensity=1.0`, `duration=0.3`. |
| `~ camera [x=<px>] [y=<px>] [zoom=<float>] [duration=<sec>] [easing=<func>]` | Move/zoom the camera; omitted `x=`/`y=`/`zoom=` values are left unchanged. Defaults: `duration=0.5`, `easing=ease_in_out_quad`. |
| `~ camera reset [duration=<sec>] [easing=<func>]` | Return the camera to its origin at zoom `1.0`. `reset` is the only special positional word for `~ camera`. |

### Overlay images

`~ image` takes **two** positionals — an element id and an asset id:

```es
~ image sunset_overlay cg_sunset at center layer=foreground z=50 opacity=0.8 tint=#ffffff duration=0.5
~ hide_image sunset_overlay layer=foreground duration=0.3
~ hide_element foreground sunset_overlay
~ hide_element sunset_overlay layer=foreground
```

| Hook | Key arguments |
|------|---------------|
| `~ image <elem_id> <asset_id> [at <pos>]` | `layer=` (default `foreground`), `pos=` (alternative to `at`, default `center`), `anchor=` (default `center`), `opacity=` (default `1.0`), `z=` (default `50`), `tint=` (default white), `duration=` (default `0.0`) |
| `~ hide_image <elem_id>` | `layer=` (default `foreground`), `duration=` (default `0.0`) |
| `~ hide_element [<layer>] <elem_id>` | Two positionals mean `<layer> <elem_id>`; with one positional, `layer=` selects the layer (default `foreground`). `duration=` defaults to `0.0`. |

---

## Audio

```es
~ play_music theme fade=1.0 volume=0.8 loop=true
~ play theme
~ play track=theme channel=music
~ crossfade_bgm night_theme duration=2.0
~ pause_bgm
~ volume_master 0.8
```

Channels are `music`, `sound`, `voice`, and `ambient`, with `bgm` as an alias for `music` and `sfx` as an alias for `sound`.

| Hook | Purpose |
|------|---------|
| `~ play [<channel>] <track>` | Forms: `<channel> <track>`; a single `<track>` (channel defaults to `music`); or `track=<track>` with optional `channel=<channel>`. |
| `~ play_<channel> <track>` | Play on one channel directly. Suffixes: `_bgm`, `_music`, `_sfx`, `_sound`, `_voice`, `_ambient`. |
| `~ crossfade_bgm <track>` | Crossfade the music channel to a new track. `duration=` defaults to `1.0`; `loop=` defaults to `true`; `volume=`, `loop_start=`, `loop_end=` optional. |
| `~ pause [channel]` / `~ resume [channel]` | Pause/resume one channel, or all channels when no channel is given. `channel=<channel>` is also accepted. Shorthands: `~ pause_bgm`, `~ resume_sound`, etc. (all suffixes above). |
| `~ stop [channel] [fade=<sec>]` | Stop one channel, or all channels when no channel is given. `fade_out=` is accepted as an alias for `fade=`. Shorthand: `~ stop_<channel> [fade=<sec>]`. |
| `~ volume <channel> <level>` | Set a channel (or `master`) volume. Also accepted: `<level>` with `channel=<channel>`, or `channel=<channel> volume=<level>`; with no channel given, volume targets `master`. Shorthand: `~ volume_<channel> <level>`. |
| `~ volume_master <level>` | Set the master volume directly. |

Shared `~ play`/`~ play_<channel>` keywords: `fade=`/`fade_in=` (fade-in seconds, `fade=` takes precedence), `volume=`, `loop=`, `loop_start=`, `loop_end=`.

Audio defaults worth knowing:

- **Loop defaults are channel-dependent.** With no `loop=` given, `music` and `ambient` loop by default; `sound` and `voice` do not (`~ crossfade_bgm` always defaults `loop=true`).
- **Volumes are clamped to `0..1`** everywhere (per-play `volume=`, `~ volume`, `~ volume_master`, preferences) — out-of-range values are clamped, not rejected.
- **Skip suppression:** while skip is active, `sound`/`voice` plays via `~ play`/`~ play_<channel>` and dialogue voice are suppressed (music/ambient still play).

---

## Video, Unlocks & Input

| Hook | Purpose |
|------|---------|
| `~ video <asset_id> [skippable=<bool>]` | Play a cutscene video through the host's video handler. `skippable=` defaults to `true`. |
| `~ unlock <kind> <id>` | Unlock progression content. Kinds: `cg`, `track`, `scene`, `achievement` (`music`/`bgm` are also accepted as aliases for `track`). |
| `~ achievement <id>` | Shorthand for unlocking an achievement. |
| `~ input <var_name> [<prompt>]` | Prompt the user for text input into `<var_name>`, with an optional prompt string. Wired in the VM: `~ input` is intercepted before dispatch and returns the same `TextInputPromptEvent` as `@input` (pending-prompt machinery, sanitisation on submit, headless handling) — there is intentionally no stage handler for it, since a stage handler cannot pause VM execution. Supports `default=`/`max_length=` kwargs like `@input`. |

---

## Asset Directory Layout

By default, Eager looks for an `assets/` folder next to your script (or project root), or you can pass `--asset-dir <path>`:

```text
assets/
├── bg/            # Background images (e.g. classroom_day.png)
├── characters/    # Character folders or sprites (e.g. hoshiko/smile.png)
├── images/        # Overlay images shown with ~ image
├── audio/         # Music, sound effects, ambient, and voice files
└── video/         # Cutscene videos shown with ~ video
```

These folder names are conventional prefixes: the resolver also tries the asset root and sibling prefixes (for example `backgrounds/` for backgrounds, `images/` for overlay images, and `videos/`/`movies/` for video).

Validate that every asset referenced in your script exists on disk:

```bash
uv run eager check my_story --assets
```

At runtime the stage predicts assets from upcoming beats and recent history and pre-warms them where the host provides a preloader, reducing first-display hitches.
