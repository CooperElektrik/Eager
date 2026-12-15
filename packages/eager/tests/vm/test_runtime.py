"""Unit tests for story runtime execution: VM flow, choices, subroutines, and expressions."""

from __future__ import annotations

import pytest

import eager.script
from eager.core.events import (
    AppendEvent,
    ChoicePromptEvent,
    DialogueEvent,
    FreshBoxEvent,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
    TextInputPromptEvent,
)
from eager.core.storage import PersistentData
from eager.script import parse, parse_graph, to_graph
from eager.vm import StoryRuntimeError, StoryVM

LINEAR_SCRIPT = """
## Intro --- intro
The sun rises over the quiet hills.
- The morning mist slowly clears.
/ A rooster crows in the distance.
Hero: Time to begin our adventure.
> forest

## Forest --- forest
Dense trees shade the path ahead.
Hero (determined): Let's keep moving.
"""

CHOICE_SCRIPT = """
## Crossroads --- crossroads
Narrator: Two paths diverge before you.
? Take the mountain pass (mountain)
? Walk through the dark valley (valley)

## Mountain Pass --- mountain
Narrator: The air is crisp and cold.
> finish

## Dark Valley --- valley
Narrator: Shadows stretch long across the canyon.
> finish

## Finished --- finish
Narrator: Journey complete.
"""

INLINE_CHOICE_SCRIPT = """
@default gold = 10

## Tavern --- tavern
Bartender: What will it be?
? Order an ale
    $ gold -= 3
    Bartender: Coming right up.
? Ask for water
    Bartender: Suit yourself.
Bartender: Anything else?
> nightfall

## Nightfall --- nightfall
Narrator: The night deepens.
"""

JUMP_INLINE_SCRIPT = """
## Crossroads --- crossroads
? Take the shortcut
    Narrator: You duck through the alley.
    > arrive
Narrator: Reached only when the block falls through.

## Arrive --- arrive
Narrator: You arrive early.
"""

SUBROUTINE_SCRIPT = """
## Main --- main
Hero: Preparing to investigate.
>> sub_inspect
Hero: Investigation concluded.
> final

## Sub Inspect --- sub_inspect
Narrator: Inspecting ancient relic.
>> sub_nested
Narrator: Relic inspection finished.
<<

## Sub Nested --- sub_nested
Narrator: Found hidden engravings!
<<

## Final --- final
Narrator: The story ends.
"""


# ---------------------------------------------------------------------------
# Linear Flow and Visited Scenes
# ---------------------------------------------------------------------------


def test_linear_execution_flow() -> None:
    graph = eager.script.parse_graph(LINEAR_SCRIPT)
    vm = StoryVM(graph)
    events = []
    while not vm.is_ended:
        event = vm.step()
        if event is not None:
            events.append(event)

    # 1. SceneEnterEvent for intro
    assert isinstance(events[0], SceneEnterEvent)
    assert events[0].scene_id == "intro"

    # 2. NarrationEvent
    assert isinstance(events[1], NarrationEvent)
    assert "The sun rises" in events[1].text

    # 3. AppendEvent
    assert isinstance(events[2], AppendEvent)
    assert "The morning mist" in events[2].text

    # 4. FreshBoxEvent
    assert isinstance(events[3], FreshBoxEvent)
    assert "A rooster crows" in events[3].text

    # 5. DialogueEvent
    assert isinstance(events[4], DialogueEvent)
    assert events[4].speaker == "Hero"
    assert events[4].text == "Time to begin our adventure."
    assert events[4].emotion is None

    # 6. SceneExitEvent (jump)
    assert isinstance(events[5], SceneExitEvent)
    assert events[5].transition_kind == "jump"
    assert events[5].target == "forest"

    # 7. SceneEnterEvent for forest
    assert isinstance(events[6], SceneEnterEvent)
    assert events[6].scene_id == "forest"

    # 8. Narration in forest
    assert isinstance(events[7], NarrationEvent)

    # 9. Dialogue with emotion
    assert isinstance(events[8], DialogueEvent)
    assert events[8].emotion == "determined"

    # 10. StoryEndEvent
    assert isinstance(events[9], StoryEndEvent)
    assert events[9].reason == "terminal"
    assert vm.is_ended
    assert vm.visited_scenes == {"intro", "forest"}


