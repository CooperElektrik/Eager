"""Asset validation and consistency linter for Eager screenplays."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

__all__ = [  # noqa: RUF022
    "AUDIO_EXTENSIONS",
    "AssetCatalog",
    "AssetInventory",
    "AssetKind",
    "AssetReference",
    "IMAGE_EXTENSIONS",
    "VIDEO_EXTENSIONS",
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
    BACKGROUND, CHARACTER, AUDIO, VOICE, IMAGE = (
        "background",
        "character",
        "audio",
        "voice",
        "image",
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
            cands.extend(
                _candidate_paths_for_character_layer(
                    cid, cfg.get(expr, expr) if expr else "default", cfg
                )
            )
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
    return list(dict.fromkeys(cands))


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
