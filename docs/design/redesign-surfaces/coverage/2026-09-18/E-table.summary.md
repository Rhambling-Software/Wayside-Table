# E-table coverage audit — summary

Page: `tools/feedback-site/static/prototype/lane4.html` (+ `shared/shell.js`).
Group: `E-table.json` — surfaces TABLE-1..TABLE-5, 200 placements.

## Counts per status

| status | count |
|---|---|
| drawn | 50 |
| partial | 18 |
| replaced | 5 |
| behaviour | 18 |
| elsewhere | 24 |
| deferred | 9 |
| MISSING | 76 |
| **total** | **200** |

TABLE-1 is by far the largest and leakiest surface (109 placed rows): the mockup draws the
*new, decided* material fully (D33 scenes, D34 phone, D35 recording-in-bar, D36 reveal targets,
D37 canvas) but leaves most of the surface's pre-existing baseline chrome and micro-states
undrawn. TABLE-2, TABLE-3 and TABLE-5 are comparatively well covered; TABLE-4 covers the
decided material (D10, D35) well but drops several existing error/empty states.

## MISSING and partial, grouped by theme

### Baseline header chrome never drawn (session switcher, Copy from, Table-view link, page title/breadcrumb)
- TABLE-1 TB-001 — no `← Session` breadcrumb; only "Leave the table" in the bar.
- TABLE-1 TB-002 — no literal "Session Shelf" page title.
- TABLE-1 TB-003 — no session-switcher dropdown.
- TABLE-1 TB-004 — no "Copy from…" select.
- TABLE-1 TB-005 — no empty-shelf state, so its "Copy from…" fallback can't appear either.
- TABLE-1 TB-007 — no "Table view" link in the bar.
- TABLE-2 TB-103 — no `← Session` breadcrumb on the player view either.

### The Ctrl-K quick-switcher is never opened — only the "Find" button that would open it
- TABLE-1 TB-071, TB-072, TB-073, TB-074, TB-075, TB-076, TB-077, TB-078, TB-079, TB-080 — the
  palette itself (search box, local match, wiki section, grouping, badges, no-matches, arrow-key
  highlight, Enter, Escape, footer hint) is never rendered as a still.
- TABLE-1 IS-023, IS-173, IS-174, IS-177, IS-171 — wiki search and rules search, both meant to
  live inside this same palette, are consequently absent too.

### Per-card controls on the board (pin, reveal, spotlight, remove, scene-picker icons)
- TABLE-1 TB-017 — no per-card scene picker; cards show only grip/title/line/footer.
- TABLE-1 TB-030 — no pin/unpin header icon (only its downstream "Carried" tag, TB-025, is shown).
- TABLE-1 TB-031 — no reveal icon on the card header (the modal is reached from the spotlight instead).
- TABLE-1 TB-032 — no spotlight icon on the card header (only the resulting `tc--spot` ring, TB-034).
- TABLE-1 TB-033 — no remove/× control on the card header.

### Card content-type formatting and preview variants never drawn
- TABLE-1 PR-158, TB-026 — the NPC glance face (lead line + 3 facts + voice cue) is never
  structured this way; cards show one flat line.
- TABLE-1 TB-024 — the card badge shows fiction type (NPC/Place/Handout/Creature), not the
  Generated/Wiki/Note source badge the row describes.
- TABLE-1 TB-027 (partial) — body text is shown but the 3-line clamp itself can't be confirmed
  from a single short sentence.
- TABLE-1 TB-028, TB-029 — no Show more/Show less toggle or expanded-body state.
- TABLE-1 TB-087 through TB-096 — none of the per-tool preview formats (rumor bullets, random-table
  rows, loot items, voice cues, prep-sheet sections, Instant-NPC full text, flavour-only, Untitled
  fallback, wiki-vs-generation distinction) are demonstrated; every card uses one flat text field.

### Loading, error and empty states missing throughout Table mode
- TABLE-1 TB-014 — cold-open load-error.
- TABLE-1 TB-023 — failed position/size-save banner.
- TABLE-1 TB-050 — reveal modal's 422-stays-in-modal / other-errors-close-it states.
- TABLE-1 TB-049 (partial) — reveal modal's busy label "Revealing…" not shown.
- TABLE-1 TB-056 — "Shown to the table" load-error.
- TABLE-1 TB-053 (partial) — the strip's zero-reveals-hidden and orphan-reveal states not shown.
- TABLE-1 TB-055 (partial) — "Take it back" busy label "Taking down…" not shown.
- TABLE-1 TB-064, TB-065 — shelf "Loading…" and top-level fetch-error banner.
- TABLE-1 TB-066 — empty-shelf explanatory state.
- TABLE-1 TB-067 — empty-scene state (Kettlebridge's chip says "empty", but its filtered board view is never shown).
- TABLE-2 TB-106, TB-107 — "Loading…" and the distinct never-loaded initial error (only the stale banner is drawn).
- TABLE-4 SE-032, IS-001 — recording panel's own connection-lost/stale banner (distinct from TABLE-2's).
- TABLE-4 SE-039 — start/stop action-error banner.
- TABLE-5 TB-062 — sweep panel's "Nothing on the shelf." empty state.
- TABLE-5 TB-058 (partial) — sweep row's 422-inline / other-error-bubbling states not shown.