def test_empty_graph_handling() -> None:
    empty_graph = eager.script.to_graph([])
    vm = StoryVM(empty_graph)
    assert vm.current_scene_id is None
    event = vm.step()
    assert isinstance(event, StoryEndEvent)
    assert event.reason == "no_entry"
    assert vm.is_ended


# ---------------------------------------------------------------------------
# Branching and Choice Handling
# ---------------------------------------------------------------------------


def test_branching_selection_numeric() -> None:
    graph = eager.script.parse_graph(CHOICE_SCRIPT)
    vm = StoryVM(graph)

    # Step until choice prompt
    prompt = None
    while not vm.is_ended:
        event = vm.step()
        if isinstance(event, ChoicePromptEvent):
            prompt = event
            break

    assert isinstance(prompt, ChoicePromptEvent)
    assert len(prompt.options) == 2
    assert prompt.options[0].text == "Take the mountain pass"
    assert prompt.options[0].target == "mountain"
    assert prompt.options[1].text == "Walk through the dark valley"
    assert prompt.options[1].target == "valley"

    # Calling step() again while choice is pending returns the prompt without advancing
    repeat_event = vm.step()
    assert repeat_event == prompt

    # Select choice 1 (valley)
    vm.choose(1)
    assert vm.pending_choice is None

    # Next event should enter valley scene
    next_event = vm.step()
    assert isinstance(next_event, SceneEnterEvent)
    assert next_event.scene_id == "valley"


def test_branching_selection_by_target_id() -> None:
    graph = eager.script.parse_graph(CHOICE_SCRIPT)
    vm = StoryVM(graph)

    while not vm.is_ended:
        event = vm.step()
        if isinstance(event, ChoicePromptEvent):
            break

    vm.choose("mountain")
    next_event = vm.step()
    assert isinstance(next_event, SceneEnterEvent)
    assert next_event.scene_id == "mountain"


def test_invalid_choice_raises_error() -> None:
    graph = eager.script.parse_graph(CHOICE_SCRIPT)
    vm = StoryVM(graph)
    while not vm.is_ended:
        event = vm.step()
        if isinstance(event, ChoicePromptEvent):
            break

    with pytest.raises(StoryRuntimeError):
        vm.choose(99)  # Index out of bounds

    with pytest.raises(StoryRuntimeError):
        vm.choose("non_existent_target")


def test_choose_without_pending_choice_raises_error() -> None:
    graph = eager.script.parse_graph(CHOICE_SCRIPT)
    vm = StoryVM(graph)
    # At start, no choice prompt active
    with pytest.raises(StoryRuntimeError):
        vm.choose(0)


# ---------------------------------------------------------------------------
# Inline Choice Blocks
# ---------------------------------------------------------------------------


def _run_inline(script: str, choice: int = 0) -> tuple[StoryVM, list[object]]:
    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph)
    events: list[object] = []
    while not vm.is_ended:
        event = vm.step()
        if event is None:
            break
        events.append(event)
        if isinstance(event, ChoicePromptEvent):
            vm.choose(choice)
    return vm, events


def test_inline_block_executes_then_resumes_scene() -> None:
    vm, events = _run_inline(INLINE_CHOICE_SCRIPT, choice=0)

    texts = [e.text for e in events if isinstance(e, DialogueEvent)]
    assert texts == ["What will it be?", "Coming right up.", "Anything else?", "The night deepens."]
    assert vm.get_variable("gold") == 7

    entered = [e.scene_id for e in events if isinstance(e, SceneEnterEvent)]
    assert "tavern__anon_1" in entered

    returns = [e for e in events if isinstance(e, SceneExitEvent) and e.transition_kind == "return"]
    assert any(r.target == "tavern" for r in returns)

    assert isinstance(events[-1], StoryEndEvent)
    assert events[-1].scene_id == "nightfall"


def test_nested_inline_blocks() -> None:
    script = """
## Hub --- hub
? Outer reaction
    Narrator: outer start
    ? Inner reaction
        Narrator: inner beat
    Narrator: outer end
Narrator: hub end
"""
    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph)
    texts: list[str] = []
    while not vm.is_ended:
        event = vm.step()
        if event is None:
            break
        if isinstance(event, DialogueEvent):
            texts.append(event.text)
        if isinstance(event, ChoicePromptEvent):
            vm.choose(0)
    assert texts == ["outer start", "inner beat", "outer end", "hub end"]


