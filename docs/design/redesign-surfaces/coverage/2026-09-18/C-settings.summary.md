# C-settings coverage audit — summary

Group: `C-settings` — CAMP-9 (General, in lane2.html) and CAMP-12 (Discord, in lane2.html), plus
CAMP-10, CAMP-11, CAMP-13, CAMP-14, CAMP-15, CAMP-16, CAMP-17 and the finished CAMP-9 (lane2b.html).

**145 placements total.**

## Counts per status

| status | count |
|---|---|
| drawn | 79 |
| partial | 38 |
| MISSING | 8 |
| elsewhere | 17 |
| deferred | 2 |
| behaviour | 1 |
| **total** | **145** |

## Every MISSING, grouped by theme

**A whole control/dialog promised by the surface's own header, never drawn anywhere**
- CAMP-10 CA-226 — no loading state or error message ever drawn for the Invites panel.
- CAMP-15 CA-111 — no disable-pack inline reason form ("Recorded in the audit log"), though CAMP-15's own header promises it under "Opens".
- CAMP-15 CA-120 — no import error message ever shown anywhere near the import form.
- CAMP-13 CA-089 — no "Test transcription connection" button or verdict anywhere in the ASR half of the AI panel (the LLM half has one).

**A whole source-mode of a form never rendered**
- CAMP-15 CA-114 — the import form's source toggle is permanently pinned to "A file"; the URL field (and its http(s)/50 MiB/JSON-zip constraints) is never drawn.

**A planned/decided feature mentioned only in prose, never drawn**
- CAMP-16 IS-321 — scene↔Foundry map pairing (D33): none of its four states (unpaired/paired/map missing/not connected) appear in foundryDoc(); only named in the header's decision note.
- CAMP-11 IS-195 — the hosted-instance "recipient needs a free slot" constraint on accepting an ownership offer is never mentioned or shown.

**A placement whose row specifically asks this surface to draw a piece, and nothing does**
- CAMP-14 IS-088 — the row calls out "CAMP-14 (levels setting)" as this surface's share of reputation-level configuration; nothing on the Wiki settings page shows any levels control.

## Every partial, grouped by theme

**Role variant: only the GM/edit view drawn, member/read-only view absent**
- CAMP-9 CA-016 — campaign-name heading: only GM's editable field shown; no member read-only view, and Settings is hidden from players in the Contents nav entirely.
- CAMP-9 CA-017 — game-system text/Linked badge: same GM-only gap; also the "hidden when blank" state is never shown.
- CAMP-9 CA-019 — description display: same GM-only gap; "hidden when blank" state also missing.

**A busy/in-flight state listed in the row's notes, never invoked**
- CAMP-10 CA-223 — "New invite link" form's busy "Creating…" never shown.
- CAMP-11 CA-030 — "Offer ownership"'s busy "Offering…" never shown.
- CAMP-9 CA-075 — Edit-form Save's busy "Saving…" and inline error never shown.
- CAMP-13 CA-091 — "Save AI settings"'s busy "Saving…" and success/error banners never shown.
- CAMP-15 CA-119 — "Load the pack"'s busy state never invoked; outcome banner and warnings list also never drawn.
- CAMP-17 CA-022 — "Export the campaign"'s busy state never invoked.
- CAMP-17 CA-200 — Delete modal's inline "Export the campaign" busy state never shown.

**Error/failure verdict shown for one twin control but not the other**
- CAMP-12 CA-055 — webhook "Test it" has no sent/failed verdict at all (only the channel test shows one).
- CAMP-12 CA-058 — channel test shows only the success verdict; no failure verdict or busy state.
- CAMP-13 CA-083 — LLM "Test it" shows only the success verdict; error, capability-gap count, and the "hidden while using instance default" state are missing.
- CAMP-12 CA-057 — channel-ID field's inline validation error is never shown, only the valid state.

**A pill/status control that only ever shows one of its two named states**
- CAMP-13 CA-077 — LLM section's status pill only ever reads "This campaign's own"; "Using instance default" never shown for LLM.
- CAMP-13 CA-084 — ASR section's status pill only ever reads "The instance's"; "This campaign's own" never shown for ASR.

