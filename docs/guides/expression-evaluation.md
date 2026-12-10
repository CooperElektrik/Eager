# Expression Evaluation

Eager uses a whitelisted AST parsing and compilation pipeline for screenplay expressions. Arbitrary `eval()`/`exec()` is never used.

## Compilation

```python
from eager.script.expr import compile_expr

expr = compile_expr(expr_string)
result = expr.evaluate(context_variables)
```

`compile_expr` parses the expression into a Python AST, validates every node against a whitelist of allowed node types, and compiles it to a safe evaluator. It raises `ExprError` for an empty expression, a syntax error, or any disallowed node/operator (see [Rejected syntax](#rejected-syntax)).

## Example

```python
expr = compile_expr("reputation >= 50 and not visited('dungeon')")
result = expr.evaluate(context_variables)
```

## Literals

- **Numbers:** integers and floats, e.g. `42`, `3.14`.
- **Strings:** single-quoted, double-quoted, or triple-quoted (`'gold'`, `"gold"`, `"""long text"""`). The contents of a string are never reinterpreted—`'true'` is the string `true`, not the boolean.
- **Booleans / none:** `True`, `False`, `None`, plus the lowercase aliases `true`, `false`, `none` (converted outside strings only). Only those six spellings are recognised—this is *not* fully case-insensitive. Other casings (e.g. `TRUE`, `NONE`, `TrUe`) are treated as variable names, so they raise `ExprError` for an undefined variable.
- **Variables:** plain names, e.g. `gold`, `player_name`. Reading an undefined variable raises `ExprError` at evaluation time.
- **List and tuple literals:** `[1, 2, 3]`, `(1, 2)`.

## Operators

| Kind | Operators |
|------|-----------|
| Arithmetic | `+` `-` `*` `/` (true division) `//` (floor division) `%` |
| Unary | `-x`, `+x`, `not x` |
| Comparison | `==` `!=` `<` `<=` `>` `>=`, chainable: `0 <= gold < 100` |
| Membership | `in`, `not in` |
| Boolean | `and`, `or` (short-circuiting, Python-style operand values) |
| Conditional | `a if cond else b` (ternary) |

Parentheses group sub-expressions as usual.

```python
compile_expr("gold >= 50 and not visited('dungeon')")
compile_expr("'bridge' in routes")
compile_expr("10 if weather == 'clear' else 25")
```

## Built-in functions

Only these call names are whitelisted. `min`/`max`/`abs`/`len`/`int`/`str`/`round` are pure and always available; `visited`/`seen`/`random`/`chance` are supplied by the story VM's evaluation environment, so calling them against a bare `evaluate({})` environment raises `ExprError` ("not provided in execution environment").

| Function | Semantics |
|----------|-----------|
| `visited(label)` | `True` if `label` was visited during the current story session. |
| `seen(label)` | `True` if `label` was ever visited across all playthroughs (persistent). |
| `random(a, b)` | Pseudo-random value between `a` and `b` (defaults `0` and `1`): an inclusive integer if both arguments are integers, otherwise a float. Sharp edge: with **no arguments** both defaults are ints, so `random()` returns the int `0` or `1` — not a float in `[0, 1)`. Use `random(0.0, 1.0)` for a float. |
| `chance(p)` | `True` with probability `p`. `p` up to `1` is a fraction (`chance(0.25)`); `p > 1` is read as a percentage (`chance(25)` is also 25%). Sharp edge: the rule is "`p > 1` means divide by 100", so `chance(1)` is 100% but `chance(1.5)` is only 1.5% — a discontinuity at `p = 1`. |
| `min(a, b)` | The smaller of two numbers. |
| `max(a, b)` | The larger of two numbers. |
| `abs(x)` | Absolute value of `x`. |
| `len(x)` | Length of a string (or list/tuple). |
| `int(x)` | Convert `x` to an integer. |
| `str(x)` | Convert `x` to a string. |
| `round(x)` | `x` rounded to the nearest integer. |

Argument labels are scene ids as strings: `visited('dungeon')`, `seen("prologue")`.

## Persistent variables

`persistent.<key>` is the one attribute access expressions allow, and only a single level deep:

- **Read:** `persistent.<key>` in an expression returns the persistent value, or `None` if the key is missing (or no persistent store is present). `persistent.a.b` and private keys such as `persistent._secret` are rejected.
- **Write:** only via a `$` statement in a screenplay—`$ persistent.<key> = <expr>`, including the augmented operators. The key must be a single identifier; nested dotted targets are invalid. Persistent values are stored outside normal story variables, survive across sessions, and are not rolled back with ordinary checkpoints.

```es
$ persistent.finished_intro = true
@if persistent.finished_intro
    Narrator: Welcome back.
@end
```

## Interpolation in text and hooks

Screenplay text interpolates variables as `[var]` / `[persistent.key]` (see [Screenplay Syntax](../user-guide/screenplay-syntax.md)); `{var}` is not interpolation there.

Hooks are the exception to be aware of: a `{expr}` segment inside a hook (`~ …`) is tokenised by the parser and skipped by validator type-checking, but at runtime the VM **evaluates** it — it runs each `{expr}` through `compile_expr` against the story environment, substitutes `[var]` as well, and re-parses the expanded hook string before dispatch. An expression that fails to evaluate is left as literal `{expr}` text (with a warning). Use `[var]` in hooks for plain variable substitution, `{expr}` when you need a computed value.

## Rejected syntax

Anything outside the whitelist raises `ExprError` at compile time, including:

- **Operators:** `**` (power), `&`, `|`, `^`, `~` (bitwise), `@` (matmul).
- **Subscripting and slicing:** `items[0]`, `text[1:2]`.
- **Dict/set literals:** `{1: 2}`, `{1, 2}`.
- **Comprehensions** and generator expressions: `[x for x in xs]`.
- **Lambda** and the **walrus operator** `:=`.
- **Attribute access** other than single-level `persistent.<key>`: `obj.attr`, `persistent.a.b`, `persistent._private`.
- **Calls** to anything but the whitelisted built-ins above, including method calls and calls on expressions (`obj.method()`, `(f)()`).

At evaluation time, an undefined variable, division (or floor-division/modulo) by zero, and type/conversion errors inside an operation or built-in call likewise raise `ExprError` rather than leaking a raw Python exception.

## Security

`compile_expr` parses the expression into an AST, validates every node against a whitelist of allowed node types (`Constant`, `Name`, single-level `persistent` attributes, whitelisted operators, whitelisted calls, boolean/conditional expressions, and list/tuple literals), and compiles it to a safe evaluator. Calls to `eval()` or `exec()` are never used.
