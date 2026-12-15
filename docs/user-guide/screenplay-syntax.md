# Screenplay Syntax (`.es`)

Eager uses `.es` (Eager-Script) files—plain-text screenplays designed to stay readable while supporting branching, state, and staging.

---

## Scenes

Define a scene with a Markdown-style heading. The explicit form separates a display title from a unique `scene_id` with `---`:

```es
## After the Bell --- prologue
Narrator: The late afternoon chime echoes down the empty corridor.
```

The `--- scene_id` part may be omitted. The `scene_id` is then derived from the title by slugifying it: the title is lowercased, punctuation other than word characters, hyphens, and spaces is removed, and each run of spaces/hyphens collapses to a single `_`:

```es
## A New Chapter
Narrator: This scene's id is a_new_chapter.
```

Both parts of the explicit form must be non-empty—an empty title, an empty `scene_id`, or a title that slugifies to empty is a parse error. Scene ids must be unique.

---

## Dialogue & Narration

Write `Speaker: line`, optionally including an expression in parentheses. A speaker name must start with a letter or `_`, after which letters, digits, spaces, and `.`, `-`, `'`, `"` may follow, and the dialogue text may be empty:

```es
Narrator: Golden sunlight slants across the desks.
Hoshiko (smile): Hey! Are you finally done packing up?
Town Guard (angry):
Dr. O'Brien: Mind the gate.
```

A bare line with no speaker is narration. Consecutive bare lines coalesce into a single narration entry, joined with a single space, until a blank line, a comment line, or another structural line (dialogue, choice, directive, …) ends the paragraph:

```es
The corridor was quiet.
No one had waited for the bell.
```

Two leading markers control how lines join the backlog:

```es
Hoshiko (smile): Hey! Are you finally done packing up?
- I thought you were about to fall asleep right on your notebook.
/ The sun's already sinking, and almost everyone has headed home.
```

- `-` **appends** to the last backlog/dialogue entry, whatever speaker that entry has. It does not set or check a speaker; the appended text joins the previous entry (with a space) and keeps that entry's speaker.
- `/` starts a **fresh box**: a new, speaker-less entry, even immediately after someone else's dialogue.

---

## Text Formatting & Pacing

Inline `{tags}` control text style and pacing inside dialogue, narration, and choice text:

| Tag | Effect |
|-----|--------|
| `{b}…{/b}` | Bold |
| `{i}…{/i}` | Italic |
| `{color=#e74c3c}…{/color}` | Colour the enclosed text |
| `{size=1.5}…{/size}` | Scale the enclosed text by the given multiplier |
| `{cps=20}…{/cps}` | Override the typewriter speed (characters per second) for the enclosed text |
| `{w}` / `{w=2}` | Pause the reveal for 0.5s, or the given number of seconds |
| `{p}` / `{p=2}` | Paragraph pause of 1.0s, or the given number of seconds |
| `{fast}` | Immediately show all text up to the tag, skipping its reveal (and any pauses before it) |
| `{id=beat_1}` | Stripped from the displayed text. The runtime **discards** it: it does not key i18n or seen-beats (both are keyed by source text / `"<scene>:<beat>"`). It is source-text/tooling metadata only. Note the runtime tag pattern requires `[a-zA-Z0-9_-]` values — `{id=my-beat}` is still matched by the editor grammar's looser pattern but not by the runtime's, so keep ids to word characters, hyphens, and underscores |

```es
Guide (smile): Run {b}eager check{/b} {w=0.5}before releasing.
Guide (smile): Look in {i}assets/characters/guide/{/i} for sprites.
Guide (smile): {color=#e74c3c}Red{/color} {size=1.5}and larger{/size}.
```

The `{voice:<path>}` tag is special: it is only extracted when it appears at the very start of a dialogue line, where it attaches a voice asset to that line and is removed from the text. Elsewhere it is not extracted and remains part of the text:

```es
Alice: {voice:alice/hello.ogg}Hello, in person.
```

Unrecognised `{tags}` are left in the text literally. Invalid **values** for recognised tags — a bad `{color=…}` hex, a non-numeric `{size=…}`/`{cps=…}`/`{w=…}`/`{p=…}` — also stay literal (the whole tag text is kept) rather than being silently applied or dropped as empty. Multiple `{fast}` tags: the **last** one wins (each overwrites the fast-forward index).

### Variable interpolation: `[var]`

Variables are interpolated with square brackets—**not** `{var}`, since braces are reserved for the tags above:

```es
Alice: You have [gold] coins, [persistent.visited_port] ports visited.
Alice: Hero [player.name] advances. [[gold]] is literal text.
```

