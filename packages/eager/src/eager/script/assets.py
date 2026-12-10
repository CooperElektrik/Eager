"""Screenplay asset reference extraction and directory validation."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eager.core.assets import (
    AUDIO_EXTENSIONS,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    AssetCatalog,
    AssetKind,
    AssetReference,
    normalize_audio_channel,
    resolve_candidate_paths,
)
from eager.core.hooks import HOOK_SCHEMA, has_interpolation, parse_hook_invocation
from eager.core.types import resolve_character_id
from eager.script.ast import (
    IfBlockNode,
    ParsedCharacter,
    ParsedChoiceSet,
    ParsedDialogue,
    ParsedHook,
    ParsedItem,
    ParsedLabel,
)
from eager.script.graph import SceneGraph

__all__ = [
    "AssetCheckReport",
    "AssetKind",
    "AssetReference",
    "MissingAssetIssue",
    "check_assets",
    "extract_asset_references",
    "resolve_candidate_paths",
]


@dataclass(frozen=True, slots=True)
class MissingAssetIssue:
    reference: AssetReference
    expected_paths: tuple[str, ...]
    message: str


@dataclass(frozen=True, slots=True)
class AssetCheckReport:
    total_references: int
    resolved_count: int
    missing: tuple[MissingAssetIssue, ...]
    unused: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        return len(self.missing) == 0


def _ingest_char_defs(
    raw_chars: Mapping[str, Any],
    configs: dict[str, dict[str, str]],
    references: list[AssetReference] | None = None,
) -> None:
    for cid, cdef in raw_chars.items():
        c_id, attrs = str(cid).strip().lower(), {}
        if isinstance(cdef, dict):
            if isinstance(raw_attrs := cdef.get("attrs"), dict):
                attrs.update({str(k): str(v) for k, v in raw_attrs.items()})
            if cdef.get("name") is not None:
                attrs["name"] = str(cdef["name"])
            if references is not None and "side_image" in attrs:
                references.append(
                    AssetReference(
                        AssetKind.CHARACTER,
                        attrs["side_image"],
                        cdef.get("line_number", 0) or 0,
                        character_id=c_id,
                    )
                )
        configs[c_id] = attrs


def extract_asset_references(
    graph_or_items: SceneGraph | Iterable[ParsedItem],
    extra_characters: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[AssetReference], dict[str, dict[str, str]]]:
    """Extract all asset references and character configs from a SceneGraph or parsed AST items."""
    references: list[AssetReference] = []
    character_configs: dict[str, dict[str, str]] = {}
    if extra_characters:
        _ingest_char_defs(extra_characters, character_configs)
    scene_items: list[tuple[str | None, ParsedItem]] = []
    if isinstance(graph_or_items, SceneGraph):
        _ingest_char_defs(graph_or_items.characters, character_configs, references)
        for p_item in graph_or_items.preamble:
            if not isinstance(p_item, ParsedCharacter):
                scene_items.append((None, p_item))
        for nid, node in graph_or_items.nodes.items():
            for body_item in node.body:
                scene_items.append((nid, body_item))
    else:
        cur_scene: str | None = None
        for item in graph_or_items:
            if isinstance(item, ParsedLabel):
                cur_scene = item.name
            elif isinstance(item, ParsedCharacter):
                c_id = item.id.strip().lower()
                attrs = {str(k): str(v) for k, v in item.attrs}
                if item.name is not None:
                    attrs["name"] = str(item.name)
                character_configs[c_id] = attrs
                if "side_image" in attrs:
                    references.append(
                        AssetReference(
                            AssetKind.CHARACTER,
                            attrs["side_image"],
                            item.line_number,
                            scene_id=cur_scene,
                            character_id=c_id,
                        )
                    )
            else:
                scene_items.append((cur_scene, item))

    def _expand_item(sid: str | None, it: ParsedItem) -> Iterable[tuple[str | None, ParsedItem]]:
        if isinstance(it, IfBlockNode):
            for branch in it.branches:
                for sub in branch.body:
                    yield from _expand_item(sid, sub)
            for sub in it.else_body:
                yield from _expand_item(sid, sub)
        elif isinstance(it, ParsedChoiceSet):
            for opt in it.options:
                for sub in opt.body:
                    yield from _expand_item(sid, sub)
        else:
            yield (sid, it)

    expanded = [pair for sid, it in scene_items for pair in _expand_item(sid, it)]

    for scene_id, item in expanded:
        if isinstance(item, ParsedHook):
            hook_name = item.command
            parsed = item.parsed_args
            if not hook_name or parsed is None:
                hook_name, parsed = parse_hook_invocation(item.hook_name)
            if not hook_name or (spec := HOOK_SCHEMA.get(hook_name)) is None or spec.asset_kind is None:
                continue
            pos, kw = parsed.positional, parsed.kwargs
            if spec.asset_kind in ("background", "image", "video"):
                if len(pos) > spec.asset_arg_index:
                    ident = pos[spec.asset_arg_index].strip()
                    if ident and ident.lower() != "none" and not has_interpolation(ident):
                        kind = {
                            "background": AssetKind.BACKGROUND,
                            "image": AssetKind.IMAGE,
                            "video": AssetKind.VIDEO,
                        }[spec.asset_kind]
                        references.append(
                            AssetReference(kind, ident, item.line_number, scene_id=scene_id)
                        )
            elif spec.asset_kind == "character":
                if not pos or (hook_name == "expr" and len(pos) < 2):
                    continue
                raw_cid = pos[0].strip()
                if not raw_cid or raw_cid.lower() == "none" or has_interpolation(raw_cid):
                    continue
                cid = resolve_character_id(raw_cid, character_configs) or raw_cid.lower()
                expr_raw = (
                    pos[1]
                    if len(pos) > 1
                    else (
                        parsed.get_str("expression")
                        or parsed.get_str("emotion")
                        or character_configs.get(cid, {}).get("default_expression", "default")
                    )
                )
                if has_interpolation(expr_raw):
                    continue
                expr = expr_raw.strip().lower() or "default"
                references.append(
                    AssetReference(
                        AssetKind.CHARACTER,
                        f"{cid}/{expr}",
                        item.line_number,
                        scene_id=scene_id,
                        character_id=cid,
                        expression=expr,
                    )
                )
            elif spec.asset_kind in ("audio", "voice"):
                track_kw, chan_kw = kw.get("track"), kw.get("channel")
                chan = track = None
                if spec.channel is not None:
                    chan = spec.channel
                    track = pos[0].strip() if pos else (track_kw.strip() if track_kw else None)
                elif pos:
                    chan = normalize_audio_channel(pos[0])
                    track = (
                        pos[1].strip()
                        if len(pos) >= 2
                        else (track_kw.strip() if track_kw else None)
                    )
                elif chan_kw and track_kw:
                    chan = normalize_audio_channel(chan_kw)
                    track = track_kw.strip()
                if (
                    chan
                    and track
                    and track.lower() != "none"
                    and not has_interpolation(chan)
                    and not has_interpolation(track)
                ):
                    references.append(
                        AssetReference(
                            AssetKind.VOICE if chan == "voice" else AssetKind.AUDIO,
                            track,
                            item.line_number,
                            scene_id=scene_id,
                            channel=chan,
                        )
                    )
        elif isinstance(item, ParsedDialogue):
            speaker = item.speaker.strip()
            speaker_lower = resolve_character_id(speaker, character_configs) or speaker.lower()
            if item.emotion and speaker.lower() not in ("narrator", "") and not has_interpolation(item.emotion):
                expr = item.emotion.strip().lower()
                references.append(
                    AssetReference(
                        AssetKind.CHARACTER,
                        f"{speaker_lower}/{expr}",
                        item.line_number,
                        scene_id=scene_id,
                        character_id=speaker_lower,
                        expression=expr,
                    )
                )
            if item.voice and not has_interpolation(item.voice):
                references.append(
                    AssetReference(
                        AssetKind.VOICE,
                        item.voice.strip(),
                        item.line_number,
                        scene_id=scene_id,
                        channel="voice",
                    )
                )
    return references, character_configs


def check_assets(
    graph_or_items: SceneGraph | Iterable[ParsedItem],
    asset_dir: str | Path,
    *,
    check_unused: bool = False,
    extra_characters: dict[str, dict[str, Any]] | None = None,
    catalog: AssetCatalog | None = None,
) -> AssetCheckReport:
    """Validate screenplay asset references against an asset directory."""
    path_asset_dir = Path(asset_dir).resolve()
    references, char_configs = extract_asset_references(
        graph_or_items, extra_characters=extra_characters
    )
    missing: list[MissingAssetIssue] = []
    used_files: set[Path] = set()
    resolved_count = 0
    if not path_asset_dir.is_dir():
        for ref in references:
            missing.append(
                MissingAssetIssue(
                    ref,
                    tuple(resolve_candidate_paths(ref, char_configs)[:4]),
                    f"Asset directory '{path_asset_dir}' does not exist. Missing {ref.kind} '{ref.identifier}'.",
                )
            )
        return AssetCheckReport(len(references), 0, tuple(missing), ())
    active_catalog = catalog if catalog is not None else AssetCatalog(path_asset_dir)
    for ref in references:
        cands = resolve_candidate_paths(ref, char_configs)
        try:
            found = active_catalog.resolve_candidates(cands, ref.identifier, index_only=True)
        except ValueError:
            found = None
        if found is not None:
            resolved_count += 1
            used_files.add(found.resolve())
        else:
            missing.append(
                MissingAssetIssue(
                    ref,
                    tuple(cands[:5]),
                    f"Line {ref.line_number}: {ref.kind.capitalize()} asset '{ref.identifier}' not found in '{asset_dir}'",
                )
            )
    unused_list: list[str] = []
    if check_unused:
        known_ext = (set(IMAGE_EXTENSIONS) | set(AUDIO_EXTENSIONS) | set(VIDEO_EXTENSIONS)) - {""}
        for rel, f in active_catalog.scan().raw_files.items():
            if f.suffix.lower() in known_ext and f.resolve() not in used_files:
                unused_list.append(rel)
        unused_list.sort()
    return AssetCheckReport(len(references), resolved_count, tuple(missing), tuple(unused_list))
