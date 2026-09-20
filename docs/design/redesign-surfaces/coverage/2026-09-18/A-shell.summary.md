# A-shell coverage audit summary

Pages: `lane1.html` (SH-1, SH-2, SH-3, SH-4, SH-5, SH-9), `lane2.html` (SH-6, SH-8).
58 placements across 8 surfaces.

## Counts per status

| status | count |
|---|---:|
| drawn | 29 |
| partial | 5 |
| replaced | 6 |
| behaviour | 9 |
| elsewhere | 1 |
| deferred | 1 |
| MISSING | 7 |
| **total** | **58** |

## MISSING and partial, grouped by theme

**Single-campaign edge states for the Contents switcher never drawn** — the fixture
campaign always has two campaigns, so the switcher's other states have no still.
- SH-2 SH-018 (partial) — only the "≥2 campaigns" dropdown state is rendered; 0-campaigns,
  1-campaign-not-inside-it and 1-campaign-inside-it are only described in prose.
- SH-2 SH-019 (MISSING) — the single-campaign plain (non-clickable) name state has no still at all.

**A control quietly dropped, not replaced**
- SH-1 CA-001 (MISSING) — no clickable "← Campaigns" link back to the dashboard in the app
  bar; the crumb is static text, and nothing on the page states this was intentionally replaced.

**The Settings navigation gap the lane admits itself**
- SH-3 IS-310 (MISSING) — no Contents sub-list or "‹ Settings" back bar for the nine settings
  sections is drawn; rail() always shows a single flat "Settings" entry. lane2.html's own
  retrospective says "It never drew the way back," and D21 only prescribes a future fix.

**A banner defined in code but never rendered in any still**
- SH-8 CA-007 (MISSING) — the ownership-offer-pending banner (`BANNER.offerPending`) never
  appears as its own card; it only surfaces as a name inside another banner's folded "Also:" line.
- SH-8 IS-193 (MISSING) — `BANNER.lapsed` is defined (rank, text, Renew/Export actions) but no
  `shot()` anywhere passes `show:['lapsed']`; neither active nor lapsed state is shown.

**Busy/in-flight states missing from banners that are otherwise drawn**
- SH-8 CA-006 (partial) — the ownership-offer-received banner is drawn; its busy state
  (buttons disabled while the request is in flight) is not.
- SH-8 CA-009 (partial) — the archived banner is drawn (owner and non-owner variants); the busy
  "Restoring…" state is not.

**A planned account-menu entry the header itself asked to be mocked, both ways**
- SH-4 IS-190 (MISSING) — SH-4's header explicitly calls for "with vs without the later Plan &
  billing entry," but `accountMenu()` never renders a billing item in any still.

**A list has a bulk action but no per-item one**
- SH-5 IS-160 (partial) — "Mark all read" is drawn; there is no per-row control anywhere in
  `bellPanel()`'s row markup to mark a single notification read.

**An edge-case state not drawn**
- SH-4 SH-037 (partial) — the OS-follows-Auto default theme state is drawn; the private-browsing
  localStorage-fallback state (the row's own note) is never shown.

**A surface whose absence can't be verified because the surface itself is never drawn**
- SH-6 IS-309 (MISSING) — Table mode (TABLE-1) is never drawn anywhere in lane 1 or lane 2, so no
  still can show the live bar's absence inside it.

## Completeness check

Verified with `py -3`: loaded `A-shell.json` and `A-shell.result.json`, built the expected set of
`SURFACE|ID` keys from every placement in the group file, and compared it against the result
file's keys (also checked each entry's `kind` matches the group file and `status` is one of the
seven allowed values). **Result: PASS** — expected count 58, result count 58, zero missing, zero
extra, zero bad statuses, zero kind mismatches.
