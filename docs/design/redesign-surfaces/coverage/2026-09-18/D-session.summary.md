# D-session coverage audit — summary

Group: `D-session` · Page: `tools/feedback-site/static/prototype/lane3.html` (+ `shared/shell.js`)
Surfaces: SESS-1, SESS-2, SESS-3, SESS-4, SESS-5, SESS-7 · 232 placements

## Counts per status

| status | count |
|---|---|
| drawn | 49 |
| partial | 55 |
| MISSING | 83 |
| replaced | 16 |
| behaviour | 5 |
| deferred | 4 |
| elsewhere | 20 |
| **total** | **232** |

MISSING + partial = 138 of 232 placements (59%) have a real gap of some kind.

## MISSING and partial, grouped by theme

### Scheduling modes: Tentative and Direct are never drawn at all
Only Vote mode (multi-slot grid) is ever rendered; the header's own "States to mock" bullet calls for all three.
- SESS-1 SE-014 — no scheduling-mode badge (Vote/Direct/Tentative) drawn anywhere
- SESS-1 SE-021 — GM "Confirm Session" (tentative mode) never drawn; tentative's single-slot state doesn't exist in this mockup
- SESS-1 SE-114 — "Times"/"When" headings are mode-generic; the Vote-vs-Direct/Tentative label variance is never shown
- SESS-2 SE-114 (also) — same generic-heading gap

### Phone app bar drops the breadcrumb and title entirely
`appbar2()`'s campaign-search-box branch (shell.js) replaces the whole title/crumb area whenever `o.phone && inCampaign && !o.phoneAlt` — true for every phone still in this lane — so neither the "← Campaign" breadcrumb nor the session title appears on any phone screenshot, only on desktop ones.
- SESS-1 SE-001 — breadcrumb missing on both SESS-1 phone stills
- SESS-1 SE-002 — title missing on both SESS-1 phone stills

### The voting grid's own states-to-mock, mostly missing
- SESS-1 CA-211 / SE-127 — no per-slot viewer-local-time line anywhere in the grid or the phone list
- SESS-1 SE-130 — the zero-slots "renders nothing" state is never invoked (`o.empty` is never `true`)
- SESS-1 SE-115 — the "No time slots yet." empty state is likewise never invoked
- SESS-1 SE-118 — no per-slot GM "Remove" control
- SESS-1 SE-120 — no distinct GM slate-action error state
- SESS-1 CA-208 — no per-slot "busy while saving" cell state
- SESS-1 CA-210 / SE-126 — clash count shown, but no tooltip naming the conflicted members
- SESS-1 SE-124 — the "no star when top score is 0" edge case is never shown (SLOTS data is static, not derived)
- SESS-1 CA-213 / SE-129 — no single legend block enumerating Yes(+2)/Maybe(+1)/No/you/best together
- SESS-1 CA-212 / SE-128 — vote-save failure banner is page-level, not per-slot, and never names the failed slot
- SESS-1 SE-013 — the one status ("In progress") the page's own "Found" callout says is buggy is never itself drawn as a badge still, only discussed in prose
- SESS-1 SE-116 / SESS-2 SE-116 / SESS-3 SE-116 — a time-slots list with a "Confirmed" badge on the winning slot is never drawn on any surface

### A dialog or form never opened, only its trigger button
Consistent pattern across the whole session lifecycle: the button/entry-point is drawn, but the DateTimePicker form, confirm() dialog text, or edit textarea it opens is not.
- SESS-1 SE-119 — "Add another time" button drawn; DateTimePicker form + 5-slot-cap error never shown
- SESS-1 SE-019 (also) / SESS-2 SE-019 — "reopen for voting" only gets a confirm-style modal; the actual 2–5-row form with "at least 2" validation is never drawn
- SESS-2 SE-018 — "Move it" button drawn; reschedule DateTimePicker never shown
- SESS-4 SE-061 — "Un-approve" button drawn; its confirm() text never shown
- SESS-4 SE-067 — "Edit it yourself" button drawn; summary textarea never shown open
- SESS-4 SE-068 / IS-245 — "Put back the version from before" button drawn; its confirm() never shown
- SESS-4 SE-075 — "Reword" button + after-rewrite result shown; the 500-char editor itself never shown open
- SESS-4 SE-087 / IS-244 — Regenerate button + banner drawn; its explaining confirm() dialog never shown
- SESS-4 SE-108 — "+ Add one" highlight button drawn; the add form never shown open
- SESS-5 CA-150 — "Put it back on the calendar" (Reinstate) button drawn; its confirm() text never shown

### SESS-4's Review tab: most of its 68 rows of machinery are simply absent
A single consolidated screen stands in for a surface the catalogue describes as the densest in the product; most individual controls, states and dialogs never appear.
- No audio-section error banner (SE-050), lore-generation badge/failure text (SE-053, SE-055), audio-processing failure text (SE-056), party feedback tally (SE-058), Approve action itself (SE-059), Retry (SE-062), explicit "Suggest wiki updates" button (SE-063), table-notes sub-disclosure (SE-070)
- Emphasise/un-emphasise is never demonstrated at all: no control, no undo, no star indicator (SE-080, SE-081, SE-083)
- Story-kind picker (`<select>` of combat/decision/reveal/travel/social/other) never shown (SE-078); no "was: ⟨original kind⟩" note on a relabelled event (SE-084)
- Regenerate has no running/elapsed-timer state, no stale notice, no failed notice (SE-088, SE-089, SE-090, IS-246)
- The full transcript — disclosure, edit control, and content — is never shown at all (SE-091, SE-092, SE-093), nor is any per-event transcript-line citation (IS-241) or failed-validation event example (IS-240)
- Per-highlight Edit and Delete are never shown (SE-109, SE-110), nor the empty state (SE-112)
- Attendance auto-fill read-error/retry never shown (SE-146); no explicit Present/Absent toggle or empty state (SE-145, partial)
- The unsaved-changes guard is discussed only in the page's own prose callout, never drawn as an actual confirm()/beforeunload still (SE-154)
- Character pin (API-023, IS-236, IS-237, IS-238), summarisation-run history (API-024), and per-speaker transcript stats (API-025) — all three explicitly promised "drawn fresh" by the header's own text — were not drawn at all
- Pronoun on transcript speaker labels never shown, because no transcript is shown (IS-233); GM speaker-naming UI never shown (IS-170)