def test_inline_option_with_condition() -> None:
    script = """
@default has_key = False
## Door --- door
? Pick the lock if has_key
    $ picked = True
    Narrator: The lock clicks open.
? Knock
    $ knocked = True
    Narrator: You knock politely.
"""
    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph)
    vm.step()  # SceneEnter
    prompt = vm.step()  # ChoicePrompt
    assert isinstance(prompt, ChoicePromptEvent)
    assert not prompt.options[0].enabled
    assert prompt.options[1].enabled

    with pytest.raises(StoryRuntimeError):
        vm.choose(0)

    vm.choose(1)
    while not vm.is_ended:
        if vm.step() is None:
            break
    assert vm.get_variable("knocked") is True
    assert vm.get_variable("picked") is None


def test_nested_inline_jump_abandons_all_inline_frames() -> None:
    script = """
## Main --- main
Narrator: main start
? Option A
    Narrator: in A
    ? Option B
        Narrator: in B
        > final_scene
    Narrator: after B in A
Narrator: main end

## FinalScene --- final_scene
Narrator: in final scene
"""
    _vm, events = _run_inline(script, choice=0)
    texts = [e.text for e in events if isinstance(e, DialogueEvent)]
    assert texts == ["main start", "in A", "in B", "in final scene"]
    assert "main end" not in texts
    assert "after B in A" not in texts


def test_choice_inside_inline_targeting_named_scene_abandons_inline_frames() -> None:
    script = """
## Main --- main
Narrator: main start
? Option A
    Narrator: in A
    ? Go away (final_scene)
Narrator: main end

## FinalScene --- final_scene
Narrator: in final scene
"""
    _vm, events = _run_inline(script, choice=0)
    texts = [e.text for e in events if isinstance(e, DialogueEvent)]
    assert texts == ["main start", "in A", "in final scene"]
    assert "main end" not in texts


# ---------------------------------------------------------------------------
# Logic, Variables, Conditionals, and Expressions
# ---------------------------------------------------------------------------


def test_variable_default_and_mutation() -> None:
    script = """
@default affinity = 0
@default player_name = "Alex"

## Start --- start
Narrator: Hello, [player_name]!
$ affinity += 10
$ player_name = "Alexander"
Narrator: Now named [player_name] with affinity [affinity].
"""
    graph = parse_graph(script)
    vm = StoryVM(graph)

    ev = vm.step()  # SceneEnter
    assert isinstance(ev, SceneEnterEvent)
    assert ev.type == "scene_enter"

    ev = vm.step()  # Narration
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Hello, Alex!"

    ev = vm.step()  # Narration after $ mutations
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Now named Alexander with affinity 10."
    assert vm.get_variable("affinity") == 10
    assert vm.get_variable("player_name") == "Alexander"


def test_conditional_if_elif_else_branching() -> None:
    script = """
@default score = 15

## Scene --- scene
@if score > 20
Narrator: High score!
@elif score > 10
Narrator: Medium score!
@else
Narrator: Low score!
@end
Narrator: End of evaluation.
"""
    graph = parse_graph(script)
    vm = StoryVM(graph)
    vm.step()  # SceneEnter

    ev = vm.step()  # Medium score!
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Medium score!"

    ev = vm.step()  # End of evaluation.
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "End of evaluation."


def test_escaped_brackets_and_nested_expressions() -> None:
    script = """
@default x = 5

## Scene --- scene
Narrator: Escaped [[bracket]] and value [x].
"""
    graph = parse_graph(script)
    vm = StoryVM(graph)
    vm.step()
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Escaped [bracket] and value 5."


def test_private_attribute_blocking_in_interpolation() -> None:
    script = """
## Scene --- scene
Narrator: Secret is [persistent.__class__], [persistent._data], and [_private].
"""
    graph = parse_graph(script)
    vm = StoryVM(graph)
    vm.set_variable("persistent", PersistentData())
    vm.set_variable("_private", "secret_leak")
    vm.step()  # SceneEnter
    ev = vm.step()  # Narration
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Secret is [persistent.__class__], [persistent._data], and [_private]."


# ---------------------------------------------------------------------------
# Subroutine Execution
# ---------------------------------------------------------------------------


