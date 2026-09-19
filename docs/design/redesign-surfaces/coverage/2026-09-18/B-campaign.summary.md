# Coverage audit — Group B-campaign (lane2.html: CAMP-1, CAMP-2, CAMP-3, CAMP-8)

## Counts per status (113 placements)

| status | count |
|---|---|
| drawn | 42 |
| partial | 30 |
| MISSING | 34 |
| replaced | 5 |
| deferred | 1 |
| elsewhere | 1 |
| behaviour | 0 |

## MISSING and partial, grouped by theme

### A whole control never expanded: the character/member edit forms (CAMP-8)
The inline character add/edit form is never shown expanded anywhere on this page — only
the display row and its "Edit" trigger button are drawn. Everything that lives *inside*
that form is therefore missing, not just a state of it:
- CAMP-8 CA-043 — inline character add/edit form (name, pronouns, "also heard as") never expanded.
- CAMP-8 CA-044 — character sheet URL/notes fields (inside the same unexpanded form).
- CAMP-8 CA-045 — GM-only wiki-link selector (inside the same unexpanded form).
- CAMP-8 CA-046 — Save/Cancel/"Delete character" (inside the same unexpanded form).
- CAMP-8 IS-276 — fallback manual character-sheet URL/notes field (same gap).

### A whole control never expanded: invite and add-member flows (CAMP-8)
- CAMP-8 CA-029 — "Transfer ownership…" control: absent entirely, not just unexpanded.
- CAMP-8 CA-031 — invite panel embedded in the member list header: never shown expanded.
- CAMP-8 CA-033 — add-member-by-name search (query box, loading, results, "No account found"): never expanded.
- CAMP-8 CA-225 — compact invite-link panel inside the "no account found" fallback: depends on CA-033, also absent.
- CAMP-8 CA-050 — "Assign to account" stub search (query, results, empty state, Cancel): never expanded, only the trigger button shown.
- CAMP-8 CA-012 (also) — the invite panel CA-012's checklist action opens is never shown on CAMP-8.
- CAMP-8 CA-026 — "Invite players" is shown; the toggled "Hide invite" + expanded panel state is not (partial).
- CAMP-8 CA-027 — "Add someone" button is shown; its expanded inline search box is not (partial).
- CAMP-8 CA-032 — approval list is shown; its per-row busy/disabled state is not (partial).

### Foundry actor sync is entirely absent from Members (CAMP-8)
Catalogued as five separate CAMP-8 rows; none of the underlying behaviour or UI (fetch,
key stats, deep link, "Last synced", manual refresh) appears anywhere on the page.
- CAMP-8 IS-272 — fetch/store Foundry actor data by character name.
- CAMP-8 IS-273 — member list renders key stats + deep link from stored actor payload.
- CAMP-8 IS-274 — "Last synced" timestamp per member.
- CAMP-8 IS-275 — manual "refresh" to re-sync actor data.

### Sheet links and wiki-linked names never appear (CAMP-8)
Every character name on this page is rendered as a plain `<span>`, never as a link, and
no "Sheet" link is drawn anywhere — affecting the sole-character row, the multi-character
row, and the imported-stub row alike.
- CAMP-8 CA-037 — sole-character line: Sheet link missing; wiki-link variant missing (partial).
- CAMP-8 CA-038 — multi-character list: same two gaps (partial).
- CAMP-8 CA-048 — stub row: wiki-link variant missing (partial).

### Success/error/busy feedback after an action (CAMP-1, CAMP-2, CAMP-3, CAMP-8)
A first still shows the form or control; the state after submitting it (success, error,
or busy) is consistently the piece left undrawn across every surface in this lane.
- CAMP-1 SE-006 — "Previously on": loading/error/empty states of the recap panel never shown (partial).
- CAMP-1 SE-025 — RSVP: busy "Saving…" and the Maybe/No confirmation-text variants, plus error text, never shown (partial).
- CAMP-2 CA-095 — session filter/search: no 2-char-disabled or busy "Searching…" state anywhere.
- CAMP-2 CA-097 — no zero-results empty state anywhere.
- CAMP-2 CA-098 — no search-error state anywhere.
- CAMP-2 CA-151 — "Load more" busy "Loading…" state missing (partial).
- CAMP-2 CA-194 — merge-notes modal "Loading note…" busy state missing (partial).
- CAMP-2 CA-197 — merge-notes modal busy "Saving…" and disabled-until-valid submit missing (partial).
- CAMP-3 CA-124 — "Recurring series created…" success banner: never shown, text absent from the page entirely.
- CAMP-3 CA-128 — Regenerate's own "Requesting…" busy label never shown distinctly (partial).
- CAMP-3 CA-141 — session-form error message: `o.err` never set in any shot.
- CAMP-3 CA-142 — busy "Creating…" state never shown (partial).
- CAMP-8 CA-004 — "Erasure queued…" success banner: never shown, text absent entirely.
- CAMP-8 CA-206 — erase modal: inline error and busy "Erasing…" missing (partial).

### The DateTimePicker component itself is never drawn (CAMP-3)
Every time in the new-session form is a single free-text input pre-filled with a
formatted string ("Mon 22 Sep, 8:00 PM"), not the structured date + hour(1–12) +
minute(:00/:15/:30/:45) + AM/PM picker the catalogue describes.
- CAMP-3 CA-214 — DateTimePicker's separate fields never drawn anywhere on this page.
- CAMP-3 CA-215 — DateTimePicker's optional hint line: has nothing to attach to, never appears.
- CAMP-3 CA-132 — the "your device's timezone" fallback label for the picker never shown; only the campaign-timezone label appears (partial).