- `[var]` looks up a story variable, `[persistent.key]` a persistent variable, and dotted paths such as `[player.name]` traverse dict/attribute values.
- `[[` and `]]` escape to a literal `[` and `]`.
- A plain undefined variable, or any path part starting with `_` (private), is left literal as `[var]`.
- **Missing-key rule for dotted paths:** if the root exists and the final step is a dict `get` that returns `None`, the result is `""` — so `[persistent.missing]` renders as empty (the `persistent` root always exists), and `[d.missing]` is empty when `d` is a defined dict without that key. If the root itself is undefined (e.g. `[missing.sub]`) or traversal hits a non-container, the whole bracket stays literal. A resolved value of `None` also renders as `""`.
- Interpolation applies to dialogue text and speaker names, narration/`-`/`/` text, choice text, and `@input` prompts (and their defaults). See [Expression Evaluation](../guides/expression-evaluation.md) for how `{expr}` in hooks differs.

### Escapes and comments

A backslash escapes a following special character (`# : ? - > / ~ \ < @ $`); the backslash is removed. This matters most at the start of a line, where e.g. `\?` or `\#` would otherwise be structural:

```es
Alice: Really\? Escaped \#hash, and C# stays put.
\# Not a comment — this line is narration.
```

Comments start with `#`:

- A line whose first non-space character is `#` (but not `##`, which is a scene heading) is a comment line.
- An inline `#` starts a comment only when surrounded by whitespace: a space or tab before it, and a space, tab, or end-of-line after it. Inside quotes it is never a comment.

So `Alice: Hi # greeting` drops the trailing comment, while `C#`, `"# quoted"`, `#comment` without whitespace on both sides, and values such as `color=#e74c3c` (no whitespace before `#`) all survive as text:

```es
Alice: The C# guide is in "assets/#notes". # this trailing comment is stripped
```

---

## Choices

Consecutive `?` lines form one choice set; a blank line between options ends the set and the next `?` starts a new one.

### Target choices

Route to another scene by putting its `scene_id` in parentheses. An optional trailing `if <expr>` disables the option unless the expression is true:

```es
? Take the coastal train (coastal_train)
? Walk up to the mountain shrine (mountain_shrine) if gold >= 50
```

### Inline choices

Indent a block directly under a choice instead of creating a separate scene. The condition form works here too:

```es
? Announce yourself peacefully (peaceful_entry)
? Draw your sword if courage > 0
    $ gold -= 10
    guard (angry): So that's how it is.
    > combat_start
```

Inline choices may be nested inside another inline block:

```es
? Search the desk
    Narrator: Papers cover the desk.
    ? Read the letter (read_letter)
    ? Leave it alone (courtyard)
```

Rules and edge cases:

- Every option needs either a `(target)` or an indented block. Combining both—`(target)` **and** an indented block—is a parse error.
- Choice text may contain parentheses; the final parenthesised group on a target choice is the target, so `? Say (quietly) hello (courtyard)` keeps `(quietly)` as text.
- Scene labels (`## …`), `@default`, and `@character` are parse errors inside an inline block.
- For an inline (no-target) choice, a trailing `if …` is treated as a condition only when the rest parses as an expression—or fails to parse but contains expression characters (`=<>!+-*/%()[] . : & | ^ ~ " ' 0-9`). The heuristic cuts both ways: `? Ask if ready` with a block treats `ready` as a condition variable, while `? Ask if you like` stays prose because `you like` is not an expression and has no expression characters. A target choice needs no heuristic: `if` simply follows `(target)`.

### Timed choices

Append `[timeout=<seconds> default=<index>]` to a choice line to make the set timed. `timeout` is a positive float in seconds, `default` a zero-based option index. The first option in the set that specifies a timeout supplies both values for the whole set; other options' metadata is ignored. When the timer expires the default option is chosen, or the first enabled option if the default is unavailable:

Sharp edges: only a trailing bracket group whose **every** token is `key=value` counts as metadata — a trailing `[var]` with no `=` is choice text (interpolated at runtime), not metadata. A `timeout <= 0` value (e.g. `timeout=0`) emits a `W_INVALID_CHOICE_TIMEOUT` validator warning and is safely ignored at runtime (no timer is set); a non-numeric timeout or default is a parse error. If a choice **condition** expression errors at runtime, that option is simply disabled (not a crash).

```es
? Cross quickly (bridge) [timeout=5 default=0]
? Stay and wait (courtyard) [timeout=5 default=0]
```

---

## Flow Control (`>`, `>>`, `<<`)

| Syntax | Action | Description |
|--------|--------|-------------|
| `> scene_id` | **Jump** | Transfers execution to `scene_id`. |
| `>> scene_id` | **Call** | Pushes a return frame and runs `scene_id` as a subroutine. |
| `<<` | **Return** | Returns from a `>>` subroutine call. |

```es
## Peaceful Entry --- peaceful_entry
guard: Welcome, traveler.
>> royal_greeting
> finish

## Royal Greeting --- royal_greeting
guard: Present your credentials.
<<
```

---

## Variables, Characters & Conditionals

Declare default variables, character metadata, and conditionals using `@` and `$`. Expressions in all of these use the whitelisted evaluator described in [Expression Evaluation](../guides/expression-evaluation.md)—arbitrary Python execution is never allowed.