def test_nested_subroutine_call_stack() -> None:
    graph = eager.script.parse_graph(SUBROUTINE_SCRIPT)
    vm = StoryVM(graph)
    events = []

    while not vm.is_ended:
        event = vm.step()
        if event is not None:
            events.append(event)

    # Trace scene transitions
    enter_scenes = [e.scene_id for e in events if isinstance(e, SceneEnterEvent)]
    assert enter_scenes == ["main", "sub_inspect", "sub_nested", "final"]

    # Check call events
    calls = [e for e in events if isinstance(e, SceneExitEvent) and e.transition_kind == "call"]
    assert len(calls) == 2
    assert calls[0].scene_id == "main"
    assert calls[0].target == "sub_inspect"
    assert calls[1].scene_id == "sub_inspect"
    assert calls[1].target == "sub_nested"

    # Check return events
    returns = [e for e in events if isinstance(e, SceneExitEvent) and e.transition_kind == "return"]
    assert len(returns) == 2
    assert returns[0].scene_id == "sub_nested"
    assert returns[0].target == "sub_inspect"
    assert returns[1].scene_id == "sub_inspect"
    assert returns[1].target == "main"

    # Check dialogue beats order
    hero_dialogues = [
        e.text for e in events if isinstance(e, DialogueEvent) and e.speaker == "Hero"
    ]
    assert hero_dialogues == [
        "Preparing to investigate.",
        "Investigation concluded.",
    ]

    # End event
    last_event = events[-1]
    assert isinstance(last_event, StoryEndEvent)
    assert last_event.reason == "terminal"


def test_vm_executes_preamble_hooks_once_at_start() -> None:
    from eager.core.events import HookEvent, SceneEnterEvent

    script = """~ scene_bg intro bg_park
~ speaker_highlight on

## Intro --- intro
Hello world.
<<
"""
    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph)

    ev1 = vm.step()
    assert isinstance(ev1, HookEvent)
    assert ev1.hook_name == "scene_bg"
    assert ev1.args == "intro bg_park"

    ev2 = vm.step()
    assert isinstance(ev2, HookEvent)
    assert ev2.hook_name == "speaker_highlight"
    assert ev2.args == "on"

    ev3 = vm.step()
    assert isinstance(ev3, SceneEnterEvent)
    assert ev3.scene_id == "intro"

    # Save + restore should not replay preamble hooks
    snap = vm.save()
    vm2 = StoryVM(graph, initial_state=snap)
    ev4 = vm2.step()
    assert not isinstance(ev4, HookEvent)


def test_seen_builtin_persists_across_playthroughs() -> None:
    from eager.core.storage import PersistentData

    script = """
## Start --- start
@if seen('ending')
  Already saw ending!
@else
  First time here.
@end
> ending

## Ending --- ending
The end.
<<
"""
    graph = eager.script.parse_graph(script)
    persistent = PersistentData()

    # First playthrough: ending not seen yet
    vm1 = StoryVM(graph, persistent=persistent)
    ev1 = vm1.step()
    assert isinstance(ev1, SceneEnterEvent)
    ev2 = vm1.step()
    assert getattr(ev2, "text", None) == "First time here."
    # Advance into ending
    while vm1.step() is not None:
        pass

    # Second playthrough with same PersistentData: ending is now seen
    vm2 = StoryVM(graph, persistent=persistent)
    vm2.step()  # SceneEnterEvent
    ev_second = vm2.step()
    assert getattr(ev_second, "text", None) == "Already saw ending!"


def test_choices_nested_inside_conditionals() -> None:
    script = """
@default player_class = "mage"
## GuildHall --- guild
@if player_class == "warrior"
    ? Train swordsmanship (sword)
    ? Train shield defense (shield)
@else
    ? Study ancient spells (spells)
    ? Brew potions (potions)
@end

## Spells --- spells
Casting arcane arts.

## Potions --- potions
Brewing elixirs.
"""
    graph = parse_graph(script)
    vm = StoryVM(graph)
    vm.step()  # enter
    prompt = vm.step()
    assert isinstance(prompt, ChoicePromptEvent)
    assert len(prompt.options) == 2
    assert prompt.options[0].text == "Study ancient spells"
    assert prompt.options[1].text == "Brew potions"
    vm.choose(0)
    assert vm.current_scene_id == "spells"


