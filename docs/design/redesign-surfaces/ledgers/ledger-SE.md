# Ledger SE: the session page

Scope read: every line of every file below.

- `webapp/frontend/src/pages/SessionDetail.jsx` (2,553 lines) — full file, including the
  in-file `AudioStatusSection` component
- `webapp/frontend/src/components/SessionRsvp.jsx` (174 lines)
- `webapp/frontend/src/components/VotingGrid.jsx` (320 lines)
- `webapp/frontend/src/components/RecordingPanel.jsx` (471 lines)
- `webapp/frontend/src/components/PostSessionChecklist.jsx` (148 lines)
- `webapp/frontend/src/components/SessionHighlights.jsx` (320 lines)
- `webapp/frontend/src/components/ColdOpenPanel.jsx` (247 lines)
- `webapp/frontend/src/components/ProcessingQueueNote.jsx` (64 lines)
- `webapp/frontend/src/components/ElapsedTimer.jsx` (86 lines)
- `webapp/frontend/src/components/TitleSuggestions.jsx` (115 lines)
- `webapp/frontend/src/components/InlineError.jsx` (47 lines) — generic atom, read for completeness, not separately catalogued
- `webapp/frontend/src/components/DateTimePicker.jsx` (95 lines) — generic atom, read for completeness, not separately catalogued
- `webapp/frontend/src/hooks/useUnsavedChangesWarning.jsx` (124 lines) — the unsaved-changes guard used on this page

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| SE-001 | "← Campaign" breadcrumb link | member | `SessionDetail.jsx:1756-1758` | shown at every lifecycle status | SESS-2 + SESS-1 + SESS-3 + SESS-4 + SESS-5 |
| SE-002 | Session title shown in the header breadcrumb | member | `SessionDetail.jsx:1760` | "Untitled Session" when no title | SESS-2 + SESS-1 + SESS-3 + SESS-4 + SESS-5 |
| SE-003 | "Prep this session" quick link | GM | `SessionDetail.jsx:1766-1773` | carries the session id into the picker | PREP-1 + SESS-2 |
| SE-004 | "Shelf →" quick link | GM | `SessionDetail.jsx:1774-1781` | | TABLE-1 + SESS-4 |
| SE-005 | "At the table →" quick link | member | `SessionDetail.jsx:1782-1788` | the players' only way into table mode from here (#245) | TABLE-2 + SESS-2 |
| SE-006 | "Previously on" recap of the last session | member | `ColdOpenPanel.jsx:64-195`; mounted `SessionDetail.jsx:1792-1798` | loading: nothing rendered; error: inline banner + retry, no dismiss; empty (no recap/quests/carried): nothing rendered; truncated recap: "read the full recap" link to that session | SESS-2 + CAMP-1 |
| SE-007 | Open quests list inside the cold open | member | `ColdOpenPanel.jsx:197-216` | each shows title + status | SESS-2 + WIKI-13 |
| SE-008 | "N card(s) carried forward onto this shelf" note | member | `ColdOpenPanel.jsx:218-222` | | SESS-2 + TABLE-1 |
| SE-009 | Cold-open Hide/Show toggle | member | `ColdOpenPanel.jsx:225-233,146-163` | `collapsible` mode on this page (vs. the shelf's permanent "×" dismiss); state persisted per-session in localStorage | SESS-2 |
| SE-010 | Session title + description display | member | `SessionDetail.jsx:1840-1845` | shown at every status | SESS-2 (+ SESS-1/3/4/5) |
| SE-011 | GM: edit session title/description | GM | `SessionDetail.jsx:1813-1837,1928-1932` | form with Cancel/Save; no unsaved-changes guard (see SE-096 note) | CAMP-3 + SESS-2 |
| SE-012 | Title-suggestion chips, pickable into the edit form | GM edits; chip *display* to a non-GM only when suggestions already exist | `TitleSuggestions.jsx:22-113` | no chips + no error + non-GM → renders nothing; chip list; load error + retry (#377); GM: "↻ Regenerate" → "Requesting…" → hint "Generating… check back in a moment." (or an inline error) → "Refresh" link | CAMP-3 |
| SE-013 | Session status badge (Proposed/Confirmed/Completed/Cancelled/In progress) | member | `SessionDetail.jsx:1848-1850,73-78` | `STATUS_CLASSES` has no `in_progress` entry, so an in-progress session's badge renders with no colour class — see Notes | SESS-1/2/3/4/5 |
| SE-014 | Scheduling-mode badge (Vote/Direct/Tentative) | member | `SessionDetail.jsx:1851-1853,72` | | SESS-1/2/3 |
| SE-015 | Confirmed/tentative time line, campaign zone | member | `SessionDetail.jsx:1857-1864` | label "Confirmed:" once scheduled/in-progress/completed, else "Tentative:" | SESS-2 + SESS-3 + SESS-4 |
| SE-016 | "your time" secondary line when the viewer's zone differs | member | `SessionDetail.jsx:1865-1869` | absent when zones match or viewer has none set | SESS-2 |
| SE-017 | At-risk warning banner ("⚠️ At risk — likely below the campaign's minimum players") | member | `SessionDetail.jsx:1875-1881` | confirmed sessions only (#104) | SESS-2 + CAMP-1 |
| SE-018 | GM: reschedule a confirmed/in-progress session | GM | `SessionDetail.jsx:1884-1922,1917` | DateTimePicker (date + 12h time) + Cancel; times entered in campaign zone | SESS-2 + CAMP-3 |
| SE-019 | GM: reopen for voting | GM | `SessionDetail.jsx:1896-1914,1918` | 2–5 DateTimePicker rows, add/remove a row, "Please provide at least 2 proposed times." validation, Cancel | SESS-2 + SESS-1 + CAMP-3 |
| SE-020 | GM: Edit button on the session card | GM | `SessionDetail.jsx:1928-1932` | opens SE-011's form | SESS-2 |
| SE-021 | GM: Confirm Session (tentative mode) | GM | `SessionDetail.jsx:1933-1940` | proposed + tentative only; no confirm() dialog | SESS-1 |
| SE-022 | GM: Complete Session | GM | `SessionDetail.jsx:1941-1949,1483-1492` | confirmed or in-progress; `confirm("Mark this session as completed?")` | SESS-2 |
| SE-023 | GM: Cancel Session | GM | `SessionDetail.jsx:1950-1957,1461-1470` | proposed, confirmed or in-progress; `confirm("Cancel this session?")`; navigates back to the campaign page on success | SESS-1 + SESS-2 |
| SE-024 | GM: Detach from series | GM | `SessionDetail.jsx:1958-1966,1472-1481` | only when `series_id` is set; `confirm("Detach this session from its series? It stays on the calendar but the series will no longer follow or update it.")` | CAMP-4 + SESS-2 |
| SE-025 | RSVP Yes/Maybe/No | player | `SessionRsvp.jsx:57-141`, `rsvpIsOpen` `:51-55` | renders nothing unless confirmed, or tentative-mode-and-proposed; selected state; "Saving…"; inline confirmation text differs per choice ("Saved — you're in." / "...a maybe." / "...you're out."); error text | SESS-2 + SESS-1 |
| SE-026 | "N of M answered" RSVP counter | member | `SessionRsvp.jsx:114-118` | | SESS-2 |
| SE-027 | See every member's RSVP roster | member | `SessionRsvp.jsx:154-171` | "No answer" pill for anyone who hasn't responded | SESS-2 |
| SE-028 | Recordings-erased transparency notice | member | `SessionDetail.jsx:1982-1996` | one line per erasure note + erased-on date; only rendered when notes exist (#118) | SESS-3 + SESS-4 |
| SE-029 | Recording status badge (Live/Idle/Unknown) | GM | `RecordingPanel.jsx:286-297` | "Unknown" until the server has answered even once (#377) | TABLE-4 |
| SE-030 | Recording indicator dot | GM | `RecordingPanel.jsx:299-307` | pulsing red while live, grey otherwise | TABLE-4 |
| SE-031 | Recording status line | GM | `RecordingPanel.jsx:308-315` | "Recording in progress" / "No active recording" / "Recording status unknown" | TABLE-4 |
| SE-032 | "Connection lost, retrying…" banner | GM | `RecordingPanel.jsx:75-90,317` | shows "Showing the last reading, from X ago" once one has landed, else "Nothing has been heard from the recorder yet."; never overwrites the last known live state | TABLE-4 + SH-7 |
| SE-033 | "The bot is recording ⟨other session⟩" banner | GM | `RecordingPanel.jsx:245-252,319-327` | shown when a live recording in the same Discord server belongs to a different session; names the other session (or "another session") | TABLE-4 |
| SE-034 | Live elapsed-recording clock | GM | `RecordingPanel.jsx:331-338` | `mm:ss`, or `h:mm:ss` past an hour | TABLE-4 |
| SE-035 | "Recording timeline is falling behind" warning | GM | `RecordingPanel.jsx:256-268,340-351` | names the lagging speaker(s); only judged once >120s elapsed, 60s slack tolerance (#327) | TABLE-4 |
| SE-036 | Per-speaker captured-audio list | GM | `RecordingPanel.jsx:353-372` | name + duration captured | TABLE-4 |
| SE-037 | "Present, not captured yet" list | GM | `RecordingPanel.jsx:374-393` | members seen in the voice channel with no audio yet; "Waiting for audio" pill | TABLE-4 |
| SE-038 | "No audio captured yet — waiting for speakers" empty state | GM | `RecordingPanel.jsx:395-399` | shown when live but nobody has spoken and nobody is listed as present | TABLE-4 |
| SE-039 | Recording action-error banner | GM | `RecordingPanel.jsx:403-407` | start/stop failures | TABLE-4 |
| SE-040 | "End session when stopping recording" checkbox | GM | `RecordingPanel.jsx:410-422` | only offered while live; stop then also calls Complete Session | TABLE-4 |
| SE-041 | Start Recording button | GM | `RecordingPanel.jsx:424-433,270-279` | disabled + tooltip when the campaign has no Discord server, or another session's recording is live in the same guild | TABLE-4 |
| SE-042 | Stop Recording button | GM | `RecordingPanel.jsx:434-442` | | TABLE-4 |
| SE-043 | Disabled-Start reason text (repeated below the button) | GM | `RecordingPanel.jsx:449-451` | same two reasons as SE-041, shown on-page rather than only as a tooltip (#386) | TABLE-4 |
| SE-044 | "Join a voice channel in Discord first, then click Start Recording." hint | GM | `RecordingPanel.jsx:453-457` | shown when idle and startable | TABLE-4 |
| SE-045 | "This session has no confirmed time yet. You can still start a recording…" hint | GM | `RecordingPanel.jsx:462-468` | proposed-status only; lets a GM test the bot before committing to a date | TABLE-4 + SESS-1 |
| SE-046 | Live recording status via SSE (`/record/stream`) with auto-reconnect | GM | `RecordingPanel.jsx:118-197` | 2s reconnect backoff; falls back to a one-off poll on stream error; not itself visible but drives SE-029/032 | TABLE-4 |
| SE-047 | `#recording` deep link scrolls the panel into view | GM | `RecordingPanel.jsx:199-205` | used by the shelf's mid-session "Recording" link; guarded for environments with no `scrollIntoView` | TABLE-4 |
| SE-048 | Transcript & Summary section heading + audio-processing status badge | member | `SessionDetail.jsx:556-562,110-116` | Processing…/Ready for review/Processing failed/Approved (in trash)/Approved | SESS-3 + SESS-4 |
| SE-049 | `transcript_updated_at` timestamp next to the status badge | member | `SessionDetail.jsx:563-570` | | SESS-3 |
| SE-050 | Audio-section action-error banner | GM | `SessionDetail.jsx:574-578` | | SESS-4 |
| SE-051 | Elapsed timer while audio is processing, with a duration hint | member | `SessionDetail.jsx:584-589`, `ElapsedTimer.jsx` | hint: "usually 2–5 minutes for a 3-hour session, longer when other recordings are queued"; anchored on the hand-off stamp (#534) | SESS-3 + SESS-4 |
| SE-052 | Processing-queue note (position + ETA) | member | `ProcessingQueueNote.jsx:29-64`; mounted `SessionDetail.jsx:591` | "Queued behind N other sessions"/"Waiting for a free slot", plus a vague "about N minutes" ETA; "Nothing is stuck — there is no need to retry." | SESS-3 + SESS-4 |
| SE-053 | Lore-generation status badge | member | `SessionDetail.jsx:593-615,118-124` | Looking for wiki updates…/Reading the transcript…/Matching against the wiki…/Suggested wiki updates ready/Wiki suggestions failed | SESS-4 + WIKI-10 |
| SE-054 | "Review suggestions →" link | member | `SessionDetail.jsx:602-608` | shown once lore status is "ready" | WIKI-10 + SESS-4 |
| SE-055 | Lore-generation failure error text | member | `SessionDetail.jsx:610-612` | | SESS-4 |
| SE-056 | Audio-processing failure error text | member | `SessionDetail.jsx:618-622` | | SESS-4 |
| SE-057 | Audio-in-trash deletion countdown notice | member | `SessionDetail.jsx:624-642` | names the deletion date; extra clause when transcription also failed ("the recording is the only copy of it"); "An admin can restore it before then." (#402) | SESS-3 + SESS-4 |
| SE-058 | Party feedback tally (👍/⚠️/❌) | GM | `SessionDetail.jsx:550-552,644-652` | shown only while approval is pending and any feedback exists | SESS-4 |
| SE-059 | GM: Approve summary/transcript | GM | `SessionDetail.jsx:657-664,350-355` | confirm text differs by status: "Approve the transcript? The audio file will be moved to trash (recoverable for 7 days)." vs. "Approve this summary? It will be posted to Discord and any quotes will be published to players." | SESS-4 |
| SE-060 | Approved badge + timestamp | member | `SessionDetail.jsx:666-673` | | SESS-3 |
| SE-061 | GM: Withdraw approval | GM | `SessionDetail.jsx:673-679,368-369` | `confirm("Withdraw approval so you can correct the summary? Quotes will be unpublished from players until you approve again.")` | SESS-4 |
| SE-062 | GM: Retry processing | GM | `SessionDetail.jsx:682-690` | failed status only | SESS-4 |
| SE-063 | GM: Suggest / re-run wiki-update suggestions | GM | `SessionDetail.jsx:691-712,157-169` | label varies: "Suggest wiki updates" / "Look for wiki updates again" / "Looks stuck — run again" with a tooltip once a run has shown no progress for 30+ minutes (#416) | SESS-4 + WIKI-10 |
| SE-064 | "Recorded before a timeline fix." notice | member | `SessionDetail.jsx:721-731` | pre-#320 sessions; audio is gone so it cannot be reprocessed | SESS-3 |
| SE-065 | "Summarised under a limited configuration" notice | member | `SessionDetail.jsx:733-748` | lists each capability-gap title; points to Admin → Bot Settings for detail (#358) | SESS-3 + ADMIN-4 |
| SE-066 | Session summary display | member | `SessionDetail.jsx:805-809` | "No summary yet." placeholder when absent | SESS-3 |
| SE-067 | GM: Edit / Add summary | GM | `SessionDetail.jsx:769-810` | textarea, Save/Cancel; contributes to the unsaved-changes guard (SE-096) | SESS-4 |
| SE-068 | GM: Restore the summary from before a regenerate | GM | `SessionDetail.jsx:760-767,232-236,529-548` | only offered when a prior summary exists and differs from the current one; `confirm("Restore the summary from before it was regenerated? This replaces the current summary, including any edits made to it since.")` | SESS-4 |
| SE-069 | "Everything that happened" event-log disclosure | member | `SessionDetail.jsx:813-835` | collapsed by default; header shows the verified event count; `aria-expanded` | SESS-3 + SESS-4 |
| SE-070 | Table-notes sub-disclosure ("N table notes") | member | `SessionDetail.jsx:838-854` | folds `table_admin`-kind events (rules calls, token moves, off-topic chatter, #596/#603) out of the main list | SESS-4 |
| SE-071 | Event-log row: timestamp, actor(s), event text | member | `SessionDetail.jsx:876-900` | "Unclear" when no actor identified | SESS-3 + SESS-4 |
| SE-072 | Struck-event strikethrough display | member | `SessionDetail.jsx:862-866,933-939` | | SESS-3 + SESS-4 |
| SE-073 | GM: Strike an event | GM | `SessionDetail.jsx:442-443,1043-1052` | client-side pending correction; excludes every other correction on that event | SESS-4 |
| SE-074 | GM: Undo strike | GM | `SessionDetail.jsx:1032-1040` | | SESS-4 |
| SE-075 | GM: Correct (rewrite) an event's wording | GM | `SessionDetail.jsx:447-458,1063-1072`, editor `:901-931` | textarea, 500-char cap (`REWRITE_MAX_CHARS`), "Save correction"/Cancel; Escape cancels (keyboard) | SESS-4 |
| SE-076 | GM: Undo a pending rewrite | GM | `SessionDetail.jsx:1053-1061` | | SESS-4 |
| SE-077 | GM: Mark event as a table note | GM | `SessionDetail.jsx:463-464,1097-1105` | drops any pending emphasis (backend refuses the pair) | SESS-4 |
| SE-078 | GM: Mark a table note as story, with a kind picker | GM | `SessionDetail.jsx:466-474,1086-1095`, picker `:995-1031` | `<select>` of `combat/decision/reveal/travel/social/other`, default "other"; Apply/Cancel; picker autofocuses on open (#607); Escape cancels (keyboard) | SESS-4 |
| SE-079 | GM: Undo a pending relabel | GM | `SessionDetail.jsx:1076-1084` | | SESS-4 |
| SE-080 | GM: Emphasise / un-emphasise an event | GM | `SessionDetail.jsx:477-478,1119-1132` | only offered for narrated (non-table-note, non-struck) events | SESS-4 |
| SE-081 | GM: Undo a pending emphasis change | GM | `SessionDetail.jsx:1109-1117` | | SESS-4 |
| SE-082 | Pending-correction tags inline ("edited", "→ table note", "→ story: ⟨kind⟩", "→ emphasised", "→ not emphasised") | GM | `SessionDetail.jsx:944-959` | | SESS-4 |
| SE-083 | Emphasised-event star indicator | GM | `SessionDetail.jsx:963-968` | ★ with "Emphasised by GM" tooltip/`sr-only` text, for events the last run already marked | SESS-4 |
| SE-084 | "was: ⟨original kind⟩" note on a relabeled event | GM | `SessionDetail.jsx:969-976` | | SESS-4 |
| SE-085 | "struck by GM" tag on a previously struck event | GM | `SessionDetail.jsx:977-981` | shown only while no new pending correction overrides it | SESS-4 |
| SE-086 | "Corrected by GM" disclosure showing the original wording | GM | `SessionDetail.jsx:984-991` | native `<details>`/`<summary>` | SESS-4 |
| SE-087 | GM: Regenerate summary from corrected events | GM | `SessionDetail.jsx:1173-1185,480-499` | button text includes the pending correction count; `confirm()` dialog explains the old summary is kept and restorable, with an extra paragraph when the summary is already approved (Discord copy won't update without withdraw-then-reapprove) | SESS-4 |
| SE-088 | Regenerate-running status + elapsed timer | GM | `SessionDetail.jsx:1154-1160` | hint "usually a minute or two"; polls every 3s (`RECOMPOSE_POLL_MS`) | SESS-4 |
| SE-089 | Regenerate-stale notice | GM | `SessionDetail.jsx:162-169,228,1162-1166` | "This regenerate has shown no result for a long while. It can be started again."; backend is the authority on staleness (30 min) | SESS-4 |
| SE-090 | Regenerate-failed notice | GM | `SessionDetail.jsx:1167-1171` | includes the error when available; "The summary was not changed." | SESS-4 |
| SE-091 | Full-transcript disclosure ("Show/Hide full transcript") | member — see Notes; a code comment says "GM only" but nothing gates this block on `isGm` | `SessionDetail.jsx:1190-1200` | | SESS-4 |
| SE-092 | GM: Edit transcript | GM | `SessionDetail.jsx:1201-1208`, editor `:1213-1234` | only offered once the transcript is open and not yet content-approved; textarea, Save/Cancel | SESS-4 |
| SE-093 | Full transcript content display | member (see SE-091) | `SessionDetail.jsx:1237-1239` | monospace, pre-wrapped | SESS-4 |
| SE-094 | Section renders nothing until there is audio data, or a GM viewing a confirmed/in-progress/completed session | member | `SessionDetail.jsx:343-346` | empty state = component entirely absent | SESS-2 + SESS-3 + SESS-4 |
| SE-095 | Post-session processing checklist heading | member | `PostSessionChecklist.jsx:107-119` | whole panel hidden until at least one of the six tasks has any record (`:113`) | SESS-3 |
| SE-096 | Checklist row: Transcript & summary | member | `PostSessionChecklist.jsx:41-47,82-90` | | SESS-3 |
| SE-097 | Checklist row: Suggested wiki updates | member | `PostSessionChecklist.jsx:50-56,91-99` | | SESS-3 + WIKI-10 |
| SE-098 | Checklist row: Campaign storyline | member | `PostSessionChecklist.jsx:100` | states come from a generic JSON status column (queued/running/succeeded/skipped/failed) | SESS-3 + CAMP-6 |
| SE-099 | Checklist row: Journal entry | member | `PostSessionChecklist.jsx:101` | | SESS-3 |
| SE-100 | Checklist row: Next-session titles | member | `PostSessionChecklist.jsx:102` | | SESS-3 + CAMP-3 |
| SE-101 | Checklist row: Recap email | member | `PostSessionChecklist.jsx:59,103` | uses "Sent" instead of "Done" for its succeeded state | SESS-3 |
| SE-102 | Checklist status pill vocabulary | member | `PostSessionChecklist.jsx:31-38` | No record / Queued / Running… / Done / Skipped / Failed | SESS-3 |
| SE-103 | GM-only failure/skip reason text under a checklist row | GM | `PostSessionChecklist.jsx:133-141` | can contain exception text or a mail-server message; deliberately withheld from players | SESS-4 |
| SE-104 | Highlights: loading state | member | `SessionHighlights.jsx:126-132` | "Loading highlights…" | SESS-3 |
| SE-105 | Highlights list: quote or moment | member | `SessionHighlights.jsx:279-300` | quote renders "“text” — speaker"; moment renders plain text; optional timestamp shown | SESS-3 + CAMP-5 |
| SE-106 | Draft badge on an unapproved highlight | GM (a non-GM never receives an unapproved row at all) | `SessionHighlights.jsx:285-289` | "Draft — publishes when the session summary is approved" | SESS-4 |
| SE-107 | "N of these are still drafts" notice | GM | `SessionHighlights.jsx:162-171` | explains that approving the *summary* (not a per-highlight action) publishes them | SESS-4 |
| SE-108 | GM: Add a highlight | GM | `SessionHighlights.jsx:148-156,173-225` | kind select (Quote/Moment), speaker (quote only), optional timestamp, required text; inline add-error | SESS-4 + CAMP-5 |
| SE-109 | GM: Edit a highlight | GM | `SessionHighlights.jsx:236-277` | same fields, inline | SESS-4 |
| SE-110 | GM: Delete a highlight | GM | `SessionHighlights.jsx:115-124,307-309` | `confirm("Delete this highlight?")`; **there is no separate reject/unapprove-one action** — see Notes | SESS-4 |
| SE-111 | Highlights load/action error text | member/GM | `SessionHighlights.jsx:159-160` | | SESS-3 |
| SE-112 | "No highlights recorded yet." empty state | GM only (non-GM sees no panel at all when empty, `:138-140`) | `SessionHighlights.jsx:228` | | SESS-4 |
| SE-113 | Highlights panel absent entirely for a non-GM with nothing approved | player | `SessionHighlights.jsx:138-140` | | SESS-3 |
| SE-114 | Time-slots panel heading | member | `SessionDetail.jsx:2026-2028` | "Proposed Time Slots" (vote mode) vs. "Scheduled Time" (direct/tentative) | SESS-1 + SESS-2 |
| SE-115 | "No time slots yet." empty state | member | `SessionDetail.jsx:2030-2031` | | SESS-1 |
| SE-116 | Time-slot row with "Confirmed" badge on the winner | member | `SessionDetail.jsx:2034-2079` | list persists (with the winner marked) even after confirmation/completion | SESS-1 + SESS-2 + SESS-3 |
| SE-117 | GM: Confirm this slot | GM | `SessionDetail.jsx:2055-2062` | vote-mode, proposed only | SESS-1 |
| SE-118 | GM: Remove a time slot | GM | `SessionDetail.jsx:2066-2075,1611-1618` | only while >2 slots remain, vote mode, proposed; confirm text names the vote count: "Remove this time? N vote(s) already cast for it will be deleted." (or "Remove this time from the vote?" if none) | SESS-1 |
| SE-119 | GM: Add another time option to an open vote | GM | `SessionDetail.jsx:2086-2115` | DateTimePicker + Add/Cancel; up to 5 slots total, then "A vote can offer at most 5 times." (#371 — the non-destructive alternative to Reopen for voting) | SESS-1 |
| SE-120 | Slate action error | GM | `SessionDetail.jsx:2088-2090` | | SESS-1 |
| SE-121 | Voting instructions text | member | `SessionDetail.jsx:2127-2129` | "Click your cell to vote — cycles Yes → Maybe → No → (clear)" | SESS-1 |
| SE-122 | VotingGrid: click own cell to cycle a vote | player | `VotingGrid.jsx:41,147-182,253-275` | cycles yes → maybe → no → cleared | SESS-1 |
| SE-123 | VotingGrid: read others' votes | member | `VotingGrid.jsx:276-284` | "—" when no vote cast | SESS-1 |
| SE-124 | VotingGrid: best-slot highlight | member | `VotingGrid.jsx:219,231-233,289-297` | ★ + green row tint + bold score, only when the top score is >0 | SESS-1 |
| SE-125 | VotingGrid: per-slot score | member | `VotingGrid.jsx:44-48,135-140` | yes=+2, maybe=+1, no=0 | SESS-1 |
| SE-126 | VotingGrid: standing-availability conflict indicator | member | `VotingGrid.jsx:50-53,96-124,239-246` | "⚠ N unavailable", tooltip names the conflicted members (#104) | SESS-1 |
| SE-127 | VotingGrid: "your time" secondary time-zone line per slot | member | `VotingGrid.jsx:234-238` | | SESS-1 |
| SE-128 | VotingGrid: vote-save error + retry | player | `VotingGrid.jsx:84-90,186-188,304-312` | per-slot, re-sends the exact vote that failed (#377) | SESS-1 |
| SE-129 | VotingGrid: legend key | member | `VotingGrid.jsx:314-317` | "✓ = Yes (+2) · ~ = Maybe (+1) · ✗ = No · * = you · ★ = best slot" | SESS-1 |
| SE-130 | VotingGrid renders nothing with no time slots | member | `VotingGrid.jsx:184` | | SESS-1 |
| SE-131 | Session Notes display | member | `SessionDetail.jsx:2183-2187` | "No notes yet." placeholder | SESS-7 |
| SE-132 | GM: Add/Edit session notes | GM | `SessionDetail.jsx:2147-2182` | textarea, Save/Cancel; no unsaved-changes guard (see Notes) | SESS-7 + SESS-2 |
| SE-133 | Loot & XP this-session summary | member | `SessionDetail.jsx:2192-2255` | loot list (name ×qty, est. value+currency, holder or "Party pool"); XP list (party or member, amount); gold list (description, colour-coded ± amount+currency); read-only here, editing lives on the campaign ledger | WIKI-12 + SESS-3 |
| SE-134 | Loot & XP load error + retry | member | `SessionDetail.jsx:2192-2200` | without this the panel would look like "nothing was awarded" (#377) | WIKI-12 |
| SE-135 | Loot & XP panel absent when nothing to show and no error | member | `SessionDetail.jsx:2192` | fetched unconditionally regardless of session status — see Notes | WIKI-12 |
| SE-136 | My Notes (private) display | member | `SessionDetail.jsx:2318-2322` | "No private notes yet." placeholder; "Private" badge | SESS-7 |
| SE-137 | Member: Add/Edit private note | member | `SessionDetail.jsx:2267-2317` | textarea, Save/Cancel; no unsaved-changes guard | SESS-7 |
| SE-138 | Private-note save conflict (409) banner | member | `SessionDetail.jsx:2281-2291,1645-1671` | "Reload from server (replaces what you've typed here)" button; the typed draft is never discarded automatically (#403) | SESS-7 |
| SE-139 | GM Notes (public, shared with players) display | GM | `SessionDetail.jsx:2387-2391` | "No public notes yet." placeholder; "Public — shared with players" badge | SESS-7 |
| SE-140 | GM: Add/Edit public note | GM | `SessionDetail.jsx:2336-2386` | textarea, Save/Cancel; no unsaved-changes guard | SESS-7 |
| SE-141 | Public-note save conflict (409) banner | GM | `SessionDetail.jsx:2350-2360` | same reload-on-request pattern as SE-138 | SESS-7 |
| SE-142 | Attendance auto-fill banner | GM | `SessionDetail.jsx:2400-2463` | completed sessions only; lists proposed attendees with a "spoke" / "in channel, silent" source badge; unmatched-speaker names listed separately; result text after Apply; error banner | SESS-4 |
| SE-143 | GM: Apply attendance auto-fill proposals | GM | `SessionDetail.jsx:2439-2450` | disabled with nothing to apply | SESS-4 |
| SE-144 | GM: Dismiss attendance auto-fill proposals | GM | `SessionDetail.jsx:2451-2458` | | SESS-4 |
| SE-145 | Attendance panel | GM | `SessionDetail.jsx:2470-2511` | shown from `in_progress` onward, not only `completed`; "No attendance data." empty state; per-member Present/Absent toggle | SESS-4 (skeleton also lists it under SESS-3) |
| SE-146 | Attendance auto-fill read-error + retry | GM | `SessionDetail.jsx:2470-2484` | otherwise looks like "the recording recognised nobody" (#377) | SESS-4 |
| SE-147 | Add to Calendar: Google Calendar link | member | `SessionDetail.jsx:2524-2531,98-108` | opens in a new tab; event length is a fixed +4h regardless of the session's actual length — see Notes | SESS-2 + SESS-3 |
| SE-148 | Add to Calendar: Download .ics | member | `SessionDetail.jsx:2532-2538` | server-generated, so it matches the feed and emailed invites (#389) | SESS-2 + SESS-3 |
| SE-149 | .ics compatibility note | member | `SessionDetail.jsx:2540-2543` | "works with Apple Calendar, Outlook and anything else that reads calendar files" | SESS-2 |
| SE-150 | Add to Calendar panel gate | member | `SessionDetail.jsx:2520` | shown whenever `confirmed_time` is set, with no status check — see Notes (a cancelled session that had a confirmed time keeps this panel) | SESS-2 + SESS-5 |
| SE-151 | Page loading state | member | `SessionDetail.jsx:1719-1725` | "Loading…" | SESS-1/2/3/4/5 |
| SE-152 | Page error state | member | `SessionDetail.jsx:1727-1736` | error message or "Session not found."; "Back to dashboard" link | SESS-1/2/3/4/5 |
| SE-153 | Page-level action-error banner | member | `SessionDetail.jsx:1801-1805` | catches confirm/cancel/complete/detach/reschedule/reopen failures | SESS-1/2/3/4/5 |
| SE-154 | Unsaved-changes guard on summary/transcript edits and pending event corrections | GM | `SessionDetail.jsx:328-341`, `useUnsavedChangesWarning.jsx:34-35,72-121` | covers both a same-tab in-app navigation (`confirm("You have unsaved changes on this page. They will be lost if you leave. Leave anyway?")`) and a tab close/reload (native `beforeunload` prompt, browser-worded); **only wired for this one editor** — see Notes | SESS-4 + SH-7 |
| SE-155 | Keyboard: Escape cancels an in-progress event rewrite | GM | `SessionDetail.jsx:906-908` | | SESS-4 |
| SE-156 | Keyboard: Escape cancels the open story-kind picker | GM | `SessionDetail.jsx:1003-1005` | | SESS-4 |
| SE-157 | Recording panel has no lifecycle gate at all | GM | `RecordingPanel.jsx:207` | renders (and Start/Stop remain live) on a session of *any* status, including completed and cancelled — see Notes | TABLE-4 + SESS-5 |
| SE-158 | GM: "Remind who hasn't answered" button under "Are you in?" (D302) | GM | `RemindUnanswered.jsx`; mounted `ConfirmedView.jsx` | shown only while someone besides the GM is unanswered; disabled with the reason inside 12 hours of the last nudge; busy "Reminding…"; after sending "Reminded 5 people at 8:02 pm." in the reader's zone; the server's 409 sentence shown on a refusal | SESS-2 |

## Surfaces found

- Session header bar with breadcrumb + quick links — `SessionDetail.jsx:1754-1790`
- Cold-open ("Previously on") strip — `ColdOpenPanel.jsx`, mounted `SessionDetail.jsx:1792-1798`
- Session header/status card (left rail) — `SessionDetail.jsx:1812-1971`
- Inline reschedule form — `SessionDetail.jsx:1887-1895`
- Inline reopen-for-voting form — `SessionDetail.jsx:1897-1914`
- "Are you in?" RSVP panel — `SessionRsvp.jsx`
- Recordings-erased notice — `SessionDetail.jsx:1982-1996`
- Recording panel — `RecordingPanel.jsx`
  - "Connection lost, retrying…" banner — `RecordingPanel.jsx:75-90`
  - "Bot recording another session" banner — `RecordingPanel.jsx:319-327`
  - "Recording timeline falling behind" banner — `RecordingPanel.jsx:340-351`
- Transcript & Summary panel (`AudioStatusSection`) — `SessionDetail.jsx:171-1246`
  - Audio-in-trash deletion-countdown notice — `:624-642`
  - Pre-timeline-fix notice — `:721-731`
  - Capability-gaps notice — `:739-748`
  - "Everything that happened" event log disclosure — `:813-1144`
  - Story-kind picker (inline) — `:995-1031`
  - Regenerate-summary status panel — `:1149-1188`
  - Full-transcript disclosure — `:1190-1243`
- Post-session processing checklist — `PostSessionChecklist.jsx`
- Highlights panel, plus its Add/Edit forms — `SessionHighlights.jsx`
- Time slots panel, plus its Add-slot form — `SessionDetail.jsx:2025-2141`
- Voting grid — `VotingGrid.jsx`
- Session Notes panel — `SessionDetail.jsx:2144-2188`
- Loot & XP this-session panel — `SessionDetail.jsx:2190-2256`
- My Notes (private) panel — `SessionDetail.jsx:2258-2325`
- GM Notes (public) panel — `SessionDetail.jsx:2327-2394`
- Note-save-conflict (409) banner — appears in both the private and public note panels
- Attendance auto-fill banner — `SessionDetail.jsx:2400-2463`
- Attendance panel — `SessionDetail.jsx:2470-2511`
- Add to Calendar panel — `SessionDetail.jsx:2520-2545`
- Page loading screen / error screen — `SessionDetail.jsx:1719-1736`
- Native `confirm()` dialogs (10 total): approve (2 wordings), withdraw approval, regenerate summary (2 wordings), restore summary, cancel session, detach from series, complete session, remove time slot (2 wordings), delete highlight, and the unsaved-changes leave-page prompt

## NO FIT

None — every feature found placed onto an existing skeleton surface (mostly SESS-1 through SESS-7, with TABLE-4, WIKI-10, WIKI-12, WIKI-13, CAMP-1, CAMP-3, CAMP-4, CAMP-5, CAMP-6, PREP-1 and ADMIN-4 as secondaries). Two things worth flagging even though they *do* fit somewhere:

- SESS-6 ("Session: Talk tab", #654) has no counterpart anywhere in this page's current code — expected, since it is `new` per the skeleton.
- The skeleton's SESS-4 notes mention "character pin (#422)" and "speaker naming (#542)" as part of GM review mode; neither exists anywhere in `SessionDetail.jsx` or the components in this scope. They likely live in the Shelf/Table surfaces instead (out of this sweep's scope) — worth the orchestrator confirming the Shelf/Table agent has them, so they aren't lost between sweeps.

## Notes for the designer

1. **The recording panel has no lifecycle gate at all.** `RecordingPanel` returns null only for `!isGm || !session` (`RecordingPanel.jsx:207`) — it renders Start/Stop and full live status on a `cancelled` or `completed` session exactly as it does on `in_progress`. Only the copy changes (a "no confirmed time yet" hint on `proposed`). If the redesign wants recording controls confined to certain lifecycle states, that's new logic, not a rename.
2. **"Cancelled" is barely a distinct state today.** Aside from the status badge and the disappearance of the GM action buttons gated on `isProposed`/`isConfirmed`/`in_progress`, almost nothing else on the page checks for `cancelled`: Loot & XP, both note panels, the time-slots list, the recording panel, and the Add-to-Calendar panel (SE-150, if `confirmed_time` survives cancellation) can all still render on a cancelled session. Worth deciding deliberately for SESS-5 rather than inheriting today's incidental behaviour.
3. **`STATUS_CLASSES` has no `in_progress` entry** (`SessionDetail.jsx:73-78`), so today's status badge silently loses its colour for that one status. Small, but a good canary that "in progress" wasn't designed for as its own state originally.
4. **The full transcript may not actually be GM-only.** The code comment at `SessionDetail.jsx:1190` says "Full transcript — GM only," but nothing in that block checks `isGm` except the Edit button. Any member who can see the summary (i.e. `session.summary` is set) and for whom `session.transcript` is set would see the same "Show full transcript" toggle and raw content. Worth explicitly deciding transcript visibility in the redesign rather than trusting the comment.
5. **Highlights have no per-item reject.** The only way to keep a draft highlight from ever being published is to delete it (SE-110); "reject" as a distinct state doesn't exist. Publication itself is entirely a side-effect of approving the *session summary* (one shared action for every highlight on it), not a per-highlight control.
6. **The event-log corrections (strike/rewrite/relabel/emphasise) are held only in component state** until a GM clicks Regenerate — there is no autosave and no server round-trip per click. A page reload with pending corrections silently discards them (with the leave-page confirm as the only safety net, SE-154), unlike every other editor on the page which persists per click.
7. **The unsaved-changes guard is not universal on this page.** It only covers the summary/transcript editors and pending event corrections (SE-154). The title/description edit form, session notes, and both private/public per-user notes all have their own Cancel buttons with no equivalent guard — closing the tab or navigating away mid-edit loses them silently.
8. **Google Calendar events are always a fixed 4 hours** (`googleCalendarUrl`, `SessionDetail.jsx:98-108`), not the session's actual length — the .ics download is server-generated and may differ.
9. **The "Reopen for voting" and "add one more option to an open vote" (#371) controls solve overlapping problems differently**: reopening replaces the whole slate and deletes every vote already cast; adding a slot keeps the existing votes. Both are offered side-by-side on a confirmed/proposed vote-mode session, and it is easy to reach for the more destructive one by habit.
10. **Loot & XP is fetched and can render regardless of session status** — a cancelled or even proposed session that already has ledger entries (e.g. entered by hand) shows the same read-only panel.
11. **RSVP explicitly excludes vote-mode proposed sessions** (`rsvpIsOpen`, `SessionRsvp.jsx:51-55`) — a player choosing time-slot availability is treated as already having answered "are you in", so there's no separate RSVP control until the session is confirmed.
12. **The lore/wiki-suggestions "stuck" detection is purely time-based** (30 minutes with no progress stamp update, mirrored from the backend) and only offers a re-run, never a cancel of the presumed-dead run.
13. **Attendance marking is available from `in_progress` onward**, not only after completion — a GM can mark people present/absent live, mid-session, from this same page section that also does the post-session auto-fill review.
14. **Ten `confirm()` dialogs total** gate destructive or hard-to-undo actions on this page (approve ×2 wordings, withdraw approval, regenerate ×2 wordings, restore, cancel session, detach from series, complete session, remove time slot ×2 wordings, delete highlight) plus the unsaved-changes leave-page prompt — all native browser dialogs, no typed-name confirmation anywhere on this page.
15. **The story-kind picker and event corrections only ever offer the six hardcoded `STORY_KINDS`** (`combat, decision, reveal, travel, social, other`) — there is no way to invent a new kind from this UI.
