# Accuracy eval harness (#349)

Nothing in the summarisation pipeline, before this harness, ever measured
whether a produced summary was actually *correct*. Every existing check
verifies that a **step completed** — the LLM returned JSON, a beat cited a
real timestamp, the compose call returned non-empty text — never that the
result matches what actually happened in the session. That gap is exactly
why a total corruption of the input (#320) shipped for months without
tripping anything: it read fine to a human, and nothing else was checking.

This package scores a produced summary against a hand-verified fixture on
four independent axes, deterministically and without a model in the loop for
scoring itself. It exists so "we changed the prompt/model and it got better"
is a number, not a vibe.

## Running it

```sh
cd webapp/backend

# Deterministic, no network — what CI runs.
python -m evals --provider stub

# Against a real endpoint (see "Providers" below for the env vars).
python -m evals --provider live --record

# The real, hand-verified session (see "Private fixtures" below).
python -m evals --fixtures evals/fixtures/private --provider stub
```

`--record` appends one JSON line per scored fixture to
`evals/results/history.jsonl` (append-only — it is never rewritten), so a
model or prompt change's effect on these numbers over time is visible in
git history for that one file.

Each record carries **what the scores cost** as well as the scores:
`wall_seconds`, `llm_calls`, `prompt_tokens`, `completion_tokens` and
`tokens_per_second` (#353). Tokens come from the same `usage_meter` scope
production uses, so they mean what they mean on a real run. This is what makes
the harness able to answer "is the cheap tier good enough?" rather than only
"is this model accurate?" — two configurations that both score 0.8 are not the
same deployment if one takes ninety seconds and the other takes fifty minutes.
The hardware profiles in `docs/OPERATIONS.md` are built from these fields.

They are deliberately **not** in `render_report`, which is documented as
deterministic: two stub runs over the same fixtures must print identical text.

Any `--fail-under-coverage`, `--fail-under-attribution`,
`--fail-under-chronology`, `--fail-under-beat-validation` or
`--fail-under-precision` or `--fail-under-pronouns` flag makes the run exit non-zero if the **mean** of
that metric across every *scored* fixture (skipped fixtures, see below, don't
count) falls below the given 0-1 value. Chronology's threshold is checked on
its **normalised** (0-1) scale, not raw tau, so all the thresholds share the
same range.

## The metrics

Every scorer returns a small dataclass carrying the score **and** the
evidence for it (which events matched, which sentence was checked, the
per-event order) — a bare number is not something you can act on when it
drops. See `scoring.py` for the exact implementation; this is the summary.

- **coverage** — of the fixture's events, the fraction whose `mentions` all
  matched (case-insensitive substring) somewhere in the summary. `mentions`
  is a list of *groups*; each group is a list of alternative phrases, and an
  event counts as mentioned only when *every* group has *at least one*
  alternative present. `None` (not 0.0) when the fixture has no events.

- **attribution** — of the *covered* events, the fraction where at least one
  of that event's `actors` appears in the same sentence as the event's first
  mention. Sentences are split on `.`/`!`/`?` followed by whitespace — this
  is intentionally naive (no abbreviation handling), which is fine for the
  short, plain-prose sentences both beat rendering and compose output
  produce. `None` (not 0.0) when nothing was covered — attribution is
  undefined over an empty set, not automatically failing.

  A note on "first mention": an event's `mentions` groups can in principle
  match at different points in the summary. This harness defines an event's
  single reference offset as the *earliest* character offset among **all**
  matched alternatives from **any** group — the first textual evidence of
  any kind that the event appears at all. That is a deliberate
  simplification (the spec this harness implements does not pin down which
  group should win when they disagree); in practice a covered event's groups
  land in the same sentence or an adjacent one, so it rarely matters.

- **chronology** — Kendall's tau-b between (a) the covered events ordered by
  their fixture `window` start time and (b) the same events ordered by where
  they first appear in the summary. Implemented by hand (`_kendall_tau_b`,
  O(n²) — fine for the handful of events a session summary ever has), not
  via scipy, and it handles tied ranks the way tau-b is supposed to rather
  than raising `ZeroDivisionError`. Reported as both the raw tau (`-1` to
  `1`) and a normalised `(tau + 1) / 2` (`0` to `1`) for callers that want a
  0-1 scale. **`None`, not `1.0`, with fewer than two covered events** —
  order is not a meaningful concept for zero or one point, and inventing a
  perfect score there would hide exactly the "nothing was actually covered"
  case this harness exists to catch.

- **beat_validation_rate** — valid beats over total emitted beats, straight
  from `app.services.beat_service.validate_beats`. `None` (not 0.0) when no
  beat was emitted at all — a provider that produced nothing is a different
  failure than one whose every beat failed validation, and collapsing both
  to 0.0 would erase that distinction.

- **precision** (#586) — of the fixture's `forbidden` claims, the fraction the
  summary did **not** make. The only metric here that can fall when a summary
  gets *longer*, and the only one that can fail a summary for something it
  added rather than something it missed.

  The other four are all recall or correctness measures over what the summary
  *does* contain, so a summary that invents an extra, false claim scores 1.000
  on every one of them. That is not hypothetical: #584 was a verified beat
  that put the party in a town they had only discussed from the road, it
  survived every model tried, and it was found by a person reading the prose.
  `fixtures/synthetic/fabricated_location.json` is that failure made
  reproducible — it scores 1.000 on coverage, attribution, chronology and beat
  validation, and 0.5 on precision.

  A claim fires on exactly the same rule as coverage: every group must have at
  least one alternative present. `None` (not 1.0) when a fixture pins no
  forbidden claims — "not measured" — and such fixtures are excluded from the
  mean rather than averaged in as clean passes, or the aggregate would rise as
  fixtures *without* the check were added.

- **pronouns** (#1378) — of the third-person pronouns the summary uses for the
  fixture's `characters`, the fraction that are the character's own. The
  failure it exists for: models slip back to he/she for a they/them or
  neopronoun character, and nothing else here can see it (every other metric
  scores 1.000 on a summary that misgenders someone).

  Counting rules, all in `scoring.score_pronouns`: text in double quotes is
  dropped; sentences end at `. ! ?` plus whitespace and at every line break; a
  sentence **names** a character by their full name or first name. A sentence
  naming **exactly one** character belongs to them, and so do the sentences
  after it on the same line until one names a different character (a line break
  ends it too). In those sentences every whole-word `she/her/hers/herself`,
  `he/him/his/himself`, `they/them/their/theirs/themselves` and every fixture
  character's own five forms is counted: **correct** if it is in the character's
  own set (for a mixed set like she/they, either family), otherwise a **slip**.
  `None` (not 1.0) when the fixture has no characters or the summary used no
  such pronoun; those fixtures are left out of the mean. A set that
  `pronoun_context.parse_pronouns` cannot read ("any") is not scored.

  Known limits, by design (it is a string match, not a reader): the they family
  is skipped in a sentence with a plural cue ("the party", "everyone", "the
  group", ...) or a capitalised companion joined to the character ("Wren and
  Mirren"), but "they" for a group that is only implied still counts, and a
  he/she for an *unlisted* NPC in the same sentence as a listed character is
  counted as a slip. A sentence naming two characters counts for neither.
  Pronouns in the summary of a character who is never named (only "the
  innkeeper") are not seen at all. Read the evidence (`slipping_sentences`,
  clipped, at most five per character) before trusting a drop.

  How the model is told: a fixture's `characters` go to the summariser through
  `pronoun_context.PronounNotes(...).render()` with `pronoun_text`, the same
  renderer production's `pronoun_context.notes` ends in, so the block (five
  forms, the instruction not to guess) is byte-for-byte what production sends.
  It follows the speaker legend in the header, as in `audio_service.summary_header`.
  Only the roster read is replaced by the fixture's list.

### Beat detail — a report, not a metric (#1189)

`--detail` prints a second table: how specific the **verified story beats** are,
which none of the five metrics can see ("Kira made a deal." and "Kira paid Old
Brannoc ten silver for the map." score the same). Per fixture: mean words per
beat, and the capitalised names in beat summaries sorted by where their words
appear — in the beat's own cited lines, elsewhere in the transcript or the
speaker legend, or **nowhere the model could have read them** (invented). The
same numbers go into `--record` lines as `detail_*` fields. See `detail.py`.

It is deliberately not thresholdable: capitalisation is a crude proxy for "a
name", and a gate on it would tune prompts to the proxy. Read it next to
precision when a prompt asks for more detail — more words are only better if
the invented column stays where it was.

## What the stub provider actually scores

`StubProvider` returns a fixture's canned `stub_beats` verbatim — no
network, fully deterministic, what CI runs. Those beats go through the real
`beat_service.validate_beats`, `beat_service.select_beats_for_compose` and
`beat_service.render_beats_for_compose`, exactly as the app does. (Every
fixture here is well under `_COMPOSE_MAX_BEATS`, so the selection is the
identity function on all of them, apart from dropping `table_admin` beats, which
are never narrated at any size (#596) — a fixture that ever crossed the cap would
be scoring the capped summary, which is what the product delivers, and the
event log it is capped against is not scored here at all.) But **there is no model to run the compose step**
with a stub, so `StubProvider.compose()` returns `None`, and the runner
falls back to scoring **the validated beat rendering itself** as the
"summary" — not a composed prose summary.

This is a real limitation, stated plainly rather than glossed over: the
compose step (turning verified beats into readable prose) is itself a place
a model could still introduce errors — dropping an event, misreporting an
actor, reordering despite being told not to — and the stub run cannot catch
any of that, because it never runs compose at all. What the stub run *does*
prove is that the beat-extraction-and-validation half of the pipeline (the
half #332-#334 built specifically to be checkable in code) behaves as
expected on a known input, and that the scorers themselves work — which is
also exactly why the synthetic fixtures below are adversarial rather than
just "here is a normal session": if the stub run could only ever produce
correct beats, none of the four metrics would ever be exercised on a
failure path.

Running with `--provider live` runs the *actual* compose step (via the same
provider-detection dispatcher the app uses) and scores the real composed
summary — that is the only way to evaluate the compose step itself.

## Providers

Both providers expose the same `get_beats` / `compose` interface, so
`runner.py` never branches on which one it has:

- **`StubProvider`** — returns a fixture's `stub_beats` verbatim; `compose()`
  always returns `None` (see above). Deterministic and network-free.
- **`LiveProvider`** — calls `beat_service.extract_beats` for beats and the
  app's own prose dispatcher for compose, so it exercises the exact code
  path a real session goes through. Configured entirely by environment
  variable, not CLI flags:

  | Variable | Meaning |
  |---|---|
  | `QB_EVAL_ENDPOINT` | LLM endpoint URL (required for `--provider live`) |
  | `QB_EVAL_API_KEY` | API key/token, if the endpoint needs one |
  | `QB_EVAL_MODEL` | Model name/identifier |
  | `QB_EVAL_CONTEXT_TOKENS` | Context window size, for transcript-window sizing and the request itself |
 | `QB_EVAL_PROVIDER` | LLM provider name (`anthropic`, `openai`, `ollama`, `llamacpp`); unset guesses from the URL |

## Adding a fixture

A fixture is one JSON file. See a synthetic one (e.g.
`fixtures/synthetic/clean_run.json`) for the full shape:

- `id`, `title`, `provenance`, `notes[]` — identification and free-text
  rationale for why the fixture exists and what it is meant to catch.
- `transcript` (inline) or `transcript_file` (a sibling filename) — the
  session transcript in the pipeline's own `[HH:MM:SS] Speaker: text` form.
- `reference_summary` / `reference_summary_file` — optional, a
  human-approved summary, kept for reference (not currently scored against
  directly).
- `identities[]` — `{owner_id, label, role: gm|player|unknown, display_name,
  characters[]}`, matching `speaker_service.SpeakerIdentity`.
- `events[]` — `{id, description, actors[], window: [start, end], evidence[],
  mentions[][]}` — the hand-verified ground truth. `mentions` is a list of
  groups of alternative phrases, as described above.
- `characters[]` (optional) — `[{"name": "Wren Halloway", "pronouns":
  "they/them"}]`; `pronouns` as typed on a page: a known label (`she/they`) or
  five forms (`xe/xem/xyr/xyrs/xemself`). Adds the pronoun block to the prompt
  and turns on the `pronouns` metric; a synthetic fixture with characters pins
  `expected.pronouns`, `pronouns_correct` and `pronouns_slips`. Not the same as
  `identities[].characters`, which names who a player plays.
- `forbidden[]` (optional) — `{id, description, mentions[][]}`: claims a
  summary of this session must **not** make, matched exactly like `mentions`
  and scored as `precision` above. Write the groups as *alternatives* ("is in
  Ironroot Hold", "arrived at Ironroot Hold", "reached Ironroot Hold") or the
  claim measures wording rather than meaning. Use a second group when a phrase
  is only false *in combination* — "Ironroot Hold" alone is fine, since the
  session discusses it.

A **synthetic** fixture additionally carries:

- `stub_beats[]` — the exact beat objects `StubProvider` returns, in the
  same shape `beat_service.extract_beats` produces (`t_start`, `t_end`,
  `actors`, `type`, `summary`, `evidence`, `narrated`).
- `expected` — the scores `tests/test_evals_scoring.py` asserts against, so
  a fixture's intended behaviour is pinned and any drift (in the fixture, or
  in a scorer) is caught by the test suite, not discovered later. It may also
  carry `absent[]`: phrases the scored summary must *not* contain
  (case-insensitive), asserted directly by the test rather than scored.
  `table_admin_labelled.json` uses it to prove table-admin beats (#596) never
  reach compose. Prefer `forbidden[]` for anything that is a *claim about the
  session* — it produces a reported, thresholdable number, where `absent[]`
  only fails a test. A fixture carrying `forbidden[]` must also pin
  `expected.precision`, or the test fails: a forbidden claim nothing asserts a
  number about is a check that cannot fail.

When adding a new synthetic fixture, make it **adversarial**: construct it
so the stub's beats are deliberately wrong in some specific way and assert
that the relevant metric catches it (see the four already here for the
pattern). A fixture where everything is correct proves nothing except that
the scorer doesn't cry wolf on a clean run — useful as a baseline, but the
whole point of this harness is fixtures that prove a real failure mode is
detectable.

## The synthetic session — the same scene, with audio (#433)

`synthetic_session/` is a sibling harness, not another fixture. It holds a fully
invented 30-minute session as **committed TTS audio** plus a manifest, and it
tests the half of the pipeline this harness cannot reach at all: transcription.
Everything scored here starts from a transcript; that one starts from six
speaker tracks and produces one.

They meet at `fixtures/synthetic_session/eval/`, which is an ordinary fixture
directory for this runner — its `transcript_file` is the golden transcript
derived from that manifest through the production renderer. So the same scene
can be scored three ways:

```sh
# The LLM half on perfect input, deterministically.
python -m evals --fixtures evals/fixtures/synthetic_session/eval --provider stub

# The LLM half on perfect input, against a real model.
python -m evals --fixtures evals/fixtures/synthetic_session/eval --provider live
```

A third leg — the same events scored on what Whisper actually produced — is the
measurement worth having, because leg 3 minus leg 2 is ASR-induced degradation
isolated from model variance. It is not wired up yet; see that harness's own
README under "Known gaps".

Two things to know before touching it:

- **Do not hand-edit `fixtures/synthetic_session/eval/halloway_reach.json`.** It
  is generated by `evals/synthetic_session/build_fixture.py` from the manifest
  and the scene's probes, so a probe and an event cannot drift apart.
- It carries a **precision** metric this harness does not have
  (`synthetic_session/scorers.py` → `score_table_talk`). The four scorers here
  are all recall or correctness measures, so nothing in them can penalise a
  summary for containing something it should not — which is exactly what a
  table-talk filter has to be judged on.

## Private fixtures — real player data never goes in `synthetic/`

`fixtures/private/` is **git-ignored** (see its own `.gitignore`) because it
holds real players' verbatim recorded speech — a full session transcript and
the approved summary derived from it. That is not something that belongs in
a public git history under any circumstances, hand-verified fixture or not.

Rules that follow from that:

- **Never** move, copy, or paste content from `fixtures/private/` into
  `fixtures/synthetic/`, into this README, into a commit message, or into
  any other tracked file. If a real session exposes a failure mode worth a
  regression fixture, write a *new*, entirely invented transcript that
  reproduces the same *shape* of failure — see the four synthetic fixtures
  in this directory for exactly that pattern (`misattributed_actor.json`
  was written to reproduce the milestone's motivating complaint without
  using a single real line from any session).
- A private fixture is not required to carry `stub_beats` — it usually
  won't, since nobody hand-writes a canned beat list for a real session. The
  runner treats a fixture with no `stub_beats` as **skipped**, not failed:
  `--provider stub` prints "skipped: fixture has no 'stub_beats' …" for it
  and does not count it toward any aggregate or threshold. Score a private
  fixture with `--provider live` instead, against a real model.
- CI never touches `fixtures/private/` — the stub-provider job in
  `.forgejo/workflows/ci.yml` only ever points at `fixtures/synthetic/`.
