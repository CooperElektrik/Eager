"""Tests for StageCompositor visual composition, transitions, and render lists."""

import pytest

from eager.backends.renderers.null import NullRenderer
from eager.core.types import BLACK, WHITE, Anchor, Vec2
from eager.stage.compositor import StageCompositor


def test_compositor_background_instant_and_crossfade() -> None:
    comp = StageCompositor(1920, 1080)
    # Instant background
    comp.set_background("bg/courtyard", transition="cut")
    items = comp.render_list()
    assert len(items) == 1
    assert items[0].asset_id == "bg/courtyard"
    assert items[0].opacity == 1.0
    assert items[0].layer == "background"

    # Crossfade background transition over 1.0s
    comp.set_background("bg/hall", transition="crossfade", duration=1.0)
    # Advance slightly into crossfade
    comp.update(0.1)
    items_mid = comp.render_list()
    assert len(items_mid) == 2  # courtyard fading out, hall fading in

    # Step to half second total (0.1 + 0.4 = 0.5)
    comp.update(0.4)
    items_half = comp.render_list()
    assert len(items_half) == 2
    # Check that opacity is progressing
    hall_item = next(it for it in items_half if it.asset_id == "bg/hall")
    assert hall_item.opacity == pytest.approx(0.5, abs=0.1)

    # Step to completion
    comp.update(0.6)
    items_done = comp.render_list()
    assert len(items_done) == 1
    assert items_done[0].asset_id == "bg/hall"
    assert items_done[0].opacity == 1.0


def test_compositor_character_show_hide_move() -> None:
    comp = StageCompositor(1920, 1080, ground_y=1000.0)

    # Show Alice at left with fade
    comp.show_character("alice", "happy", position="left", transition="fade", duration=0.4)
    # Initial opacity is 0.0, so render list won't yield invisible item until opacity > 0
    comp.update(0.2)
    items = comp.render_list()
    assert len(items) == 1
    assert items[0].asset_id == "alice/happy"
    assert items[0].x == pytest.approx(480.0)
    assert items[0].y == pytest.approx(1000.0)
    assert items[0].opacity == pytest.approx(0.5, abs=0.1)

    # Complete fade
    comp.update(0.3)
    items = comp.render_list()
    assert items[0].opacity == 1.0

    # Expression change
    success = comp.set_expression("alice", "angry")
    assert success is True
    assert comp.render_list()[0].asset_id == "alice/angry"

    # Move Alice to right over 0.5s
    comp.move_character("alice", "right", duration=0.5)
    comp.update(0.25)
    item_moving = comp.render_list()[0]
    assert 480.0 < item_moving.x < 1440.0

    comp.update(0.3)
    item_arrived = comp.render_list()[0]
    assert item_arrived.x == pytest.approx(1440.0)

    # Hide Alice
    comp.hide_character("alice", transition="fade", duration=0.2)
    comp.update(0.3)
    assert len(comp.render_list()) == 0


def test_compositor_camera_shake_exemption() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/space", transition="cut")
    comp.show_character("bob", "normal", position="center", transition="cut")
    comp.show_element("ui", "dialogue_box", "ui/box", position=Vec2(960.0, 900.0))

    # Trigger camera shake
    comp.shake(intensity=2.0, duration=0.5)
    comp.update(0.05)  # advance into shake

    assert comp.shake_offset != Vec2(0.0, 0.0)

    items = {it.layer: it for it in comp.render_list()}
    # Background and Character layers should be offset by camera shake
    assert items["background"].x == pytest.approx(comp.shake_offset.x)
    assert items["characters"].x == pytest.approx(960.0 + comp.shake_offset.x)

    # UI layer must be exempt from shake
    assert items["ui"].x == pytest.approx(960.0)
    assert items["ui"].y == pytest.approx(900.0)

    # Update past shake duration -> shake returns to 0
    comp.update(0.6)
    assert comp.shake_offset == Vec2(0.0, 0.0)


