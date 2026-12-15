"""Core visual stage compositor, animation driver, and render list generator."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field, replace
from typing import Any

from eager.backends.types import RenderItem
from eager.core.layout import LayoutResolver, get_easing
from eager.core.layout import Timeline as _CoreTimeline
from eager.core.storage import dc_to_dict
from eager.core.types import BLACK, WHITE, Anchor, Color, TransitionKind, Vec2

logger = logging.getLogger(__name__)
__all__ = [
    "ClearLayer",
    "CompletionAction",
    "ElementState",
    "Layer",
    "PromoteBackground",
    "RemoveElement",
    "Stage",
    "StageCompositor",
    "StageElement",
    "Timeline",
]


# iter_tweens() lives on core Timeline (eager.core.layout); this alias
# keeps the stage package's exported Timeline name working.
Timeline = _CoreTimeline


class CompletionAction:
    """Declarative stage mutation executed when a tween finishes or is flushed for snapshot."""

    def apply(self, stage: Stage) -> None:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class PromoteBackground(CompletionAction):
    """Promote incoming background element to main background and clear older elements."""

    layer_name: str = "background"
    incoming_id: str = "bg_incoming"
    main_id: str = "bg_main"

    def apply(self, stage: Stage) -> None:
        if (layer := stage.get_layer(self.layer_name)) is None:
            return
        if (inc := layer.get_element(self.incoming_id)) is None:
            return
        layer.clear()
        inc.element_id = self.main_id
        inc.state.z_index = 0
        inc.state.opacity = 1.0
        inc.state.position = Vec2(0.0, 0.0)
        inc.state.anchor = Anchor.TOP_LEFT
        inc.state.scale = Vec2(1.0, 1.0)
        layer.add_element(inc)


@dataclass(frozen=True, slots=True)
class ClearLayer(CompletionAction):
    """Remove all elements from a stage layer."""

    layer_name: str

    def apply(self, stage: Stage) -> None:
        if (layer := stage.get_layer(self.layer_name)) is not None:
            layer.clear()


@dataclass(frozen=True, slots=True)
class RemoveElement(CompletionAction):
    """Remove a single element from a stage layer."""

    layer_name: str
    element_id: str

    def apply(self, stage: Stage) -> None:
        if (layer := stage.get_layer(self.layer_name)) is not None:
            layer.remove_element(self.element_id)

_SLIDE_VECTORS: dict[TransitionKind, tuple[float, float]] = {
    TransitionKind.SLIDE_LEFT: (1.0, 0.0),
    TransitionKind.SLIDE_RIGHT: (-1.0, 0.0),
    TransitionKind.SLIDE_UP: (0.0, 1.0),
    TransitionKind.SLIDE_DOWN: (0.0, -1.0),
}


def _slide_offset(kind: TransitionKind, dx: float, dy: float) -> Vec2:
    sx, sy = _SLIDE_VECTORS.get(kind, (0.0, 0.0))
    return Vec2(sx * dx, sy * dy)


def _to_trans(transition: str | TransitionKind) -> TransitionKind:
    return TransitionKind.from_str(transition) if isinstance(transition, str) else transition


class StageCompositor:
    """Renderer-agnostic stage compositor managing visual layers, animations, and transitions."""

    def __init__(
        self, virtual_width: int = 1920, virtual_height: int = 1080, *, ground_y: float = 1080.0
    ) -> None:
        self.virtual_width, self.virtual_height = virtual_width, virtual_height
        self.stage = Stage()
        self.timeline = Timeline()
        self.layout = LayoutResolver(
            virtual_width=virtual_width, virtual_height=virtual_height, ground_y=ground_y
        )
        self.shake_exempt_layers: set[str] = {"ui", "overlay"}
        self._shake_intensity = self._shake_duration = self._shake_elapsed = 0.0
        self._shake_offset = Vec2(0.0, 0.0)
        self.camera_x = self.camera_y = 0.0
        self.camera_zoom = 1.0
        self.layer_parallax: dict[str, float] = {
            "background": 0.5,
            "characters": 1.0,
            "foreground": 1.2,
        }

    @property
    def shake_offset(self) -> Vec2:
        return self._shake_offset

    def _cancel_layer_tweens(self, layer: Layer) -> None:
        self.timeline.cancel_tweens_for(layer)
        for elem in list(layer.elements.values()):
            self.timeline.cancel_tweens_for(elem.state)

    def clear_layer(self, layer_name: str) -> bool:
        """Cancel tweens on *layer_name* before clearing it.

        Cancelling first prevents orphaned completion actions (e.g. a
        pending ``RemoveElement`` from a fade-out hide) from deleting a
        same-id element re-shown after the clear.
        """
        if (layer := self.stage.get_layer(layer_name)) is None:
            return False
        self._cancel_layer_tweens(layer)
        layer.clear()
        return True

    def _add_stage_tween(
        self,
        target: Any,
        property_name: str,
        end_value: Any,
        *,
        duration: float,
        easing: Any = None,
        action: CompletionAction | None = None,
    ) -> None:
        on_done = (lambda a=action: a.apply(self.stage)) if action is not None else None
        self.timeline.add_tween(
            target,
            property_name,
            end_value,
            duration=duration,
            easing=easing or get_easing("linear"),
            on_complete=on_done,
            metadata=action,
        )

    def set_camera(
        self,
        *,
        x: float | None = None,
        y: float | None = None,
        zoom: float | None = None,
        duration: float = 0.5,
        easing: str = "ease_in_out_quad",
    ) -> None:
        """Pan and/or zoom the 2D stage camera."""
        if duration <= 0.0:
            ease_fn = None
        else:
            try:
                ease_fn = get_easing(easing)
            except ValueError:
                logger.warning(
                    "Unknown camera easing %r; falling back to 'ease_in_out_quad'", easing
                )
                ease_fn = get_easing("ease_in_out_quad")
        for attr, target in (
            ("camera_x", None if x is None else float(x)),
            ("camera_y", None if y is None else float(y)),
            ("camera_zoom", None if zoom is None else max(0.1, float(zoom))),
        ):
            if target is None:
                continue
            if ease_fn is None:
                self.timeline.cancel_tweens_for(self, attr)
                setattr(self, attr, target)
            else:
                self.timeline.add_tween(self, attr, target, duration=duration, easing=ease_fn)

    def reset_camera(self, *, duration: float = 0.5, easing: str = "ease_in_out_quad") -> None:
        self.set_camera(x=0.0, y=0.0, zoom=1.0, duration=duration, easing=easing)

    def set_background(
        self,
        asset_id: str,
        *,
        transition: str | TransitionKind = TransitionKind.CUT,
        duration: float = 0.5,
    ) -> None:
        """Set or swap the active background image with an optional transition."""
        trans_kind = _to_trans(transition)
        logger.debug(
            "Setting background %r (transition=%s, duration=%.2f)",
            asset_id,
            trans_kind.value,
            duration,
        )
        bg_layer = self.stage.get_or_create_layer("background", z_order=0)
        bg_pos, bg_anchor = Vec2(0.0, 0.0), Anchor.TOP_LEFT
        self._cancel_layer_tweens(bg_layer)

        if trans_kind == TransitionKind.CUT or duration <= 0.0:
            bg_layer.clear()
            bg_layer.add_element(
                StageElement(
                    "bg_main", ElementState(asset_id=asset_id, position=bg_pos, anchor=bg_anchor)
                )
            )
            return

        if (existing := bg_layer.get_element("bg_incoming")) is not None:
            bg_layer.remove_element("bg_incoming")
            for old_id in list(bg_layer.elements):
                bg_layer.remove_element(old_id)
            (
                existing.element_id,
                existing.state.z_index,
                existing.state.opacity,
                existing.state.position,
                existing.state.scale,
                existing.state.anchor,
            ) = "bg_main", 0, 1.0, bg_pos, Vec2(1.0, 1.0), Anchor.TOP_LEFT
            bg_layer.add_element(existing)

        old_elems = list(bg_layer.elements.values())
        is_slide = trans_kind in _SLIDE_VECTORS
        is_wipe = trans_kind in (TransitionKind.WIPE_LEFT, TransitionKind.WIPE_RIGHT)
        is_iris = trans_kind == TransitionKind.IRIS

        inc_pos, inc_scale, inc_anchor = bg_pos, Vec2(1.0, 1.0), bg_anchor
        if is_slide:
            inc_pos = bg_pos + _slide_offset(
                trans_kind, float(self.virtual_width), float(self.virtual_height)
            )
        elif is_wipe:
            inc_pos = (
                Vec2(float(self.virtual_width), 0.0)
                if trans_kind == TransitionKind.WIPE_LEFT
                else Vec2(0.0, 0.0)
            )
            inc_scale = Vec2(0.0, 1.0)
        elif is_iris:
            inc_pos, inc_anchor, inc_scale = (
                Vec2(self.virtual_width * 0.5, self.virtual_height * 0.5),
                Anchor.CENTER,
                Vec2(0.05, 0.05),
            )

        new_elem = StageElement(
            "bg_incoming",
            ElementState(
                asset_id=asset_id,
                position=inc_pos,
                anchor=inc_anchor,
                scale=inc_scale,
                opacity=1.0 if (is_slide or is_wipe) else 0.0,
                z_index=10,
            ),
        )
        bg_layer.add_element(new_elem)

        promote = PromoteBackground()
        if is_wipe:
            ease = get_easing("ease_in_out_quad")
            self._add_stage_tween(
                new_elem.state,
                "scale",
                Vec2(1.0, 1.0),
                duration=duration,
                easing=ease,
                action=promote,
            )
            if trans_kind == TransitionKind.WIPE_LEFT:
                self._add_stage_tween(
                    new_elem.state, "position", bg_pos, duration=duration, easing=ease
                )
        elif is_iris:
            ease = get_easing("ease_out_quad")
            self._add_stage_tween(
                new_elem.state,
                "scale",
                Vec2(1.0, 1.0),
                duration=duration,
                easing=ease,
                action=promote,
            )
            self._add_stage_tween(
                new_elem.state, "opacity", 1.0, duration=duration, easing=ease
            )
        elif is_slide:
            ease = get_easing("ease_in_out_quad")
            self._add_stage_tween(
                new_elem.state,
                "position",
                bg_pos,
                duration=duration,
                easing=ease,
                action=promote,
            )
            delta = _slide_offset(trans_kind, float(self.virtual_width), float(self.virtual_height))
            for old in old_elems:
                self._add_stage_tween(
                    old.state, "position", old.position - delta, duration=duration, easing=ease
                )
        else:
            self._add_stage_tween(
                new_elem.state, "opacity", 1.0, duration=duration, action=promote
            )

    def clear_background(
        self, *, transition: str | TransitionKind = TransitionKind.CUT, duration: float = 0.5
    ) -> None:
        """Clear the background, optionally fading out to black."""
        trans_kind = _to_trans(transition)
        bg_layer = self.stage.get_layer("background")
        if bg_layer is None or not bg_layer.elements:
            return
        self._cancel_layer_tweens(bg_layer)
        if trans_kind == TransitionKind.CUT or duration <= 0.0:
            bg_layer.clear()
            return
        elems = list(bg_layer.elements.values())
        for idx, elem in enumerate(elems):
            self._add_stage_tween(
                elem.state,
                "opacity",
                0.0,
                duration=duration,
                action=ClearLayer("background") if idx == len(elems) - 1 else None,
            )

    def show_character(
        self,
        character_id: str,
        expression: str = "default",
        *,
        position: str | Vec2 | tuple[float, float] = "center",
        transition: str | TransitionKind = TransitionKind.FADE,
        duration: float = 0.3,
        z_index: int = 0,
        flip_h: bool = False,
        flip_v: bool = False,
        scale: float | Vec2 = 1.0,
        scale_x: float | None = None,
        scale_y: float | None = None,
        rotation: float = 0.0,
        tint: Color = WHITE,
        asset_prefix: str | None = None,
    ) -> None:
        """Place or transition a character sprite on the stage."""
        char_layer = self.stage.get_or_create_layer("characters", z_order=100)
        target_pos = self.layout.resolve_position(position)
        asset_id = f"{asset_prefix or character_id}/{expression}"
        trans_kind = _to_trans(transition)
        scale_vec = (
            Vec2(scale.x if scale_x is None else scale_x, scale.y if scale_y is None else scale_y)
            if isinstance(scale, Vec2)
            else Vec2(
                float(scale if scale_x is None else scale_x),
                float(scale if scale_y is None else scale_y),
            )
        )

        if (existing := char_layer.get_element(character_id)) is not None:
            self.timeline.cancel_tweens_for(existing.state)
            existing.asset_id, existing.state.flip_h, existing.state.flip_v = (
                asset_id,
                flip_h,
                flip_v,
            )
            if existing.state.z_index != z_index:
                existing.state.z_index = z_index
                char_layer.invalidate_sort_cache()
            existing.state.scale, existing.state.rotation, existing.state.tint = (
                scale_vec,
                rotation,
                tint,
            )
            if duration <= 0.0 or trans_kind == TransitionKind.CUT:
                existing.position, existing.opacity, existing.visible = target_pos, 1.0, True
                return
            offset = _slide_offset(trans_kind, 300.0, 200.0)
            if offset != Vec2(0.0, 0.0):
                existing.position = target_pos + offset
            if existing.position != target_pos:
                self.timeline.add_tween(
                    existing.state,
                    "position",
                    target_pos,
                    duration=duration,
                    easing=get_easing("ease_out_quad"),
                )
            if existing.opacity < 1.0 or not existing.visible:
                existing.visible = True
                self.timeline.add_tween(existing.state, "opacity", 1.0, duration=duration)
            return

        instant = trans_kind == TransitionKind.CUT or duration <= 0.0
        start_pos = target_pos if instant else target_pos + _slide_offset(trans_kind, 300.0, 200.0)
        state = ElementState(
            asset_id=asset_id,
            position=start_pos,
            anchor=Anchor.BOTTOM_CENTER,
            opacity=1.0 if instant else 0.0,
            scale=scale_vec,
            rotation=rotation,
            tint=tint,
            visible=True,
            flip_h=flip_h,
            flip_v=flip_v,
            z_index=z_index,
        )
        char_layer.add_element(StageElement(character_id, state))
        if not instant:
            self.timeline.add_tween(state, "opacity", 1.0, duration=duration)
            if start_pos != target_pos:
                self.timeline.add_tween(
                    state,
                    "position",
                    target_pos,
                    duration=duration,
                    easing=get_easing("ease_out_quad"),
                )

    def hide_character(
        self,
        character_id: str,
        *,
        transition: str | TransitionKind = TransitionKind.FADE,
        duration: float = 0.3,
    ) -> None:
        """Fade out or remove a character from the stage."""
        if (found := self.stage.find_element(character_id)) is None:
            return
        layer_name, elem = found
        if (target_layer := self.stage.get_layer(layer_name)) is None:
            return
        trans_kind = _to_trans(transition)
        self.timeline.cancel_tweens_for(elem.state)
        if duration <= 0.0 or trans_kind == TransitionKind.CUT:
            target_layer.remove_element(character_id)
            return
        self._add_stage_tween(
            elem.state,
            "opacity",
            0.0,
            duration=duration,
            action=RemoveElement(layer_name, character_id),
        )
        if trans_kind in (TransitionKind.SLIDE_LEFT, TransitionKind.SLIDE_RIGHT):
            dx = -300.0 if trans_kind == TransitionKind.SLIDE_LEFT else 300.0
            self.timeline.add_tween(
                elem.state, "position", elem.position + Vec2(dx, 0.0), duration=duration
            )

    def move_character(
        self,
        character_id: str,
        position: str | Vec2 | tuple[float, float],
        *,
        duration: float = 0.5,
        easing: str = "ease_in_out_quad",
    ) -> None:
        """Smoothly slide an existing character to a new stage position."""
        if (found := self.stage.find_element(character_id)) is None:
            return
        _, elem = found
        target_pos = self.layout.resolve_position(position)
        self.timeline.cancel_tweens_for(elem.state, "position")
        if duration <= 0.0:
            elem.position = target_pos
            return
        self.timeline.add_tween(
            elem.state, "position", target_pos, duration=duration, easing=get_easing(easing)
        )

    def set_expression(
        self, character_id: str, expression: str, *, asset_prefix: str | None = None
    ) -> bool:
        if (found := self.stage.find_element(character_id)) is None:
            return False
        found[1].asset_id = f"{asset_prefix or character_id}/{expression}"
        return True

    def show_element(
        self,
        layer: str,
        element_id: str,
        asset_id: str,
        *,
        position: str | Vec2 | tuple[float, float] = "center",
        anchor: Anchor = Anchor.CENTER,
        opacity: float = 1.0,
        duration: float = 0.0,
        z_index: int = 0,
        tint: Color = WHITE,
    ) -> None:
        """Add or show an arbitrary visual element on any layer."""
        st_layer = self.stage.get_or_create_layer(layer)
        pos = self.layout.resolve_position(position)
        if (elem := st_layer.get_element(element_id)) is None:
            elem = StageElement(
                element_id,
                ElementState(
                    asset_id=asset_id,
                    position=pos,
                    anchor=anchor,
                    opacity=0.0 if duration > 0.0 else opacity,
                    tint=tint,
                    z_index=z_index,
                ),
            )
            st_layer.add_element(elem)
        else:
            self.timeline.cancel_tweens_for(elem.state)
            elem.asset_id, elem.state.anchor, elem.state.tint = asset_id, anchor, tint
            if elem.state.z_index != z_index:
                elem.state.z_index = z_index
                st_layer.invalidate_sort_cache()
        if duration > 0.0:
            self.timeline.add_tween(elem.state, "opacity", opacity, duration=duration)
            if elem.position != pos:
                self.timeline.add_tween(elem.state, "position", pos, duration=duration)
        else:
            elem.position, elem.opacity = pos, opacity

    def hide_element(self, layer: str, element_id: str, *, duration: float = 0.0) -> None:
        """Hide or remove an arbitrary element from a layer."""
        if (st_layer := self.stage.get_layer(layer)) is None or (
            elem := st_layer.get_element(element_id)
        ) is None:
            return
        self.timeline.cancel_tweens_for(elem.state)
        if duration <= 0.0:
            st_layer.remove_element(element_id)
            return
        self._add_stage_tween(
            elem.state,
            "opacity",
            0.0,
            duration=duration,
            action=RemoveElement(layer, element_id),
        )

    def _screen_overlay_tween(
        self,
        element_id: str,
        *,
        color: Color,
        start_opacity: float,
        end_opacity: float,
        duration: float,
        z_index: int = 100,
        easing: Any = None,
        reset_opacity: bool = False,
        cancel_existing: bool = False,
        remove_on_complete: bool = False,
    ) -> None:
        overlay_layer = self.stage.get_or_create_layer("overlay", z_order=400)
        if (elem := overlay_layer.get_element(element_id)) is None:
            elem = StageElement(
                element_id,
                ElementState(
                    asset_id="__builtin_color_rect__",
                    position=Vec2(0.0, 0.0),
                    anchor=Anchor.TOP_LEFT,
                    scale=Vec2(float(self.virtual_width), float(self.virtual_height)),
                    opacity=start_opacity,
                    tint=color,
                    z_index=z_index,
                ),
            )
            overlay_layer.add_element(elem)
        else:
            if cancel_existing:
                self.timeline.cancel_tweens_for(elem.state)
            if reset_opacity:
                elem.opacity = start_opacity
            elem.state.tint = color
        self._add_stage_tween(
            elem.state,
            "opacity",
            end_opacity,
            duration=duration,
            easing=easing or get_easing("linear"),
            action=RemoveElement("overlay", element_id) if remove_on_complete else None,
        )

    def fade_in(self, *, duration: float = 1.0, color: Color | None = None) -> None:
        self._screen_overlay_tween(
            "__screen_fade__",
            color=color or BLACK,
            start_opacity=1.0,
            end_opacity=0.0,
            duration=duration,
            reset_opacity=True,
            remove_on_complete=True,
        )

    def fade_out(self, *, duration: float = 1.0, color: Color | None = None) -> None:
        self._screen_overlay_tween(
            "__screen_fade__",
            color=color or BLACK,
            start_opacity=0.0,
            end_opacity=1.0,
            duration=duration,
        )

    def flash(self, *, duration: float = 0.15, color: Color | None = None) -> None:
        self._screen_overlay_tween(
            "__screen_flash__",
            color=color or WHITE,
            start_opacity=1.0,
            end_opacity=0.0,
            duration=duration,
            z_index=200,
            easing=get_easing("ease_out_quad"),
            reset_opacity=True,
            cancel_existing=True,
            remove_on_complete=True,
        )

    def shake(self, *, intensity: float = 1.0, duration: float = 0.3) -> None:
        self._shake_intensity, self._shake_duration, self._shake_elapsed = (
            max(0.0, intensity),
            max(0.0, duration),
            0.0,
        )

    def update(self, dt: float) -> None:
        self.timeline.update(dt)
        if self._shake_elapsed < self._shake_duration:
            self._shake_elapsed += dt
            amp = (
                self._shake_intensity
                * 25.0
                * max(0.0, 1.0 - (self._shake_elapsed / self._shake_duration))
            )
            self._shake_offset = Vec2(
                amp * math.sin(self._shake_elapsed * 60.0),
                amp * math.cos(self._shake_elapsed * 45.0),
            )
        else:
            self._shake_offset = Vec2(0.0, 0.0)

    def step(self, dt: float = 1.0 / 60.0) -> None:
        self.update(dt)

    def render_list(self) -> list[RenderItem]:
        """Compute and yield an ordered list of RenderItems ready for drawing."""
        items: list[RenderItem] = []
        cx, cy = self.virtual_width * 0.5, self.virtual_height * 0.5
        for layer in self.stage.get_sorted_layers():
            if not layer.visible or layer.opacity <= 0.0:
                continue
            apply_cam = layer.name not in self.shake_exempt_layers
            shake_ox = self._shake_offset.x if apply_cam else 0.0
            shake_oy = self._shake_offset.y if apply_cam else 0.0
            parallax = self.layer_parallax.get(layer.name, 1.0) if apply_cam else 0.0
            zoom = self.camera_zoom if apply_cam else 1.0
            cam_active = apply_cam and (zoom != 1.0 or self.camera_x != 0.0 or self.camera_y != 0.0)
            for elem in layer.get_sorted_elements():
                if not elem.visible or elem.opacity <= 0.0:
                    continue
                if cam_active:
                    px = cx + (elem.position.x - cx) * zoom - self.camera_x * parallax + shake_ox
                    py = cy + (elem.position.y - cy) * zoom - self.camera_y * parallax + shake_oy
                    sx, sy = elem.state.scale.x * zoom, elem.state.scale.y * zoom
                else:
                    px, py = elem.position.x + shake_ox, elem.position.y + shake_oy
                    sx, sy = elem.state.scale.x, elem.state.scale.y
                items.append(
                    RenderItem(
                        asset_id=elem.asset_id,
                        x=px,
                        y=py,
                        opacity=max(0.0, min(1.0, elem.opacity * layer.opacity)),
                        scale_x=sx,
                        scale_y=sy,
                        rotation=elem.state.rotation,
                        anchor=elem.state.anchor,
                        tint=elem.state.tint,
                        flip_h=elem.state.flip_h,
                        flip_v=elem.state.flip_v,
                        layer=layer.name,
                        z_order=layer.z_order * 1000 + elem.state.z_index,
                    )
                )
        return items

    def finish_animations(self) -> None:
        self.timeline.finish_all()

    def save_state(self) -> dict[str, Any]:
        """Create a serializable snapshot of the visual stage state.

        Active tweens are settled to their end values (with completion
        actions applied) in the snapshot; shake/parallax state is not
        captured.
        """
        cam_state = {"x": self.camera_x, "y": self.camera_y, "zoom": self.camera_zoom}
        if not self.timeline.has_tweens():
            return {
                "stage": self.stage.to_dict(),
                "virtual_width": self.virtual_width,
                "virtual_height": self.virtual_height,
                "camera": cam_state,
            }

        cloned_stage, state_remap = self.stage.clone_with_state_map()
        actions: list[CompletionAction] = []
        for tw in self.timeline.iter_tweens():
            if tw.target is self:
                if tw.property_name.startswith("camera_"):
                    cam_state[tw.property_name.removeprefix("camera_")] = float(tw.end_value)
            elif (cloned_state := state_remap.get(id(tw.target))) is not None:
                setattr(cloned_state, tw.property_name, tw.end_value)
            if isinstance(tw.metadata, CompletionAction):
                actions.append(tw.metadata)
        for action in actions:
            action.apply(cloned_stage)
        return {
            "stage": cloned_stage.to_dict(),
            "virtual_width": self.virtual_width,
            "virtual_height": self.virtual_height,
            "camera": cam_state,
        }

    def load_state(self, state: dict[str, Any]) -> None:
        """Restore stage state exactly from a snapshot dictionary."""
        self.timeline.clear()
        self._shake_offset = Vec2(0.0, 0.0)
        self._shake_elapsed = self._shake_duration = 0.0
        cam = state.get("camera")
        if isinstance(cam, dict):
            self.camera_x, self.camera_y, self.camera_zoom = (
                float(cam.get("x", 0.0)),
                float(cam.get("y", 0.0)),
                float(cam.get("zoom", 1.0)),
            )
        else:
            self.camera_x = self.camera_y = 0.0
            self.camera_zoom = 1.0
        if "stage" in state:
            self.stage = Stage.from_dict(state["stage"])
        if "virtual_width" in state:
            self.virtual_width = self.layout.virtual_width = int(state["virtual_width"])
        if "virtual_height" in state:
            self.virtual_height = self.layout.virtual_height = int(state["virtual_height"])

    def clear(self) -> None:
        self.timeline.clear()
        self.stage.clear()
        self.camera_x = self.camera_y = 0.0
        self.camera_zoom = 1.0


@dataclass(slots=True)
class ElementState:
    """Mutable visual state of an individual element on the stage."""

    asset_id: str
    position: Vec2 = field(default_factory=lambda: Vec2(960.0, 540.0))
    anchor: Anchor = Anchor.BOTTOM_CENTER
    opacity: float = 1.0
    scale: Vec2 = field(default_factory=lambda: Vec2(1.0, 1.0))
    rotation: float = 0.0
    tint: Color = WHITE
    visible: bool = True
    flip_h: bool = False
    flip_v: bool = False
    z_index: int = 0

    def clone(self) -> ElementState:
        return replace(
            self,
            position=Vec2(self.position.x, self.position.y),
            scale=Vec2(self.scale.x, self.scale.y),
        )

    def to_dict(self) -> dict[str, Any]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElementState:
        return cls(
            asset_id=data["asset_id"],
            position=Vec2.from_dict(data["position"]),
            anchor=Anchor.from_str(data.get("anchor", "bottom_center")),
            opacity=float(data.get("opacity", 1.0)),
            scale=Vec2.from_dict(data.get("scale", {"x": 1.0, "y": 1.0})),
            rotation=float(data.get("rotation", 0.0)),
            tint=Color.from_dict(data.get("tint", {"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0})),
            visible=bool(data.get("visible", True)),
            flip_h=bool(data.get("flip_h", False)),
            flip_v=bool(data.get("flip_v", False)),
            z_index=int(data.get("z_index", 0)),
        )


@dataclass(slots=True)
class StageElement:
    """An identified element hosted within a stage layer."""

    element_id: str
    state: ElementState

    @property
    def asset_id(self) -> str:
        return self.state.asset_id

    @asset_id.setter
    def asset_id(self, val: str) -> None:
        self.state.asset_id = val

    @property
    def position(self) -> Vec2:
        return self.state.position

    @position.setter
    def position(self, val: Vec2) -> None:
        self.state.position = val

    @property
    def opacity(self) -> float:
        return self.state.opacity

    @opacity.setter
    def opacity(self, val: float) -> None:
        self.state.opacity = max(0.0, min(1.0, val))

    @property
    def visible(self) -> bool:
        return self.state.visible

    @visible.setter
    def visible(self, val: bool) -> None:
        self.state.visible = val

    def clone(self) -> StageElement:
        return StageElement(self.element_id, self.state.clone())

    def to_dict(self) -> dict[str, Any]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StageElement:
        return cls(element_id=data["element_id"], state=ElementState.from_dict(data["state"]))


@dataclass(slots=True)
class Layer:
    """A visual container representing a stage layer with its own z-order and elements."""

    name: str
    z_order: int
    visible: bool = True
    opacity: float = 1.0
    elements: dict[str, StageElement] = field(default_factory=dict)
    _sorted_cache: list[StageElement] | None = field(default=None, repr=False, compare=False)

    def add_element(self, element: StageElement) -> None:
        self.elements[element.element_id] = element
        self._sorted_cache = None

    def remove_element(self, element_id: str) -> StageElement | None:
        elem = self.elements.pop(element_id, None)
        if elem is not None:
            self._sorted_cache = None
        return elem

    def get_element(self, element_id: str) -> StageElement | None:
        return self.elements.get(element_id)

    def has_element(self, element_id: str) -> bool:
        return element_id in self.elements

    def clear(self) -> None:
        self.elements.clear()
        self._sorted_cache = None

    def invalidate_sort_cache(self) -> None:
        self._sorted_cache = None

    def get_sorted_elements(self) -> list[StageElement]:
        if self._sorted_cache is None:
            self._sorted_cache = sorted(self.elements.values(), key=lambda elem: elem.state.z_index)
        return self._sorted_cache

    def clone(self) -> Layer:
        return Layer(
            name=self.name,
            z_order=self.z_order,
            visible=self.visible,
            opacity=self.opacity,
            elements={eid: elem.clone() for eid, elem in self.elements.items()},
        )

    def to_dict(self) -> dict[str, Any]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Layer:
        layer = cls(
            name=data["name"],
            z_order=int(data["z_order"]),
            visible=bool(data.get("visible", True)),
            opacity=float(data.get("opacity", 1.0)),
        )
        for elem_id, elem_data in data.get("elements", {}).items():
            layer.elements[elem_id] = StageElement.from_dict(elem_data)
        return layer


class Stage:
    """Root visual stage containing ordered layers of visual elements."""

    DEFAULT_LAYERS: tuple[tuple[str, int], ...] = (
        ("background", 0),
        ("characters", 100),
        ("foreground", 200),
        ("ui", 300),
        ("overlay", 400),
    )

    def __init__(self) -> None:
        self._layers: dict[str, Layer] = {
            name: Layer(name=name, z_order=z) for name, z in self.DEFAULT_LAYERS
        }
        self._sorted_cache: list[Layer] | None = None

    @property
    def layers(self) -> dict[str, Layer]:
        return self._layers

    def get_layer(self, name: str) -> Layer | None:
        return self._layers.get(name)

    def get_or_create_layer(self, name: str, z_order: int = 50) -> Layer:
        if name not in self._layers:
            self._layers[name] = Layer(name=name, z_order=z_order)
            self._sorted_cache = None
        return self._layers[name]

    def add_layer(self, layer: Layer) -> None:
        self._layers[layer.name] = layer
        self._sorted_cache = None

    def remove_layer(self, name: str) -> Layer | None:
        layer = self._layers.pop(name, None)
        if layer is not None:
            self._sorted_cache = None
        return layer

    def get_sorted_layers(self) -> list[Layer]:
        if self._sorted_cache is None:
            self._sorted_cache = sorted(self._layers.values(), key=lambda lay: lay.z_order)
        return self._sorted_cache

    def get_element(self, layer_name: str, element_id: str) -> StageElement | None:
        layer = self.get_layer(layer_name)
        return layer.get_element(element_id) if layer is not None else None

    def find_element(self, element_id: str) -> tuple[str, StageElement] | None:
        for layer_name, layer in self._layers.items():
            if (elem := layer.get_element(element_id)) is not None:
                return (layer_name, elem)
        return None

    def clear(self) -> None:
        for layer in self._layers.values():
            layer.clear()
        self._sorted_cache = None

    def clone_with_state_map(self) -> tuple[Stage, dict[int, ElementState]]:
        cloned = Stage()
        cloned._layers.clear()
        state_map: dict[int, ElementState] = {}
        for name, layer in self._layers.items():
            cloned_layer = layer.clone()
            cloned._layers[name] = cloned_layer
            for eid, orig_elem in layer.elements.items():
                state_map[id(orig_elem.state)] = cloned_layer.elements[eid].state
        return cloned, state_map

    def clone(self) -> Stage:
        return self.clone_with_state_map()[0]

    def to_dict(self) -> dict[str, Any]:
        return {"layers": {name: layer.to_dict() for name, layer in self._layers.items()}}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Stage:
        stage = cls()
        for name, layer_data in data.get("layers", {}).items():
            stage._layers[name] = Layer.from_dict(layer_data)
        return stage