**A confirm() dialog promised by the row's notes, never drawn**
- CAMP-15 AD-146 / CA-109 — "Export"/"Remove" pack buttons drawn, but the confirm() naming the record count (named explicitly under CAMP-15's header "Opens") never appears.

**A mode/option in a listed set never rendered**
- CAMP-13 CA-073 — audio-retention mode select shows 3 of 4 catalogued modes; "retain indefinitely" for audio is missing.
- CAMP-15 CA-117 — "Records visible to" is catalogued as a 3-way choice (Default (GM only)/Everyone/GM only); drawn as a 2-option toggle, collapsing the default-vs-pinned distinction.
- CAMP-10 CA-219 — dead-link reason shows "Expired" and "Used up" but never "No longer works".

**Wording drawn does not match the specific helper text the row calls for**
- CAMP-12 CA-056 — Server field's hint reads "The bot is in this server," not the catalogued "leave blank to use webhook only" guidance, which never appears.

**A "before/after" or transitional state only half-shown**
- CAMP-13 CA-076 — D25's "kept and inert" panel is drawn (superseding the old "absent entirely" behaviour), but the loading state "Loading AI settings…" is never shown.
- CAMP-13 IS-312 — names both the default and the cap, but only the "within range" value is shown; "using the default" and "at the cap" states are missing.
- CAMP-13 IS-313 — the retention-shortening confirm is drawn only for the "transcripts only" case; "audio only", "both", and "nothing old enough (no prompt)" are missing.
- CAMP-13 IS-314 — only "configured then switched off" is drawn; "never configured (no panel)" is missing.
- CAMP-15 IS-315 — the "no licence + here's the fix" state and its modal are drawn, but no pack row ever shows the "after" state (a licence the GM set, marked as theirs).
- CAMP-15 AD-147 — the import form is fully drawn, but the affirmation-changed (422 re-arm) state and the post-import outcome/warnings states are never shown.
- CAMP-15 CA-118 — same affirmation box; "Loading the affirmation…" and the 422 re-arm state never shown.
- CAMP-9 CA-060 — reminders list never reaches 3 set, so the "+ Optional fourth reminder" label swap is never shown.
- CAMP-9 CA-052 / CA-216 — game-system control's loading state and "No registry systems available — use free text." message never shown.
- CAMP-9 CA-100 — convert-queue's loading/empty/error/per-row-busy states never shown, only the populated list.
- CAMP-13 CA-086 — ASR key field only shown in its "no key set" state; "Remove the stored transcription key" action never demonstrated.
- CAMP-15 AD-144 / CA-103 — pack list's own empty-state and list-level loading/error states (parity with the admin-scope AD-103–109) never shown, though individual per-pack states (loading, failed, disabled) are.
- CAMP-17 CA-023 — "Archive it" button drawn, but its confirm() dialog, busy "Archiving..." state, and the hidden-once-already-archived state are all missing.
- CAMP-17 CA-202 — Delete modal's Cancel/Delete drawn, but inline error and busy "Deleting…" states are missing.

## Deferred (marked speculative in the catalogue)
- CAMP-9 IS-215 — feedback attribution setting, marked "(speculative)".
- CAMP-14 IS-227 — full calendar definition, marked "(speculative — most of #126 is already covered by #593's world_date)".

Note: three other speculative-marked rows (CAMP-17 IS-224/225/226, the Clone flow) were nonetheless
drawn in full via `cloneModal()`, so those are classified `drawn`, not `deferred` — the mockup went
ahead and built them despite the catalogue's speculative tag.

## behaviour
- CAMP-12 EX-038 — silent backend recording of a Discord delivery failure; its visible form is the
  separate CA-008 banner (drawn on SH-8, classified `elsewhere` here).

## Completeness assertion

Verified with `py -3`: loaded `C-settings.json` and `C-settings.result.json`, built the expected set
of `SURFACE|ID` keys from every placement in the group file, and asserted it equals the result file's
key set exactly (no missing, no extra), and that each entry's `kind` matches the group file's `kind`.

**Result: PASSED.** 145 expected placements, 145 result entries, 0 missing, 0 extra, 0 kind mismatches.

## Output files
- `C-settings.result.json`
- `C-settings.summary.md` (this file)