def test_compositor_fade_and_flash() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/night", transition="cut")

    # Fade out to black over 1.0s
    comp.fade_out(duration=1.0)
    comp.update(0.5)
    items = comp.render_list()
    overlay_item = next(it for it in items if it.layer == "overlay")
    assert overlay_item.tint == BLACK
    assert overlay_item.opacity == pytest.approx(0.5, abs=0.1)

    comp.update(0.6)
    items_done = comp.render_list()
    overlay_full = next(it for it in items_done if it.layer == "overlay")
    assert overlay_full.opacity == pytest.approx(1.0)


def test_compositor_save_and_load_state() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/garden", transition="cut")
    comp.show_character("alice", "smile", position="left", transition="cut")
    comp.show_character("bob", "thinking", position="right", transition="cut")

    snapshot = comp.save_state()
    assert "stage" in snapshot
    assert snapshot["virtual_width"] == 1920

    # Wipe stage
    comp.clear()
    assert len(comp.render_list()) == 0

    # Restore stage
    comp.load_state(snapshot)
    items = comp.render_list()
    assert len(items) == 3
    asset_ids = {it.asset_id for it in items}
    assert asset_ids == {"bg/garden", "alice/smile", "bob/thinking"}


def test_compositor_background_slide_transitions() -> None:
    """Verify slide transitions on set_background move position with full opacity."""
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/garden", transition="cut")

    # Slide left transition (incoming enters from right, old slides to left)
    comp.set_background("bg/hall", transition="slide_left", duration=0.5)
    items_start = comp.render_list()
    assert len(items_start) == 2
    incoming = next(it for it in items_start if it.asset_id == "bg/hall")
    old = next(it for it in items_start if it.asset_id == "bg/garden")
    assert incoming.opacity == 1.0
    assert old.opacity == 1.0
    assert incoming.x == pytest.approx(1920.0)
    assert old.x == pytest.approx(0.0)

    # Halfway through slide
    comp.update(0.25)
    items_mid = comp.render_list()
    incoming_mid = next(it for it in items_mid if it.asset_id == "bg/hall")
    old_mid = next(it for it in items_mid if it.asset_id == "bg/garden")
    assert incoming_mid.x < 1920.0 and incoming_mid.x > 0.0
    assert old_mid.x < 0.0

    # Finish transition
    comp.update(0.3)
    items_end = comp.render_list()
    assert len(items_end) == 1
    assert items_end[0].asset_id == "bg/hall"
    assert items_end[0].x == pytest.approx(0.0)
    assert items_end[0].opacity == 1.0

    # Slide right transition
    comp.set_background("bg/shrine", transition="slide_right", duration=0.4)
    items_right = comp.render_list()
    incoming_right = next(it for it in items_right if it.asset_id == "bg/shrine")
    assert incoming_right.x == pytest.approx(-1920.0)
    assert incoming_right.opacity == 1.0

    comp.update(0.5)
    assert len(comp.render_list()) == 1
    assert comp.render_list()[0].asset_id == "bg/shrine"

    # Slide up transition
    comp.set_background("bg/sky", transition="slide_up", duration=0.4)
    incoming_up = next(it for it in comp.render_list() if it.asset_id == "bg/sky")
    assert incoming_up.y == pytest.approx(1080.0)

    comp.update(0.5)
    assert len(comp.render_list()) == 1
    assert comp.render_list()[0].asset_id == "bg/sky"

    # Slide down transition
    comp.set_background("bg/basement", transition="slide_down", duration=0.4)
    incoming_down = next(it for it in comp.render_list() if it.asset_id == "bg/basement")
    assert incoming_down.y == pytest.approx(-1080.0)

    comp.update(0.5)
    assert len(comp.render_list()) == 1
    assert comp.render_list()[0].asset_id == "bg/basement"


