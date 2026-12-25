# Ledger TB: Live play — the GM's Shelf and the players' Table

Scope read:
- `webapp/frontend/src/pages/SessionShelf.jsx` (1597 lines) — full read
- `webapp/frontend/src/components/ShelfPalette.jsx` (169 lines) — full read
- `webapp/frontend/src/components/AddToShelf.jsx` (121 lines) — full read, plus every call site (`WikiArticle.jsx`, `GeneratorPanel.jsx`, `CampaignPlanning.jsx` import, `workbenchTools.jsx` sibling control)
- `webapp/frontend/src/components/shelfText.js` (17 lines) — full read
- `webapp/frontend/src/components/generationPreview.js` (131 lines) — full read
- `webapp/frontend/src/components/ColdOpenPanel.jsx` (247 lines) — full read, plus its two mount sites (`SessionShelf.jsx`, `SessionTable.jsx`; also `SessionDetail.jsx`, out of scope, noted only)
- `webapp/frontend/src/pages/SessionTable.jsx` (177 lines) — full read
- `webapp/frontend/src/hooks/useUnsavedChangesWarning.jsx` (124 lines) — full read, to describe the Tonight-notes save guarantee accurately
- `webapp/frontend/src/components/InlineError.jsx` (47 lines) — full read, to describe the shared error/retry pattern accurately
- `webapp/frontend/src/components/workbenchTools.jsx` — read lines 600–800 (the session-prep tool's own "Add to shelf"/"Save to this session" actions)
- `webapp/frontend/src/pages/CampaignPlanning.jsx` — read the "Session Shelf" header-link block (~1020–1058) and the `AddToShelf` import

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| TB-001 | "← Session" breadcrumb link back to the session page | GM | `SessionShelf.jsx:1373-1378` | | TABLE-1 |
| TB-002 | "Session Shelf" static page title | GM | `SessionShelf.jsx:1380-1382` | | TABLE-1 |
| TB-003 | Session switcher dropdown: jump to another session's shelf in the same campaign | GM | `SessionShelf.jsx:1385-1401`, ordering `SessionShelf.jsx:65-76`, label `SessionShelf.jsx:78-83` | desktop only (`hidden sm:block`); label is title/date + `(status)`; dated sessions sort oldest→newest, undated sort after all dated ones | TABLE-1 |
| TB-004 | "Copy from…" select in the header: merges another session's shelf cards onto this one | GM | `SessionShelf.jsx:1402-1408`, handler `1241-1254`, control `SessionShelf.jsx:89-111` | desktop only; disabled while copying; select is a placeholder that always snaps back to "Copy from…" after a pick; hidden entirely if no other sessions exist; no confirmation before merging | TABLE-1 |
| TB-005 | Same "Copy from…" control repeated inside the empty-shelf state | GM | `SessionShelf.jsx:1489-1503` | only shown when this shelf has 0 cards and other sessions exist | TABLE-1 |
| TB-006 | "Find" button opens the Ctrl-K quick-switcher | GM | `SessionShelf.jsx:1409-1418` | desktop only; shows the `Ctrl K` hint chip | TABLE-1 |
| TB-007 | "Table view" link to the player-facing view | GM | `SessionShelf.jsx:1419-1425` | desktop only; tooltip "What the players see — only what you've revealed" | TABLE-1 + TABLE-2 |
| TB-008 | "Recording" link to the session page's recording anchor | GM | `SessionShelf.jsx:1429-1435` | desktop only; tooltip "Start or stop the recording, and see who the bot can hear"; navigates fully away from the board (recording controls are not embedded here) | TABLE-1 + TABLE-4 |
| TB-009 | "End-of-session sweep" button opens the sweep panel | GM | `SessionShelf.jsx:1436-1443` | desktop only | TABLE-5 |
| TB-010 | Cold-open "Previously on" strip: last session's title/date + recap summary, with a "read the full recap" link when truncated | GM | `ColdOpenPanel.jsx:165-196`, mounted `SessionShelf.jsx:1447` | hidden entirely if there is no recap, no open quests, and nothing carried forward | TABLE-1 |
| TB-011 | Cold-open "Open quests (N)" list, each with its status | GM | `ColdOpenPanel.jsx:197-216` | hidden if there are no open quests | TABLE-1 |
| TB-012 | Cold-open "N card(s) carried forward onto this shelf" note | GM | `ColdOpenPanel.jsx:218-222` | only shown when carried count > 0 | TABLE-1 |
| TB-013 | Dismiss (×) the cold-open strip, remembered per session | GM | `ColdOpenPanel.jsx:136-139,235-243`, storage `dismissKey` `ColdOpenPanel.jsx:29` | persists in `localStorage`; once dismissed it never reappears for that session, even after a reload | TABLE-1 |
| TB-014 | Cold-open load-error line, with retry, and no dismiss control | GM | `ColdOpenPanel.jsx:118-127` | "Couldn't load the recap of last session." | TABLE-1 + SH-7 |
| TB-015 | Scene bar: chips for "All", each named scene, and "Unfiled" (only if any card is untagged), each showing a card count | GM | `SessionShelf.jsx:141-190` | the whole bar is hidden until at least one card carries a scene tag | TABLE-1 |
| TB-016 | Click a scene chip to filter the board to that scene | GM | `SessionShelf.jsx` `onPick`/`matchesScene:135-139` | filtering only hides cards — their stored x/y is untouched, so switching back restores the exact layout | TABLE-1 |
| TB-017 | Per-card scene picker: assign to an existing scene, clear to "No scene", or "+ New scene…" (swaps to an inline text input) | GM | `SessionShelf.jsx:256-314`, on the card `SessionShelf.jsx:664` | new-scene input: autofocus, Enter commits, Escape cancels, blur commits | TABLE-1 |
| TB-018 | A scene exists only as a name tagged on ≥1 card — creating and retiring a scene has no dedicated management UI; it happens implicitly through per-card tagging | GM | `SessionShelf.jsx:113-121` (comment) | no bulk rename or delete of a scene name | TABLE-1 |
| TB-019 | Freeform card board: absolute positions the GM sets by hand; a never-placed card cascades into a default grid spot rather than stacking at the origin | GM | `SessionShelf.jsx:1515-1538`, `positionFor:56-63` | | TABLE-1 |
| TB-020 | Drag a card by its header to reposition it | GM | `SessionShelf.jsx:510-512`, `onPointerMove:1131-1149` | touch-capable (`touchAction: none`) | TABLE-1 |
| TB-021 | Resize a card via its corner grip | GM | `SessionShelf.jsx:676-693` | minimum 180×120; default new-card size 240×220 | TABLE-1 |
| TB-022 | Card position/size persists to the server on release | GM | `savePosition:SessionShelf.jsx:1154-1169` | saves the card's *live* board position at save time, not the one captured when the drag started, so a retry after a failure always saves "where it is now" | TABLE-1 |
| TB-023 | Failed position/size save shown as an inline banner naming the card, with retry | GM | `positionError` state `SessionShelf.jsx:963`, banner `1463-1472` | board still visually shows the new (unsaved) position; a reload before the retry succeeds silently reverts it | TABLE-1 + SH-7 |
| TB-024 | Card kind badge: "Generated" / "Wiki" / "Note", colour-coded | GM | `KIND_BADGES:SessionShelf.jsx:41-45`, rendered `493,600-604` | a card with an unrecognised/missing kind defaults to the "Note" badge | TABLE-1 |
| TB-025 | "· carried" tag on a card pinned in from an earlier session | GM | `SessionShelf.jsx:605-612` | shown only when `pin_origin_session_id` differs from the session currently open; tooltip "Carried forward from an earlier session" | TABLE-1 |
| TB-026 | NPC "glance face": a one-line lead (want, else occupation), up to 3 quick facts, and a 🗣 voice/mannerism cue | GM | `npcGlance`, `generationPreview.js:45-61`, rendered `SessionShelf.jsx:620-639` | only for generation cards whose output has a `name` plus one of want/occupation/voice_cue/secret/pronouns; the NPC's secret is deliberately withheld even from the glance | TABLE-1 |
| TB-027 | Non-NPC glance face: a clamped 3-line text gist | GM | `SessionShelf.jsx:640-646` | | TABLE-1 |
| TB-028 | "Show more" / "Show less" toggle | GM | `SessionShelf.jsx:498,650-660` | only shown when there's a glance face or the preview text exceeds 140 characters | TABLE-1 |
| TB-029 | Expanded card body: full preview text, whitespace preserved | GM | `SessionShelf.jsx:614-619` | | TABLE-1 |
| TB-030 | Pin / unpin a card ("carry forward to later sessions") via a header icon | GM | `togglePin:SessionShelf.jsx:1283-1295`, icon `516-543` | filled indigo pin icon once pinned; tooltip differs by state | TABLE-1 |
| TB-031 | Reveal-to-table icon on a card header, opens the reveal modal | GM | `SessionShelf.jsx:544-569` | icon turns emerald once the card has an active reveal; tooltip "Shown to the table — reveal again to update it" vs. "Reveal to the table" | TABLE-1 |
| TB-032 | Spotlight icon on a card header — puts it on stage | GM | `SessionShelf.jsx:570-586` | tooltip "Spotlight (or press its number)" | TABLE-1 |
| TB-033 | Remove a card from the shelf via its header × — deletes immediately, no confirmation | GM | `removeCard:SessionShelf.jsx:1211-1222`, button `587-594` | clears the spotlight stage first if the removed card was the one on it | TABLE-1 |
| TB-034 | The on-board card gets a highlighted border/ring while it is the one currently on the spotlight stage | GM | `SessionShelf.jsx:500-506` | | TABLE-1 |
| TB-035 | "Tonight's notes" per-card text field | GM | `TonightNotes:SessionShelf.jsx:210-254`, on the card `665-672`, on the stage `764-771` | autosaves 1.5 s after the last keystroke and immediately on blur; an unsaved edit warns before a tab close/reload (`beforeunload`), but **not** before an in-app navigation (e.g. clicking "← Session" or switching sessions mid-keystroke) — only `useUnsavedChangesWarning` is wired here, not the in-app-blocking `useUnsavedChangesPrompt` | TABLE-1 |
| TB-036 | Tonight-notes follows the stored value if the card changes underneath the GM (a reload, a sweep) without clobbering an edit in progress | GM | `SessionShelf.jsx:217-219` | | TABLE-1 |
| TB-037 | Spotlight stage panel ("On stage") — the currently spotlit card shown large, fixed to the screen | GM | `SpotlightStage:SessionShelf.jsx:697-775` | | TABLE-1 |
| TB-038 | Spotlight position counter "N / total" | GM | `SessionShelf.jsx:709-716` | hidden when only one card is visible, or when the staged card sits outside the currently active scene (shows nothing rather than a wrong number) | TABLE-1 |
| TB-039 | Prev (‹) / Next (›) buttons cycle the spotlight | GM | `SessionShelf.jsx:717-737`, `cycleSpotlight:1297-1306` | shown only when more than one card is visible; cycles within the active scene's cards only | TABLE-1 |
| TB-040 | Clear-stage (×) button | GM | `SessionShelf.jsx:738-746` | | TABLE-1 |
| TB-041 | Stage body: kind badge, title, full card text | GM | `SessionShelf.jsx:749-761` | | TABLE-1 |
| TB-042 | Stage has its own copy of the Tonight's-notes field (same component/behaviour as the board card's) | GM | `SessionShelf.jsx:763-772` | | TABLE-1 |
| TB-043 | Keyboard: number keys 1–9 spotlight the Nth *visible* card | GM | `SessionShelf.jsx:1330-1339` | numbered against the active scene's cards, not the whole shelf; ignored while typing in a field or while the palette is open | TABLE-1 |
| TB-044 | Keyboard: Arrow-Right / `]` and Arrow-Left / `[` cycle the spotlight forward/back | GM | `SessionShelf.jsx:1340-1346` | only live while something is already spotlit | TABLE-1 |
| TB-045 | Keyboard: Escape clears the spotlight | GM | `SessionShelf.jsx:1323-1329` | only if a card is spotlit, not typing in a field, and the palette is closed | TABLE-1 |
| TB-046 | Keyboard: Ctrl-K / Cmd-K toggles the Find palette | GM | `SessionShelf.jsx:1311-1317` | the one shortcut on the page that still fires while focus is in a text field | TABLE-1 |
| TB-047 | Reveal modal: "What the players see" text box, pre-filled with what was shown last time (`card.player_text`); blank means "use the card's read-aloud text" (server decides the safe default) | GM | `RevealModal:SessionShelf.jsx:380-484`, textarea `432-439` | | TABLE-1 |
| TB-048 | Reveal modal: "Show on" checkboxes — Players (in Quest Board) / Discord (the campaign channel) | GM | `SessionShelf.jsx:441-459`, `REVEAL_TARGET_OPTIONS:36-39` | the Reveal button is disabled with zero targets checked; the target list is a fixed pair, not derived from whether the campaign actually has Discord connected | TABLE-1 + EXT-2 |
| TB-049 | Reveal modal: Cancel / Reveal buttons, busy label "Revealing…" | GM | `SessionShelf.jsx:464-480` | | TABLE-1 |
| TB-050 | Reveal modal: a 422 (e.g. nothing safe to show, or a target that can't be dispatched to) stays in the modal next to the fix; any other error closes the modal and surfaces on the page instead | GM | `SessionShelf.jsx:402-409,461` | | TABLE-1 + SH-7 |
| TB-051 | Reveal modal closes on backdrop click without saving | GM | `SessionShelf.jsx:413-419` | shared click-outside-to-close pattern, also used by the sweep panel and the Ctrl-K palette | TABLE-1 + SH-7 |
| TB-052 | On success, the shown text and revealed flag are saved back onto the card, so re-opening Reveal is pre-filled with what the table last saw | GM | `onRevealed:SessionShelf.jsx:1270-1281` | | TABLE-1 |
| TB-053 | "Shown to the table" strip: live list of everything currently revealed this session | GM | `RevealedStrip:SessionShelf.jsx:326-370`, mounted `1473-1481` | hidden entirely when there are zero live reveals and no error; the only place an "orphan" reveal (its source card since removed) can still be found and taken down | TABLE-1 |
| TB-054 | Each reveal row: title + comma-joined target names | GM | `SessionShelf.jsx:349-355` | | TABLE-1 |
| TB-055 | "Un-reveal" a shown item | GM | `SessionShelf.jsx:356-365`, `unreveal:1040-1071` | busy label "Taking down…"; a card can be revealed more than once (e.g. to two targets at once, or re-revealed later) and only flips back to GM-only once none of its reveals remain up | TABLE-1 |
| TB-056 | "Shown to the table" load-error, with retry | GM | `SessionShelf.jsx:327-336` | | TABLE-1 + SH-7 |
| TB-057 | End-of-session sweep panel: a triage pass over tonight's cards | GM | `SweepPanel:SessionShelf.jsx:784-937` | the row list is a snapshot taken when the panel opens — a card's row keeps showing its outcome even as the live board changes underneath it | TABLE-5 |
| TB-058 | Sweep row: "Promote to wiki" — kicks off an AI clean-up draft | GM | `promote:SessionShelf.jsx:791-804` | success shows "✓ Draft created — Review →" linking to the wiki draft-review page; a 422 shows inline on that row; other errors bubble to the page-level error | TABLE-5 + WIKI-9 |
| TB-059 | Sweep row: "Carry forward" — pins the card | GM | `carryForward:SessionShelf.jsx:806-816` | shows "Carried ✓"; the card stays on the live board | TABLE-5 |
| TB-060 | Sweep row: "Discard" — deletes the card | GM | `discard:SessionShelf.jsx:818-828` | shows "Discarded ✓"; also removes it from the live board immediately | TABLE-5 |
| TB-061 | Sweep row busy/disabled state while an action is in flight for that row | GM | `SessionShelf.jsx` `status.busy` | | TABLE-5 |
| TB-062 | Sweep panel empty state: "Nothing on the shelf." | GM | `SessionShelf.jsx:849-852` | | TABLE-5 |
| TB-063 | Sweep panel "Done" button closes it | GM | `SessionShelf.jsx:925-932` | | TABLE-5 |
| TB-064 | Shelf loading state: "Loading…" | GM | `SessionShelf.jsx:1457` | | TABLE-1 |
| TB-065 | Shelf top-level fetch-error banner | GM | `SessionShelf.jsx:1458-1462` | plain red text, **no retry button** — unlike the position-save and reveals-list errors on the same page | TABLE-1 + SH-7 |
| TB-066 | Empty-shelf state: explanatory copy pointing at Prep/wiki's "Add to shelf" | GM | `SessionShelf.jsx:1482-1506` | includes the "Copy from…" fallback (TB-005) when other sessions exist | TABLE-1 |
| TB-067 | Empty-scene state: the active scene filter matches no cards | GM | `SessionShelf.jsx:1508-1513` | only shown when the shelf has cards overall but none in the current filter | TABLE-1 |
| TB-068 | Shelf auto-refreshes from the server on tab focus/visibility change, plus a 20 s poll backstop | GM | `refresh:SessionShelf.jsx:1104-1129` | reconciliation is non-destructive: it never clobbers a card mid-drag or with unsaved local edits, it only adds new cards and drops removed ones. Since #1659 each refresh takes every card as the server has it (hit points, conditions and notes included), keeping its place on this board, and is skipped if a card changed here while it was on its way | TABLE-1 |
| TB-069 | Reconciliation is how a card added from another tab (Prep or the wiki's "Add to shelf") appears on the board without a manual reload | GM | `SessionShelf.jsx:1100-1103` (comment) | | TABLE-1 |
| TB-070 | Six header controls — session switcher, Copy from, Find, Table view, Recording, End-of-session sweep — are hidden below the `sm` breakpoint, with no phone-only replacement; only the back link and title remain | GM | `SessionShelf.jsx:1393,1407,1412,1422,1432,1440` | phone-only state | TABLE-1 |
| TB-071 | Ctrl-K quick-switcher: single search box, autofocused on open | GM | `ShelfPalette.jsx:17-25,116-124` | placeholder "Jump to a card or wiki entry…" | TABLE-1 |
| TB-072 | Instant local match against tonight's shelf cards (title + full text), full list shown before typing anything | GM | `ShelfPalette.jsx:27-35` | | TABLE-1 |
| TB-073 | Debounced (200 ms) wiki search across the campaign once text is entered, capped at 6 results | GM | `ShelfPalette.jsx:43-51`, `WIKI_LIMIT:13` | no wiki section at all until the box has text | TABLE-1 + WIKI-1 |
| TB-074 | Results grouped under "On the shelf" / "In the wiki" section headers | GM | `ShelfPalette.jsx:131-143` | | TABLE-1 |
| TB-075 | Each result row shows a type badge ("Card", or the wiki entry's type / "Wiki") | GM | `ShelfPalette.jsx:154-157` | | TABLE-1 |
| TB-076 | "No matches." empty state | GM | `ShelfPalette.jsx:126-128` | | TABLE-1 |
| TB-077 | Arrow Up/Down move the highlighted row; mouse hover also moves it; the highlight resets to the first row whenever the query text changes | GM | `ShelfPalette.jsx:89-95,146,67-72` | | TABLE-1 |
| TB-078 | Enter activates the highlighted row | GM | `ShelfPalette.jsx:96-98,74-87` | a shelf hit puts that card on the spotlight stage, switching the board's active scene to the card's own scene first if needed so the board shows it behind the stage; a wiki hit opens the article in a **new browser tab**, leaving the shelf in place | TABLE-1 + WIKI-3 |
| TB-079 | Escape, or a click on the backdrop, closes the palette | GM | `ShelfPalette.jsx:99-102,108-111` | | TABLE-1 |
| TB-080 | Footer keyboard hint: "↑↓ to move · Enter to open · Esc to close" | GM | `ShelfPalette.jsx:163-165` | | TABLE-1 |
| TB-081 | "Add to shelf" session-target picker: a dropdown of the campaign's proposed/confirmed/in-progress sessions, soonest first, defaulting to the in-progress one else the soonest upcoming | GM | `AddToShelf.jsx:23-36,90-103`; embedded on a wiki article `WikiArticle.jsx:1792-1796` (GM only) and after any generic Prep tool result `GeneratorPanel.jsx:612-628` | | WIKI-6 / PREP-2 + TABLE-1 (destination is the session's shelf) |
| TB-082 | "Add to shelf" button, caller-set label, busy label "Adding…" | GM | `AddToShelf.jsx:104-111` | | WIKI-6 / PREP-2 + TABLE-1 |
| TB-083 | Inline success/error status line after adding ("Added to the session's shelf." / the error message) | GM | `AddToShelf.jsx:112-118` | | WIKI-6 / PREP-2 + TABLE-1 |
| TB-084 | Empty state when there is no upcoming session: explanatory text and a link to the campaign to schedule one, instead of hiding the control | GM | `AddToShelf.jsx:54-74` | fixed for #382 — previously this rendered nothing, which read as "this can't be shelved" | WIKI-6 / PREP-2 + TABLE-1 |
| TB-085 | The session-prep tool's own dedicated "Add to shelf" — no picker, always targets the session the sheet is already about | GM | `workbenchTools.jsx:649-673,775-782` | success message links "Open the shelf" for that session; deliberately kept separate from the generic `AddToShelf` picker so a GM is never offered "add to shelf" twice with different semantics (`workbenchTools.test.jsx:660-662`) | PREP-2 + TABLE-1 |
| TB-086 | Prep-page "Session Shelf" header link — the entry point from Prep into the shelf | GM | `CampaignPlanning.jsx:1050-1057` | shown only when an eligible upcoming/in-progress session exists; hidden on phone | PREP-1 + TABLE-1 |
| TB-087 | Card title fallback: "Untitled" when a card's snapshot has no title | GM | `shelfText.js:8-10` | | TABLE-1 |
| TB-088 | Card preview text varies by snapshot kind: a wiki card shows the entry's summary, a generation card runs through the shared preview formatter, anything else shows nothing | GM | `shelfText.js:12-17` | | TABLE-1 |
| TB-089 | Description/read-aloud generation preview: one-liner and/or paragraph | GM | `generationPreview.js:66-69` | | TABLE-1 |
| TB-090 | Rumor-mill preview: each rumor as a bullet with its truth tag | GM | `generationPreview.js:72-76` | | TABLE-1 |
| TB-091 | Random-table preview: roll → result rows | GM | `generationPreview.js:79-81` | | TABLE-1 |
| TB-092 | Loot-parcel preview: optional flavour line, then each item with quantity and estimated value/currency | GM | `generationPreview.js:84-93` | | TABLE-1 |
| TB-093 | NPC voice-cues preview: each cue as a bullet | GM | `generationPreview.js:96-98` | | TABLE-1 |
| TB-094 | Session-prep-sheet preview: strong start, numbered scenes, secrets & clues, NPCs (with notes), loose ends | GM | `formatPrep:generationPreview.js:13-31` | | TABLE-1 |
| TB-095 | Instant-NPC full-text preview: pronouns, occupation, want, secret, voice | GM | `generationPreview.js:106-116` | the secret is only ever visible in this expanded text, never in the glance face (TB-026) | TABLE-1 |
| TB-096 | Flavour-only preview | GM | `generationPreview.js:119` | | TABLE-1 |
| TB-097 | Unrecognised output shape falls back to the first list-shaped field (bulleted), else any plain string fields, so an unknown generator tool still shows something rather than a blank card | GM | `generationPreview.js:121-129` | | TABLE-1 |
| TB-098 | Table view's cold-open strip: fold it away and bring it back, rather than a permanent dismiss | member | `ColdOpenPanel.jsx:225-233`, mounted `SessionTable.jsx:136` | separate `localStorage` key from the GM's dismiss key (`collapsedKey` vs. `dismissKey`), so hiding it on the Shelf doesn't hide it at the Table or vice versa | TABLE-2 |
| TB-099 | "Previously on — show" link when folded | member | `ColdOpenPanel.jsx:153-160` | | TABLE-2 |
| TB-100 | "Hide" button when expanded (collapsible mode) | member | `ColdOpenPanel.jsx:225-233` | | TABLE-2 |
| TB-101 | Cold-open load-error line, with retry, on the Table view too | member | `ColdOpenPanel.jsx:118-127` | same component/behaviour as TB-014, member-facing here | TABLE-2 + SH-7 |
| TB-102 | "At the table" page: a read-only, player-safe list of everything the GM has revealed this session | member | `SessionTable.jsx:1-176` | readable by **any campaign member**, not only players — the backend enforces membership, not a role | TABLE-2 |
| TB-103 | "← Session" breadcrumb link | member | `SessionTable.jsx:115-120` | | TABLE-2 |
| TB-104 | "Connection lost, retrying…" stale banner | member | `SessionTable.jsx:124-131`, `stale` state `52` | shown only once an initial load has succeeded and a later poll then fails; the reveal list itself stays on screen, unchanged, rather than being replaced by an error | TABLE-2 + SH-7 |
| TB-105 | Polls for new reveals every 8 s, plus a refresh on window focus / tab visibility | member | `POLL_MS:SessionTable.jsx:36`, `93-109` | | TABLE-2 |
| TB-106 | Loading state: "Loading…" | member | `SessionTable.jsx:139` | | TABLE-2 |
| TB-107 | Initial-load error banner — distinct from the stale banner: this is "there was never a successful first load" | member | `SessionTable.jsx:140-144,84` | | TABLE-2 |
| TB-108 | Empty state: "Nothing has been shown to the table yet. Anything your GM reveals this session will appear here." | member | `SessionTable.jsx:146-151` | | TABLE-2 |
| TB-109 | Reveal list, newest first: title, the time it was revealed (locale time string), and the player-safe text | member | `SessionTable.jsx:153-172`, `revealedAtLabel:38-42` | | TABLE-2 |
| TB-110 | No un-reveal control, no editing, and no keyboard shortcuts on this page — taking something back down is GM-only, from the Shelf's "Shown to the table" strip (TB-055) | member | (absence, by design) | | TABLE-2 |
| TB-111 | No scene concept on the Table view — every reveal appears in one flat, chronological list regardless of which scene its source card belonged to on the Shelf | member | (absence, contrast with TABLE-1's scene bar) | | TABLE-2 |
| TB-112 | The Table view's own campaign-id fetch is silent on failure — it only powers the nav bar's campaign links, and nothing rendered on the page itself depends on it | member | `SessionTable.jsx:53-69` | | TABLE-2 |

## Surfaces found

- Session Shelf header toolbar — `SessionShelf.jsx:1371-1445`
- Cold-open "Previously on" strip, non-collapsible (Shelf) and collapsible (Table) variants — `ColdOpenPanel.jsx`, mounted `SessionShelf.jsx:1447` and `SessionTable.jsx:136` (also `SessionDetail.jsx:1797`, out of this ledger's scope)
- Scene bar — `SessionShelf.jsx:141-190`
- Card board (freeform, drag/resize) — `SessionShelf.jsx:1515-1538`
- Shelf card — `SessionShelf.jsx:486-695`
- Spotlight stage panel — `SessionShelf.jsx:697-775`
- Reveal-to-table modal — `SessionShelf.jsx:380-484`
- "Shown to the table" strip — `SessionShelf.jsx:326-370`
- End-of-session sweep panel — `SessionShelf.jsx:784-937`
- Ctrl-K quick-switcher (shelf cards + wiki) — `ShelfPalette.jsx`
- "Add to shelf" session-target picker — `AddToShelf.jsx`, embedded in `WikiArticle.jsx:1792` and `GeneratorPanel.jsx:613`
- Session-prep tool's own "Add to shelf" / "Save to this session" buttons — `workbenchTools.jsx:619-673,756-800`
- Prep page's "Session Shelf" header link — `CampaignPlanning.jsx:1050-1057`
- "At the table" player/member page — `SessionTable.jsx`

## NO FIT

None. Every feature found in this scope placed onto an existing skeleton surface — mainly TABLE-1, TABLE-2, and TABLE-5, with secondary placements on WIKI-3, WIKI-6, WIKI-9, PREP-1, PREP-2, EXT-2, and SH-7 where the feature's home page or ultimate destination lives elsewhere.

## Notes for the designer

- The Shelf's header hides six controls below the `sm` breakpoint — session switcher, Copy from, Find, Table view, Recording, and End-of-session sweep — leaving only the back link and title on phone, with no phone-specific replacement (TB-070).
- The skeleton's TABLE-1 notes list "who's here" as part of the GM face; it isn't actually on the Shelf. That lives in `RecordingPanel` on the session detail page, reached only by leaving the board via the "Recording" link (TB-008).
- Ctrl-K is the only shortcut that fires while typing in a text field — every other shortcut (1–9, arrows, Escape) is suppressed while a form field has focus (TB-043-046).
- Tonight-notes only guards against closing the tab (`beforeunload`); there is no in-app-navigation guard, so clicking "← Session" or switching sessions mid-keystroke, before the 1.5 s debounce fires, silently drops the note (TB-035).
- Card removal and "Copy from" both act immediately with no confirmation dialog — an exception to the app's usual confirm-tier pattern (TB-004, TB-033).
- The reveal modal's target list (Players / Discord) is a fixed, hardcoded pair, not derived from whether the campaign actually has a Discord channel connected (TB-048).
- A card can be revealed to more than one target at once; "un-revealed" only flips the card's own indicator back to GM-only once none of its reveals remain up (TB-055).
- Spotlight numbering (1–9) and the position counter both key off "what's on screen right now" — a card outside the active scene has no number, and if it's already on stage, its counter goes blank rather than wrong (TB-038, TB-043).
- Scenes have no rename/delete control of their own — a scene is purely the free-text tag shared by its member cards; renaming one means retyping the tag on every card in it (TB-018).
- The Shelf's own top-level load error has no retry button, unlike the position-save and reveals-list errors on the very same page (TB-023, TB-056, TB-065) — worth deciding if that's deliberate.
- "Add to shelf" (the generic picker) and the session-prep tool's own dedicated "Add to shelf" are two different controls by design (#374) — a redesign that unifies "send this to a session" should keep "the tool that already knows its session skips the picker" (TB-081, TB-085).
- The Table view is open to any campaign member, not only players, and has no scenes, no un-reveal control, and no shortcuts — a flat, read-only, chronological list (TB-102, TB-110, TB-111).
- A stale poll on the Table view keeps the last-known reveal list on screen and adds a "Connection lost, retrying…" banner rather than blanking it, specifically so a silent stall isn't mistaken for "GM hasn't revealed anything" (TB-104).
- "Promote to wiki" from the sweep panel hands off into the separate wiki draft-review flow rather than completing inline — the sweep panel's own success state is just a link out (TB-058).
- "Copy from" replaces the board wholesale with the server's merged result; it isn't an incremental/reversible append, which matters if the mockup implies undo.