### The session-edit and reschedule flows are never drawn, only creation (CAMP-3)
`sessionFormDoc`'s `editing` flag is coded but `o.editing` is never true in any shot —
every CAMP-3 still is "A new session," never "Edit Session N."
- CAMP-3 SE-011 — GM edit session title/description: `editing` state never invoked.
- CAMP-3 SE-012 — title-suggestion chips in the edit context, and the non-GM "renders nothing" variant: neither shown (partial).
- CAMP-3 SE-018 (also) — reschedule form (date+time only): no still shows it; CAMP-1's "Change the time" button opens nothing drawn here.
- CAMP-3 SE-019 (also) — reopen-for-voting: structurally resembles the vote-mode creation shot, but its "Please provide at least 2 proposed times." validation text is never shown, and no shot is explicitly framed as reopening a session vs. creating one (partial).
- CAMP-3 CA-148 (also) — "Reuse" pre-fill from a cancelled session: destination form shown, but never in its pre-filled state (partial).
- CAMP-3 CA-131 — "recurring series" checkbox is only ever shown ticked (series mode); plain, un-ticked Direct mode is never drawn as its own still (partial).

### Campaign-level session settings catalogued on the session form are only in Settings (CAMP-3)
- CAMP-3 CA-062 — "Auto-close voting after N hours": only in Settings → General (CAMP-9), never on the session form.
- CAMP-3 CA-063 — "Minimum players (quorum)": same — only in Settings → General, never on the session form.

### Prep-surface features listed as "also" on CAMP-3 are not drawn on this page at all
- CAMP-3 PR-042 — Prep's "Series Titles" result list: absent; PREP-1 isn't a lane-2 surface.
- CAMP-3 PR-044 — Prep's "Series Titles" manual form: absent, same reason.
- CAMP-3 SE-100 — PostSessionChecklist's "Next-session titles" row: absent, SESS-3 isn't a lane-2 surface.

### Role-variant rows never demonstrated (CAMP-2, CAMP-8)
- CAMP-2 CA-144 — proposed and in_progress session-status styling: never shown; the shared fixture data has no session in either state (partial).
- CAMP-2 CA-146 — "End session" (in_progress row action): the code's action ternary has no in_progress branch at all, so this can never render regardless of data.
- CAMP-2 CA-147 — "Undo complete" (GM + completed row): no shot pairs a GM viewer with the Completed tab, so it never renders even though the code supports it.
- CAMP-8 CA-034 — "Player" role pill: never drawn; only the GM pill ever appears, players get no chip at all (partial).
- CAMP-8 CA-040 — "Remove GM": never shown, no second GM exists in the fixture; and the control is hidden on the owner's own row, contradicting the row's note that it should include the owner's row (partial).

### Empty-state wording incomplete across tabs (CAMP-2)
- CAMP-2 CA-143 — only the Upcoming tab's GM/player empty wording is shown; Completed's and Cancelled's own empty-state text is never drawn (partial).

### The checklist's not-shown states (CAMP-1)
- CAMP-1 CA-010 — checklist card: only the "3 left" state is shown; dismissed, all-4-done and archived-campaign states never drawn (partial).
- CAMP-1 CA-011 — "Set timezone" checklist item: shown only in its done state; the not-done state with the actual action button never appears (partial).

### Search-result content detail missing (CAMP-2)
- CAMP-2 CA-096 — search result rows show title + a line of text, but no highlighted match snippet and no distinct "occurred date" field (partial).

### Heading/label patterns paraphrased or dropped without a decision (CAMP-8)
- CAMP-8 CA-025 — "Members (N)" heading pattern: the count only appears in body prose, not in the heading itself (partial).
- CAMP-8 CA-048 — stub row wiki-link variant missing (also listed above); see Sheet-links theme.
- CAMP-8 CA-049 — "<role> owner of <lore entry>" badges on the imported stub row: entirely absent.

### Generic error banner never demonstrated (CAMP-8)
- CAMP-8 CA-003 (also) — the shared inline action-error banner (SH-7) never appears in any CAMP-8 still.

## Replaced (by decision, drawn correctly)
- CAMP-1 IS-003 — superseded by D17 (one clock, not two); replacement drawn.
- CAMP-1 SE-149 — removed per D20 (no explanatory callouts); confirmed absent, per the decision.
- CAMP-2 CA-092, CA-093, CA-094 — superseded by D16 (filter wins; transcript search moves to the app-bar switch); replacements drawn.

## Deferred
- CAMP-1 IS-213 — marked "(speculative)" in the catalogue row itself; nothing drawn, correctly.

## Elsewhere
- CAMP-3 CA-207 — the row's own note states it is hosted on SESS-1, not CAMP-3.

## Outputs
- Result: `…\scratchpad\audit\B-campaign.result.json` (113 entries, one per SURFACE|ID placement)
- Summary: `…\scratchpad\audit\B-campaign.summary.md` (this file)

## Completeness assertion
Verified with `py -3` (`verify_b_campaign.py`): every `SURFACE|ID` placement listed in
`B-campaign.json` (113 total) has a matching entry in `B-campaign.result.json`, with no
missing keys, no extra keys, and matching `kind` for every entry. **PASSED.**