def test_compositor_character_reshow_with_slide() -> None:
    """Verify re-showing an existing character honors slide transitions."""
    comp = StageCompositor(1920, 1080, ground_y=1000.0)
    comp.show_character("alice", "happy", position="center", transition="cut")
    initial_items = comp.render_list()
    assert len(initial_items) == 1
    assert initial_items[0].x == pytest.approx(960.0)

    # Re-show alice with slide_right to right position
    # target_pos for right is x=1440.0. slide_right starts at target_pos - (300, 0) = 1140.0
    comp.show_character("alice", "sad", position="right", transition="slide_right", duration=0.5)
    comp.update(0.01)
    items = comp.render_list()
    alice = next(it for it in items if "alice" in it.asset_id)
    assert alice.asset_id == "alice/sad"
    # Should be sliding towards 1440.0 from 1140.0
    assert 1140.0 <= alice.x < 1440.0

    # Complete transition
    comp.update(0.6)
    items_done = comp.render_list()
    alice_done = next(it for it in items_done if "alice" in it.asset_id)
    assert alice_done.x == pytest.approx(1440.0)
    assert alice_done.opacity == 1.0

    # Re-show with slide_left
    # target_pos for left is x=480.0. slide_left starts at target_pos + (300, 0) = 780.0
    comp.show_character(
        "alice", "surprised", position="left", transition="slide_left", duration=0.5
    )
    comp.update(0.01)
    items_left = comp.render_list()
    alice_left = next(it for it in items_left if "alice" in it.asset_id)
    assert alice_left.asset_id == "alice/surprised"
    assert 480.0 < alice_left.x <= 780.0

    comp.update(0.6)
    items_left_done = comp.render_list()
    alice_left_done = next(it for it in items_left_done if "alice" in it.asset_id)
    assert alice_left_done.x == pytest.approx(480.0)


def test_compositor_save_state_flushes_active_fade_and_crossfade() -> None:
    """Verify save_state snaps active tweens so checkpoints do not store opacity 0.0 or pending transitions."""
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/garden", transition="cut")

    # Start a fade-in show_character with duration 0.5 without ticking update()
    comp.show_character("alice", "happy", position="center", transition="fade", duration=0.5)

    # Crossfade background to bg/hall without ticking update()
    comp.set_background("bg/hall", transition="dissolve", duration=0.5)

    assert comp.timeline.active_count > 0

    # save_state() snapshots settled state while preserving live active animations
    snapshot = comp.save_state()
    assert comp.timeline.active_count > 0

    # Clear and restore snapshot
    comp.clear()
    assert len(comp.render_list()) == 0

    comp.load_state(snapshot)
    items = comp.render_list()
    asset_ids = {it.asset_id for it in items}
    assert "alice/happy" in asset_ids
    assert "bg/hall" in asset_ids
    assert "bg/garden" not in asset_ids  # old background was cleaned up

    alice_item = next(it for it in items if it.asset_id == "alice/happy")
    assert alice_item.opacity == pytest.approx(1.0)

    # finish_animations flushes active tweens on the live compositor
    comp.fade_out(duration=0.5)
    assert comp.timeline.active_count > 0
    comp.finish_animations()
    assert comp.timeline.active_count == 0


def test_opacity_culling_boundaries() -> None:
    """Verify strict opacity culling: opacity <= 0 is culled, > 0 is preserved."""
    comp = StageCompositor(1920, 1080)
    backend = NullRenderer()

    comp.show_character("actor_zero", "idle", position="center", transition="cut")
    comp.show_character("actor_tiny", "idle", position="center", transition="cut")
    comp.show_character("actor_full", "idle", position="center", transition="cut")

    e_zero = comp.stage.get_element("characters", "actor_zero")
    e_tiny = comp.stage.get_element("characters", "actor_tiny")
    e_full = comp.stage.get_element("characters", "actor_full")

    assert e_zero is not None and e_tiny is not None and e_full is not None
    e_zero.state.opacity = 0.0
    e_tiny.state.opacity = 0.001
    e_full.state.opacity = 1.0

    backend.render_compositor(comp, 1280, 720)
    rendered_assets = [it.asset_id for it in backend.last_frame]

    assert not any("actor_zero" in a for a in rendered_assets)
    assert any("actor_tiny" in a for a in rendered_assets)
    assert any("actor_full" in a for a in rendered_assets)


