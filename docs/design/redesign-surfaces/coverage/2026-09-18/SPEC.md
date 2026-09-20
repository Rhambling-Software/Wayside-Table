# Coverage audit of a redesign lane — spec

You are checking whether a set of **static mockup pages** actually draws every feature that a
**catalogue** says belongs on the surfaces those pages cover. A previous lane was found to have
silently dropped a third of its features; the point of this audit is to find every such gap,
honestly. **Be strict. A false "drawn" hides a gap; that is the worst outcome.**

Paths are relative to the repository root. **Do not edit any file in the repo.** Write only to the
output paths named below.

## Inputs

1. Your group file: `audit/<GROUP>.json` (path given in your task). It has:
   - `pages`: the lane page(s) to check, under `tools/feedback-site/static/prototype/`.
   - `surfaces`: for each surface ID, its `header` (who/devices/states to mock/opens/watch for,
     and `Decided (Dn…)` lines) and its `placements`: each `{id, kind, row}`.
     - `kind: "placed"` = the row belongs to this surface.
     - `kind: "also"` = the row belongs to another surface and is only *also shown or reached* here.
     - `row` = the full catalogue row: `| ID | Feature | Who | Where today / Issue | States, variants, notes | Surface |`.
2. The lane page(s). They are HTML files whose content is built by JavaScript template strings —
   read the **source**: section templates (`SECTIONS.push(...)`), helper functions, data arrays,
   captions (`shot('Caption', 'note', …)`), and the static "Found, settled, and open" section.
   Stills are made with `shot(...)`; a section can hide nothing — everything in the source renders.
   Shared helpers live in `tools/feedback-site/static/prototype/shared/shell.js` (the app bar,
   Contents rail, account menu, bell, search, footer, banners, roster) — they count as drawn when a
   lane page calls them in a still.
3. The decisions: `docs/design/redesign-surfaces/sources/intro.md` (the table of D1–D44). A
   decision can supersede a feature (e.g. "no picker: the sheet is the session").

## Classify every placement — one of

| status | when | evidence required |
|---|---|---|
| `drawn` | A reviewer looking at the rendered stills would **see** this feature: its control, label, message, or state is in a still. | An exact quote (≤120 chars) from the page source that renders it — a button label, a message, the helper call. |
| `partial` | The feature is drawn, but a state or variant the row's notes list (empty, error, loading, busy, a role variant, a phone variant, a dialog it opens) is not. | Quote for what is drawn; `note` says exactly what is missing. |
| `replaced` | A decision (Dn) or an explicit statement on the page supersedes the feature, and the replacement is drawn. | The decision ID and a quote of the replacement. |
| `behaviour` | Nothing a person sees: data handling, API, caching, timing, polling, an `aria-*` attribute only, a redirect with no page. | One line saying why no still is possible. |
| `elsewhere` | `kind: "also"` rows owned by another surface, **or** the page/decision explicitly assigns it to another lane. | The owning surface or lane. |
| `deferred` | The catalogue row or a decision marks it speculative / research-only / deferred. | Quote of the marker. |
| `MISSING` | A person would see or do this, and no still shows it. | `note`: what should have been drawn. |

Rules:
- A **caption or prose that merely mentions** a feature is not a drawing of it, unless it describes
  a still that shows it.
- A **state** (empty, loading, error, blocked, stale, in progress, many items) counts only if a
  still shows that state.
- **Role variants** matter: if the row is for a player and only the GM view is drawn, it is `partial`
  or `MISSING`.
- A `kind: "also"` row: check whether *this* surface's stills show the way into it or the piece of
  it that appears here. If the row's own surface is elsewhere and nothing here needs drawing, it is
  `elsewhere`.
- When genuinely unsure between `drawn` and `partial`/`MISSING`, choose the stricter one and say why
  in `note`.

## Outputs

1. `audit/<GROUP>.result.json` — one entry per placement, keyed `"SURFACE|ID"`:
   `{"surface": "...", "id": "...", "kind": "placed|also", "status": "...", "evidence": "...", "note": "..."}`
2. `audit/<GROUP>.summary.md` — counts per status; then every `MISSING` and `partial`
   grouped by **theme** (e.g. "error and empty states", "a dialog never drawn", "player view
   missing", "phone variant missing"), each line: `SURFACE ID — what is missing`.
3. Before finishing, **verify completeness** with Python (`py -3` on this machine):
   load the group JSON and your result JSON and assert every `SURFACE|ID` placement has an entry.
   Report the assertion's result.

Your final reply: the counts per status, the path of both outputs, and the completeness result.
Keep it short — the detail is in the files.
