"""Command-line interface for the Eager runtime."""

from __future__ import annotations

import argparse
import inspect
import logging
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import eager.script
from eager.core.hooks import BUILTIN_HOOK_NAMES
from eager.script.assets import check_assets
from eager.script.ast import ProjectConfig, resolve_project_entry
from eager.script.graph import to_graph
from eager.script.includes import discover_includes, parse_file
from eager.script.validator import validate
from eager.vm.runtime import StoryRuntimeError, StoryVM

logger = logging.getLogger(__name__)
__all__ = ["build_parser", "main", "run_test_run"]


def _resolve_target(
    raw_target: str | Path, asset_dir: str | Path | None = None
) -> tuple[Path, ProjectConfig, str | None]:
    target = Path(raw_target)
    if not target.exists():
        raise FileNotFoundError(f"Path '{target}' not found.")
    script_path, cfg = resolve_project_entry(target)
    if asset_dir is not None:
        return script_path, cfg, str(asset_dir)
    cand = script_path.resolve().parent / "assets"
    return script_path, cfg, str(cand) if cand.is_dir() else None


def _create_audio_backend(backend: str, *, no_audio: bool = False) -> Any:
    from eager.core.audio import NullAudioBackend

    if no_audio or backend != "pyglet":
        return NullAudioBackend()
    try:
        from eager.backends.audio.pyglet import PygletAudioBackend

        return PygletAudioBackend()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to initialize PygletAudioBackend, falling back to NullAudioBackend: %s", exc
        )
        return NullAudioBackend()


_PYGLET_REQUIRED_HINT = 'Pyglet is required for the graphical player: pip install "eager[gui]"'


def _script_mtimes(paths: Sequence[Path]) -> dict[Path, float | None]:
    mtimes: dict[Path, float | None] = {}
    for path in paths:
        try:
            mtimes[path] = path.stat().st_mtime
        except OSError:
            mtimes[path] = None
    return mtimes


def _poll_script_watch(paths: Sequence[Path], mtimes: dict[Path, float | None]) -> bool:
    """Return True (and refresh *mtimes*) if any watched file changed on disk."""
    changed = False
    for path in paths:
        try:
            mtime: float | None = path.stat().st_mtime
        except OSError:
            mtime = None
        if mtime != mtimes.get(path):
            changed = True
            mtimes[path] = mtime
    return changed


def _collect_watch_paths(script_path: Path) -> list[Path]:
    """Collect the entry script, transitive @included scripts, and sibling game.toml."""
    paths = discover_includes(script_path, missing_ok=True)
    if not paths:
        paths = [script_path]
    cfg_path = script_path.resolve().parent / "game.toml"
    if cfg_path.is_file() and cfg_path not in paths:
        paths.append(cfg_path)
    return paths


def _supports_watch_paths(player_cls: Any) -> bool:
    try:
        params = inspect.signature(player_cls).parameters
    except (TypeError, ValueError):
        return False
    if "watch_paths" in params:
        return True
    return any(param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values())


def _run_null_session(
    session: Any,
    *,
    max_steps: int,
    choice: int,
    watch_paths: Sequence[Path] = (),
) -> int:
    from eager.backends.renderers.null import NullRenderer

    renderer = NullRenderer()
    watch_mtimes = _script_mtimes(watch_paths) if watch_paths else {}
    steps = 0
    while not session.is_finished and steps < max_steps:
        if watch_paths and _poll_script_watch(watch_paths, watch_mtimes):
            session.reload_script()
        if session.active_choice_prompt is not None:
            enabled = [o.index for o in session.active_choice_prompt.options if o.enabled]
            session.choose(choice if choice in enabled else (enabled[0] if enabled else 0))
        elif session.active_text_input is not None:
            # @input: submit the prompt's default/empty value instead of
            # spinning on advance(), which re-returns the pending prompt.
            session.submit_text_input("")
        else:
            session.advance()
        session.update(1.0 / 60.0)
        session.draw(renderer, session.virtual_width, session.virtual_height)
        steps += 1
    print(f"Headless run completed: {steps} steps, ended={session.is_finished}.")
    return 0 if session.is_finished else 1


