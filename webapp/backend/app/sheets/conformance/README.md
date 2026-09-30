# Sheet conformance fixtures

Both evaluators — `app/sheets/` (Python) and `webapp/frontend/src/sheets/`
(JavaScript) — run every file here, verbatim, and must agree on all of them
(lane 11, #737; build contract §3.4–§3.5). A missing directory is a failure,
never a skip. The files are plain JSON with no language-specific values.

## `expr/*.json` — one expression at a time

```json
{ "name": "…", "description": "…",
  "context": { … },                        // optional, the default for every case
  "cases": [
    { "expr": "1 + 2 * 3", "expect": 7 },
    { "expr": "@a.b + 1", "context": { "data": {} }, "expect": 1, "note": "…" },
    { "expr": "min(", "error": "parse", "at": 4 } ] }
```

- A case's own `context` **replaces** the file's (it is not merged).
- `context` keys, all optional:
  - `data` — a flat map of path → value; `@a.b.c` reads the key `"a.b.c"`
    (never a nested object). A list path `@x[*].c` reads the list under `"x"`,
    then `.c` of each element.
  - `tables`, `scales` — as in a definition; `@tables.<t>.<k>`, `lookup`,
    `step`, `rank(x, "scale")`.
  - `fields` — `{path: {"type": "rank", "scale": s}}` declares rank fields for
    `rank(@path)` / `rank_name(@path)`.
  - `ext` — `@ext.<name>`.
  - `has` — `[{"kind", "slug"}]`, what `has(kind, slug)` finds.
  - `locals` — `{row?, entry?, it?}`: bound at the top level (only the keys
    given are bound; any other local is a `bad_path`).
  - `repeat` — `{key, label?, params?}`: compile inside a repeat template
    (`$`, `$label`, `$<param>` in path segments).
- `expect` is compared after output normalisation (below); numbers within
  1e-9, booleans only equal booleans, lists and objects element-wise.
- `error` is the compile error code; `at`, when given, is the 0-based
  character offset. All fixtures with `at` are ASCII, so UTF-16 and code-point
  offsets agree.

## `sheet/*.json` — a whole sheet

```json
{ "name": "…", "description": "…",
  "invalid_definition": false,             // true: the validator must refuse it
  "definition": { …inline… } | "generic/character",
  "data": {}, "entries": [], "resources": {}, "overrides": {},
  "reference": { "<entry_id>": { "kind", "slug", "name", "fields" } },
  "ext": {},
  "expect": {
    "values":      { "ac": 23 },                                   // each listed path equals
    "derivations": { "ac": [["10", 10], ["Prof", 8, "trained"]] }, // terms: [label, value, note?]
    "modifiers":   { "ac": [["Frightened 1", -1, true]] },         // [label, value, applied], in order
    "overrides":   { "ac": { "value": 25, "computed": 23, "reason": "…" } },
    "absent":  ["spell_dc"],                                       // each is absent
    "present": ["ac"],                                             // each is not
    "errors":  [{ "path": "bad", "code": "runtime" }] } }          // exact set; omitted = none
```

A string `definition` names a built-in file (`builtin/<system>/<kind>.json`).
Inside a definition's own `fixtures/` directory `definition` may be omitted.
A path missing from `values` compares as `null`.

## Semantics both sides implement

Grammar, precedence and tokens are in `expr.py`'s docstring. The rules that
are easy to get subtly wrong:

- **Numbers** are IEEE doubles. `%` is floored: `a - b*floor(a/b)` (never JS
  `%`, never Python `%` — the formula, so the bits match). `x / 0` and `x % 0`
  are 0. An arithmetic result that is not finite is `null`.
- **`round`** is `sign(x)*floor(abs(x)+0.5)`. Not banker's, not `Math.round`.
- **Output normalisation**: a number equal to its floor becomes an integer;
  otherwise `sign(x)*floor(abs(x)*1e6+0.5)/1e6`, and an integer again if that
  is integral (`-0` is `0`). Only emitted values are normalised; dependents
  read the unrounded value.
- **Number → text** (`str`, `concat`, `signed`, lookup keys): the normalised
  integer's digits, or the normalised number with 6 decimals, trailing zeros
  and a trailing point removed. Never an exponent.
- **Coercion**: in arithmetic `true/false` → 1/0, `null`, strings, lists and
  objects → 0. `string + string` concatenates.
- **Comparison**: a `null` side → false, `!=` included; different types →
  false; strings by code point (JS must not compare UTF-16 units); booleans
  only `==`/`!=`; lists and objects never compare.
- **Truthiness**: `false`, `null`, `0`, `""` are false; everything else —
  including `[]` and `{}` — is true. `and`/`or` short-circuit and return
  booleans.
- **min/max** flatten list arguments one level, ignore nulls, are `null` when
  nothing is left. `clamp(x, lo, hi)` is `min(max(x, lo), hi)` with those rules.
- **sum/count/any/all**: `null` is an empty list, a non-list one element.
  `count` without a condition counts elements (nulls included).
- **first/last/join** use the same list rules: `first(x)`/`last(x)` are the
  first/last element, `null` for an empty list (or `null`); `first(5)` is 5.
  `join(list, sep)` is the text of each non-null element (number → text as
  above, `true`/`false`, a list or object `""`) joined by `to_text(sep)`,
  default `", "`; `join(null)` is `""`.
- **Ranks**: `rank`/`rank_name` of a number that is not a finite,
  non-negative integer is `null` (1e400, which parses as infinity on both
  sides, included) — never an error.
- **Bindings** in a per-element argument: `it` = the element; an object with
  both `fields` and `entry` is an entries row, so `row` = its `fields` and
  `entry` = its `entry`; any other object: `row` = the object, `entry` = null;
  a non-object: both null. An inner binding shadows an outer one.
- **Tokenizing first**: the whole expression is tokenized before it is
  parsed, so a lexical error wins over an earlier grammar error. `NUMBER`
  directly followed by `d<digits>` is a `dice_not_allowed` lexical error;
  an identifier `d<digits>` (optionally `kh|kl|dh|dl<digits>`) in operand
  position is `dice_not_allowed` too, unless it is called.
- **Nesting** deeper than 64 (parentheses, calls, unary operators, `not`) is a
  `parse` error; so is an expression longer than 2,000 characters (at 2000).

The evaluator's rules (modifier order and stacking, `when`, resources,
entries, derived rows, overrides, rounding) are in `evaluator.py`'s
docstring and each sheet case's `description`. Two that concern text:

- **Labels from expressions.** A derivation term object
  `{label, label_expr?, note?|note_expr?}`: `label_expr` is evaluated in the
  field's own scope (a derived_rows column's with `it`/`row`/`entry` bound);
  when it is not `null` its text replaces `label`, and the term's `value` is
  unchanged. `note` and `note_expr` are the same expression under two
  spellings (one of them); a `null` result leaves the note off. A modifier's
  `label_expr` is evaluated where its `value` is (with the entry/condition
  bindings for one carried by an entry or condition), only when it applies;
  when not `null` its text replaces `label` in the derivation's `modifiers`.
- **Malformed entry rows** never raise: a row whose `kind` is not a string
  gets no kind row defaults and is not found by `has()`.