def test_subroutine_called_from_inline_choice() -> None:
    script = """
## Crossroads --- crossroads
? Seek blessing
    >> priest_blessing
    Alice: We are now blessed!
? Proceed without blessing
    Alice: Moving on.

Alice: Journey continues.

## Blessing --- priest_blessing
Priest: May the light guide you.
<<
"""
    graph = parse_graph(script)
    vm = StoryVM(graph)
    vm.step()  # enter
    vm.step()  # choice
    vm.choose(0)  # pick inline choice that calls subroutine

    dialogues = []
    while not vm.is_ended:
        ev = vm.step()
        if isinstance(ev, DialogueEvent):
            dialogues.append(f"{ev.speaker}: {ev.text}")
    assert dialogues == [
        "Priest: May the light guide you.",
        "Alice: We are now blessed!",
        "Alice: Journey continues.",
    ]


def test_vm_eval_env_does_not_overwrite_user_vars_and_case_insensitive_chars() -> None:
    script = (
        '@character Alice "Alice Wonderland"\n'
        "@default visited = False\n"
        "## Start --- start\n"
        "@if visited\n"
        "alice: Was visited\n"
        "@else\n"
        "alice: Not visited\n"
        "@end\n"
    )
    graph = to_graph(parse(script))
    assert "alice" in graph.characters
    vm = StoryVM(graph)
    vm.step()  # SceneEnterEvent
    ev = vm.step()
    assert ev is not None
    assert getattr(ev, "speaker", None) == "Alice Wonderland"
    assert getattr(ev, "text", None) == "Not visited"


def test_vm_set_zero_division_and_invalid_targets() -> None:
    graph_div = to_graph(parse("@default x = 10\n## Start --- start\n$ x /= 0\nHi\n"))
    vm_div = StoryVM(graph_div)
    vm_div.step()
    with pytest.raises(StoryRuntimeError, match="Error executing"):
        vm_div.step()

    graph_dot = to_graph(parse("## Start --- start\n$ foo.bar = 1\nHi\n"))
    vm_dot = StoryVM(graph_dot)
    vm_dot.step()
    with pytest.raises(StoryRuntimeError, match="Invalid variable target"):
        vm_dot.step()

    graph_priv = to_graph(parse("## Start --- start\n$ persistent._seen_scenes = []\nHi\n"))
    vm_priv = StoryVM(graph_priv)
    vm_priv.step()
    with pytest.raises(StoryRuntimeError, match="Invalid persistent variable target"):
        vm_priv.step()


def test_vm_computed_vars_eval_interpolation_and_readonly() -> None:
    graph = parse_graph(
        """
## Start --- start
@if party_alive and "rusty_key" in inventory
    Narrator: [party.leader] has [party_hp] HP.
@end
"""
    )
    hp = 45
    vm = StoryVM(graph)
    vm.bind_computed("party_hp", lambda: hp)
    vm.bind_computed("party_alive", lambda: hp > 0)
    vm.bind_computed("inventory", lambda: ["rusty_key", "potion"])
    vm.bind_computed("party", lambda: {"leader": "Aria"})

    _ = vm.step()  # SceneEnterEvent
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Aria has 45 HP."

    with pytest.raises(StoryRuntimeError, match="read-only"):
        vm.set_variable("party_hp", 999)

    snap = vm.save()
    assert "party_hp" not in snap.variables
    assert "inventory" not in snap.variables

    with pytest.raises(ValueError, match="reserved"):
        vm.bind_computed("persistent", dict)


def test_expr_builtins_and_reserved_computed_names_parity() -> None:
    from eager.script.expr import BUILTIN_EXPR_FUNCTION_NAMES
    from eager.script.tokens import _BUILTIN_FUNCS
    from eager.vm.runtime import _RESERVED_COMPUTED_NAMES

    assert set(_BUILTIN_FUNCS) == set(BUILTIN_EXPR_FUNCTION_NAMES)
    assert set(BUILTIN_EXPR_FUNCTION_NAMES).issubset(set(_RESERVED_COMPUTED_NAMES))