def _launch_pyglet_player(
    session: Any,
    cfg: ProjectConfig,
    asset_dir: str | None,
    args: argparse.Namespace,
    *,
    watch_paths: Sequence[Path] = (),
) -> int:
    from eager.core.types import ScaleMode

    try:
        from eager.ui.pyglet_player import PygletPlayer
    except ImportError:
        sys.stderr.write(f"Error: {_PYGLET_REQUIRED_HINT}\n")
        return 1
    raw_mode = getattr(args, "scale_mode", None) or cfg.scale_mode
    scale_mode = ScaleMode.CROP if raw_mode == "cover" else ScaleMode(raw_mode)
    player_kwargs: dict[str, Any] = {
        "session": session,
        "width": session.virtual_width or 1280,
        "height": session.virtual_height or 720,
        "title": cfg.title or "Eager Visual Novel",
        "asset_dir": asset_dir,
        "scale_mode": scale_mode,
        "uncapped": getattr(args, "uncapped", False),
    }
    if watch_paths:
        if _supports_watch_paths(PygletPlayer):
            player_kwargs["watch_paths"] = [str(path) for path in watch_paths]
        else:
            sys.stderr.write(
                "Warning: --watch needs PygletPlayer watch_paths support; "
                "continuing without hot-reload.\n"
            )
    PygletPlayer(**player_kwargs).run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the unified CLI argument parser."""
    from eager import __version__

    parser = argparse.ArgumentParser(prog="eager", description="Eager Visual Novel Engine CLI")
    parser.add_argument("--version", action="version", version=f"eager {__version__}")
    parser.add_argument(
        "--log-level",
        default="WARNING",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Logging verbosity",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="command", required=True)
    specs: list[tuple[str, str, Any, list[tuple[tuple[str, ...], dict[str, Any]]]]] = [
        (
            "run",
            "Run an Eager visual novel (.es script or project directory).",
            _cmd_run,
            [
                (
                    ("target",),
                    {"nargs": "?", "default": ".", "help": "Path to .es file or project dir"},
                ),
                (("--backend",), {"choices": ("pyglet", "null"), "default": "pyglet"}),
                (("--asset-dir",), {"help": "Asset directory path"}),
                (("--no-audio",), {"action": "store_true"}),
                (
                    ("--scale-mode",),
                    {
                        "choices": (
                            "letterbox",
                            "stretch",
                            "crop",
                            "fit_width",
                            "fit_height",
                            "cover",
                        )
                    },
                ),
                (("--skip-title",), {"action": "store_true"}),
                (("--uncapped",), {"action": "store_true"}),
                (("--max-steps",), {"type": int, "default": 2000}),
                (("--choice",), {"type": int, "default": 0}),
                (("--locale",), {"help": "Locale code to activate (e.g. en, ja)"}),
            ],
        ),
        (
            "play",
            "Play an Eager visual novel (.es script or project dir), optionally warping to a scene.",
            _cmd_play,
            [
                (
                    ("target",),
                    {"nargs": "?", "default": ".", "help": "Path to .es file or project dir"},
                ),
                (("--backend",), {"choices": ("pyglet", "null"), "default": "pyglet"}),
                (
                    ("--warp",),
                    {"metavar": "SCENE_ID", "help": "Jump directly to SCENE_ID after loading"},
                ),
                (
                    ("--watch",),
                    {
                        "action": "store_true",
                        "help": "Hot-reload the script when it changes on disk",
                    },
                ),
                (("--asset-dir",), {"help": "Asset directory path"}),
                (("--no-audio",), {"action": "store_true"}),
                (
                    ("--scale-mode",),
                    {
                        "choices": (
                            "letterbox",
                            "stretch",
                            "crop",
                            "fit_width",
                            "fit_height",
                            "cover",
                        )
                    },
                ),
                (("--skip-title",), {"action": "store_true"}),
                (("--uncapped",), {"action": "store_true"}),
                (("--max-steps",), {"type": int, "default": 2000}),
                (("--choice",), {"type": int, "default": 0}),
                (("--locale",), {"help": "Locale code to activate (e.g. en, ja)"}),
            ],
        ),
        (
            "check",
            "Validate screenplay syntax, reachability, and assets.",
            _cmd_check,
            [
                (("script",), {"help": "Path to .es file or project dir"}),
                (("--assets",), {"action": "store_true"}),
                (("--asset-dir",), {}),
                (("--strict-hooks",), {"action": "store_true"}),
            ],
        ),
        (
            "test-run",
            "Simulate a headless playthrough of the screenplay.",
            run_test_run,
            [
                (("script",), {"help": "Path to .es file or project dir"}),
                (("--max-steps",), {"type": int, "default": 5000}),
                (("--max-paths",), {"type": int, "default": 1000}),
                (("--all-paths",), {"action": "store_true"}),
            ],
        ),
        (
            "new",
            "Create a new Eager visual novel project.",
            _cmd_new,
            [(("name",), {"help": "Project directory name"})],
        ),
        (
            "i18n",
            "Extract and validate flat JSON localization tables.",
            _cmd_i18n,
            [
                (("action",), {"choices": ("extract", "check"), "help": "i18n action"}),
                (("script",), {"help": "Path to .es file or project dir"}),
                (("--output", "-o"), {"help": "Output JSON path for extract"}),
                (("--locales-dir",), {"help": "Locales directory for check"}),
                (("--strict",), {"action": "store_true", "help": "Exit 1 on missing keys"}),
            ],
        ),
        (
            "doctor",
            "Inspect Python, Eager, GUI, and LSP environment health.",
            _cmd_doctor,
            [],
        ),
        (
            "export",
            "Run standalone bundler (forwards arguments to packaging/build_export.py).",
            _cmd_export,
            [(("export_args",), {"nargs": argparse.REMAINDER, "help": "Arguments for build_export.py"})],
        ),
    ]
    for name, help_txt, func, args_spec in specs:
        p = sub.add_parser(name, help=help_txt)
        for flags, kw in args_spec:
            p.add_argument(*flags, **kw)
        p.set_defaults(func=func)
    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    from eager.session import GameSession

    try:
        script_path, cfg, asset_dir = _resolve_target(args.target, getattr(args, "asset_dir", None))
    except FileNotFoundError as err:
        sys.stderr.write(f"Error: {err}\n")
        return 1
    session = GameSession(
        str(script_path),
        backend=args.backend,
        audio_backend=_create_audio_backend(
            args.backend, no_audio=getattr(args, "no_audio", False)
        ),
        asset_dir=asset_dir,
        config=cfg,
    )
    if getattr(args, "locale", None):
        session.set_locale(args.locale)
    if args.backend == "null":
        return _run_null_session(session, max_steps=args.max_steps, choice=args.choice)
    if not getattr(args, "skip_title", False):
        session.screens.show("title", session)
        session.mode = "title"
    return _launch_pyglet_player(session, cfg, asset_dir, args)


def _cmd_play(args: argparse.Namespace) -> int:
    from eager.session import GameSession

    try:
        script_path, cfg, asset_dir = _resolve_target(args.target, getattr(args, "asset_dir", None))
    except FileNotFoundError as err:
        sys.stderr.write(f"Error: {err}\n")
        return 1
    session = GameSession(
        str(script_path),
        backend=args.backend,
        audio_backend=_create_audio_backend(
            args.backend, no_audio=getattr(args, "no_audio", False)
        ),
        asset_dir=asset_dir,
        config=cfg,
    )
    if getattr(args, "locale", None):
        session.set_locale(args.locale)
    warp = getattr(args, "warp", None)
    if warp:
        try:
            # advance=False: replay_scene's own advance() would consume the
            # warped scene's first beat before the player/null loop draws it.
            # The loop's first advance()/player init advance() lands on it.
            session.replay_scene(warp, advance=False)
        except StoryRuntimeError as err:
            sys.stderr.write(f"Error: {err}\n")
            return 1
    watch_paths: list[Path] = _collect_watch_paths(script_path) if getattr(args, "watch", False) else []
    if args.backend == "null":
        return _run_null_session(
            session,
            max_steps=getattr(args, "max_steps", 2000),
            choice=getattr(args, "choice", 0),
            watch_paths=watch_paths,
        )
    # Warping lands directly in a scene, so the title screen must not
    # intercept it (mirrors --skip-title handling in _cmd_run).
    if not warp and not getattr(args, "skip_title", False):
        session.screens.show("title", session)
        session.mode = "title"
    return _launch_pyglet_player(session, cfg, asset_dir, args, watch_paths=watch_paths)


def _cmd_check(args: argparse.Namespace) -> int:
    try:
        script_path, cfg, asset_dir = _resolve_target(args.script, getattr(args, "asset_dir", None))
        items = parse_file(script_path)
        graph = to_graph(items)
    except (
        eager.script.EagerScriptError,
        FileNotFoundError,
        OSError,
        ValueError,
        TypeError,
    ) as err:
        sys.stderr.write(f"Check failed: {err}\n")
        return 1
    known = set(BUILTIN_HOOK_NAMES) | set(cfg.custom_hooks)
    res = validate(
        items, known_hooks=known, warn_unknown_hooks=getattr(args, "strict_hooks", False)
    )
    for w in res.warnings:
        print(f"WARNING line {w.line_number}: {w.message}")
    for e in res.errors:
        print(f"ERROR line {e.line_number}: {e.message}")
    asset_errors = 0
    if getattr(args, "assets", False):
        # No assets/ dir resolved: check against the would-be assets/ path
        # anyway — check_assets reports every reference missing when the dir
        # does not exist (and passes cleanly if the script references none),
        # instead of silently skipping the check and printing PASSED.
        rep = check_assets(graph, asset_dir or (script_path.resolve().parent / "assets"))
        for m in rep.missing:
            print(f"MISSING ASSET: {m.message}")
            asset_errors += 1
        if asset_errors == 0:
            print("All referenced assets resolved successfully.")
    if res.errors or asset_errors:
        print("Script validation FAILED.")
        return 1
    print(f"Script validation PASSED ({len(graph.nodes)} scenes, {len(res.warnings)} warnings).")
    return 0


def _step_path(
    graph: Any,
    max_steps: int,
    decision_path: list[int],
    all_paths: bool,
    frontier: list[list[int]],
    visited_seqs: set[tuple[int, ...]],
    visited_states: set[tuple[tuple[Any, ...], int]],
) -> tuple[int, int, bool]:
    vm = StoryVM(graph, rng_seed=0)
    steps = events = decision_idx = 0
    current_decisions: list[int] = []
    while not vm.is_ended and steps < max_steps:
        if vm.step() is None:
            break
        events += 1
        steps += 1
        if vm.pending_text_input is not None:
            # @input: submit the default/empty value so headless paths do
            # not spin forever re-returning the pending prompt.
            vm.submit_text_input("")
            continue
        if vm.pending_choice is None:
            continue
        enabled = [opt.index for opt in vm.pending_choice.options if opt.enabled]
        if not enabled:
            break
        if not all_paths:
            vm.choose(enabled[0])
            continue
        state_key = (
            vm.current_scene_id,
            vm.beat_index,
            tuple(sorted((k, repr(v)) for k, v in vm.variables.items())),
        )
        if decision_idx < len(decision_path):
            chosen = decision_path[decision_idx]
            if chosen not in enabled:
                break
        else:
            chosen = enabled[0]
            for alt in enabled[1:]:
                alt_seq = tuple(current_decisions + [alt])
                if (state_key, alt) not in visited_states and alt_seq not in visited_seqs:
                    visited_seqs.add(alt_seq)
                    visited_states.add((state_key, alt))
                    frontier.append(list(alt_seq))
            if (state_key, chosen) in visited_states:
                break
        visited_states.add((state_key, chosen))
        current_decisions.append(chosen)
        decision_idx += 1
        vm.choose(chosen)
    return steps, events, vm.is_ended


def run_test_run(args: argparse.Namespace) -> int:
    """Perform headless test run, optionally exploring all branching paths."""
    try:
        script_file, _, _ = _resolve_target(args.script)
        graph = to_graph(parse_file(script_file))
    except (
        eager.script.EagerScriptError,
        FileNotFoundError,
        OSError,
        ValueError,
        TypeError,
    ) as err:
        sys.stderr.write(f"Test run failed with error: {err}\n")
        return 1
    all_paths = bool(getattr(args, "all_paths", False))
    max_paths = max(1, int(getattr(args, "max_paths", 1000))) if all_paths else 1
    paths = total_steps = total_events = 0
    frontier: list[list[int]] = [[]]
    visited_seqs: set[tuple[int, ...]] = set()
    visited_states: set[tuple[tuple[Any, ...], int]] = set()
    last_ended = False
    try:
        while frontier and paths < max_paths:
            s, e, last_ended = _step_path(
                graph,
                args.max_steps,
                frontier.pop(),
                all_paths,
                frontier,
                visited_seqs,
                visited_states,
            )
            total_steps += s
            total_events += e
            paths += 1
    except (StoryRuntimeError, eager.script.EagerScriptError, ValueError, TypeError) as err:
        sys.stderr.write(f"Test run failed with error: {err}\n")
        return 1
    if all_paths:
        print(
            f"All-paths exploration completed: {paths} paths explored{' (capped at max_paths=' + str(max_paths) + ')' if frontier else ''}, {total_steps} steps, {total_events} events dispatched."
        )
    else:
        print(
            f"Test run completed: {total_steps} steps, {total_events} events dispatched, ended: {last_ended}."
        )
    # Single-path mode: a story that never ended (steps exhausted, e.g. an
    # unhandled @input spinning) is a failure for CI purposes. All-paths
    # exploration keeps exit 0: cyclic branches legitimately terminate by
    # step-cap/visited-state rather than by reaching an ending.
    if not all_paths and not last_ended:
        return 1
    return 0


def _cmd_new(args: argparse.Namespace) -> int:
    target_dir = Path(args.name)
    if target_dir.exists():
        sys.stderr.write(f"Error: Directory '{target_dir}' already exists.\n")
        return 1
    title = target_dir.name.replace("_", " ").replace("-", " ").title()
    template_dir = Path(__file__).resolve().parent.parent / "template"
    if template_dir.is_dir():
        shutil.copytree(template_dir, target_dir)
        if (cfg_path := target_dir / "game.toml").exists():
            cfg_path.write_text(
                cfg_path.read_text(encoding="utf-8").replace(
                    'title = "My First Visual Novel"', f'title = "{title}"'
                ),
                encoding="utf-8",
            )
    else:
        for sub in ("assets/characters", "assets/bg", "assets/audio"):
            (target_dir / sub).mkdir(parents=True, exist_ok=True)
        (target_dir / "game.toml").write_text(
            f'[game]\ntitle = "{title}"\nversion = "0.1.0"\nauthor = "Your Name"\nentry_script = "main.es"\n\n[window]\nwidth = 1920\nheight = 1080\n',
            encoding="utf-8",
        )
        (target_dir / "main.es").write_text(
            "## Start --- start\nNarrator: Welcome to your new visual novel!\nNarrator: Create characters, dialogue, and choices here.\n",
            encoding="utf-8",
        )
    print(
        f"Created new Eager project in '{target_dir}'.\nNext steps:\n  eager run {target_dir}               # Launch the game\n  eager check {target_dir} --assets    # Validate script & assets"
    )
    return 0


def _extract_i18n_strings(graph: Any) -> list[str]:
    from eager.script.ir import (
        EmitAppend,
        EmitDialogue,
        EmitFreshBox,
        EmitNarration,
        PromptChoice,
        PromptInput,
    )

    seen: set[str] = set()
    ordered: list[str] = []

    def _add(val: str | None) -> None:
        if val and val not in seen:
            seen.add(val)
            ordered.append(val)

    for node in graph.nodes.values():
        for instr in node.instructions:
            if isinstance(instr, EmitDialogue):
                _add(instr.speaker)
                _add(instr.text)
            elif isinstance(instr, (EmitNarration, EmitAppend, EmitFreshBox)):
                _add(instr.text)
            elif isinstance(instr, PromptChoice):
                for opt in instr.options:
                    _add(opt.text)
            elif isinstance(instr, PromptInput):
                _add(instr.prompt)
                _add(instr.default)
    return sorted(ordered)


def _cmd_i18n(args: argparse.Namespace) -> int:
    import json

    try:
        script_path, _, _ = _resolve_target(args.script)
        graph = to_graph(parse_file(script_path))
    except (eager.script.EagerScriptError, FileNotFoundError, OSError, ValueError) as err:
        sys.stderr.write(f"i18n error: {err}\n")
        return 1

    keys = _extract_i18n_strings(graph)
    if args.action == "extract":
        out_map: dict[str, str] = {k: k for k in keys}
        out_arg = getattr(args, "output", None)
        if out_arg:
            out_path = Path(out_arg)
            if out_path.is_file():
                try:
                    existing = json.loads(out_path.read_text(encoding="utf-8"))
                    if isinstance(existing, dict):
                        for k in keys:
                            if k in existing and isinstance(existing[k], str):
                                out_map[k] = existing[k]
                except (OSError, ValueError):
                    pass
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(out_map, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Extracted {len(out_map)} string(s) to {out_path}")
        else:
            print(json.dumps(out_map, indent=2, ensure_ascii=False))
        return 0

    locales_dir = (
        Path(args.locales_dir)
        if getattr(args, "locales_dir", None)
        else (script_path.resolve().parent / "locales")
    )
    if not locales_dir.is_dir():
        print(f"No locales directory found at {locales_dir}")
        return 1 if getattr(args, "strict", False) else 0

    key_set = set(keys)
    missing_total = 0
    for loc_file in sorted(locales_dir.glob("*.json")):
        try:
            raw = json.loads(loc_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            sys.stderr.write(f"{loc_file.name}: invalid JSON ({err})\n")
            missing_total += 1
            continue
        if not isinstance(raw, dict):
            sys.stderr.write(f"{loc_file.name}: expected JSON object\n")
            missing_total += 1
            continue
        present = {str(k) for k in raw}
        missing = sorted(key_set - present)
        unused = sorted(present - key_set)
        missing_total += len(missing)
        print(f"{loc_file.name}: {len(present)} keys, {len(missing)} missing, {len(unused)} unused")
    if getattr(args, "strict", False) and missing_total > 0:
        return 1
    return 0


def _cmd_doctor(_args: argparse.Namespace) -> int:
    import importlib.util

    from eager import __version__

    print(f"eager: {__version__}")
    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    for pkg in ("pyglet", "PIL", "eager_script_lsp"):
        status = "installed" if importlib.util.find_spec(pkg) is not None else "missing"
        print(f"{pkg}: {status}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    import subprocess

    cli_file = Path(__file__).resolve()
    candidates = [p / "packaging" / "build_export.py" for p in cli_file.parents]
    candidates.append(Path.cwd() / "packaging" / "build_export.py")
    cand = next((p for p in candidates if p.is_file()), None)
    if cand is None:
        sys.stderr.write(
            "packaging/build_export.py not found (only available in a source checkout).\n"
        )
        return 1
    extra = list(getattr(args, "export_args", None) or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    return subprocess.run([sys.executable, str(cand), *extra], check=False).returncode


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    level_name = (
        "DEBUG" if getattr(args, "verbose", False) else getattr(args, "log_level", "WARNING")
    )
    logging.basicConfig(
        level=getattr(logging, level_name, logging.WARNING),
        format="%(levelname)s %(name)s: %(message)s",
    )
    return int(args.func(args))
