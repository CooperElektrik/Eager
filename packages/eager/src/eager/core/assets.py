"""Asset catalog, resolution, and validation for Eager screenplays."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

__all__ = [  # noqa: RUF022
    "AUDIO_CHANNEL_ALIASES",
    "AUDIO_EXTENSIONS",
    "AssetCatalog",
    "AssetInventory",
    "AssetKind",
    "AssetReference",
    "IMAGE_EXTENSIONS",
    "VIDEO_EXTENSIONS",
    "normalize_audio_channel",
    "normalize_background_id",
    "resolve_candidate_paths",
    "resolve_visual_asset_candidates",
    "validate_asset_path",
]
IMAGE_EXTENSIONS = ("", ".png", ".jpg", ".jpeg", ".webp", ".bmp")
AUDIO_EXTENSIONS = ("", ".ogg", ".wav", ".mp3", ".flac", ".opus", ".m4a")
VIDEO_EXTENSIONS = ("", ".mp4", ".webm", ".mkv", ".avi", ".mov")
AUDIO_CHANNEL_ALIASES: dict[str, str] = {"bgm": "music", "sfx": "sound"}


def normalize_audio_channel(channel: str) -> str:
    """Normalize audio channel aliases (e.g. 'bgm' -> 'music', 'sfx' -> 'sound')."""
    return AUDIO_CHANNEL_ALIASES.get(lowered := channel.strip().lower(), lowered)


def normalize_background_id(asset_id: str) -> str:
    """Normalize a background asset ID to include the 'bg/' prefix when unqualified."""
    return (
        f"bg/{asset_id}"
        if "/" not in asset_id and not asset_id.startswith(("bg/", "backgrounds/"))
        else asset_id
    )


class AssetKind(str, Enum):
    BACKGROUND, CHARACTER, AUDIO, VOICE, IMAGE, VIDEO = (
        "background",
        "character",
        "audio",
        "voice",
        "image",
        "video",
    )


@dataclass(frozen=True, slots=True)
class AssetReference:
    kind: AssetKind | str
    identifier: str
    line_number: int
    scene_id: str | None = None
    character_id: str | None = None
    expression: str | None = None
    channel: str | None = None



def _candidate_paths_for_character_layer(cid: str, layer: str, cfg: dict[str, str]) -> list[str]:
    prefixes = [cid]
    if p := cfg.get("asset_prefix"):
        prefixes.append(p)
    if (
        (n := cfg.get("name"))
        and (nc := n.strip().lower()) != cid
        and nc != (cfg.get("asset_prefix") or "").lower()
    ):
        prefixes.append(nc)
    return [
        f"{s}{ext}"
        for ext in IMAGE_EXTENSIONS
        for pre in prefixes
        for s in (
            f"{pre}/{layer}",
            f"{pre}_{layer}",
            f"characters/{pre}/{layer}",
            f"characters/{pre}_{layer}",
        )
    ]


def resolve_candidate_paths(
    ref: AssetReference, character_configs: dict[str, dict[str, str]] | None = None
) -> list[str]:
    """Generate potential relative asset paths for an asset reference."""
    cands: list[str] = []
    configs = character_configs or {}
    if ref.kind == AssetKind.BACKGROUND:
        name, stripped = ref.identifier, ref.identifier.removeprefix("bg/")
        for ext in IMAGE_EXTENSIONS:
            cands.extend((f"{name}{ext}", f"bg/{stripped}{ext}", f"backgrounds/{stripped}{ext}"))
    elif ref.kind == AssetKind.CHARACTER:
        cid = ref.character_id or ref.identifier.split("/")[0]
        if ref.expression is None and "/" not in ref.identifier and ref.identifier != cid:
            side = ref.identifier.strip()
            for ext in IMAGE_EXTENSIONS:
                cands.extend(
                    (
                        f"{side}{ext}",
                        f"characters/{side}{ext}",
                        f"{cid}/{side}{ext}",
                        f"characters/{cid}/{side}{ext}",
                    )
                )
        elif ref.expression is None and "/" in ref.identifier:
            side = ref.identifier.strip()
            for ext in IMAGE_EXTENSIONS:
                cands.append(f"{side}{ext}")
                if not side.startswith("characters/"):
                    cands.append(f"characters/{side}{ext}")
                if not side.startswith(f"{cid}/"):
                    cands.extend((f"{cid}/{side}{ext}", f"characters/{cid}/{side}{ext}"))
        else:
            expr = ref.expression or (
                ref.identifier.split("/")[1] if "/" in ref.identifier else "default"
            )
            cfg = configs.get(cid, {})
            # Expression aliases are case-insensitive: @character alice
            # Happy=joyful must resolve an emotion written as "happy".
            expr_norm = expr.strip().lower() if expr else "default"
            alias_layer = next(
                (v for k, v in cfg.items() if k.strip().lower() == expr_norm), expr_norm
            )
            cands.extend(_candidate_paths_for_character_layer(cid, alias_layer, cfg))
    elif ref.kind == AssetKind.AUDIO:
        track, chan = ref.identifier, ref.channel or "audio"
        for ext in AUDIO_EXTENSIONS:
            cands.extend(
                (
                    f"{track}{ext}",
                    f"audio/{track}{ext}",
                    f"{chan}/{track}{ext}",
                    f"audio/{chan}/{track}{ext}",
                )
            )
    elif ref.kind == AssetKind.VOICE:
        for ext in AUDIO_EXTENSIONS:
            cands.extend(
                (
                    f"{ref.identifier}{ext}",
                    f"voice/{ref.identifier}{ext}",
                    f"audio/voice/{ref.identifier}{ext}",
                    f"audio/{ref.identifier}{ext}",
                )
            )
    elif ref.kind == AssetKind.IMAGE:
        for ext in IMAGE_EXTENSIONS:
            cands.extend((f"{ref.identifier}{ext}", f"images/{ref.identifier}{ext}"))
    elif ref.kind == AssetKind.VIDEO:
        for ext in VIDEO_EXTENSIONS:
            cands.extend(
                (
                    f"{ref.identifier}{ext}",
                    f"video/{ref.identifier}{ext}",
                    f"videos/{ref.identifier}{ext}",
                    f"movies/{ref.identifier}{ext}",
                )
            )
    deduped = list(dict.fromkeys(cands))
    if ref.kind in (AssetKind.BACKGROUND, AssetKind.CHARACTER, AssetKind.IMAGE):
        # Oversample variants: a plain reference ("classroom") must also find
        # a shipped HiDPI file ("classroom@2x.png") — previously the explicit
        # suffix was required in the .es reference. Plain candidates keep
        # priority; @2x/@3x/@4x variants (suffix before extension) follow.
        oversampled: list[str] = []
        for cand in deduped:
            for ext in IMAGE_EXTENSIONS:
                if ext and cand.lower().endswith(ext):
                    stem = cand[: -len(ext)]
                    oversampled.extend(f"{stem}@{n}x{ext}" for n in (2, 3, 4))
                    break
            else:
                oversampled.extend(f"{cand}@{n}x" for n in (2, 3, 4))
        deduped = list(dict.fromkeys([*deduped, *oversampled]))
    return deduped


@dataclass(frozen=True, slots=True)
class AssetInventory:
    """Categorized inventory of assets discovered under an asset directory."""

    backgrounds: tuple[str, ...] = ()
    images: tuple[str, ...] = ()
    audio: tuple[str, ...] = ()
    voice: tuple[str, ...] = ()
    videos: tuple[str, ...] = ()
    characters: dict[str, frozenset[str]] = field(default_factory=dict)
    raw_files: dict[str, Path] = field(default_factory=dict)
    file_paths: dict[str, Path] = field(default_factory=dict)


def validate_asset_path(
    asset_dir: Path, relative_candidate: str, asset_id: str, error_cls: type[Exception] = ValueError
) -> Path:
    """Resolve *relative_candidate* under *asset_dir* and guard against path traversal."""
    from eager.core.storage import safe_resolve

    return safe_resolve(asset_dir, relative_candidate, error_cls, f"asset ID {asset_id}")


def resolve_visual_asset_candidates(asset_id: str) -> list[str]:
    """Return ordered relative candidate paths for a visual *asset_id* using core rules."""
    cands: list[str] = []
    if asset_id.startswith(("bg/", "backgrounds/")):
        cands.extend(resolve_candidate_paths(AssetReference(AssetKind.BACKGROUND, asset_id, 0)))
    elif "/" in asset_id:
        cid, expr = asset_id.split("/", 1)
        cands.extend(
            resolve_candidate_paths(
                AssetReference(AssetKind.CHARACTER, asset_id, 0, character_id=cid, expression=expr)
            )
        )
        cands.extend(resolve_candidate_paths(AssetReference(AssetKind.IMAGE, asset_id, 0)))
        cands.extend(resolve_candidate_paths(AssetReference(AssetKind.BACKGROUND, asset_id, 0)))
    else:
        cands.extend(resolve_candidate_paths(AssetReference(AssetKind.IMAGE, asset_id, 0)))
        cands.extend(
            resolve_candidate_paths(
                AssetReference(
                    AssetKind.CHARACTER, asset_id, 0, character_id=asset_id, expression="default"
                )
            )
        )
        cands.extend(f"characters/{asset_id}{ext}" for ext in IMAGE_EXTENSIONS)
        cands.extend(resolve_candidate_paths(AssetReference(AssetKind.BACKGROUND, asset_id, 0)))
    return list(dict.fromkeys(cands))


class AssetCatalog:
    """Unified asset directory indexer and path resolver with path-traversal guards."""

    def __init__(self, asset_dir: str | Path | None = None) -> None:
        self.asset_dir: Path | None = Path(asset_dir).resolve() if asset_dir is not None else None
        self._index: dict[str, Path] | None = None
        self._raw_files: dict[str, Path] | None = None
        self._inventory: AssetInventory | None = None

    def invalidate(self) -> None:
        """Clear the cached directory index and inventory."""
        self._index = None
        self._raw_files = None
        self._inventory = None

    def _ensure_index(self) -> dict[str, Path]:
        if self._index is not None:
            return self._index
        idx: dict[str, Path] = {}
        raw: dict[str, Path] = {}
        if self.asset_dir is not None and self.asset_dir.is_dir():
            for p in self.asset_dir.rglob("*"):
                if p.is_file() and not p.name.startswith("."):
                    try:
                        rel = p.relative_to(self.asset_dir).as_posix()
                        raw[rel] = p
                        idx[rel] = p
                        idx.setdefault(rel.lower(), p)
                    except ValueError:
                        pass
        self._raw_files = raw
        self._index = idx
        return idx

    def scan(self) -> AssetInventory:
        """Scan *asset_dir* and return a categorized, cached :class:`AssetInventory`."""
        if self._inventory is not None:
            return self._inventory
        self._ensure_index()
        self._inventory = self._build_inventory()
        return self._inventory

    def _build_inventory(self) -> AssetInventory:
        """Build an inventory from the cached raw-file map (no filesystem access)."""
        raw = self._raw_files or {}
        img_exts = set(IMAGE_EXTENSIONS) - {""}
        aud_exts = set(AUDIO_EXTENSIONS) - {""}
        vid_exts = set(VIDEO_EXTENSIONS) - {""}

        backgrounds: list[str] = []
        images: list[str] = []
        audio: list[str] = []
        voice: list[str] = []
        videos: list[str] = []
        characters: dict[str, set[str]] = defaultdict(set)
        file_paths: dict[str, Path] = {}

        for rel, p in sorted(raw.items()):
            ext, parts = p.suffix.lower(), Path(rel).parts
            stem_rel = Path(rel).with_suffix("").as_posix()
            if ext in img_exts:
                if parts[0] in ("bg", "backgrounds"):
                    backgrounds.append(stem_rel.split("/", 1)[1] if "/" in stem_rel else stem_rel)
                elif parts[0] == "characters":
                    if len(parts) >= 3:
                        cid, expr = parts[1].lower(), Path(parts[2]).stem.lower()
                        characters[cid].add(expr)
                        file_paths[f"char:{cid}/{expr}"] = p
                    elif len(parts) == 2 and "_" in Path(parts[1]).stem:
                        cid, expr = Path(parts[1]).stem.split("_", 1)
                        characters[cid.lower()].add(expr.lower())
                        file_paths[f"char:{cid.lower()}/{expr.lower()}"] = p
                else:
                    images.append(stem_rel.removeprefix("images/"))
            elif ext in aud_exts:
                if parts[0] == "voice" or (
                    len(parts) >= 2 and parts[0] == "audio" and parts[1] == "voice"
                ):
                    voice.extend(
                        (stem_rel.split("voice/", 1)[1] if "voice/" in stem_rel else stem_rel, rel)
                    )
                else:
                    audio.append(stem_rel.removeprefix("audio/"))
            elif ext in vid_exts:
                vid_id = stem_rel
                for pre in ("video/", "videos/", "movies/"):
                    if vid_id.startswith(pre):
                        vid_id = vid_id.removeprefix(pre)
                        break
                videos.append(vid_id)

        self._inventory = AssetInventory(
            backgrounds=tuple(backgrounds),
            images=tuple(images),
            audio=tuple(audio),
            voice=tuple(voice),
            videos=tuple(videos),
            characters={k: frozenset(v) for k, v in characters.items()},
            raw_files=dict(raw),
            file_paths=file_paths,
        )
        return self._inventory

    def invalidate_paths(self, paths: Iterable[Path]) -> bool:
        """Incrementally refresh cached entries for *paths* without rescanning the tree.

        Each path that exists on disk is added/updated in the cached
        ``_index``/_raw_files maps; each missing path is removed from them.
        When an inventory is already cached it is rebuilt from the updated
        in-memory raw map only — this method never walks the filesystem.

        Returns ``True`` when the cache was updated in place. Returns
        ``False`` (without mutating the cache) when the caller must fall
        back to a full :meth:`scan`: no ``asset_dir`` is set, no cache has
        been populated yet, or a passed path is a directory / denotes a
        deleted directory (directory-structure change). Paths outside
        ``asset_dir`` are ignored.
        """
        return self._apply_path_updates(paths, force_remove=False)

    def remove_paths(self, paths: Iterable[Path]) -> bool:
        """Incrementally drop *paths* from the cached index/inventory.

        Like :meth:`invalidate_paths`, but removal is forced regardless of
        whether the file still exists on disk. A directory path drops every
        cached entry beneath it. Returns ``False`` only when there is no
        populated cache to update (see :meth:`invalidate_paths`).
        """
        return self._apply_path_updates(paths, force_remove=True)

    def _apply_path_updates(self, paths: Iterable[Path], *, force_remove: bool) -> bool:
        if self.asset_dir is None or self._index is None or self._raw_files is None:
            return False
        base = self.asset_dir
        raw = self._raw_files
        resolved = [Path(p).resolve() for p in paths]
        # Pre-check: a directory (or a deleted directory, recognisable as a
        # prefix of cached raw keys) is a structure change — signal rescan
        # before mutating anything, unless removal was forced.
        if not force_remove:
            for rp in resolved:
                if not rp.is_relative_to(base):
                    continue
                rel = rp.relative_to(base).as_posix()
                if rp.is_dir():
                    return False
                if not rp.is_file() and any(k.startswith(rel + "/") for k in raw):
                    return False
        for rp in resolved:
            if not rp.is_relative_to(base):
                continue
            rel = rp.relative_to(base).as_posix()
            if force_remove:
                doomed = [k for k in raw if k == rel or k.startswith(rel + "/")]
                for key in doomed:
                    self._drop_cached(key)
                continue
            if rp.name.startswith(".") or not rp.is_file():
                self._drop_cached(rel)
                continue
            raw[rel] = rp
            self._index[rel] = rp
            self._index.setdefault(rel.lower(), rp)
        if self._inventory is not None:
            self._inventory = self._build_inventory()
        return True

    def _drop_cached(self, rel: str) -> None:
        """Remove one relative path from the cached raw/index maps."""
        if self._raw_files is None or self._index is None:
            return
        removed = self._raw_files.pop(rel, None)
        indexed = self._index.pop(rel, None)
        removed = removed if removed is not None else indexed
        if removed is None:
            return
        lower = rel.lower()
        current = self._index.get(lower)
        if current is not None and current.resolve() == removed.resolve():
            self._index.pop(lower, None)
            # Restore a case-variant twin, if one is still cached.
            for other_rel, other_path in self._raw_files.items():
                if other_rel.lower() == lower:
                    self._index.setdefault(lower, other_path)
                    break

    def resolve_candidates(
        self,
        candidates: Iterable[str],
        asset_id: str = "",
        error_cls: type[Exception] = ValueError,
        *,
        index_only: bool = False,
    ) -> Path | None:
        """Return the first existing file from *candidates* under *asset_dir*, guarding against traversal."""
        if self.asset_dir is None:
            return None
        idx = self._ensure_index()
        for cand in candidates:
            safe_p = validate_asset_path(
                self.asset_dir, cand, asset_id or cand, error_cls=error_cls
            )
            if (hit := idx.get(cand) or idx.get(cand.lower())) is not None:
                return hit
            if not index_only and safe_p.is_file():
                return safe_p
        return None

    def resolve_visual(self, asset_id: str, error_cls: type[Exception] = ValueError) -> Path | None:
        """Resolve a visual asset (background, character, or overlay image)."""
        return self.resolve_candidates(
            resolve_visual_asset_candidates(asset_id), asset_id, error_cls=error_cls
        )

    def resolve_audio(
        self, track: str, channel: str = "audio", error_cls: type[Exception] = ValueError
    ) -> Path | None:
        """Resolve an audio or voice asset."""
        norm = normalize_audio_channel(channel)
        kind = AssetKind.VOICE if norm == "voice" else AssetKind.AUDIO
        cands = resolve_candidate_paths(AssetReference(kind, track, 0, channel=norm))
        return self.resolve_candidates(cands, track, error_cls=error_cls)

    def resolve_video(self, asset_id: str, error_cls: type[Exception] = ValueError) -> Path | None:
        """Resolve a video asset."""
        cands = [
            f"{p}{ext}"
            for ext in VIDEO_EXTENSIONS
            for p in (asset_id, f"video/{asset_id}", f"videos/{asset_id}", f"movies/{asset_id}")
        ]
        return self.resolve_candidates(cands, asset_id, error_cls=error_cls)

    def resolve_by_kind(
        self, kind: str | None, identifier: str, *, character: str = ""
    ) -> Path | None:
        """Resolve an asset by kind string (used by LSP and asset checkers)."""
        if not identifier:
            return None
        if kind == "character":
            cid = character.strip().lower()
            expr = identifier.strip().lower()
            ref = AssetReference(
                AssetKind.CHARACTER,
                f"{cid}/{expr}" if cid else expr,
                0,
                character_id=cid or None,
                expression=expr,
            )
            return self.resolve_candidates(resolve_candidate_paths(ref), identifier)
        if kind == "background":
            return self.resolve_candidates(
                resolve_candidate_paths(AssetReference(AssetKind.BACKGROUND, identifier, 0)),
                identifier,
            )
        if kind == "image":
            cands = list(
                dict.fromkeys(
                    [
                        *resolve_candidate_paths(AssetReference(AssetKind.IMAGE, identifier, 0)),
                        *(f"image/{identifier}{ext}" for ext in IMAGE_EXTENSIONS),
                        *resolve_candidate_paths(
                            AssetReference(AssetKind.BACKGROUND, identifier, 0)
                        ),
                    ]
                )
            )
            return self.resolve_candidates(cands, identifier)
        if kind in ("audio", "voice"):
            return self.resolve_audio(identifier, channel="voice" if kind == "voice" else "audio")
        if kind == "video":
            return self.resolve_video(identifier)
        return self.resolve_visual(identifier)
