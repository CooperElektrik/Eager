# Hook Parsing

Engine hooks (`~ hook_name args`) are parsed in `eager.core.hooks` and handled in the graphics/runtime layer.

## Parsing hook arguments

```python
from eager.core.hooks import parse_hook_args, parse_hook_invocation

args = parse_hook_args(raw_hook_string)
command, args = parse_hook_invocation("show alice happy at left duration=0.5")
```

`parse_hook_args` always returns a `HookArgs` — including for `~ input`, which is an ordinary `HookSpec` in `HOOK_SCHEMA`, not a special args type. `parse_hook_invocation` splits a raw invocation string into `(command, HookArgs)`, lowercasing the command.

Parsing behavior:

- Tokens are split on whitespace, honoring single- and double-quoted substrings and balanced `{expr}` blocks (which are kept intact as token text).
- `key=value` tokens go into `kwargs`.
- The contextual keywords `at`, `with`, and `to` capture the following token into the `at`, `with_`, and `to` fields — unless the next token contains `=`. Pass `parse_contextual=False` to disable this and treat them as plain positionals.
- Everything else is a positional token, in order.

`HookArgs` exposes typed getters over those fields: `get_str`/`get_float`/`get_int`/`get_bool` for kwargs, `get_pos_str`/`get_pos_int`/`get_pos_float`/`get_pos_bool` for positionals, and `get_list` for comma-separated kwarg values. Invalid numeric/boolean text falls back to the getter's default.

## Validating against the schema

`HOOK_SCHEMA` (also in `eager.core.hooks`) declares each built-in hook's usage string, positional parameters, contextual keywords, and kwarg specs; the LSP/editor surface uses it for hover text and kwarg completion. `validate_hook_args(hook_name, args)` checks a parsed `HookArgs` against that schema and returns a list of error strings (empty when valid):

```python
from eager.core.hooks import validate_hook_args

errors = validate_hook_args(command, args)
```

It type-checks known kwargs (`float`, `int`, `bool`, hex `color`, `easing`, and `transition`, including the `with` transition). Unknown kwargs are ignored, and values containing interpolation are skipped.

> **Interpolation note:** `{expr}` blocks in hook arguments are tokenized (and preserved as-is) by the parser, and validation skips interpolated values — but expressions **are** evaluated at runtime by the VM: before dispatch the VM runs `{expr}` segments through `compile_expr` (plus `[var]` substitution) and re-parses the expanded hook string. An expression that fails to evaluate is left as literal `{expr}` text (with a warning logged). See [Expression Evaluation](expression-evaluation.md#interpolation-in-text-and-hooks).

## Handling hooks

Hook handlers are registered on the runtime event dispatcher. `StageDirector.bind(dispatcher)` wires each hook name (`bg`, `show`, `move`, `play`, `shake`, etc.) to a stage compositor action:

```python
from eager.stage.director import StageDirector

director = StageDirector(compositor)
director.bind(dispatcher)
```

The parser is rendering-agnostic; the graphics layer decides how to act on each hook.