def test_vm_load_restores_visited_and_rng_before_applying_defaults() -> None:
    g1 = parse_graph("## Start --- start\nHi\n## Next --- next\nBye\n")
    vm1 = StoryVM(g1, rng_seed=12345)
    vm1.step()  # enters start
    snap = vm1.save()

    g2 = parse_graph(
        "@default was_seen = visited('start')\n@default roll = random(1, 100)\n## Start --- start\nHi\n## Next --- next\nBye\n"
    )
    vm2 = StoryVM(g2, rng_seed=999)
    vm2.load(snap)
    assert vm2.get_variable("was_seen") is True

    vm_ref = StoryVM(g2, rng_seed=12345)
    vm_ref.step()
    assert vm2.get_variable("roll") == vm_ref.get_variable("roll")


def test_vm_submit_text_input_sanitizes_tags_and_whitespace() -> None:
    g = parse_graph('## Start --- start\n@input name "Name?" default="Alex"\nHi [name]\n')
    vm = StoryVM(g)
    vm.step()  # SceneEnterEvent
    vm.step()  # TextInputPromptEvent
    vm.submit_text_input("{color=#ff0000}Kai\n{/color}")
    ev = vm.step()
    assert ev is not None
    assert getattr(ev, "text", None) == "Hi color=#ff0000Kai/color"

    vm2 = StoryVM(g)
    vm2.step()
    vm2.step()
    vm2.submit_text_input("   ")
    ev2 = vm2.step()
    assert ev2 is not None
    assert getattr(ev2, "text", None) == "Hi Alex"


def test_vm_hook_event_interpolates_and_reuses_parsed_args() -> None:
    from eager.core.events import HookEvent
    from eager.script.ir import EmitHook

    script = """
@default room = "library"
@default trans = "dissolve"
## Start --- start
~ bg forest with cut
~ bg [room] with [trans] duration=1.5
"""
    g = parse_graph(script)
    vm = StoryVM(g)
    vm.step()  # SceneEnterEvent

    ev_static = vm.step()
    assert isinstance(ev_static, HookEvent)
    assert ev_static.hook_name == "bg"
    assert ev_static.parsed_args is not None
    assert ev_static.parsed_args.positional == ("forest",)
    assert ev_static.parsed_args.with_ == "cut"

    # Verify compile-time parsed_args object is reused for static hooks
    static_ir = next(
        ins
        for ins in g.nodes["start"].instructions
        if isinstance(ins, EmitHook) and "[" not in ins.hook_name
    )
    assert ev_static.parsed_args is static_ir.parsed_args

    ev_interp = vm.step()
    assert isinstance(ev_interp, HookEvent)
    assert ev_interp.hook_name == "bg"
    assert ev_interp.args == "library with dissolve duration=1.5"
    assert ev_interp.parsed_args is not None
    assert ev_interp.parsed_args.positional == ("library",)
    assert ev_interp.parsed_args.with_ == "dissolve"
    assert ev_interp.parsed_args.get_float("duration") == 1.5


def test_vm_hook_event_expands_expr_interpolation_and_lowercases_name() -> None:
    from eager.core.events import HookEvent

    script = """
@default bg_var = "castle"
@default fade_t = 0.25
## Start --- start
~ BG {bg_var} duration={fade_t + 0.25}
~ {bg_var} forest
"""
    vm = StoryVM(parse_graph(script))
    vm.step()  # SceneEnterEvent
    ev = vm.step()
    assert isinstance(ev, HookEvent)
    assert ev.hook_name == "bg"
    assert ev.parsed_args is not None
    assert ev.parsed_args.positional == ("castle",)
    assert ev.parsed_args.get_float("duration") == 0.5

    # Dynamic hook name from a variable: [bg_var] is not a builtin hook, but
    # the command must still be lowercased/reparsed, not left literal.
    ev2 = vm.step()
    assert isinstance(ev2, HookEvent)
    assert ev2.hook_name == "castle"


def test_vm_set_rejects_computed_and_bare_persistent() -> None:
    script = """
## Start --- start
$ comp = 99
Narrator: Done.
"""
    vm = StoryVM(parse_graph(script), computed_vars={"comp": lambda: 1})
    vm.step()
    with pytest.raises(StoryRuntimeError, match="computed"):
        vm.step()

    script2 = """
## Start --- start
$ persistent = 99
Narrator: Done.
"""
    vm2 = StoryVM(parse_graph(script2))
    vm2.step()
    with pytest.raises(StoryRuntimeError, match="persistent"):
        vm2.step()
    assert "persistent" not in vm2.variables