def test_compositor_overlapping_transitions_and_z_cache() -> None:
    comp = StageCompositor(1920, 1080)

    # Overlapping smooth backgrounds should not delete the newer incoming background
    comp.set_background("bg/a", transition="crossfade", duration=1.0)
    comp.timeline.update(0.2)
    comp.set_background("bg/b", transition="crossfade", duration=1.0)
    comp.timeline.update(1.1)

    bg_layer = comp.stage.get_layer("background")
    assert bg_layer is not None
    main_bg = bg_layer.get_element("bg_main")
    assert main_bg is not None
    assert main_bg.asset_id == "bg/b"
    assert bg_layer.get_element("bg_incoming") is None

    # clear_background followed by set_background should not wipe the new background
    comp.clear_background(transition="fade", duration=1.0)
    comp.set_background("bg/c", transition="cut")
    comp.timeline.update(1.1)
    main_bg = bg_layer.get_element("bg_main")
    assert main_bg is not None
    assert main_bg.asset_id == "bg/c"

    # show_element after hide_element cancels removal tween and invalidates z-sort cache
    comp.show_element("foreground", "prop_a", "a.png", z_index=10, duration=0.0)
    comp.show_element("foreground", "prop_b", "b.png", z_index=20, duration=0.0)
    fg = comp.stage.get_layer("foreground")
    assert fg is not None
    assert [e.element_id for e in fg.get_sorted_elements()] == ["prop_a", "prop_b"]

    comp.hide_element("foreground", "prop_a", duration=1.0)
    comp.show_element("foreground", "prop_a", "a.png", z_index=30, duration=0.0)
    comp.timeline.update(1.1)
    assert fg.get_element("prop_a") is not None
    assert [e.element_id for e in fg.get_sorted_elements()] == ["prop_b", "prop_a"]


def test_fade_in_with_custom_color() -> None:
    """fade_in should support custom colors (e.g. white fade-in from flash)."""
    comp = StageCompositor(1920, 1080)
    comp.fade_in(duration=0.4, color=WHITE)

    items = comp.render_list()
    assert len(items) == 1
    assert items[0].asset_id == "__builtin_color_rect__"
    assert items[0].tint == WHITE
    assert items[0].opacity == pytest.approx(1.0)

    comp.update(0.2)
    items_mid = comp.render_list()
    assert len(items_mid) == 1
    assert items_mid[0].opacity == pytest.approx(0.5)

    comp.update(0.2)
    assert len(comp.render_list()) == 0


def test_overlay_scale_produces_stage_sized_coverage() -> None:
    """1x1 color rect scaled by stage dimensions produces full stage coverage."""
    comp = StageCompositor(1920, 1080)
    comp.flash(duration=1.0)

    items = comp.render_list()
    assert len(items) == 1
    item = items[0]
    assert item.asset_id == "__builtin_color_rect__"
    assert item.scale_x == 1920.0
    assert item.scale_y == 1080.0
    assert item.anchor == Anchor.TOP_LEFT
    assert item.x == 0.0
    assert item.y == 0.0


def test_camera_rig_and_transitions() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg_room", transition="wipe_left", duration=0.5)
    comp.step(0.6)
    comp.set_background("bg_yard", transition="iris", duration=0.5)
    comp.step(0.6)

    comp.set_camera(x=100.0, y=50.0, zoom=1.5, duration=0.4)
    comp.step(0.5)
    assert comp.camera_x == 100.0
    assert comp.camera_zoom == 1.5

    items = comp.render_list()
    assert len(items) == 1
    assert items[0].scale_x == 1.5

    saved = comp.save_state()
    comp2 = StageCompositor(1920, 1080)
    comp2.load_state(saved)
    assert comp2.camera_x == 100.0
    assert comp2.camera_zoom == 1.5


def test_camera_partial_tween_preserves_inflight_pan() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_camera(x=200.0, duration=1.0)
    comp.step(0.5)
    # Starting a zoom-only tween mid-pan should not cancel the active camera_x tween
    comp.set_camera(zoom=1.5, duration=0.5)
    comp.step(0.6)
    assert comp.camera_x == 200.0
    assert comp.camera_zoom == 1.5


def test_save_state_resets_iris_bg_incoming_geometry() -> None:
    from eager.core.types import Anchor

    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/old", duration=0.0)
    comp.set_background("bg/new", transition="iris", duration=1.0)
    comp.step(0.25)

    saved = comp.save_state()
    bg_main = saved["stage"]["layers"]["background"]["elements"]["bg_main"]
    st = bg_main["state"]
    assert st["position"] == {"x": 0.0, "y": 0.0}
    assert st["anchor"] == Anchor.TOP_LEFT.value
    assert st["scale"] == {"x": 1.0, "y": 1.0}


