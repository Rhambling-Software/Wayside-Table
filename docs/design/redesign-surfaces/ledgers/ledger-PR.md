# Ledger PR: GM Prep workspace and generation tools

Scope read:
- `webapp/frontend/src/pages/CampaignPlanning.jsx` (1154 lines)
- `webapp/frontend/src/components/workbenchTools.jsx` (1389 lines)
- `webapp/frontend/src/components/GeneratorPanel.jsx` (635 lines)
- `webapp/frontend/src/components/GenerationHistory.jsx` (155 lines)
- `webapp/frontend/src/components/BeatNotesEditor.jsx` (222 lines)
- `webapp/frontend/src/components/LorePicker.jsx` (210 lines)
- `webapp/frontend/src/components/WorkbenchResultActions.jsx` (199 lines)
- `webapp/frontend/src/components/generationPreview.js` (131 lines) — path in scope note said `utils/`; actual file lives at `components/generationPreview.js`
- `webapp/frontend/src/components/ElapsedTimer.jsx` (87 lines)
- Followed into scope (imported UI needed to describe the above):
  - `webapp/frontend/src/components/AddToShelf.jsx` (122 lines) — generic shelf-picker reused by 8 of 9 GeneratorPanel tools
  - `webapp/frontend/src/components/BlockedState.jsx` (51 lines) — non-GM blocked screen
  - `webapp/frontend/src/components/InlineError.jsx` (48 lines) — shared error line
  - `webapp/frontend/src/vocabulary.js` lines 1–79 — tool/group labels (`TOOL_LABELS`, `toolLabel`, `PREP`, `QUESTS`)
  - `webapp/frontend/src/api/planning.js` (83 lines) — confirms request shapes for arcs/threads/beat-notes/names endpoints cited below

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| PR-001 | Prep page header: breadcrumb link back to the campaign ("← {campaign name}") | GM | `pages/CampaignPlanning.jsx:1035-1040` | falls back to "Campaign" if name not loaded | PREP-1 |
| PR-002 | Page title "Prep" next to the breadcrumb | GM | `pages/CampaignPlanning.jsx:1042` (uses `PREP` vocab const) | | PREP-1 |
| PR-003 | "Pre-generating name suggestions…" status text beside the title | GM | `pages/CampaignPlanning.jsx:1043-1047` | only shown when prefetch status is "queued"; hidden below `lg` breakpoint (`hidden lg:inline`) | PREP-1 |
| PR-004 | "Session Shelf" link in the header | GM | `pages/CampaignPlanning.jsx:1050-1057` | only rendered if a target session exists (`defaultSessionId`); hidden below `sm`; links to `/sessions/{id}/shelf` | PREP-1 + TABLE-1 |
| PR-005 | Page-level loading state ("Loading…", centered) | GM | `pages/CampaignPlanning.jsx:944-950` | shown while campaign/members/sessions fetch is in flight | PREP-1 |
| PR-006 | Page-level error state (fetch of campaign/members/sessions failed) | GM | `pages/CampaignPlanning.jsx:965-971` | full-screen red text, no retry button, replaces entire page | PREP-1 |
| PR-007 | Blocked state for a non-GM who reaches the Prep URL | member (non-GM) | `pages/CampaignPlanning.jsx:952-963`, `components/BlockedState.jsx` | message "Prep is for the GM of this campaign."; detail explaining the page; links "Back to the campaign" and "Back to dashboard"; deliberately friendlier than a bare "GM access only" because this page is reached via a shared link (#382) | PREP-1 |
| PR-008 | Name-prefetch fired once per page load, silently, right after GM-gate passes | GM | `pages/CampaignPlanning.jsx:908-920` | guarded by a ref so it never re-fires on remounts/StrictMode | PREP-1 (background) |
| PR-009 | Name-prefetch error banner | GM | `pages/CampaignPlanning.jsx:1132-1136`, `916-919` | shown inline above the active tool regardless of which tool is open; wording: "Couldn't pre-generate name suggestions — the tools here still work, but anything that asks the model will be slower the first time. {error}"; commonest cause noted in code as no LLM endpoint configured (503) | PREP-1 |
| PR-010 | Left rail tool palette (desktop, `md`+): 6 top-level entries | GM | `pages/CampaignPlanning.jsx:1063-1085` | entries: Session Prep, Story Arcs, Quests, NPCs, Names, At the Table; active entry highlighted (`aria-current`); clicking selects that group's first tool | PREP-2 |
| PR-011 | Mobile tool `<select>` replacing the rail | GM | `pages/CampaignPlanning.jsx:1089-1102` | shown only below `md`; grouped via `<optgroup>` per palette group, one `<option>` per leaf tool | PREP-2 |
| PR-012 | Sub-tabs for a palette group with more than one tool | GM | `pages/CampaignPlanning.jsx:1104-1130` | `role="tablist"`; only rendered when the active group has >1 leaf tool; hidden below `md` (mobile select already flattens the choice) | PREP-2 |
| PR-013 | Deep link opens directly on a named tool (`?tool=`) | GM | `pages/CampaignPlanning.jsx:882-885` | falls back to `session_prep` if the id is unknown or absent; read once into state, not a live binding | PREP-2 |
| PR-014 | Deep link preselects a session inside the opened tool (`?session=`) | GM | `pages/CampaignPlanning.jsx:886`, `GeneratorPanel.jsx:99-107` | only applies if that session is one the tool's `sessionSelect` field would offer anyway | PREP-1 + PREP-2 |
| PR-015 | "Re-open" a past run from Generation History switches to its tool and re-seeds that tool's inputs/result | GM | `pages/CampaignPlanning.jsx:926-935`, `GeneratorPanel.jsx:254-260,276-279` | only for tool ids in `WORKBENCH_REOPEN_TOOL_IDS` (all GeneratorPanel tools); silently no-ops for other rows; **"names" is in this set but its renderer ignores the reopened run entirely** — see Notes | PREP-2 + PREP-3 |
| PR-016 | Leaving a tool clears any pending "reopened run" seed | GM | `pages/CampaignPlanning.jsx:939-942` | any edit/tool switch means the panel's own draft, not the reopened run's, going forward | PREP-2 |
| PR-017 | Confirm: discard unsaved prep notes when switching session in the Beat Planner's own picker | GM | `pages/CampaignPlanning.jsx:264-272` | `confirm("You have unsaved prep notes for the current session. Switching sessions will discard them. Continue?")`; only guards the Beat Planner's *own* dropdown, not outside navigation | PREP-1 |
| PR-018 | Confirm: discard unsaved prep notes when switching the Session Prep tool's session field | GM | `GeneratorPanel.jsx:398-413` | same confirm text/behavior as PR-017, triggered from any `sessionSelect` field paired with a dirty `beatNotes` field (in practice, `session_prep`'s Session field) | PREP-2 |
| PR-019 | Confirm: delete a Story Arc | GM | `pages/CampaignPlanning.jsx:130-137` | `confirm("Delete this arc?")` | PREP-4 |
| PR-020 | Confirm: delete a Quest/plot thread | GM | `pages/CampaignPlanning.jsx:375-382` | `confirm("Delete this thread?")` | WIKI-13 |
| PR-021 | Tool group: Session Prep — bundles the prep-sheet generator, the Beat Planner, and Series Titles under one entry (#374) | GM | `pages/CampaignPlanning.jsx:814-838` | comment explains rationale: each palette entry is "a job", not a flat tool list | PREP-1 + PREP-2 |
| PR-022 | Session Prep tool: generate a structured prep sheet for a chosen session | GM | `components/workbenchTools.jsx:806-903` | async; produces Strong start, Scenes, Secrets & clues, NPCs, Loose ends, grounded in the session's notes, last summaries, open quests and the wiki | PREP-1 |
| PR-023 | Session Prep input: session picker | GM | `workbenchTools.jsx:819-828` | limited to proposed/confirmed/in_progress; auto-selects in-progress else soonest upcoming; label includes date via `sessionPickerLabel` | PREP-1 |
| PR-024 | Session Prep input: "Notes for this session" — the live Beat Notes editor embedded in the tool | GM | `workbenchTools.jsx:830-844` | full `BeatNotesEditor` (see PR-057–PR-064); hint: "Saved to the session, and the main thing this sheet is built from." | PREP-1 |
| PR-025 | Session Prep input: "What I want from this session (this sheet only)" direction textarea | GM | `workbenchTools.jsx:846-853` | not persisted — steers this one generation only, per its own hint text | PREP-1 |
| PR-026 | Session Prep: empty state when no upcoming session exists | GM | `workbenchTools.jsx:855-860` | whole panel body replaced with "No upcoming sessions." | PREP-1 |
| PR-027 | Session Prep: busy state with elapsed timer | GM | `workbenchTools.jsx:815`, `GeneratorPanel.jsx:578-584` | hint: "usually under a minute on a warm model" | PREP-1 |
| PR-028 | Session Prep result: rendered sheet (strong start italic, numbered scenes, bulleted secrets & clues, bulleted NPCs, bulleted loose ends) | GM | `workbenchTools.jsx:676-754` | | PREP-1 |
| PR-029 | Session Prep result: NPC names auto-link to a matching wiki article by title | GM | `workbenchTools.jsx:710-740`, `GeneratorPanel.jsx:373-385` (`needsLoreEntries`) | case-insensitive title match against all campaign lore entries; unmatched NPCs render as plain text | PREP-1 + WIKI-3 |
| PR-030 | Session Prep result action: "Save to this session" | GM | `workbenchTools.jsx:619-647` | appends the formatted sheet to the session's existing beat notes (re-reads current notes immediately before writing, so nothing is clobbered); disabled until a read-probe confirms the notes are readable; success message links "Open the session" | PREP-1 + SESS-7 |
| PR-031 | Session Prep: "Save to this session" disabled + tooltip when the session's notes can't be read | GM | `workbenchTools.jsx:592-611,761-774` | button title: "This session's existing prep notes could not be read, so there is nothing safe to add to."; button label reads "Checking prep notes…" while the probe is outstanding | PREP-1 |
| PR-032 | Session Prep result action: "Add to shelf" | GM | `workbenchTools.jsx:649-673` | adds a shelf card to *this* session specifically (not a generic session picker); success message links "Open the shelf" | PREP-1 + TABLE-1 |
| PR-033 | Session Prep: on-mount silent restore of the session's last matching run | GM | `GeneratorPanel.jsx:338-361`, `workbenchTools.jsx:866-883` | only restores if the stored run's session_id and direction text still match the panel's current inputs; a session that has since been played/cancelled is excluded outright | PREP-1 |
| PR-034 | Session Prep: changing the session clears the shown result | GM | `workbenchTools.jsx:820-825` (`clearsResultOnChange`), `GeneratorPanel.jsx:415-421` | | PREP-1 |
| PR-035 | Beat Planner: session picker (bespoke, not part of the Session Prep tool) | GM | `pages/CampaignPlanning.jsx:239-314` | same upcoming-session filter and default-selection rule as Session Prep; option label shows status in parens, e.g. "(confirmed)" | PREP-1 |
| PR-036 | Beat Planner: empty state, no active sessions | GM | `pages/CampaignPlanning.jsx:281-282` | "No upcoming sessions." | PREP-1 |
| PR-037 | Beat Planner: embeds the Beat Notes editor for the picked session | GM | `pages/CampaignPlanning.jsx:301-309` | remounted (keyed) per session so a switch starts from a clean load, never the previous session's draft | PREP-1 |
| PR-038 | Beat Planner reloads after another tool (Session Prep) writes the same session's notes | GM | `pages/CampaignPlanning.jsx:890,897,1003` | driven by page-level `prepNotesVersion` bump on any `onWrote` | PREP-1 |
| PR-039 | Series Titles tool: suggest titles for the next occurrence of a recurring session, from the last occurrence's summary | GM | `workbenchTools.jsx:1215-1266` | sync | PREP-1 |
| PR-040 | Series Titles input: "Occurrence" picker | GM | `workbenchTools.jsx:1223-1232` | limited to sessions with a `series_id` in an upcoming status; option label appends the series occurrence date when present | PREP-1 |
| PR-041 | Series Titles: empty state, no upcoming recurring occurrences | GM | `workbenchTools.jsx:1235-1239` | "No upcoming recurring-series sessions to title." | PREP-1 |
| PR-042 | Series Titles result: list of title/description suggestions, each with "Use this title" | GM | `workbenchTools.jsx:1070-1137` | clicking writes the session's title+description (`updateSession`); per-row "Titled this session {title}." confirmation or error, independent per row | PREP-1 + CAMP-3 |
| PR-043 | Series Titles: "No suggestions yet" message | GM | `workbenchTools.jsx:1092-1098` | shown when there's no prior summarised occurrence to draw from; points at the manual form below | PREP-1 |
| PR-044 | Series Titles footer: always-visible manual title/description form | GM | `workbenchTools.jsx:1140-1213,1265` | independent Save action and its own success/error line, separate from the suggestions list's (a known behavior gap noted in the file's own comment, workbenchTools.jsx:1254-1258) | PREP-1 + CAMP-3 |
| PR-045 | Series Titles: changing the occurrence clears the shown result | GM | `workbenchTools.jsx:1224-1229` | | PREP-1 |
| PR-046 | Series Titles: on-mount silent restore + explicit Re-open, gated to sessions still upcoming | GM | `workbenchTools.jsx:1242-1253` | | PREP-1 |
| PR-047 | Story Arcs group: bundles the Arc Board and the Arc Suggester (#374) | GM | `pages/CampaignPlanning.jsx:839` | | PREP-4 + PREP-2 |
| PR-048 | Arc Board: list of story arcs in campaign order | GM | `workbenchTools.jsx` n/a; `pages/CampaignPlanning.jsx:91-234` | shows title, colored status label, notes (if any) | PREP-4 + CAMP-6 |
| PR-049 | Arc Board: empty state, no arcs yet | GM | `pages/CampaignPlanning.jsx:163-165` | "No arcs yet — add one below." | PREP-4 |
| PR-050 | Arc Board: add an arc (title only) | GM | `pages/CampaignPlanning.jsx:103-114,222-232` | button disabled while empty/submitting; label "Adding…" while busy | PREP-4 |
| PR-051 | Arc Board: edit an arc inline (title, status, notes) | GM | `pages/CampaignPlanning.jsx:116-128,173-198` | status options: Planned / Active / Concluded (colored blue/green/gray); Save / Cancel | PREP-4 |
| PR-052 | Arc Board: delete an arc | GM | `pages/CampaignPlanning.jsx:130-137,213` | confirm() — see PR-019 | PREP-4 |
| PR-053 | Arc Board: reorder — move an arc up one position | GM | `pages/CampaignPlanning.jsx:139-154,201-202` | ↑ button only (no explicit "down" — achieved by moving the item below it up); disabled/dimmed on the top row; swaps `sort_order` with the previous arc via two concurrent PATCHes | PREP-4 |
| PR-054 | Arc Board: inline error banner on any arc operation failure | GM | `pages/CampaignPlanning.jsx:93,161` | boxed `InlineError` | PREP-4 |
| PR-055 | Arc Suggester tool: propose candidate story arcs grounded in recent sessions, existing arcs, open threads, and the wiki | GM | `workbenchTools.jsx:1348-1374` | async; hint "usually under a minute on a warm model" | PREP-4 + PREP-2 |
| PR-056 | Arc Suggester input: Count (1–6, default 3) | GM | `workbenchTools.jsx:1270-1272,1359-1366` | | PREP-4 + PREP-2 |
| PR-057 | Arc Suggester result: each suggestion shows title, premise, and bulleted hooks | GM | `workbenchTools.jsx:1300-1321` | | PREP-4 + PREP-2 |
| PR-058 | Arc Suggester result action: "Accept" — adds the suggestion to the Arc Board | GM | `workbenchTools.jsx:1278-1298` | creates a new arc with status "planned", notes composed from the premise and hooks; per-row busy/status | PREP-4 + PREP-2 |
| PR-059 | Arc Suggester: generic "Add to shelf" also offered on the raw suggestion set | GM | `GeneratorPanel.jsx:610-629` (not `ownsSaveActions`) | | PREP-2 + TABLE-1 |
| PR-060 | Beat Notes editor: loads the session's stored prep notes before allowing edits | GM | `components/BeatNotesEditor.jsx:91-118` | textarea disabled and placeholder reads "Loading…" until the read completes | PREP-1 |
| PR-061 | Beat Notes editor: load-failure state | GM | `BeatNotesEditor.jsx:159-172` | red banner: "Couldn't load this session's prep notes: {err} Saving is disabled until they load — writing now would replace notes you have not seen."; "Try again" retry button; Save stays disabled the whole time | PREP-1 |
| PR-062 | Beat Notes editor: stale/conflict state (notes changed elsewhere while a draft was being typed) | GM | `BeatNotesEditor.jsx:173-188` | amber banner: "These prep notes were updated elsewhere. Your unsaved edits are still here — save them, or discard them and reload."; "discard them and reload" link | PREP-1 |
| PR-063 | Beat Notes editor: Save disabled until the draft actually differs from the last loaded/saved value | GM | `BeatNotesEditor.jsx:77,206-217` | prevents an untouched empty editor from overwriting real notes with nothing (#303) | PREP-1 |
| PR-064 | Beat Notes editor: "Saved." confirmation | GM | `BeatNotesEditor.jsx:78,207` | shown only while the draft still matches what was just saved, for the session that save was for | PREP-1 |
| PR-065 | Beat Notes editor: save-failure banner | GM | `BeatNotesEditor.jsx:201-205` | red text below the textarea | PREP-1 |
| PR-066 | Beat Notes editor: writes are conditional on the last-read `updated_at` (optimistic concurrency) | GM | `BeatNotesEditor.jsx:126-131`, `api/planning.js:50-57` | a second tab/GM writing first surfaces as a save error rather than silently clobbering | PREP-1 |
| PR-067 | Beat Notes editor: unsaved-changes browser warning | GM | `BeatNotesEditor.jsx:79` (`useUnsavedChangesWarning`) | native "leave site" prompt while dirty | PREP-1 + SH-7 |
| PR-068 | Beat Notes editor: reloads when another surface says the notes moved | GM | `BeatNotesEditor.jsx:23-27,64-66,88-90` | driven by a `refreshToken` prop (e.g. Session Prep's "Save to this session"); held off instead of overwriting if the GM has unsaved typing (becomes the stale state, PR-062) | PREP-1 |
| PR-069 | Quests group: bundles the plot-thread tracker with the Rumor Mill ("only action is add as a plot thread") | GM | `pages/CampaignPlanning.jsx:840` | | PREP-2 + WIKI-13 |
| PR-070 | Quest Tracker: list of plot threads with open/closed counts | GM | `pages/CampaignPlanning.jsx:399-402` | "{n} open · {n} closed" | WIKI-13 + PREP-2 |
| PR-071 | Quest Tracker: "Show closed" / "Hide closed" toggle | GM | `pages/CampaignPlanning.jsx:403-409` | closed = completed/failed/abandoned | WIKI-13 |
| PR-072 | Quest Tracker: empty states | GM | `pages/CampaignPlanning.jsx:411-415` | "No open threads." (closed hidden) vs "No threads yet." (closed shown, still nothing) | WIKI-13 |
| PR-073 | Quest Tracker: per-thread "Players" visibility checkbox | GM | `pages/CampaignPlanning.jsx:358-364,431-443` | tooltip: "Visible to players — click to hide" / "Hidden from players — click to show"; PATCHes instantly, no confirm | WIKI-13 |
| PR-074 | Quest Tracker: thread row display — title (struck-through/dimmed when closed), colored status label | GM | `pages/CampaignPlanning.jsx:444-450` | statuses: Rumored (purple), Active (green), Completed (blue), Failed (red), Abandoned (gray) | WIKI-13 + PREP-2 |
| PR-075 | Quest Tracker: "Introduced: {session}" line when a thread is linked to a session | GM | `pages/CampaignPlanning.jsx:451-455,386-390` | falls back to a truncated id if the session isn't in the loaded list | WIKI-13 + PREP-2 |
| PR-076 | Quest Tracker: collapsed-row previews of the player summary and GM notes | GM | `pages/CampaignPlanning.jsx:456-461` | player summary in emerald, GM notes in gray, both `line-clamp-2`; hidden once the row is expanded for editing | WIKI-13 |
| PR-077 | Quest Tracker: Edit/Cancel toggle per thread, expanding an inline edit form | GM | `pages/CampaignPlanning.jsx:463-479,484-532` | fields: title, status, GM notes (labeled "private"), player summary (labeled "shown in the quest log"), introduced-session picker ("No session linked" option); Save button | WIKI-13 |
| PR-078 | Quest Tracker: delete a thread | GM | `pages/CampaignPlanning.jsx:375-382,480` | confirm() — see PR-020 | WIKI-13 |
| PR-079 | Quest Tracker: add-new-thread form | GM | `pages/CampaignPlanning.jsx:539-586` | fields: title (required), status select, introduced-session picker, player summary textarea, "Visible to players" checkbox with helper text "(GM notes stay private either way — only the player summary is shown)" | WIKI-13 + PREP-2 |
| PR-080 | Quest Tracker: inline error banner on any thread operation failure | GM | `pages/CampaignPlanning.jsx:320,397` | boxed | WIKI-13 |
| PR-081 | Rumor Mill tool: generate a batch of tavern-ready rumors, some true/false/distorted | GM | `workbenchTools.jsx:254-290` | sync | PREP-2 |
| PR-082 | Rumor Mill input: Count (1–12, default 5) | GM | `workbenchTools.jsx:151-153,264-270` | | PREP-2 |
| PR-083 | Rumor Mill input: "Ground in existing wiki articles" (multi-select) | GM | `workbenchTools.jsx:271-276` | LorePicker, multiple | PREP-2 |
| PR-084 | Rumor Mill result: each rumor tagged True (emerald) / Distorted (amber) / False (red) | GM | `workbenchTools.jsx:156-160,205-220` | | PREP-2 |
| PR-085 | Rumor Mill result action: "Add as plot thread" | GM | `workbenchTools.jsx:171-190` | creates a thread with status "rumored", `player_visible: false`, title truncated to 120 chars, notes recording the truth value and full text; per-row busy/status | PREP-2 + WIKI-13 |
| PR-086 | Rumor Mill result action: "Copy" (clipboard) | GM | `workbenchTools.jsx:192-203` | per-row success/failure text | PREP-2 |
| PR-087 | Rumor Mill: generic "Add to shelf" also offered | GM | `GeneratorPanel.jsx:610-629` | | PREP-2 + TABLE-1 |
| PR-088 | Rumor Mill: no on-mount silent restore (only explicit Re-open) | GM | `workbenchTools.jsx:284-286` (`restore.toValues` only, no `matches`) | count restored, grounding entries always reset to empty on restore | PREP-2 |
| PR-089 | NPCs group: bundles Instant NPC ("conjure one") with NPC Voice Cues ("then get voice cues for one") | GM | `pages/CampaignPlanning.jsx:841` | | PREP-2 |
| PR-090 | Instant NPC tool: draw a fully-formed NPC from a background-warmed pool | GM | `workbenchTools.jsx:993-1011` | draw mode — a fetch, not a generation, unless the pool is cold | PREP-2 |
| PR-091 | Instant NPC: no inputs; button label changes after first draw | GM | `workbenchTools.jsx:1000,1006` | "Conjure an NPC" → "Conjure another" | PREP-2 |
| PR-092 | Instant NPC: busy hint | GM | `workbenchTools.jsx:1004` | "instant from the warm pool; a few seconds if it has run dry" | PREP-2 |
| PR-093 | Instant NPC: empty-pool message | GM | `workbenchTools.jsx:1007` | "No NPC available yet — try again in a moment." | PREP-2 |
| PR-094 | Instant NPC result card: name, pronouns, occupation, want, secret, voice cue | GM | `workbenchTools.jsx:917-990` | any missing field simply omitted | PREP-2 |
| PR-095 | Instant NPC result action: "Save as wiki article" | GM | `workbenchTools.jsx:921-940` | entry_type "npc"; success message links "Open" to the new article | PREP-2 + WIKI-8 |
| PR-096 | Instant NPC: generic "Add to shelf" also offered, using the raw drawn item (no persisted result id to reference) | GM | `GeneratorPanel.jsx:610-629` | | PREP-2 + TABLE-1 |
| PR-097 | Instant NPC: prefetch pool warmed on mount and again after every draw | GM | `GeneratorPanel.jsx:363-369`, `workbenchTools.jsx:1009` (drawn again inside `runDraw`) | background, not user-visible beyond faster subsequent draws | PREP-2 |
| PR-098 | NPC Voice Cues tool: generate voice/mannerism cues for an existing NPC | GM | `workbenchTools.jsx:1015-1059` | sync | PREP-2 |
| PR-099 | NPC Voice Cues input: NPC picker (LorePicker restricted to entry type "npc") | GM | `workbenchTools.jsx:1023-1031` | Generate button disabled until an NPC is chosen (`canGenerate`) | PREP-2 |
| PR-100 | NPC Voice Cues result: bulleted cue list | GM | `workbenchTools.jsx:1042-1048` | | PREP-2 |
| PR-101 | NPC Voice Cues result actions: Save as wiki article / Append to entry / Copy | GM | `workbenchTools.jsx:1049-1056`, `components/WorkbenchResultActions.jsx` | default save title "{NPC} — voice & mannerisms", default type "npc"; Append targets the same NPC entry the cues were generated for | PREP-2 + WIKI-8 + WIKI-9 |
| PR-102 | NPC Voice Cues: no restore at all — Re-open just switches tools | GM | `workbenchTools.jsx` (no `restore` key on `npcVoiceConfig`), doc comment `workbenchTools.jsx:26-32` | LorePicker's value can't be rehydrated from a persisted `entry_id` alone | PREP-2 |
| PR-103 | Names tool: pre-generated (cached) or custom name suggestions across 13 categories | GM | `pages/CampaignPlanning.jsx:593-803` | bespoke component, **not** GeneratorPanel-based | PREP-2 |
| PR-104 | Names: session-context picker ("for saving names to the wiki") | GM | `pages/CampaignPlanning.jsx:700-717` | same upcoming-session filter/default as Beat Planner; empty message "No active sessions — create one to save names to the wiki." | PREP-2 |
| PR-105 | Names: Category select — 13 options | GM | `pages/CampaignPlanning.jsx:38-52,725-734` | Player Character, NPC, Settlement, Country, Geography, Organization, Deity, Business, Historical Event, Artifact, Creature, Concept, Document; changing category clears options/error/message | PREP-2 |
| PR-106 | Names: optional custom prompt | GM | `pages/CampaignPlanning.jsx:736-742` | blank → load cached suggestions; filled → generate custom options; requires a session to be selected if used (else inline error) | PREP-2 |
| PR-107 | Names: "Load Suggestions" / "Generate Options" button, label depends on whether a prompt is entered | GM | `pages/CampaignPlanning.jsx:748-756` | busy label "Loading…" | PREP-2 |
| PR-108 | Names: "Served from cache" badge | GM | `pages/CampaignPlanning.jsx:602,745-747` | shown only when results came from the pre-generated cache | PREP-2 |
| PR-109 | Names result: per-option name, editable description, "Use this name", "Re-roll description" | GM | `pages/CampaignPlanning.jsx:759-801` | both actions disabled without a session selected | PREP-2 |
| PR-110 | Names: "Use this name" saves the chosen name (with its edited description and the full option set) to campaign lore | GM | `pages/CampaignPlanning.jsx:676-692`, `api/planning.js:11-15` | success message: `Saved "{name}" and added it to the campaign lore.` | PREP-2 + WIKI-8 |
| PR-111 | Names: "Re-roll description" regenerates just the description text for one option | GM | `pages/CampaignPlanning.jsx:657-674` | | PREP-2 |
| PR-112 | Names: inline error banner | GM | `pages/CampaignPlanning.jsx:601,719` | boxed | PREP-2 |
| PR-113 | Names: no Generation History integration and no shelf action | GM | `pages/CampaignPlanning.jsx:593-804` | uses a session-scoped endpoint (`api/sessions.js`/`api/planning.js`), not the shared workbench-run pipeline that other tools use | PREP-2 + PREP-3 (absence) |
| PR-114 | At the Table group: bundles the three improv aids reached for mid-session (Description, Random Table, Loot Parcel) | GM | `pages/CampaignPlanning.jsx:843` | name coincides with the unrelated in-play "Table mode" surfaces — see Notes | PREP-2 |
| PR-115 | Read-Aloud Description tool: generate boxed sensory second-person text for a place/person/object/scene | GM | `workbenchTools.jsx:71-147` | sync | PREP-2 |
| PR-116 | Description input: free-text Subject | GM | `workbenchTools.jsx:79-86` | | PREP-2 |
| PR-117 | Description input: "Describe an existing wiki entry" (single LorePicker, optional) | GM | `workbenchTools.jsx:87-92` | | PREP-2 |
| PR-118 | Description input: Tone select — 9 options | GM | `workbenchTools.jsx:59-69,93-99` | Default, Ominous, Mysterious, Heroic, Grim/horror, Melancholy, Whimsical, Tense, Comedic | PREP-2 |
| PR-119 | Description: validation error when neither a subject nor a wiki entry is given | GM | `workbenchTools.jsx:101-106` | "Enter a subject or pick a wiki article to describe." | PREP-2 |
| PR-120 | Description result: one-liner (italic) plus paragraph | GM | `workbenchTools.jsx:126-137` | | PREP-2 |
| PR-121 | Description result actions: Save as wiki article / Append to entry (only if a wiki entry was the subject) / Copy | GM | `workbenchTools.jsx:121-146`, `WorkbenchResultActions.jsx` | default title = subject text or entry title | PREP-2 + WIKI-8 + WIKI-9 |
| PR-122 | Description: generic "Add to shelf" also offered | GM | `GeneratorPanel.jsx:610-629` | | PREP-2 + TABLE-1 |
| PR-123 | Random Table tool: generate a d6/d12/d20 roll table | GM | `workbenchTools.jsx:306-383` | sync | PREP-2 |
| PR-124 | Random Table input: Prompt (required) | GM | `workbenchTools.jsx:316-321,336-339` | validation error "Enter a prompt to generate a table." | PREP-2 |
| PR-125 | Random Table input: Die size select (d6/d12/d20, default d6) | GM | `workbenchTools.jsx:294-299,322-328` | | PREP-2 |
| PR-126 | Random Table input: "Ground in existing wiki articles" (multi-select, optional) | GM | `workbenchTools.jsx:329-334` | | PREP-2 |
| PR-127 | Random Table result: Roll/Result table | GM | `workbenchTools.jsx:353-374` | | PREP-2 |
| PR-128 | Random Table result actions: Save as wiki article (as a "document") / Copy | GM | `workbenchTools.jsx:375-380` | no Append option (no entry field on this tool) | PREP-2 + WIKI-8 |
| PR-129 | Random Table: generic "Add to shelf" also offered | GM | `GeneratorPanel.jsx:610-629` | | PREP-2 + TABLE-1 |
| PR-130 | Loot Parcel tool: generate a sized loot parcel from a source | GM | `workbenchTools.jsx:510-549` | sync | PREP-2 |
| PR-131 | Loot Parcel input: Source (required) | GM | `workbenchTools.jsx:519-525,534-537` | validation error "Enter a source for the loot parcel." | PREP-2 |
| PR-132 | Loot Parcel input: "Party level / size" (optional free text) | GM | `workbenchTools.jsx:526-533` | | PREP-2 |
| PR-133 | Loot Parcel result: optional flavor text plus an items table (Name/Qty/Value/Currency/Notes) | GM | `workbenchTools.jsx:436-508` | | PREP-2 |
| PR-134 | Loot Parcel result action: "Save as artifact" per item | GM | `workbenchTools.jsx:391-412` | creates a wiki lore entry, entry_type "artifact", body = notes + estimated value line; per-row busy/status | PREP-2 + WIKI-8 |
| PR-135 | Loot Parcel result action: "Add to ledger" per item | GM | `workbenchTools.jsx:414-434` | posts name/qty/est_value/currency/notes to the campaign loot ledger; per-row busy/status | PREP-2 + WIKI-12 |
| PR-136 | Loot Parcel: generic "Add to shelf" also offered on the whole parcel | GM | `GeneratorPanel.jsx:610-629` | | PREP-2 + TABLE-1 |
| PR-137 | Generic shared control: session picker for grounding/targeting a tool (`sessionSelect`) | GM | `GeneratorPanel.jsx:80-124,162-180` | soonest-first ordering; auto-select-first = in-progress else soonest upcoming; option label via `sessionPickerLabel` so an untitled session shows its date, not a bare "Untitled" | PREP-1 + PREP-2 |
| PR-138 | Generic shared control: wiki-article picker (`lorePicker` / `LorePicker.jsx`) | GM | `components/LorePicker.jsx` | search box (debounced 200ms, server-side), results grouped by entry type with sticky group headers, selected entries as removable chips, optional one-tap "Suggested" chips row (unused by current configs — no caller passes `suggestedEntries`), loading state "Searching…", empty states "No matching articles."/"No wiki articles yet.", closes on outside click | PREP-2 |
| PR-139 | Generic shared control: numeric input with min/max and safe-empty handling | GM | `GeneratorPanel.jsx:201-222` | clearing the field snaps back to the field's default rather than becoming NaN/0 unexpectedly | PREP-2 |
| PR-140 | Generic result-landing row: WorkbenchResultActions — "Save as wiki article" | GM | `components/WorkbenchResultActions.jsx:31-115,136-177` | inline expand-in-place form: title text field (pre-filled), entry-type select (all 13 lore types), Save/Cancel; success links to the new article | PREP-2 + WIKI-8 |
| PR-141 | Generic result-landing row: WorkbenchResultActions — "Append to entry" | GM | `WorkbenchResultActions.jsx:83-99,116-125` | only shown when the tool's own input named a target wiki entry; creates a review draft (never writes directly); success links to the draft-review screen | PREP-2 + WIKI-9 |
| PR-142 | Generic result-landing row: WorkbenchResultActions — "Copy" | GM | `WorkbenchResultActions.jsx:46-54,126-133` | clipboard only; success/failure text | PREP-2 |
| PR-143 | Generic result-landing row: AddToShelf — session picker + "Add to shelf" | GM | `components/AddToShelf.jsx` | independent of any session the tool itself used (e.g. Series Titles can shelve its result under a *different* session than the one it titled) — see Notes; success/failure text | PREP-2 + TABLE-1 |
| PR-144 | AddToShelf: empty state when there's no upcoming session to shelve to | GM | `AddToShelf.jsx:54-74` | "No upcoming session to add this to — schedule one first." with a link to the campaign page when `campaignId` is supplied | PREP-2 |
| PR-145 | Busy state: elapsed timer shown beside the Generate button while a tool runs | GM | `GeneratorPanel.jsx:578-584`, `components/ElapsedTimer.jsx` | "Elapsed {Xs / Xm Ys / Xh Ym}" plus a per-tool `busyHint`, defaulting to "usually a few seconds" (`WORKBENCH_HINT`) if the tool declares none; ticks once per second; clamps to zero against clock skew | PREP-1 + PREP-2 |
| PR-146 | Async-mode run: client-side polling with a hard timeout | GM | `GeneratorPanel.jsx:424-470` | polls every 1.5s up to ~60s (40 attempts); on timeout: "This is taking longer than expected — check Generation History shortly."; applies to `session_prep` and `arc_suggester`, the two async-mode tools | PREP-1 + PREP-2 |
| PR-147 | Async/sync run failure: inline red error box | GM | `GeneratorPanel.jsx:434-436,449-451,486-488,602-606` | shows the server's `error` message, or a generic "Generation failed. Try again." | PREP-1 + PREP-2 |
| PR-148 | Generation History panel: list of past tool runs | GM | `components/GenerationHistory.jsx` | header + description: "Past tool runs. Pin the ones you want to keep — unpinned runs are cleared after 30 days." | PREP-3 |
| PR-149 | Generation History: filter by tool | GM | `GenerationHistory.jsx:87-97` | dropdown only appears once ≥1 distinct tool has produced a run; options sorted by the tool's display label; "All tools" default | PREP-3 |
| PR-150 | Generation History row: tool label, status badge, pin marker, timestamp | GM | `GenerationHistory.jsx:108-124` | status badges: Pending (amber), Ready (emerald), Failed (red); pin marker 📌 with tooltip "Pinned"; timestamp via `toLocaleString()` | PREP-3 |
| PR-151 | Generation History row action: "Re-open" | GM | `GenerationHistory.jsx:126-132` | hands the row to the page, which switches tools and seeds the panel (see PR-015) | PREP-3 |
| PR-152 | Generation History row action: "Pin" / "Unpin" | GM | `GenerationHistory.jsx:60-68,133-139` | toggles retention past the 30-day unpinned cleanup | PREP-3 |
| PR-153 | Generation History row action: "Delete" | GM | `GenerationHistory.jsx:70-76,140-146` | no confirm() before deleting | PREP-3 |
| PR-154 | Generation History: empty state | GM | `GenerationHistory.jsx:104-106` | "No generations yet." | PREP-3 |
| PR-155 | Generation History: inline error on any fetch/pin/unpin/delete failure | GM | `GenerationHistory.jsx:35,41,67,75,100-102` | boxed | PREP-3 |
| PR-156 | Generation History refetches live when a run starts or finishes anywhere on the page | GM | `GenerationHistory.jsx:37-46`, `pages/CampaignPlanning.jsx:892,898` | driven by a page-level `historyVersion` counter, not its own polling | PREP-3 |
| PR-157 | Session Reference Shelf: generation-card preview text rendering | GM | `components/generationPreview.js:63-130` | maps each tool's raw `output` shape to a compact plain-text preview (bulleted rumors/table rows/loot items/cues, formatted prep sheet, formatted instant-NPC fields, description one-liner+paragraph); unrecognized shapes fall back to the first list-like field, then any plain string fields, so a new tool still shows *something* rather than a blank card | TABLE-1 (secondary; consumed by SessionShelf, not rendered on this page) |
| PR-158 | Session Reference Shelf: structured "glance" face for an Instant-NPC card | GM | `generationPreview.js:38-61` | lead line (want, else occupation), up to 3 quick facts, a voice/mannerism cue line; the NPC's `secret` is returned separately so the card can hold it back until expanded | TABLE-1 (secondary) |

## Surfaces found

- `pages/CampaignPlanning.jsx` — the Prep page shell, header, palette, and page-level loading/error/blocked states
- `ArcBoard` section — `pages/CampaignPlanning.jsx:91-234`
- `BeatPlanner` section (bespoke, wraps `BeatNotesEditor`) — `pages/CampaignPlanning.jsx:239-314`
- `ThreadTracker` section ("Quests") — `pages/CampaignPlanning.jsx:318-589`
- `NameGeneratorPanel` section ("Names") — `pages/CampaignPlanning.jsx:593-804`
- `GeneratorPanel` generic shell (renders 9 of the 13 tools: description, rumor, random_table, loot_parcel, session_prep, instant_npc, npc_voice, series_titles, arc_suggester) — `components/GeneratorPanel.jsx`
- `GenerationHistory` right-rail panel — `components/GenerationHistory.jsx`
- `BeatNotesEditor` — `components/BeatNotesEditor.jsx` (embedded both in the Beat Planner and inside the Session Prep tool's inputs)
- `LorePicker` dropdown/search overlay — `components/LorePicker.jsx`
- `WorkbenchResultActions` inline save/append/copy row — `components/WorkbenchResultActions.jsx`
- `AddToShelf` generic session-picker + add row — `components/AddToShelf.jsx`
- `ElapsedTimer` busy indicator — `components/ElapsedTimer.jsx`
- `BlockedState` — non-GM screen for this page — `components/BlockedState.jsx`
- `InlineError` — shared error line/box used throughout this scope — `components/InlineError.jsx`
- `generationPreview.js` helpers — consumed by `pages/SessionShelf.jsx` (out of this ledger's file scope, but its on-screen effects are listed as PR-157/PR-158 per the task brief)

## NO FIT

None. Every feature found placed cleanly under PREP-1/PREP-2/PREP-3 plus a secondary landing surface (WIKI-8, WIKI-9, WIKI-12, WIKI-13, TABLE-1, CAMP-3, CAMP-6, SESS-7) already listed in `SKELETON.md`.

## Notes for the designer

- **Design A folds Beat Planner into the prep sheet's "Beats" section** per the brief, but today it is a fully separate palette entry with its own session picker, its own confirm() dialog, and its own copy of the unsaved-notes guard that the Session Prep tool *also* implements independently (`pages/CampaignPlanning.jsx:264-272` vs `GeneratorPanel.jsx:398-413` — same message, two call sites). A merge should make sure only one of these two guards survives, not both stacked.
- **"Re-open" on a Names history row is a dead end.** `WORKBENCH_REOPEN_TOOL_IDS` includes `"names"` (`CampaignPlanning.jsx:810-813`) and switches the palette to the Names tool, but `renderTool.names` never receives or applies the reopened run (`CampaignPlanning.jsx:1013-1019`) — so the GM sees the tool open on a blank sheet, not the run they clicked. Easy to lose in a redesign since the row *looks* identical to every other "Re-open".
- **The Names tool doesn't participate in the generation-run pipeline at all** — no async/draw/sync mode, no polling, no shelf action, and (per the point above) effectively no working history restore, even though it appears in Generation History and shares the same `TOOL_LABELS` map as the other 12 tools. It is architecturally its own thing wearing the same clothes.
- **AddToShelf's session picker is independent of whatever session the tool itself targeted.** For Series Titles (which titles one specific occurrence) and any wiki-grounded tool, "Add to shelf" lets the GM shelve the result under a *different* session than the one the tool just wrote to — worth a deliberate decision either way in the mockup, not an accident of two independent pickers.
- **Session Prep is the only tool with `ownsSaveActions`** — it gets two named, session-specific destinations ("Save to this session" / "Add to shelf") instead of the generic AddToShelf picker every other GeneratorPanel tool gets. If Design A wants consistent save UX across tools, this is the one outlier to reconcile.
- **The "At the Table" palette group name is a false cognate** with the SKELETON's `TABLE-*` surfaces (during-play GM/player faces). The Prep group is three improv generators run *before or between* sessions, not the live table view; their outputs reach the live table only via "Add to shelf".
- **Rumor Mill lives under the "Quests" palette group, not "At the Table"**, specifically because its only landing action is "Add as plot thread" — a mockup that groups it by subject matter (rumors ≈ table flavor) rather than by destination would silently change its home.
- **Thirteen tools, but only 12 in `TOOL_LABELS`' "backend generation tools" comment** (`vocabulary.js:52-56` says "the first ten"; the palette actually drives 9 GeneratorPanel tools + names + arcs + beats + threads = 13 leaf ids, with `arcs`/`beats`/`threads` explicitly called out as "panels that only exist in the Prep palette"). Not a UI bug, just a comment worth re-deriving fresh rather than trusting during the redesign.
- **NPC Voice Cues cannot be reopened with its input restored** (no `restore.toValues` at all) because its only input is a LorePicker, which holds a hydrated entry object the panel has no way to refetch from a persisted `entry_id`. Any redesign that wants "Re-open always returns exactly what you had" needs to either store denormalized entry data in the run or accept this is permanently a partial restore.
- **The Session Prep "Save to this session" button silently blocks on an invisible network probe** — the button reads "Checking prep notes…" with no spinner or timeout distinct from ordinary busy state, so a GM watching it never resolve (e.g. the beat-notes endpoint hanging) sees the same text as a normal quick check.
- **Two independent 60-second timeout paths exist for async tools** (session_prep, arc_suggester): the client gives up polling at ~60s with a message pointing at Generation History, while the run itself may still complete server-side later — Generation History is the correct source of truth, and a mockup showing a "failed/timed out" state should make clear the run isn't actually dead.
- **The Arc Board has no "move down"** — reordering is only exposed as "move up", so moving an arc later in the order requires moving every arc below it up one step instead. Worth deciding whether Design A wants a real drag-reorder or keeps this asymmetric control.
- **`LorePicker`'s `suggestedEntries` one-tap row is unused** by every current tool config in this scope — the capability exists in the component but no caller passes `suggestedEntries`, so it's effectively dead code today. Not a feature actively in front of GMs, but worth knowing before assuming it needs to be preserved.