def test_vm_choose_missing_target_preserves_pending_prompt() -> None:
    script = """
## Start --- start
? Bad (nowhere)
? Good (end)

## End --- end
Narrator: Done.
"""
    # Build the prompt manually around a graph whose target scene is absent:
    # parse_graph keeps both labels, so drop the target node to simulate a
    # stale/renamed target.
    graph = parse_graph(script)
    del graph.nodes["end"]
    vm = StoryVM(graph)
    vm.step()
    prompt = vm.step()
    assert isinstance(prompt, ChoicePromptEvent)
    # Option 0 ("Bad") targets a scene that never existed in this graph
    # variant... use the Good option whose node we removed instead.
    with pytest.raises(StoryRuntimeError):
        vm.choose(1)
    assert vm.pending_choice is prompt


def test_vm_preamble_input_raises_instead_of_dropping() -> None:
    script = """
@input name "Who?"
## Start --- start
Narrator: Hi.
"""
    vm = StoryVM(parse_graph(script))
    with pytest.raises(StoryRuntimeError, match="preamble"):
        vm.step()


def test_vm_tilde_input_hook_prompts_and_submits() -> None:
    # "~ input" is the hook form of @input: the VM must return a
    # TextInputPromptEvent (not a HookEvent), block re-stepping the same
    # prompt until submission, then continue with the variable set.
    script = """
## Start --- start
~ input hero_name "Who goes there?"
Narrator: Hello [hero_name].
"""
    vm = StoryVM(parse_graph(script))
    vm.step()  # SceneEnterEvent
    ev = vm.step()
    assert isinstance(ev, TextInputPromptEvent)
    assert ev.var_name == "hero_name"
    assert ev.prompt == "Who goes there?"
    assert vm.step() is ev  # pending prompt re-returned until submitted
    vm.submit_text_input("Kai")
    ev2 = vm.step()
    assert isinstance(ev2, DialogueEvent)
    assert ev2.text == "Hello Kai."
    assert vm.variables["hero_name"] == "Kai"


def test_vm_builtins_win_in_call_position_but_not_bare_access() -> None:
    """U11: call position resolves to the VM builtin; bare names keep the user var.

    ``visited``/``seen``/``random``/``chance`` are VM-provided: a script
    variable sharing the name must not break ``visited('scene')``, while
    bare ``visited`` still reads the variable (the pre-existing
    ``@default visited = False`` + ``@if visited`` behaviour).
    """
    script = """
@default visited = False
@default seen = "user-seen"
@default random = 99
@default chance = 0
## Start --- start
@if visited('start')
Narrator: visited call true
@else
Narrator: visited call false
@end
@if visited
Narrator: bare visited truthy
@else
Narrator: bare visited falsy
@end
$ roll = random(1, 1)
$ hit = chance(1.0)
$ read_seen = seen
Narrator: done
"""
    vm = StoryVM(parse_graph(script))

    # Bare access reads the user variables, not the builtins.
    assert vm._evaluate_expr("visited") is False
    assert vm._evaluate_expr("seen") == "user-seen"
    assert vm._evaluate_expr("random") == 99
    assert vm._evaluate_expr("chance") == 0

    # Call position always reaches the VM builtin despite the shadowing vars.
    assert vm._evaluate_expr("visited('start')") is True
    assert vm._evaluate_expr("visited('nope')") is False
    assert vm._evaluate_expr("seen('start')") is True
    assert vm._evaluate_expr("random(1, 1)") == 1
    assert vm._evaluate_expr("chance(1.0)") is True
    assert vm._evaluate_expr("chance(0.0)") is False

    vm.step()  # SceneEnterEvent
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "visited call true"
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "bare visited falsy"
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "done"
    assert vm.get_variable("roll") == 1
    assert vm.get_variable("hit") is True
    assert vm.get_variable("read_seen") == "user-seen"


def test_runtime_choice_condition_error_logs_warning_and_disables_option(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from eager.core.events import ChoicePromptEvent

    script = """\
## Start --- start
? Broken (start) if undefined_var > 0
? Safe (end)

## End --- end
Narrator: Done.
"""
    vm = StoryVM(parse_graph(script))
    vm.step()  # SceneEnterEvent
    with caplog.at_level(logging.WARNING):
        prompt = vm.step()
    assert isinstance(prompt, ChoicePromptEvent)
    assert prompt.options[0].enabled is False
    assert prompt.options[1].enabled is True
    assert "Error evaluating choice condition" in caplog.text