### Cold-open strip is reduced on both faces
- TABLE-1 TB-011 — no "Open quests (N)" list.
- TABLE-1 TB-012, SE-008 — no "N card(s) carried forward" note.
- TABLE-1 TB-010 (partial) — the "read the full recap" truncation link never appears.
- TABLE-2 TB-098, TB-099, TB-100, TB-101 — the player-view cold-open strip doesn't exist in this
  mock at all (fold/unfold behaviour, its own error state) — a bigger gap than TABLE-1's, which at
  least draws the strip itself.

### Spotlight stage is missing controls
- TABLE-1 TB-035, TB-042 — no per-card "Tonight's notes" field on the board card or its stage copy
  (only a single session-wide "Quick note" exists, a different feature).
- TABLE-1 TB-040 — no clear-stage (×) control.
- TABLE-1 TB-039 (partial) — only "Next card" is drawn; no Prev/‹ control anywhere.

### Recording panel (TABLE-4) drops several existing states
- TABLE-4 SE-030 — no distinct pulsing/grey indicator dot; no colour-state CSS found for `.rec`.
- TABLE-4 SE-029, SE-031 (partial) — Live/Idle shown, but the "Unknown" (never-answered) state and
  the literal 3-state status text are not.
- TABLE-4 SE-038 — no "live but nobody has spoken yet" empty state.
- TABLE-4 SE-041 (partial) — **a real inconsistency, not just an undrawn state**: the Start button's
  `disabled` attribute only checks `o.blocked`, so in the "another session already recording" still
  the button renders enabled even though the row says it should be disabled for that reason too.
- TABLE-4 SE-044 — no idle-and-startable state with the "join a voice channel first" hint.
- TABLE-4 SE-045 — no proposed-session ("no confirmed time yet") hint state.
- TABLE-4 IS-015 — no recording-source selector (Discord / mic / uploaded file).

### D36/D37 new-decision states only partly covered
- TABLE-1 IS-324 (partial) — players-only and players+Discord reveal-target states are drawn;
  the third state (also a paired shared screen) never appears on TABLE-1's own reveal modal.
- TABLE-1 IS-325 (partial) — the wide canvas is shown, but "dragging a card past the edge grows
  the board" is not demonstrated as its own state.
- TABLE-1 IS-326 (partial) — only the right-edge "2 cards" marker is shown; "cards off both sides"
  is not.
- TABLE-1 IS-327 — "See the whole board" overview toggle is not drawn anywhere.
- TABLE-1 IS-318 (partial) — with-cards and empty scene states are drawn; the post-delete
  "cards survive without a scene" state is only described in hint copy, never shown as a still.
- TABLE-1 TB-015 (partial) — the scene bar never shows an "Unfiled" chip (sceneBar() only maps
  the SCENES array, with no untagged-card path).

### Entry-point links living on other pages are not drawn
- TABLE-1 SE-004 — no session-detail page stub showing the "Shelf →" link.
- TABLE-2 SE-005 — no session-detail page stub showing the "At the table →" link.

### Drag/resize interaction states
- TABLE-1 TB-020 (partial) — a drag-handle affordance is drawn; no mid-drag state.
- TABLE-1 TB-021 — no distinct resize-corner control at all (only one `.fb__grip` per card).
- TABLE-1 TB-019 (partial) — freeform positions are shown; the never-placed-card default-grid-spot
  case is not (every mock card has an explicit x/y).

### Cross-cutting features not reachable from Table mode
- TABLE-1 IS-171 — rules/creature search not reachable anywhere on TABLE-1.
- TABLE-1 IS-235 — no pronoun shown next to any name on a card or reveal.
- TABLE-1 IS-009 (partial) — the desktop Ctrl-K shortcut hint is shown; no explicit touch-equivalent
  is documented on the phone view.

## Completeness assertion

Ran with `py -3`: loaded `E-table.json` and `E-table.result.json`, built the expected set of
`SURFACE|ID` keys from every placement in the group file, and asserted it equals the result file's
key set exactly (no missing, no extra). **Result: PASS** — all 200 placements have exactly one
result entry, no duplicates.