### Preamble: `@default` and `@character`

`@default` and `@character` register story-wide defaults and character metadata. Both are preamble-only: they must appear before the first scene label (the validator reports them as misplaced afterwards), and they are forbidden inside inline choice blocks.

```es
@default gold = 100
@character guard "Town Guard" color=#e74c3c asset_prefix=guard_spr default_expression=neutral happy=smile_1
```

`@default name = <expr>` sets the initial value of a plain variable name.

Preamble placement is enforced in both directions: `@default`/`@character` after the first scene label are errors (`E_MISPLACED_DIRECTIVE`), and executable statements in the preamble — dialogue/narration, `-` append, `/` fresh-box, `$` set, choices, jumps/calls/returns, `@input`, `@rollback`, and `@if` blocks — are validator errors (`E_PREAMBLE_STMT`) **and** raise in the VM at runtime (`StoryRuntimeError` for an unsupported preamble statement). Duplicate `@character` ids are a warning (`W_DUPLICATE_CHARACTER`) and the **later** definition wins.

`@character <id> "<Display Name>" key=value …` registers a character. The display name is optional and defaults to the id. Attributes must be `key=value` pairs (values may be quoted): a bare token without `=` is silently dropped, so a colour must be written `color=#e74c3c`, never as a bare `#e74c3c`. The recognised keys are:

| Key | Meaning |
|-----|---------|
| `asset_prefix` | Sprite asset prefix; sprites are looked up as `<asset_prefix>/<expression>` (falling back to the character id) |
| `default_expression` | Expression used when a line gives no `(emotion)` (default `"default"`) |
| `default_position` | Default stage position (default `"center"`) |
| `side_image` | Side portrait asset |
| `color` | Speaker colour, e.g. `color=#e74c3c` |

Any other `key=value` is not an error—it is stored as an expression alias, mapping an emotion name used in dialogue to the sprite expression it resolves to. In the example above, `guard (happy): …` resolves to the `smile_1` sprite expression.

### Setting variables: `$`

`$ target <op> <expr>` assigns with `=`, `+=`, `-=`, `*=`, `/=`, or `%=`:

```es
## Courtyard --- courtyard
$ gold -= 10
$ gold += 5 * multiplier
$ persistent.completed_intro = true
```

The target is a plain variable name, or a single-level `persistent.<key>`. Persistent variables survive across sessions/playthroughs and are not rolled back with normal checkpoints; reading a missing `persistent.<key>` in an expression yields `None`. A nested target such as `persistent.a.b` is invalid. Augmented assignment to an undefined variable starts from `0` for `+=`/`-=`, and from `1` for `*=`/`/=`/`%=`.

### Conditionals: `@if` / `@elif` / `@else` / `@end`

An `@if` block is a run of lines (conventionally indented) closed by `@end`—that is the terminator; there is no other spelling. `@elif` adds further branches and `@else` is an optional final branch. Blocks belong inside a scene, not in the preamble, and an unclosed block is a validation error:

```es
## Courtyard --- courtyard
$ gold -= 10

@if gold >= 50
    guard: You have plenty of coin.
@elif gold > 0
    guard: Better watch your spending.
@else
    guard: The guard eyes your empty purse.
@end
```

### Player input: `@input`

`@input var "Prompt" [default="…"] [max_length=N]` prompts for text at that point in a scene and stores the entered text in `var`. The prompt is required and double-quoted; `default` defaults to `""` and `max_length` to `32`. Submitting empty text stores the default. The prompt (and default) support `[var]` interpolation. On submit the value is sanitised: `{`/`}` characters and control characters (`ord < 32`) are stripped, the result is truncated to `max_length`, and a blank result falls back to the default (note DEL, `ord 127`, is kept). `@input` must appear inside a scene — in the preamble it is a validator error and raises in the VM. The hook form `~ input <var> [<prompt>]` is wired equivalently: the VM intercepts it and returns the same text-input prompt (there is no separate stage handler).

```es
@input player_name "What is your name?" default="Ash" max_length=16
Alice: [player_name]? A fine name.
```

### Including files: `@include`

`@include "file.es"` (single or double quotes) inlines another screenplay file at that point. Paths are relative to the including file, resolution is recursive, and `@include` inside `@if`/`@elif`/`@else` bodies (and inline choice bodies) resolves too (`discover_includes` / `iter_ast_includes` walk those bodies as well). The sandbox root is the **entry-file directory** when `root_dir` is unset — not necessarily the project root — so an include that escapes that directory, a missing file, or a circular include is an error:

```es
@include "shared/common.es"
@include 'chapters/chapter2.es'
```

### Rollback guards: `@rollback`

`@rollback block` and `@rollback fix` attach a guard to the next checkpoint captured after the directive. The directive must appear inside a scene, not in the preamble:

- `block` stops rollback from stepping back across that checkpoint.
- `fix` locks a choice prompt restored by rolling back onto its previously chosen option, so the choice cannot be changed on roll-forward.