def test_interrupt_promote_resets_scale_and_anchor_iris_and_wipe() -> None:
    """I10: interrupting an iris/wipe incoming bg promotes it with scale/anchor reset."""
    for trans in ("iris", "wipe_left", "wipe_right"):
        comp = StageCompositor(1920, 1080)
        comp.set_background("bg/old", duration=0.0)
        comp.set_background("bg/incoming", transition=trans, duration=1.0)
        comp.step(0.25)  # mid-flight: iris scale ~0.3 / center anchor, wipe scale x < 1

        bg_layer = comp.stage.get_layer("background")
        assert bg_layer is not None
        incoming = bg_layer.get_element("bg_incoming")
        assert incoming is not None, trans
        # sanity: mid-flight geometry is not yet the settled bg geometry
        assert incoming.state.scale != Vec2(1.0, 1.0) or incoming.state.anchor != Anchor.TOP_LEFT or incoming.state.position != Vec2(0.0, 0.0)

        # Interrupt with a new transition: incoming must be promoted to bg_main
        # with scale and anchor reset (mirroring PromoteBackground.apply).
        comp.set_background("bg/new", transition="crossfade", duration=1.0)
        main = bg_layer.get_element("bg_main")
        assert main is not None, trans
        assert main.asset_id == "bg/incoming"
        assert main.state.scale == Vec2(1.0, 1.0)
        assert main.state.anchor == Anchor.TOP_LEFT
        assert main.state.position == Vec2(0.0, 0.0)
        assert main.state.opacity == 1.0
        assert main.state.z_index == 0


def test_clear_layer_cancels_pending_remove_element() -> None:
    """I2 (compositor level): clear_layer cancels tweens before clearing."""
    comp = StageCompositor(1920, 1080)
    comp.show_character("alice", "happy", position="center", transition="cut", duration=0.0)
    comp.hide_character("alice", transition="fade", duration=1.0)
    assert comp.clear_layer("characters") is True
    comp.show_character("alice", "happy", position="center", transition="cut", duration=0.0)
    comp.step(1.1)
    char_layer = comp.stage.get_layer("characters")
    assert char_layer is not None
    assert char_layer.get_element("alice") is not None
    assert comp.clear_layer("no_such_layer") is False


def test_clone_and_flush_save_state_mid_transitions() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg/old", duration=0.0)
    comp.set_background("bg/new", transition="slide_left", duration=1.0)
    comp.show_character("alice", "happy", transition="cut", duration=0.0)
    comp.hide_character("alice", transition="fade", duration=1.0)
    comp.fade_in(duration=1.0)
    comp.set_camera(x=120.0, zoom=1.25, duration=1.0)
    comp.step(0.25)

    saved = comp.save_state()
    # Live state must still have active tweens and in-flight elements
    assert comp.timeline.has_tweens()
    bg_layer = comp.stage.get_layer("background")
    assert bg_layer is not None
    assert bg_layer.get_element("bg_incoming") is not None

    # Snapshot must match finish_animations() state
    comp.finish_animations()
    assert saved == comp.save_state()


def test_timeline_iter_tweens_public_accessor() -> None:
    """C4: live tweens are reachable via iter_tweens() without poking _tweens."""
    comp = StageCompositor(1920, 1080)
    comp.show_character("alice", "happy", transition="fade", duration=1.0)
    comp.set_camera(x=120.0, duration=1.0)

    tweens = list(comp.timeline.iter_tweens())
    assert {tw.property_name for tw in tweens} == {"opacity", "camera_x"}
    # The pre-existing summary accessor keeps its dict shape.
    summaries = comp.timeline.active_tweens()
    assert summaries and all(isinstance(s, dict) and "property" in s for s in summaries)

    # save_state (which consumes iter_tweens) still settles tweens/camera.
    saved = comp.save_state()
    assert saved["camera"]["x"] == pytest.approx(120.0)