### Post-session checklist moved to SESS-4 (D28) — correctly relocated, but with gaps in the move
- SESS-3 SE-095–SE-100 — correctly absent from the Read tab, replaced by SESS-4's "Still to do" section (D28)
- SESS-3/SESS-4 SE-101 — the one example drawn is the Failed state, and the pill vocabulary has no "Sent" variant at all, so this row's entire point (recap-email uses "Sent" not "Done") is never demonstrated anywhere
- SESS-3/SESS-4 SE-102 — only 4 of the catalogued 6 pill words appear ("Queued" and "Skipped" never shown)

### Transcript status: partial state coverage
- SESS-3 SE-048 — 4 of 5 badge states drawn (Ready/Processing/Failed/deleted); "Approved (in trash)" never shown
- SESS-3 SE-057 — no active in-trash deletion countdown (only the after-the-fact "gone" state exists)
- SESS-3 SE-064 — no "recorded before a timeline fix" (pre-#320) notice
- SESS-3 SE-065 — no "summarised under a limited configuration" notice
- SESS-3 SE-052 / SESS-4 SE-052 (also) — no processing-queue position/ETA note anywhere
- SESS-3 SE-066 — summary populated only; "No summary yet." placeholder never shown
- SESS-3 SE-104 / SE-111 / SE-113 — Highlights loading state, error text, and the "panel absent for non-GM with nothing approved" state are all missing

### Loot & XP is drawn as a one-line summary, not the itemised ledger the catalogue describes
- SESS-3 SE-133 — no itemised loot list (name×qty, holder), no per-member XP breakdown, no colour-coded gold ledger

### D17 (timezone) applied on SESS-2, not consistently elsewhere
D17 ("one time, always the reader's own, with abbreviation") is correctly drawn on SESS-2, but not on the surfaces it also governs.
- SESS-1 IS-003 — no per-slot timezone treatment anywhere in the voting grid
- SESS-3 IS-003 — the played-session date line carries no timezone abbreviation at all (contrast SESS-1/2's "CDT")
- SESS-3/SESS-4 SE-015 (also) — the date/time line has no explicit "Confirmed:"/"Tentative:" label prefix

### GM actions missing from SESS-2 entirely
- SE-020 — no Edit (title/description) button
- SE-022 — no Complete Session control
- SE-009 — no cold-open Hide/Show toggle
- SE-094 — no audio/recording section at all, even for a GM viewing a confirmed session (where the gating rule says it should appear)
- SE-003 / SE-005 (also) — no "Prep this session" or "At the table →" quick links
- SE-011 / SE-024 (also) — no title/description edit form, no Detach-from-series control
- SE-132 (also) — the page's own Contents sub-list promises a "Notes" jump-link, but no `id="notes"` section exists anywhere in `confirmedDoc()` — the anchor target is missing entirely

### SESS-7 notes: D30's new "GM only" audience does not match old "GM Notes" semantics
- SE-139 / SE-140 (partial) — old "GM Notes" were catalogued as *public, shared with players*; D30's new "GM only" audience is explicitly private-to-GMs and excludes players — the opposite visibility. The closest match for a player-visible GM note is the new "table" audience, which lacks the "Public — shared with players" badge wording and per-author GM attribution. Worth flagging to the surface owner as a possible semantic mismatch, not just a drawing gap.
- SE-141 (partial) — the conflict-banner pattern exists but is never paired with the `who:'gm'` still
- CA-196 — the merge-notes modal (which explains it replaces the target's note) is not drawn anywhere in the lane

### Everything genuinely elsewhere (not a gap — correctly out of scope for this page)
20 placements are `elsewhere`: owned by CAMP-2, CAMP-5, CAMP-6, WIKI-3, HOME-1, PREP-1, or TABLE-1/4, none of which this lane draws. See the result JSON for the full list (`status: "elsewhere"`).

## Notable "replaced" findings (decisions correctly applied and verifiably drawn)
- SESS-2 SE-149 — D20 removes the ".ics works with Apple Calendar and Outlook" callout exactly as D20's own text names it as the example to cut
- SESS-5 SE-150, SE-157 — D9/D10 correctly strip the calendar panel and the recording panel from a cancelled session; the page's own caption explicitly names this as "also the fix for SE-157"
- SESS-3 SE-095–SE-100 — D27/D28's Read/Review split is faithfully executed
- SESS-7 SE-131/132/136/137/138 — D30's unified audience-switch panel replaces the three old panels

## Completeness assertion

Verified with `py -3 verify_d_session.py`: loaded `D-session.json` and `D-session.result.json`, built the expected set of `SURFACE|ID` keys from every placement in every surface, and asserted equality (no missing, no extra) plus a `kind` match per entry.

**Result: PASSED.** All 232 placements have a corresponding result entry; no extras; no kind mismatches.
