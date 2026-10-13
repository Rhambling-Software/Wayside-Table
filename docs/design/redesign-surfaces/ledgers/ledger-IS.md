# Ledger IS: every future feature (open issues and design records)

Scope read:
- `LEDGER-SPEC.md` (79 lines), `SKELETON.md` (168 lines)
- `docs/design/v4.4.0-concepts/CONCEPTS.md` (623 lines, read in full)
- `docs/design/v4.4.0-concepts/shell.html` (lines 195-234 read directly for "Constraints"/"What must survive"; grepped in full)
- `docs/design/v4.4.0-concepts/concepts.html`, `meta.json` (grepped; duplicate/consistent with shell.html)
- Issue #593 (15,257-char body + 2 comments, incl. 2026-09-15 audience-model addition), read in full
- Issue #654 (4,552 chars, 0 comments)
- Issue #655 (3,710 chars, 0 comments)
- Issue #542 (3,379 chars, 0 comments)
- Issue #553 (2,370 chars + 4 comments)
- Issue #642 (6,651 chars, 0 comments)
- Issue #656 (10,727 chars + 1 comment)
- Issue #121 (2,941 chars, 0 comments)
- Issue #122 (2,567 chars, 0 comments)
- Issue #123 (3,068 chars + 1 comment)
- Issue #124 (2,688 chars, 0 comments)
- Issue #125 (2,947 chars, 0 comments)
- Issue #126 (2,775 chars + 1 comment)
- Issue #653 (3,545 chars, 0 comments)
- Issue #422 (1,898 chars, 0 comments)
- Issue #424 (3,636 chars + 5 comments)
- Issue #437 (3,128 chars + 2 comments)
- Issue #439 (2,690 chars, 0 comments)
- Issue #11 (652 chars + 1 comment)
- Issue #534 (1,922 chars + 3 comments)
- Issue #237 (2,195 chars + 1 comment)
- Issue #16 (381 chars, 0 comments)
- Issue #5 (851 chars, 0 comments)
- Issue #6 (641 chars, 0 comments)
- Issue #8 (805 chars, 0 comments)
- Issue #9 (564 chars, 0 comments)
- Issue #13 (431 chars, 0 comments)
- Issue #154 (2,688 chars, 0 comments)
- Issue #156 (2,964 chars, 0 comments)
- Issue #127 (3,352 chars, 0 comments)
- Issue #17 (629 chars, 0 comments)
- Issue #361 (2,366 chars + 3 comments)
- Issue #364 (1,813 chars, 0 comments)
- Issue #365 (1,995 chars, 0 comments)
- Issue #366 (1,319 chars, 0 comments)
- Issue #367 (1,691 chars, 0 comments)
- Issue #535 (6,129 chars + 6 comments)

## A. Brief's "What must survive" and in-person constraints (`docs/design/v4.4.0-concepts/`)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-001 | Recording panel's honesty: last known state, "connection lost, showing the reading from … ago" | GM | `shell.html:219-227` (must survive); #542 | live; stale/connection-lost | TABLE-4 |
| IS-002 | Four-stage status labelling on suggested wiki updates and drafts; "failed" reads differently from "not yet" | GM | `shell.html:219-227` | not yet / queued / failed / done | WIKI-10 + WIKI-9 |
| IS-003 | Session times shown in the campaign's timezone and the viewer's, side by side | member | `shell.html:219-227` | — | CAMP-1 + SESS-1 + SESS-2 + SESS-3 |
| IS-004 | Needs you list | member | `shell.html:219-227` | empty when nothing waits | HOME-1 |
| IS-005 | Post-session checklist (six items) | GM | `shell.html:219-227` | per-item pending/done | SESS-4 |
| IS-006 | "Previously on" cold-open recap | member | `shell.html:219-227` | — | SESS-2 + CAMP-1 |
| IS-007 | Reveal to table, with a GM side and a player-safe side | GM/player | `shell.html:219-227` | — | TABLE-1 + TABLE-2 |
| IS-008 | The spotlight card | GM | `shell.html:219-227` | — | TABLE-1 |
| IS-009 | Keyboard shortcuts on the Shelf, kept, with touch equivalents added | GM | `shell.html:219-227`; #365 | desktop keyboard vs phone touch | TABLE-1 |
| IS-010 | The voting grid | member | `shell.html:219-227` | proposed only | SESS-1 |
| IS-011 | "Are you in?" Yes / Maybe / No, with Maybe a real answer | member | `shell.html:219-227` | — | SESS-2 |
| IS-012 | Destructive actions explain their consequence; a campaign's deletion asks for its typed name | member/GM/owner | `shell.html:219-227` | confirm dialog; typed-name confirm | SH-7 |
| IS-013 | Player Table view's single-column layout ("the model for the rest") | player | `shell.html:219-227` | — | TABLE-2 |
| IS-014 | Every URL keeps working: bookmarks and Discord embeds still land on the right page through the rebuild | public/user | `shell.html:219-227` | — | SH-7 (routing/technical constraint, not a discrete control) |
| IS-015 | Recording panel: a recording-source selector (Discord voice / this device's microphone / an uploaded file) | GM | `CONCEPTS.md:614-623`; #542 | Discord-only today; source choice is new | TABLE-4 |
| IS-016 | Shared screen for the table: readable at 2-3m, no controls of its own, driven from the GM's device, paired with a short code typed on the GM's device | player/GM | `CONCEPTS.md:614-623`; #542 | pairing / paired / disconnected | TABLE-3 |
| IS-017 | No step of play requires every player to hold a device: a reveal is findable afterward on the session page "the next morning"; a vote or safety tool has a spoken fallback | player | `CONCEPTS.md:614-623`; #542 | with a phone / without one | SESS-3 + SESS-1 + CAMP-18 |

## B. #593 — Wiki redesign (design record, agreed 2026-09-10; amended 2026-09-15)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-018 | Wiki search box (fast search across articles) | member | #593 | empty / results | WIKI-1 |
| IS-019 | Article one-line summary shown in search/list results | member | #593 | — | WIKI-1 |
| IS-020 | "Last seen" info on an article | member | #593 | — | WIKI-3 |
| IS-021 | "Mentioned in" list on an article | member | #593 | empty when none | WIKI-3 |
| IS-022 | Hover preview of a linked article | member | #593 | — | WIKI-3 + SH-7 |
| IS-023 | Wiki search available inside Table mode | GM | #593 | — | TABLE-1 + WIKI-1 |
| IS-024 | Browse by group: People, Places, Groups, Things, Events, Lore, and Quests (the seventh row, to the quest log; every entry type has a row, a quest's being Quests, #1020) | member | #593 | — | WIKI-2 |
| IS-025 | Quest added as a wiki article type | member | #593 | — | WIKI-2 + WIKI-13 |
| IS-026 | GM block in article text (`:::gm:::`), visually distinct from normal text | GM | #593 | — | WIKI-3 + WIKI-7 |
| IS-027 | Server strips GM blocks before an article reaches a player — never present in the player payload | player | #593 | — | WIKI-3 (state) |
| IS-028 | Existing `gm_notes` migrated into a GM block at the top of the article text | GM | #593 | one-time migration | WIKI-7 |
| IS-029 | Per-item visibility (everyone / GM / owning player) on sidebar and timeline items | member/GM | #593 | — | WIKI-3 |
| IS-030 | "View as player" toggle — **superseded below** by "View as…" for any player/character | GM | #593 (superseded by IS-128) | — | WIKI-3 |
| IS-031 | Revealing a GM block at the table widens its audience, via the existing reveal feature | GM | #593 | — | TABLE-1 |
| IS-032 | Link syntax: `[[Title]]`, `[[Title#Section]]`, and a variant carrying custom display text | editor | #593 | — | WIKI-7 |
| IS-033 | Links saved as records, powering "Mentioned in", connection views, "related" and hover previews | member | #593 | mechanism, not a control | WIKI-3 |
| IS-034 | Link to a missing article renders in its own style; clicking creates the article with the title filled in | editor | #593 | link exists / link missing | WIKI-3 + WIKI-8 |
| IS-035 | Link to a rules entry, e.g. `[[Frightened]]` | member | #593 | — | WIKI-3 + WIKI-15 |
| IS-036 | Renaming an article keeps the old title as an alias, so old links still work | editor | #593 | — | WIKI-7 |
| IS-037 | Rename offers to update links to the old title in other articles | editor | #593 | dialog | WIKI-7 |
| IS-038 | Markdown editor with live preview: side-by-side on desktop, a Write/Preview switch on phone | editor | #593 | desktop vs phone | WIKI-7 |
| IS-039 | Formatting toolbar for people who don't know Markdown | editor | #593 | — | WIKI-7 |
| IS-040 | Syntax highlighting and keyboard shortcuts (Ctrl+B, I, K) | editor | #593 | — | WIKI-7 |
| IS-041 | `[[` autocomplete: matches titles and aliases, shows each hit's type and summary, ends with "Create '…'" | editor | #593 | — | WIKI-7 |
| IS-042 | Full Markdown rendering: tables, strikethrough, checkboxes, footnotes, callout boxes (fixes today's broken table/underline rendering) | member | #593 | — | WIKI-3 (render) + WIKI-7 (author) |
| IS-043 | Inline embeds: a map, a stat block or a handout placed inside an article (`![[Map: X]]`, `![[NPC]]`, `![[handout]]`) | editor | #593 | — | WIKI-7 + WIKI-3 |
| IS-044 | Paste or drag an image into the editor; uploads through `image_service` | editor | #593 | upload progress / failure | WIKI-7 |
| IS-045 | Paste rich text from Docs/Word; converts to Markdown | editor | #593 | — | WIKI-7 |
| IS-046 | Per-type starter templates (e.g. a new NPC starts with Appearance, Personality, Wants, a Secrets GM block), editable per campaign | GM | #593 | — | WIKI-7 (+ CAMP-14 for template editing) |
| IS-047 | Edit autosaved to the device as you type; warning before leaving with unsaved changes | editor | #593 | — | WIKI-7 (SH-7 pattern) |
| IS-048 | Section editing: edit a single heading's section only | editor | #593 | suits phones | WIKI-7 |
| IS-049 | Conflict warning when two people edit the same article: shows both versions, lets the second saver choose | editor | #593 | dialog | WIKI-7 |
| IS-050 | Version history: side-by-side comparison, restore an old version | member/GM | #593 | — | WIKI-5 |
| IS-051 | Campaign-wide "Recent changes" list | member | #593 | — | WIKI-17 |
| IS-052 | Recent changes feed the wiki front page | member | #593 | — | WIKI-1 |
| IS-053 | Campaign setting: wiki edit permissions — GM only / players edit own pages (default, today's behaviour) / players edit everything / players suggest edits for GM approval | GM/owner | #593 | four-option setting | CAMP-14 |
| IS-054 | Player-suggested edit reuses the existing suggestion-review queue | GM | #593 | — | WIKI-10 |
| IS-055 | Wiki health: wanted pages (linked but not yet written) | GM | #593 | — | WIKI-16 |
| IS-056 | Wiki health: unlinked mentions, in both directions; Link it makes the link, with an Undo (D301, #1157) | GM | #593 | — | WIKI-16 |
| IS-057 | Wiki health: duplicate titles, with a way to tell them apart | GM | #593 | — | WIKI-16 |
| IS-058 | Wiki health: orphan pages that nothing links to | GM | #593 | — | WIKI-16 |
| IS-059 | Wiki health: stale pages, e.g. "last edited in session 3, appeared in session 12" | GM | #593 | — | WIKI-16 |
| IS-060 | Merge duplicate articles: keep both names as aliases, repoint their links | GM | #593 | — | WIKI-16 + WIKI-6 |
| IS-061 | Stat block sourced from the game system's own character record (Foundry actor document, including embedded items) | GM | #593 | — · deferred to v5.0.0 (#8, D192, D200) | WIKI-3 |
| IS-062 | Import a Foundry actor's Export Data JSON onto an article | GM | #593 | — · deferred to phase 2 (D192, D200) | WIKI-7 |
| IS-063 | Existing 12-field simple stat block kept as-is for campaigns without Foundry | GM | #593 | — | WIKI-3 |
| IS-064 | Player character's stat block mirrored from Foundry | char-owner/GM | #593 | — · deferred to v5.0.0 (#8, D192, D200) | WIKI-3 |
| IS-065 | Rules-content search results tagged within the one wiki search box | member | #593 (+ #553) | — | WIKI-1 + WIKI-15 |
| IS-066 | `[[links]]` and hover previews work for rules entries | member | #593 | — | WIKI-3 |
| IS-067 | Wiki gets a Rules section/chapter | member | #593 | — | WIKI-15 |
| IS-068 | "Make it mine": copy a rules entry into an editable campaign article that remembers its source | GM | #593 | — | WIKI-15 |
| IS-069 | House rules kept as ordinary articles | GM | #593 | — | WIKI-15 |
| IS-070 | Atlas: a chain of zoom-linked maps, with a trail leading back up | member | #593 | — | WIKI-11 |
| IS-071 | Travel links connect any map to any map (portals, teleport circles, ship routes), with a marker at each end working both ways | GM | #593 | — | WIKI-11 |
| IS-072 | A marker with no more-detailed map behind it just opens its article | member | #593 | — | WIKI-11 |
| IS-073 | Underground reached as a separate atlas through entrance markers | member | #593 | Surface/Underground layer switch is a later option | WIKI-11 |
| IS-074 | Maps are uploaded images (no drawing tool) | GM | #593 | — | WIKI-11 |
| IS-075 | Map marker has a kind and a visibility; a GM-only marker stays hidden until revealed | GM/member | #593 | — | WIKI-11 |
| IS-076 | Player-added map markers, with a visibility choice: only me and the GM / the party / everyone; the GM always sees every marker (labelled as such) | player | #593 | — | WIKI-11 |
| IS-077 | Party marker and trail: the GM records where the party ended each session; each waypoint links to that session | GM | #593 | — | WIKI-11 |
| IS-078 | Party trail continues across portals; drawn as one waypoint per place listing its sessions, e.g. "Amberwake 1·3·4·6·8" | member | #593 comment (2026-09-11) | — | WIKI-11 |
| IS-079 | Map filters, e.g. "show the Guild's holdings" or "show quest markers" | member | #593 | — | WIKI-11 |
| IS-080 | Large map images tiled so panning stays smooth on phones | member | #593 | — | WIKI-11 |
| IS-081 | Map images included in backups | admin | #593 | open item: confirm media volume is covered | ADMIN-7 |
| IS-082 | Map label collision: a party marker standing in a town merges with the town's label, drops to hover when crowded | member | #593 comment | — | WIKI-11 |
| IS-083 | Empty article invites a first edit: "Nobody has written this page yet · Start writing it" | member | #593 comment | empty state | WIKI-3 |
| IS-084 | Organization article: member list built from relationships (role/rank, alive/dead, last seen) | member | #593 | — | WIKI-3 |
| IS-085 | Relationship gains a start and end session, e.g. "member of, until session 9" | member | #593 | — | WIKI-3 |
| IS-086 | Sub-groups and inter-group links (allied, rival, at war) shown as a small diagram | member | #593 | — | WIKI-3 |
| IS-087 | Organization's territory shown on the map | member | #593 | — | WIKI-11 + WIKI-3 |
| IS-088 | Party's reputation with each organization; PF2e preset levels (Revered … Hunted) as default; campaigns can set their own levels; each change recorded against a session | GM/member | #593 | — | WIKI-3 + WIKI-12 + CAMP-14 (levels setting) |
| IS-089 | GM-only section on an organization article (true goals, the real leader) | GM | #593 | example use of a GM block | WIKI-3 |
| IS-090 | In-world date on a timeline item, shown as the setting writes it, plus a hidden number for correct sort order | member | #593 | year-only / approximate dates sort correctly · deferred to #126 (D169) | WIKI-3 |
| IS-091 | An event can carry two clocks: when it happened in the world, and the session in which the party learned of it | member | #593 | — · deferred to #126 (D169) | WIKI-3 |
| IS-092 | Session records its in-world start and end date | GM | #593 | — | SESS-2 + SESS-3 |
| IS-093 | Map trail states elapsed in-world time, e.g. "12 days on the road" | member | #593 | — | WIKI-11 |
| IS-094 | Campaign timeline merging every article's timeline items with session events, filterable by type or article | member | #593 | — | CAMP-6 |
| IS-095 | Handout: a document article with a file attached (image, PDF or text) | GM/player | #593 (supersedes #123) | — | WIKI-14 |
| IS-096 | Handout revealed via the existing reveal feature: choose players, withdraw a reveal | GM | #593 | — | WIKI-14 + TABLE-1 |
| IS-097 | Player's "Handouts" collection, sorted by session, personal handouts marked | player | #593 | — | WIKI-14 |
| IS-098 | A torn letter revealed in pieces as several separate reveals | GM | #593 | — | WIKI-14 |
| IS-099 | Players can upload their own handouts, per the campaign's edit-permission setting (reverses #123's original "out of scope") | player | #593 | — | WIKI-14 |
| IS-100 | Quest article: status — rumoured, active, completed, failed, abandoned | member | #593 | — | WIKI-13 |
| IS-101 | Quest objectives checklist with per-objective visibility; a hidden objective appears once discovered | player | #593 | — | WIKI-13 |
| IS-102 | Quest shows who gave it, the reward (links to items and gold), and where (quest markers on the map) | member | #593 | — | WIKI-13 |
| IS-103 | Main quests and side quests, grouped under arcs as chapters | member | #593 | — | WIKI-13 |
| IS-104 | Quest status changes appear on its own timeline | member | #593 | — | WIKI-13 |
| IS-105 | Player quest log: shows only what the player's character knows, plus their own notes | player | #593 | — | WIKI-13 |
| IS-106 | Player posts a rumour for the GM to confirm — **superseded** by #654's Rumour thread type | player | #593 (superseded by #654) | — | WIKI-13 + CAMP-19/CAMP-20 |
| IS-107 | Several parties per campaign (West Marches, split parties); one created by default | GM | #593 | — | WIKI-12 |
| IS-108 | Party membership over time: members join and leave at a session, with an optional in-world date and a reason (joined, left, retired, died, captured, swapped characters) | GM | #593 | — | WIKI-12 |
| IS-109 | Party page shows current members, then former members with their dates | member | #593 | — | WIKI-12 |
| IS-110 | Characters can move between parties | GM | #593 | — | WIKI-12 |
| IS-111 | Party page: members, with companions, mounts and vehicles | member | #593 | — | WIKI-12 |
| IS-112 | Party page: location, trail and home base | member | #593 | — | WIKI-12 + WIKI-11 |
| IS-113 | Party page: active quests | member | #593 | — | WIKI-12 |
| IS-114 | Party page: shared loot and the party fund | member | #593 | — | WIKI-12 |
| IS-115 | Party page: XP and level | member | #593 | — | WIKI-12 |
| IS-116 | Party page: reputation (with organizations) | member | #593 | — | WIKI-12 |
| IS-117 | Party page: allies and enemies | member | #593 | — | WIKI-12 |
| IS-118 | Party page: a party timeline | member | #593 | — | WIKI-12 |
| IS-119 | Everyday loot stays a ledger line; a notable item is promoted to a full article; any line can be converted | GM | #593 | — | WIKI-12 + WIKI-3 |
| IS-120 | Item holder can be a character, the party pool, an NPC, or a place — not only a user | GM | #593 | — | WIKI-12 |
| IS-121 | Item custody history over time: found, given, stolen, each with a session | member | #593 | — | WIKI-3 |
| IS-122 | Unidentified item: players see the apparent name and description, the GM sees the truth; identifying reveals it | player/GM | #593 | unidentified / identified | WIKI-3 |
| IS-123 | "Make it mine" on an item, pulling real stats from a rules entry | GM | #593 | — | WIKI-3 + WIKI-15 |
| IS-124 | Wiki front page: a map of where the party is, recently revealed/updated articles, and the people the party has met | member | #593 | — | WIKI-1 |
| IS-125 | One audience model everywhere: an audience is always the GM plus any mix of everyone, a party, chosen players, chosen characters | editor (GM/player) | #593 comment (2026-09-15) | — | WIKI-7 (audience picker) + SH-7 |
| IS-126 | Audience picker suggests characters first when editing an article, players first on a thread note | editor | #593 comment | — | WIKI-7 + CAMP-20 |
| IS-127 | GM block generalises into a visibility block: any block can target any chosen audience, picked from a menu | editor | #593 comment | — | WIKI-7 |
| IS-128 | "View as player" becomes "View as…" for any player or character, fetched fresh from the server each time | GM | #593 comment | — | WIKI-3 |
| IS-129 | Editor shows each block's audience at a glance | editor | #593 comment | — | WIKI-7 |
| IS-130 | Article references/citations, footnote-style, listed at the foot of the article | member | #593 comment | — | WIKI-3 |
| IS-131 | Reference to an external link: shown with its domain, opens in a new tab with no referrer; the server never fetches it | member | #593 comment | — | WIKI-3 |
| IS-132 | Reference "decided in" a discussion thread or post (canon); shown only to readers who can see that thread | member | #593 comment (+#654) | — | WIKI-3 |
| IS-133 | Reference to a moment in a session (an event-log timestamp) | member | #593 comment | — | WIKI-3 + SESS-4 |
| IS-134 | Reference to a rules entry | member | #593 comment | — | WIKI-3 + WIKI-15 |

## C. #654 — Discussions: Talk pages and a campaign board

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-135 | Start a Question thread (open / answered) | member/GM | #654 | open / answered | CAMP-19 + WIKI-4 + SESS-6 |
| IS-136 | Start a Rumour thread, attached to a quest | member/GM | #654 (replaces #593's rumour-post idea) | — | WIKI-13 + CAMP-19 |
| IS-137 | Start a Discussion thread (no answer to track) | member/GM | #654 | — | CAMP-19 + WIKI-4 + SESS-6 |
| IS-138 | A thread lives on an article's or a session's Talk tab | member | #654 | — | WIKI-4 + SESS-6 |
| IS-139 | A thread lives on the campaign board, unattached (the forum half) | member | #654 | — | CAMP-19 |
| IS-140 | GM asks a question of the whole group, or of chosen players | GM | #654 | — | CAMP-19 + CAMP-20 |
| IS-141 | Choose the thread's audience at creation: "just me and the GM" (default) or "the whole group" | member | #654 | — | CAMP-19 + CAMP-20 |
| IS-142 | GM changes a thread's audience later, in either direction | GM | #654 | — | CAMP-20 |
| IS-143 | Reply to a thread (replies form one flat thread) | member | #654 | — | CAMP-20 + WIKI-4 + SESS-6 |
| IS-144 | GM adds a note with narrower visibility (GM-only, or chosen players/characters), with the audience picked explicitly | GM | #654 | — | CAMP-20 |
| IS-145 | Server refuses a post whose audience would reach outside its thread's audience | member | #654 | error state | CAMP-20 |
| IS-146 | GM marks an answer canon; a dialog asks where it goes — a new article (pre-filled) or a section of an existing one | GM | #654 | dialog | CAMP-20 |
| IS-147 | The resulting article gets a "decided in" reference back to the thread, visible only where the thread is visible | member | #654 | — | WIKI-3 |
| IS-148 | A restricted (audience-limited) answer becomes canon as a visibility block carrying the same audience | GM | #654 | — | CAMP-20 + WIKI-7 |
| IS-149 | Follow / unfollow a thread | member | #654 | — | CAMP-20 |
| IS-150 | A new group thread notifies every campaign member | member | #654 | — | SH-5 |
| IS-151 | Replies notify only followers: the thread's starter, anyone who has replied, the GM, anyone who clicked Follow | member | #654 | — | SH-5 |
| IS-152 | Needs you: the GM sees unanswered questions and rumours; players see questions addressed to them | member/GM | #654 | — | HOME-1 |
| IS-153 | Open rumours listed on the quest article | member | #654 | — | WIKI-13 |
| IS-154 | GM moderation: edit, hide or delete a post; lock a thread | GM | #654 | — | CAMP-20 |
| IS-155 | Confirm or deny a rumour | GM | #654 | confirmed / denied | WIKI-13 + CAMP-20 |
| IS-156 | Talk tab shows a count of open threads | member | #654 (per #656) | badge | WIKI-3/WIKI-4 + SESS-2/SESS-6 |
| IS-157 | Discussions board as its own entry in the campaign's navigation | member | #654 | — | SH-3 + CAMP-19 |

## D. #655 — Notifications (bell, history, delivery settings) and #11 — weekly digest (superseded)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-158 | Bell icon in the top bar with a red unread badge | user | #655 | unread / all read | SH-1 + SH-5 |
| IS-159 | Opening the bell lists every notification, newest first | user | #655 | empty / populated | SH-5 |
| IS-160 | Mark one notification read, or mark all read; opening a notification (click, Enter, or a new tab) marks it read too, and the tick beside it marks it without opening | user | #655 | — | SH-5 |
| IS-161 | Notification text is built when opened, from the subject and the reader's current permissions | user | #655 | — | SH-5 |
| IS-162 | A notification whose subject the reader can no longer see reads "no longer available" instead of the old text | user | #655 | unavailable state | SH-5 |
| IS-466 | "Show older" at the foot of the bell's list, when there may be more than the newest twenty; it adds the next twenty beneath and moves focus to the first of them, reads "Loading…" while it works, says so if the older ones did not come and stays to be tried again, and is gone when nothing older is left (#1000) | user | #1000 | more / loading / failed / none left | SH-5 |
| IS-163 | Personal delivery settings: choose email / Discord DM / in-app for each notification category | user | #655 | — | HOME-6 |
| IS-164 | Notification categories: Sessions, Discussions, Wiki, GM tasks | user | #655 | — | HOME-6 |
| IS-165 | Mute notifications per campaign | user | #655 | — | HOME-6 |
| IS-166 | Existing recap-email opt-in carried over as a setting in the new model, unchanged on ship day | user | #655 | — | HOME-6 |
| IS-167 | Delivery via Discord DM through the bot | user | #655 | — | EXT-4 |
| IS-168 | Delivery via email (existing SMTP path) | user | #655 | — | EXT-5 |
| IS-169 | Weekly digest as a delivery *option* within notification settings ("email me a weekly digest instead of each alert"), not its own opt-in column | user | #11, superseded/absorbed by #655; v5.4.0 | — | HOME-6 |

## E. #542 — In-person tables (remaining item not covered under section A)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-170 | GM names an unnamed speaker ("Speaker A") in transcript review, seeded by room-mic capture | GM | #542 (seed: #422's character pin) | — | SESS-4 |

## F. #553 — Rules and bestiary lookup at the table and in Prep

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-171 | Search rules and creatures of the campaign's game system | GM | #553 | empty / results | WIKI-15 + PREP-2 + TABLE-1 |
| IS-172 | "Look up" tool in Prep | GM | #553 | — | PREP-2 |
| IS-173 | Rules search as a third Ctrl-K section on the Shelf | GM | #553 | — | TABLE-1 |
| IS-174 | Same rules search inside Table mode's live surface | GM | #553 | — | TABLE-1 + TABLE-2 |
| IS-175 | A rules hit renders as a structured stat block | GM | #553 | — | WIKI-15 |
| IS-176 | A rules hit renders as a rule/condition/action, with its source cited | member | #553 | — | WIKI-15 |
| IS-177 | Put a rules hit onto the Shelf as a card, with a GM side and a player-safe side | GM | #553 | — | TABLE-1 |
| IS-178 | Licence attribution shown alongside rules content | member | #553 | — | WIKI-15 |
| IS-179 | Import a content pack at campaign scope | GM | #553 | — | CAMP-15 |
| IS-180 | Import a content pack at instance scope | admin | #553 | — | ADMIN-11 |
| IS-181 | Required affirmation checkbox at import time (versioned, server-recorded) | GM/admin | #553 | dialog | CAMP-15 + ADMIN-11 |
| IS-182 | Supported import formats: native Quest Board pack, Foundry VTT documents, 5etools JSON, Dungeon Master's Vault `.orcbrew`, Open5e JSON, bare JSON array/CSV | GM/admin | #553 | — | CAMP-15 + ADMIN-11 |
| IS-183 | Starter packs (PF2e under ORC, SRD 5.1/5.2.1 under CC-BY) fetched as release assets on request, never bundled | admin | #553 | — | ADMIN-11 |
| IS-184 | Campaign-scope pack is GM-only-visible by default, and wins over an instance pack on a name clash | GM | #553 | — | CAMP-15 |
| IS-185 | Content Packs screen listing imported packs (Admin tab; campaign GM panel) | admin/GM | #553 (PR #563) | — | ADMIN-11 + CAMP-15 |
| IS-186 | Rules licences and notices page | public/user | #553 | — | PUB-6 |
| IS-187 | Rightsholder notice / takedown handling surface | admin | #553 (#555) | follow-up noted: notices screen still pending | ADMIN-11 |
| IS-188 | Export withholds any record without a declared licence | GM | #553 | — | CAMP-17 |
| IS-189 | "Ask the rules" box answering with citations from retrieved text (speculative — later phase, not yet scoped) | GM | #553 (phase 3/4) | — | WIKI-15 + PREP-2 |

## G. #642 — Hosted Quest Board (user-facing parts only)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-190 | Plan & billing entry in the account menu | owner | #642 | — | SH-4 + HOME-7 |
| IS-191 | Plan & billing page: a GM account plan showing campaign slots | owner | #642 | — | HOME-7 |
| IS-192 | AI usage/allowance shown against the plan (hours or credits, pricing still unset) | owner | #642 | — | HOME-7 |
| IS-193 | Lapsed-campaign banner: read-only, grace period stated, export available | member | #642 | active / lapsed | SH-8 |
| IS-194 | Downgrade dialog: owner picks which campaigns stay active when reducing slots | owner | #642 | dialog | HOME-7 |
| IS-195 | Accepting an ownership transfer requires a free slot, on a hosted instance | owner-to-be | #642 (+#644) | — | CAMP-11 + HOME-1 |
| IS-196 | Standing-consent / data-processing statement at the join step, for a hosted table a stranger can join (speculative — not yet decided) | public | #642 (open question) | — | PUB-3 |

## H. #656 — Accepted shell decisions (2026-09-15) and "needs a place" proposals

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-197 | Identity disc opens an account menu: Profile (with pronouns and notification settings), Help, Accessibility (the statement, D4; #367), Admin (admins only), Theme, Sign out, later Plan & billing | user | #656 (owner decision 2026-09-15) | — | SH-4 |
| IS-198 | Bell sits in the top bar before the identity disc on desktop; the phone app bar makes room for it | user | #656 | desktop vs phone | SH-1 + SH-5 |
| IS-199 | Settings divided into labelled sections, each stating who can see it (member/GM/owner) | member/GM/owner | #656 | — | CAMP-9 … CAMP-17 |
| IS-200 | Members & characters visible to every member (not tucked inside Settings), with GM and owner controls inline | member | #656 | — | CAMP-8 |
| IS-201 | Article gets Read · Talk · History tabs, plus a More menu | member | #656 | — | WIKI-3 + WIKI-4 + WIKI-5 + WIKI-6 |
| IS-202 | Session gets a Talk tab | member | #656 | — | SESS-6 |
| IS-203 | Suggested wiki updates keeps its own full-queue page; the wiki front page previews the first few | GM | #656 | — | WIKI-10 + WIKI-1 |
| IS-204 | Proposed "Table rules & safety" Contents entry for #121's registry | GM/member | #656 proposal (for #121) | not yet decided as built, only proposed | CAMP-18 |
| IS-205 | Proposed flag-a-concern control in Table mode's bar and on This week | member | #656 proposal (for #121) | proposed | TABLE-1 + CAMP-1 |
| IS-206 | Proposed downtime section on the party page, beside "What we carry" | player | #656 proposal (for #124) | proposed | WIKI-12 |

## I. Planned and backlog features (#121–#17)

### #121 — Safety tools (speculative, backlog)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-207 | Lines & Veils registry (line/veil entries), GM-editable, visible to all members (speculative) | member/GM | #121 | — | CAMP-18 |
| IS-208 | Anonymous player suggestion to the registry — no author stored (speculative) | member | #121 | — | CAMP-18 |
| IS-209 | GM reviews suggestions: accept → registry entry, dismiss → deleted (speculative) | GM | #121 | badge | CAMP-18 |
| IS-210 | "Flag a concern to the GM" from the session page, anonymous free text (speculative) | member | #121 | — | SESS-2 + CAMP-18 |
| IS-211 | Optional bot DM `/concern` command (speculative) | member | #121 | — | EXT-4 |
| IS-212 | GM sees pending suggestions/flags with a badge (speculative) | GM | #121 | — | CAMP-18 |

### #122 — Post-session stars & wishes (speculative, backlog)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-213 | Post-session prompt: one star + one wish, via web banner (default) or bot DM if the campaign opts in (speculative) | player | #122 | — | HOME-1 + CAMP-1 + EXT-4 |
| IS-214 | GM digest of submitted stars/wishes on the session page (speculative) | GM | #122 | — | SESS-4 |
| IS-215 | Campaign setting: feedback attribution, attributed vs anonymous (speculative) | GM/owner | #122 | — | CAMP-9 |
| IS-216 | One prompt only, no follow-up nagging (speculative) | player | #122 | — | HOME-1 |

### #123 — Handouts (superseded by #593)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-217 | #123's original spec (a separate Handout table with `revealed_at`, Discord post on reveal, PDF preview-vs-download) is superseded by #593's "handout is a document article" design; Discord post-on-reveal and PDF preview-vs-download remain open decisions to carry into the build | GM | #123, superseded by #593 | — | WIKI-14 |

### #124 — Downtime activity tracking (speculative, backlog)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-218 | Player logs a downtime entry (activity, days spent, outcome notes) (speculative) | player | #124 | — | WIKI-12 |
| IS-219 | PF2e preset activity suggestions (Craft, Earn Income, Train, Research, Retrain, Buy/Sell, Recover) (speculative) | player | #124 | pf2e only; other systems free-text | WIKI-12 |
| IS-220 | GM approves, or edits then approves, a downtime entry (speculative) | GM | #124 | pending/approved | WIKI-12 |
| IS-221 | Per-member downtime-day totals shown between two sessions (speculative) | member | #124 | — | WIKI-12 |

### #125 — Campaign templates and cloning (speculative, backlog)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-222 | "Start from a template" option on New campaign (speculative) | user | #125 | — | HOME-2 |
| IS-223 | Built-in "one-shot mode" preset: single tentative session, trimmed reminders, no arcs (speculative) | user | #125 | — | HOME-2 |
| IS-224 | "Clone campaign" action in campaign settings (speculative) | GM/owner | #125 | — | CAMP-17 |
| IS-225 | Clone excludes sessions/transcripts/attendance/votes/journals/analytics by default; member list optional (speculative) | GM | #125 | — | CAMP-17 |
| IS-226 | GM picks which wiki entries to include in a clone, via a checkbox tree (speculative) | GM | #125 | dialog | CAMP-17 |

### #126 — In-world calendar, remainder (speculative, backlog, gated on demand)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-227 | Optional full calendar definition per campaign (months, weekdays, year epoch label) (speculative — most of #126 is already covered by #593's `world_date`) | GM | #126 | — | CAMP-14 |
| IS-228 | Timeline dates rendered per the calendar definition, once one exists (speculative) | member | #126 | — · deferred to #126 (D169) | WIKI-3 + CAMP-6 |

### #653 — Pronouns

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-229 | Player sets/changes/clears pronouns on Profile (free text, suggests she/her, he/him, they/them) | user | #653 | — | HOME-5 |
| IS-230 | Pronoun shown next to display name in member lists | member | #653 | — | CAMP-8 |
| IS-231 | Pronoun shown in the "Are you in?" roster | member | #653 | — | SESS-2 |
| IS-232 | Pronoun shown in attendance | GM | #653 | — | SESS-4 |
| IS-233 | Pronoun shown on transcript speaker labels | GM | #653 | — | SESS-4 |
| IS-234 | Pronoun shown on the party page | member | #653 | — | WIKI-12 |
| IS-235 | PC/NPC pronoun shown next to the name in article headers, hover previews, and cards/reveals at the table | member | #653 | — | WIKI-3 + TABLE-1 |

### #422 — Per-session character pin

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-236 | GM sees, per session, which character each member was running | GM | #422 (backend since #330) | — | SESS-4 |
| IS-237 | GM pins a different character for that session, or clears the pin | GM | #422 | — | SESS-4 |
| IS-238 | Only members with more than one character are surfaced for pinning | GM | #422 | single-character case shows nothing to choose | SESS-4 |

### #424 — Verified events behind a summary

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-239 | Verified events shown beside the summary, time-ordered, attributed to who said them | GM | #424 (API shipped v4.0.0; screen pending) | — | SESS-4 |
| IS-240 | Events that failed validation shown too, visibly distinguished, with the reason | GM | #424 | ok vs failed | SESS-4 |
| IS-241 | Each event traceable to the transcript lines it cites | GM | #424 | — | SESS-4 |
| IS-242 | GM strikes an event (excluded from the summary; shown struck-through to the GM only) | GM | #424 (PR #602, shipped) | — | SESS-4 |
| IS-243 | GM rewrites an event's text | GM | #424 (PR #602) | — | SESS-4 |
| IS-244 | "Regenerate summary" recomposes from the corrected events as a new run, with a confirmation explaining it replaces the current summary | GM | #424 (PR #602) | busy/async | SESS-4 |
| IS-245 | "Restore the summary from before" | GM | #424 (PR #602) | known limit: doesn't restore hand-edits made after a regenerate | SESS-4 |
| IS-246 | Async status while regenerating: busy, then success/failure shown, never swallowed | GM | #424 | — | SESS-4 |

### #437 — Admin campaign list

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-247 | Admin sees every campaign on the instance: name, GMs, member/session counts, guild linkage, retention overrides, created date | admin | #437 (backend shipped PR #538; screen pending) | — | ADMIN-2 |
| IS-248 | Metadata only — no drill-through into campaign content | admin | #437 | explicit limitation, written down | ADMIN-2 |
| IS-249 | Campaigns with more than one GM visibly distinguished | admin | #437 | — | ADMIN-2 |
| IS-250 | Discord delivery-failing indicator per campaign | admin | #437 | untested reads as false | ADMIN-2 |

### #439 — First-run setup wizard (speculative — "a direction to consider, not scoped work")

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-251 | Step: confirm the admin account (speculative) | admin | #439 | — | PUB-8 |
| IS-252 | Step: backups — destination, schedule, retention, off-host; take one and verify it restores (speculative) | admin | #439 | — | PUB-8 |
| IS-253 | Step: `SECRET_KEY` custody notice (speculative) | admin | #439 | — | PUB-8 |
| IS-254 | Step: retention posture (audio/transcript) with consequences spelled out (speculative) | admin | #439 | — | PUB-8 |
| IS-255 | Step: AI endpoints (Whisper/LLM incl. context window) with a live connectivity test (speculative) | admin | #439 | — | PUB-8 |
| IS-256 | Step: Discord — bot token, guild, channel, bot API key (speculative) | admin | #439 | — | PUB-8 |
| IS-257 | Completion summary listing anything skipped (speculative) | admin | #439 | — | PUB-8 |
| IS-258 | A quiet box at the top of Admin's index, listing each setup step that was skipped, with a link to its section | admin | #439 | D70, D108, D142 | ADMIN-1 |

### #534 — v4.3.0 follow-ups, remaining items

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-259 | Decide whether Beat Planner survives as a leaf under Session Prep, or is removed, now redundant with Session Prep's notes editor | GM | #534 (remaining; #374/#305) | decided in lane 5: folds into the sheet’s Beats section, one editor and one unsaved guard | PREP-2 |
| IS-260 | Recording panel's SSE stream opens on every GM session-page view, not gated by status; revisit if a deployment grows | GM | #534 (remaining; #386) | negligible at self-hosted scale today | TABLE-4 |

### #237 — Epic: The Shelf Listens (speculative, deferred to backlog)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-261 | Auto-surface on mention: a matching wiki card floats into a "just mentioned" tray, one-tap accept (speculative) | GM | #237 | — | TABLE-1 |
| IS-262 | Graph ghost-neighbours: pinning a card pre-fetches its one-hop wiki neighbours as faded cards (speculative) | GM | #237 | — | TABLE-1 |
| IS-263 | Open-loop catcher: unresolved threads caught live into a dangling-threads card, seeding next session's prep (speculative) | GM | #237 | — | TABLE-1 + PREP-3 |
| IS-264 | Continuity guard: contradictions vs. canon flagged, batched into the end-of-session sweep, never live (speculative) | GM | #237 | — | TABLE-5 |
| IS-265 | Hands-free voice spotlight, e.g. "show me the harbormaster" — stretch goal (speculative) | GM | #237 | — | TABLE-1 |

### #16 — FoundryVTT Phase 4: operational hooks (speculative)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-266 | Trigger a Foundry macro when a session is marked "started" (speculative) | GM | #16 | — | TABLE-1 |
| IS-267 | Pull active Foundry scene/combat state into the session dashboard (speculative) | GM | #16 | — | TABLE-1 + SESS-2 |

### #5 — Per-campaign Foundry connection settings

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-268 | Campaign settings: Foundry server URL, API key, system selector fields | GM | #5 | — | CAMP-16 |
| IS-269 | GM sets and clears the stored Foundry API key (never returned by the API) | GM | #5 | — | CAMP-16 |

### #6 — Foundry connection health check

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-270 | "Test connection" action in campaign Foundry settings | GM | #6 | — | CAMP-16 |
| IS-271 | Clear pass/fail result with an actionable error message | GM | #6 | pass / fail | CAMP-16 |

### #8 — Member-list Foundry sync

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-272 | Fetch and store Foundry actor data by character name | GM | #8 | — | CAMP-8 |
| IS-273 | Member list renders key stats and a deep link from the stored actor payload | member | #8 | — | CAMP-8 |
| IS-274 | "Last synced" timestamp shown per member | member | #8 | — | CAMP-8 |
| IS-275 | Manual "refresh" action to re-sync a member's actor data | GM | #8 | stale/fresh | CAMP-8 |
| IS-276 | Fallback manual character-sheet URL/notes field for non-Foundry campaigns | member | #8 | — | CAMP-8 |

### #9 — Push generated NPC to Foundry

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-277 | "Send to Foundry" button on NPC generation, pushing the stat block to Foundry's actor directory | GM | #9 | — · deferred to v5.x (D178) | PREP-2 |
| IS-278 | Button hidden (not disabled) when the campaign's adapter has no `npc_to_actor` | GM | #9 | hidden state | PREP-2 |

### #13 — Push lore entries to Foundry journals

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-279 | "Push to Foundry" action on a lore entry, writing it to a Foundry journal page | GM | #13 | — · deferred to v5.x (D192) | WIKI-6 |
| IS-280 | Action hidden when the adapter returns `None` | GM | #13 | hidden state · deferred to v5.x (D192) | WIKI-6 |

### #154 — Live-push UX on WikiArticle and CampaignPlanning

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-281 | GM-only "Send to Foundry" split-button on an NPC/creature article | GM | #154 | — · deferred to v5.x (D192) | WIKI-6 |
| IS-282 | Same split-button on CampaignPlanning's NPC listings | GM | #154 | — · deferred to v5.x (D178) · also D192 | PREP-2 |
| IS-283 | Default action "Send to live scene" when the session is in progress and the health check passes | GM | #154 | — · deferred to v5.x (D178) · also D192 | WIKI-6 + PREP-2 |
| IS-284 | Falls back to "Send to actor directory" otherwise | GM | #154 | — · deferred to v5.x (D178) · also D192 | WIKI-6 + PREP-2 |
| IS-285 | Toast states: queued / pushed / failed, including an explicit "no Foundry client connected" message | GM | #154 | — · deferred to v5.x (D178) · also D192 | WIKI-6 + PREP-2 |

### #156 — "Push update" for already-linked NPCs

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-286 | "Send to Foundry" becomes "Push update" once the NPC is already linked | GM | #156 | — · deferred to v5.x (D178) · also D192 | WIKI-6 + PREP-2 |
| IS-287 | Confirmation dialog before overwriting an already-linked actor, explaining only Quest-Board-owned fields are touched | GM | #156 | dialog · deferred to v5.x (D192) | WIKI-6 |
| IS-288 | Stale-push indicator when the source article changed since the last push | GM | #156 | stale/fresh · deferred to v5.x (D178) · also D192 | WIKI-6 + PREP-2 |

### #17 — Matrix / Element bot parity (speculative — mirrors Discord, adds no new web UI)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-289 | Matrix bot mirroring Discord's linking, notifications, reaction-voting and attendance flows (speculative) | member | #17 | — | EXT-1 + EXT-3 + EXT-4 (no new web-app surface; mirrors existing Discord touchpoints per #656) |
| IS-290 | Investigate recording via Element Call or a bridge (speculative, investigation only) | n/a | #17 | — | no UI; investigation only |

## J. Redesign-process additions (#364, #367) and #127 (research-only)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-291 | Design-system documentation / style guide page (component library reference) | dev-facing | #364; #535 phase 5a ("ships as a library plus a documentation page") | — | NO FIT → `DEV-1` "Component library / style guide docs" |
| IS-292 | Skip-to-content link at the top of every page | user | #367 (inferred from "keyboard navigability of every flow"; not literally named in the issue text) | — | SH-7 |
| IS-293 | Accessibility statement page | public | #367 (inferred; not literally named in the issue text) | — | NO FIT → `PUB-9` "Accessibility statement" |
| IS-294 | Screen-reader announcement when an async operation finishes (e.g. "summary finished processing"), instead of a silent swap | user | #367 | — | SH-7 |
| IS-295 | Status never conveyed by colour alone — every status pill/badge carries an icon or text too | user | #367 | — | SH-7 |
| IS-296 | Focus managed on modal open/close and on route change | user | #367 | — | SH-7 |
| IS-297 | Native voice/video/text chat inside Quest Board, as a Discord alternative (speculative, research-only: the issue's deliverable is a written go/no-go report, no code) | n/a | #127 | — | NO FIT → no existing surface; if greenlit, needs a new in-app call/room UI not in the skeleton (closest analogue is TABLE-3's shared screen, but this is a distinct live voice/video + text-chat capability for remote tables) |
| IS-298 | Search box in the app bar, searching the campaign you are in: its sessions, its people and characters, its wiki articles, and the rules packs it has enabled | member | #667 (owner decision 2026-09-15) | shown only inside a campaign; absent on Home and on every public page | SH-9 + SH-1 |
| IS-299 | Search never crosses between campaigns — two campaigns you are in never appear in one result list | member | #667 | — | SH-9 |
| IS-300 | Result list, grouped or ranked (open question), each result naming its kind: Sessions, People, Wiki, Rules | member | #667 | empty ("nothing found"); loading; error with retry; many results | SH-9 |
| IS-301 | Results are filtered on the server by the reader's audience, so a player never sees GM-only material in a result | member/GM | #667; same audience model as #593 | player view vs GM view of the same query | SH-9 |
| IS-302 | GM-only results carry a visible mark, so a GM can tell what a player would not see (open question) | GM | #667 | — | SH-9 |
| IS-303 | On a phone the app bar has no room for a permanent input: a search icon opens a full-screen search sheet (to settle when drawn) | member | #667 | phone vs desktop | SH-9 + SH-1 |

## K. The live-session bar (#363 Design A), found unplaced while scoping lane 2

SH-6 carried **no rows at all** — Design A asserts a live-session bar exists and nothing said what
it contains. These six are drawn from Design A's own shell facts and from what the product can
actually be in while a session runs; they are not new asks. Added 2026-09-16 (#659, lane 2).

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-304 | A live-session bar on every page of a campaign while one of its sessions is in progress, carrying a one-tap way into the table | member | #363 Design A shell facts (`CONCEPTS.md:488-489`: "Table is entered automatically when a session is in progress, with a one-tap way back") | present / absent | SH-6 + SH-1 |
| IS-305 | The bar names which session is live and, while the bot is recording, how long it has been running | member | #363; drawn in `look.html`'s live bar | elapsed time ticking; recording vs not | SH-6 |
| IS-306 | The bar distinguishes "in progress" from "in progress and being recorded" — a session can be live with no bot in the channel, and the bar must not imply a recording that is not happening | member | #659 lane 2 scoping; session status and recording state are independent (TABLE-4) | in progress, not recording; in progress, recording; recording stalled/connection lost (IS-001) | SH-6 + TABLE-4 |
| IS-307 | On a phone the bar is sticky, where it competes with the app bar for the only row of chrome the screen has | member | #363 (`CONCEPTS.md:507`: "a sticky 'Open the table' when in progress") | phone vs desktop | SH-6 + SH-1 |
| IS-308 | What a live session looks like from outside its own campaign — on Home, or while reading the other campaign you are in (open question: Design A says only "on campaign pages") | member | #659 lane 2 scoping; open question | live here / live elsewhere / not live | SH-6 + HOME-1 |
| IS-309 | The bar is absent inside Table mode itself, which is the place it points at | member | #363 (Table's only chrome is "Leave the table", `CONCEPTS.md:485-486`) | — | SH-6 + TABLE-1 |

## L. Settings, found unplaced while scoping lane 2b

Five rows the catalogue had nowhere for, all from the same cause: `IS-199` asks for "labelled
sections, each stating who can see it" and stops, so nothing describes how a person moves between
nine sections, and nothing describes what the retention and AI forms owe a GM who is about to
destroy something. Settled with the owner on 2026-09-17 (D21, D24, D25) except `IS-310`, which is
drawn both ways for a decision. Added 2026-09-17 (#659, lane 2b).

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| IS-310 | Each settings section has its own address — listed under Settings in the Contents, reachable from the index, and linkable on its own — so Back works and one section can be sent to someone. It also makes SH-036's unsaved-changes prompt fire, which only triggers on a change of *pathname*: nine sections as tabs of one page would silently lose an edit (open question: a Contents sub-list, a back bar, or both) | GM/owner | #656 `IS-199` stops at "labelled sections"; #659 lane 2b scoping | sub-list in the Contents / back bar / both; phone, where there is no rail at all | CAMP-9 + SH-3 |
| IS-311 | Instance retention is **two** settings, not one: a default every campaign starts from, and an absolute cap no campaign may exceed. A campaign may set anything between them | admin | #659 lane 2b scoping; today a campaign override is unbounded above (`settings_service.get_effective_retention`) | default below cap; default equal to cap (no campaign choice); audio and transcript set separately | ADMIN-5 + CAMP-13 |
| IS-312 | The campaign retention form names the instance default it is departing from and the cap it cannot pass, so a GM can see the room they have before they use it | GM | #659 lane 2b scoping (with `IS-311`) | using the default; own value within range; at the cap | CAMP-13 |
| IS-313 | Shortening a retention window asks first, naming how much it would take and where it goes — audio and transcripts both go to a bin with a grace period and a warning; a transcript can be restored by a GM until then (#680) | GM | #659 lane 2b scoping; D12; today the change is silent and the nightly sweep acts on it | nothing old enough to be affected (no prompt); audio only; transcripts only; both | CAMP-13 |
| IS-314 | When an admin turns per-campaign AI overrides off instance-wide, the panel says the campaign's own endpoints and keys are kept and will apply again if it is turned back on — rather than vanishing and leaving a GM to conclude their configuration was lost | GM | #659 lane 2b scoping; `campaign_ai_settings` makes overrides inert without deleting them, and `CA-076` removes the panel entirely | never configured (no panel); configured then switched off (the new state); switched back on | CAMP-13 |
| IS-315 | Give a pack a licence after it is loaded, when it did not declare one. Content a group wrote itself — house rules, a homebrew bestiary — arrives with no licence and is therefore locked out of export, which is backwards: it is the one pack they certainly hold the rights to | GM (campaign) / admin (instance) | #659 lane 2b review; today `export_service.decide()` withholds anything whose record or pack licence is not `redistributable`, and nothing can add one afterwards | no licence (the export block, with the way out); a licence the GM set, marked as theirs rather than the file's; a licence the file declared, which is not editable | CAMP-15 + ADMIN-11 |
| IS-316 | One notes panel with an audience switch, replacing the three separate panels (session notes, private “My Notes”, public “GM Notes”). The same act with a different reader, using #593’s single audience model rather than a fourth bespoke one | member / GM | #659 lane 3 scoping (D30, provisional); today `SESS-7` has three panels, three editors and three badges | private; shared with the table; GM-only — and the switch absent for a player, who has only two of the three | SESS-7 |
| IS-317 | Pending event corrections survive a reload. A GM’s strikes, rewrites, relabels and emphasis are held server-side until Regenerate is pressed, instead of living in one browser tab | GM | #659 lane 3 scoping (D31); today they are local state only and a reload discards them silently, with `SE-154`’s leave-page guard as the only net | no pending corrections; pending and saved; pending, then regenerated; a second tab or device showing the same pending set | SESS-4 |
| IS-318 | A scene is a thing, not a tag: campaign-scoped, named, and reusable across sessions, so the docks are the same docks in March and in July. Rename and delete are ordinary operations rather than retyping a string on every card | GM | #689 (D33); today `shelf_cards.scene` is a nullable Text column with no scene table — a scene exists only while some card carries the string (#244) | a scene with cards; an empty scene; a renamed scene; a deleted scene whose cards survive without one | TABLE-1 + PREP-1 |
| IS-319 | A scene can be built before it has anything in it — named during prep and filled later, which is what “bundle cards into scenes during prep” meant and what a derived tag cannot do | GM | #689 (D33); #235’s original premise, half-built by #244 | empty and waiting; partly filled; carried into the session’s board | PREP-1 + TABLE-1 |
| IS-320 | Switching a scene never moves a card. Filtering hides, positions are untouched, the stage keeps what it is showing, and the number keys walk the visible set — the guardrails the tag implementation earned, which any scene model must keep | GM | #235 (“spatial layout is sacred”, unanimous in the brainstorm); implemented in #244 and not to be regressed by #689 | swap and swap back restoring the exact layout; a staged card surviving a swap; Ctrl-K from another scene | TABLE-1 |
| IS-321 | A scene can be paired with a Foundry map, in both directions: switching the map in Foundry brings up that scene’s cards, and opening the scene in Quest Board loads the map | GM | #689 (D33); gives #16’s speculative Phase 4 hooks (`IS-266`, `IS-267`) something on the Quest Board side to attach to; depends on #5/#6’s connection | unpaired; paired; the paired map missing from Foundry; Foundry not connected at all | CAMP-16 + TABLE-1 |
| IS-322 | A reduced Table mode for a GM on a phone: the spotlight, reveal-to-table, recording start/stop and the end-of-session sweep — the four things done mid-session without a board in front of you. Not the freeform board, which is a desk activity | GM | #659 lane 4 scoping (D34); today `TB-070` hides six header controls below `sm` with no replacement, leaving a back link and a title | the four acts; a card staged; recording live; the sweep open; the board explicitly absent | TABLE-1 + TABLE-5 |
| IS-323 | Start and stop recording from inside Table mode, without leaving the table for the session page | GM | #659 lane 4 scoping (D35); today `TABLE-4` lives only on the session page and Table mode links out to it (`TB-008`) | not recording; recording; the session not yet confirmed (D10 hides it); another session already live in the server | TABLE-1 + TABLE-4 |
| IS-324 | Reveal targets are derived from what is actually configured: Discord appears only when this campaign has Discord set up, and the shared screen only when one is paired | GM | #659 lane 4 scoping (D36); today `TB-048` is a hardcoded Players/Discord pair regardless of configuration | players only; players and Discord; players, Discord and a paired shared screen | TABLE-1 + TABLE-3 |
| IS-325 | The shelf is a canvas that may be wider than the screen. Scrolling sideways across it is a supported way to get more room; the board scrolls within itself so the bar, the spotlight and the aside stay where they are; and dragging a card past the right edge grows the board to hold it | GM | #659 lane 4 review (D37); today positions are clamped only at zero, cards past a narrower screen spill beyond the board’s border, and it is the whole page that scrolls | fits the screen; wider than the screen, scrolled; a card dragged past the edge; a phone (D34, where the board is not shown at all) | TABLE-1 |
| IS-326 | Cards off to either side of the visible board are marked at that edge, with how many, so a card is never silently out of sight in the middle of a session | GM | #659 lane 4 review (D37); today nothing indicates a card exists beyond the visible width | nothing off-screen; cards off to the right; cards off both sides | TABLE-1 |
| IS-327 | “See the whole board” — an optional overview that scales the canvas down to fit, for orientation, and returns to 1:1 afterwards. Never the default, so cards stay readable at a glance | GM | #659 lane 4 review (D37) | 1:1 (the default); the overview; returning to where you were | TABLE-1 |
| IS-328 | The plan: the prep sheet’s own section under Beats, drafted by the session-prep generator from everything above it — where we left it, what I want, the beats, open quests and the wiki — as strong start, scenes, secrets & clues, NPCs and loose ends. Replaces the generator’s place as a palette tool | GM | #659 lane 5 (D38) | not drafted yet; drafting, with elapsed time; drafted; redrafted | PREP-1 |
| IS-329 | The plan says when the beats or what-I-want changed after it was drafted, with Redraft beside it — never redrafts on its own, because the GM may have edited it | GM | #659 lane 5 (D38) | current; out of date | PREP-1 |
| IS-330 | Each part of the plan can go to the shelf on its own — a scene, a secret, an NPC — rather than the whole sheet as one card | GM | #659 lane 5 (D38) | per part: not shelved / on the shelf | PREP-1 + TABLE-1 |
| IS-331 | “What I want from this session” is kept with the session. Today it steers one generation and is thrown away (`PR-025`) | GM | #659 lane 5 (D39) | empty; written | PREP-1 |
| IS-332 | Anything put into the sheet is kept with that session for good: the sheet is the record, not a 30-day history with pins | GM | #659 lane 5 (D39) | kept; removed from the sheet (returns to history) | PREP-1 + PREP-3 |
| IS-333 | Pin an item on the sheet and it rides forward onto every later session’s sheet until unpinned; the sheets it covered keep it. The same interval model the shelf already uses (`ShelfPin`, #254), and one pin shared with the item’s shelf card if it has one | GM | #659 lane 5 (D39) | not pinned; pinned; unpinned (span closed) | PREP-1 + TABLE-1 |
| IS-334 | “Carried forward” at the top of each sheet: the pinned items from earlier sessions, each with where it was pinned and Unpin | GM | #659 lane 5 (D39) | none; some | PREP-1 |
| IS-335 | A past session’s sheet shows a pinned item’s span — “Pinned, Sessions 12–15” — once it has been unpinned | GM | #659 lane 5 (D39) | still carried; span closed | PREP-1 |
| IS-336 | Generation history’s retention-only Pin is retired. A run that reached a sheet is kept by the sheet; any other run clears after 30 days, and says when | GM | #659 lane 5 (D39) | in a sheet; clears in N days | PREP-3 |
| IS-337 | The sheet saves itself, keeping the conflict protection the beat notes have today (`PR-066`), with the state in the sheet’s header: saved, saving, could not save (the text stays and it retries), changed elsewhere | GM | #659 lane 5 (D40) | saved; saving; could not save; changed elsewhere | PREP-1 |
| IS-338 | On a phone, the same sheet in one column, with the tools behind a Tools button that opens them as a sheet over the page | GM | #659 lane 5 (D42) | sheet; tools open | PREP-1 + PREP-2 |
| IS-339 | The sheet’s Shelf section lists the session’s cards grouped by scene, with New scene, rename and Pair a Foundry map there, and Open the board to arrange them in Table mode | GM | #659 lane 5 (D43) | grouped; an empty scene; unfiled cards | PREP-1 + TABLE-1 |
| IS-340 | “Improv” (was “At the table”): read-aloud, random tables, loot parcels and the rumour mill, which moves here from Quests and keeps Add as plot thread | GM | #659 lane 5 (D44) | — | PREP-2 |
| IS-341 | Add to shelf from any tool goes to this sheet’s session, into a scene if you pick one. The separate session picker (`PR-143`) goes | GM | #659 lane 5 | no scene; into a scene | PREP-2 + TABLE-1 |
| IS-342 | “Suggest a title” beside a recurring session’s name on its sheet, replacing the Series Titles tool | GM | #659 lane 5 | recurring only; suggestions; titled | PREP-1 |
| IS-343 | Names works like every other tool: its runs are in history and Re-open restores them, it can insert into the sheet and go to the shelf (#693) | GM | #659 lane 5; #693 | — | PREP-2 + PREP-3 |
| IS-344 | Deleting a history row can be undone for a few seconds, instead of today’s delete with no confirmation (`PR-153`) | GM | #659 lane 5 | deleted, with Undo | PREP-3 |
| IS-345 | The Story arcs and Quests drawers show what is open, suggest, and quick-add. Full editing lives with the arcs and the quest log, not in Prep | GM | #659 lane 5 | — | PREP-2 + CAMP-6 + WIKI-13 |
| IS-346 | A campaign-wide planning page for the GM, with its own place in the Contents under “Running it” | GM | #659 lane 5 (D41) | — | PREP-4 |
| IS-347 | Sessions ahead: each upcoming session with how far its prep has got — beats, the plan, cards on the shelf — and Open the sheet or Start its sheet | GM | #659 lane 5 (D41) | under way; not started; nothing scheduled | PREP-4 + PREP-1 |
| IS-348 | Everything pinned, across every session, with where each was pinned and Unpin; pins that have ended are listed with their span | GM | #659 lane 5 (D41) | none; some; ended | PREP-4 + PREP-1 |
| IS-349 | The scene library: every scene with the sessions it was used in, its cards, and its Foundry pairing, with rename and New scene | GM | #659 lane 5 (D41) | paired; unpaired; empty | PREP-4 + TABLE-1 |
| IS-350 | A scene whose Foundry map has been deleted in Foundry says so, with Pair another | GM | #659 lane 5 (D41) | map gone · deferred to v5.x (D178) | PREP-4 |
| IS-351 | The story arcs live here — add, edit in place, delete with an undo, drag to reorder in either direction, and suggest. Replaces the palette’s Arc Board | GM | #659 lane 5 (D41) | none yet; list; editing; deleted, with Undo; suggestions waiting | PREP-4 |
| IS-352 | For later: tool output kept for no session yet, moved onto a session’s sheet when there is one | GM | #659 lane 5 (D41) | empty; some | PREP-4 + PREP-1 |
| IS-353 | The tools are in this page’s margin too, and what they make lands in For later | GM | #659 lane 5 (D41) | — | PREP-4 + PREP-2 |
| IS-354 | “Plan without a date” from the no-session state opens this page | GM | #659 lane 5 (D41) | — | PREP-1 + PREP-4 |
| IS-355 | This week shows every member the campaign’s name, system and description | member | #659 lanes 1b/2c (D45) | — | CAMP-1 + CAMP-9 |
| IS-356 | A New campaign page that opens on a choice: blank, from a template, a one-shot, or import a file | user | #659 lanes 1b/2c (D46) | each choice; creating; created | HOME-2 |
| IS-357 | A pasted invite link in Join takes the invite landing’s path, so joined, requested and already-a-member read the same both ways | user | #659 lanes 1b/2c (D46) | joined; requested; already a member | HOME-3 + PUB-3 |
| IS-358 | Storyline in two parts: the story, in chapters, and the timeline — sessions, milestones and wiki events, one line each, filterable | member | #659 lanes 1b/2c (D47) | no story yet (three wordings); a story; the timeline filtered | CAMP-6 |
| IS-359 | Milestones are entries on the timeline, added by the GM or generated, rather than a separate card list | member | #659 lanes 1b/2c (D47) | GM-added; generated (no edit) | CAMP-6 |
| IS-360 | The journal leaves Storyline: each session’s notes live on the session (D30), and the Wiki tab and suggested-updates row go to the wiki | member | #659 lanes 1b/2c (D47) | — | CAMP-6 + SESS-7 |
| IS-361 | Notification settings as a grid of category against channel; a channel appears only when it can work (email if the instance sends mail, Discord DM once linked); in-app always on | user | #659 lanes 1b/2c (D48) | no mail on this instance; Discord not linked; everything available | HOME-6 |
| IS-362 | Plan & billing (provisional placeholders): $4 a month per campaign slot, no AI included; AI credits at $1 for 60; 60 credits per hour of transcription and summary; other AI features fewer. Hosted instances only | owner | #659 lanes 1b/2c (D49); #642 | no slots yet; slots in use; hosted only | HOME-7 + SH-4 |
| IS-363 | AI credits are the owner’s, shared by the campaigns they own, with each campaign’s use shown; a campaign on its own AI keys uses none | owner | #659 lanes 1b/2c (D49); #642 open question | — | HOME-7 |
| IS-364 | Buy credits, in blocks, from the plan page | owner | #659 lanes 1b/2c (D49) | buying; then IS-373 | HOME-7 |
| IS-365 | Low and out-of-credit states: out of credits, recording and summaries pause until more are added (#642’s /record start check) | owner | #659 lanes 1b/2c (D49); #642 | low; out | HOME-7 + TABLE-4 |
| IS-366 | Profile as one page in sections, with the sections in the Contents (D21); its own duplicate header goes | user | #659 lanes 1b/2c | — | HOME-5 |
| IS-367 | Archived and binned campaigns fold at the foot of Home, absent when there are none | user | #659 lanes 1b/2c | none; some archived; some in the bin | HOME-4 + HOME-1 |
| IS-368 | A recurring series is managed from the Sessions list and from any session in it | GM | #659 lanes 1b/2c | — | CAMP-4 + CAMP-2 + SESS-2 |
| IS-369 | No toasts: confirmations and undo appear where the action happened | user | #659 lanes 1b/2c | — | SH-7 |
| IS-370 | An error says what happened in plain words, with Try again — never the raw exception (today’s CA-003 banner) | user | #659 lanes 1b/2c | — | SH-7 |
| IS-371 | The unsaved-changes prompt also fires on a tab or hash change, not only a change of page | user | #659 lanes 1b/2c | — | SH-7 |
| IS-372 | Paying happens on a hosted payment provider’s own page (Stripe or similar); Quest Board never sees or stores card details, which keeps card data out of its PCI scope | owner | #659 lane 1b review (D49) | — | HOME-7 |
| IS-373 | Coming back from the payment page: the plan waits for the provider to confirm rather than claiming success, then says the credits landed — or that no payment was made | owner | #659 lane 1b review (D49) | confirming; added; left without paying | HOME-7 |
| IS-374 | Payment details and invoices are managed on the provider’s page, linked from the plan | owner | #659 lane 1b review (D49) | — | HOME-7 |
| IS-375 | A failed payment: the provider retries and emails; the campaigns carry on to the end of a grace period, then go read-only; it is fixed on the provider’s page | owner | #659 lane 1b review (D49); #642 | failed | HOME-7 |
| IS-376 | Adding a slot to a plan that already pays asks first, with the new monthly total; a first slot goes to the provider’s page. Creating a campaign waits for a free slot | owner | #659 lane 1b review (D49) | first slot; later slots; no free slot | HOME-7 + HOME-2 |
| IS-377 | The not-for-you page speaks in the game’s voice — “You have strayed from the path” — with a plain line beneath saying whose page it is | user | #659 lane 2c review | — | SH-7 |
| IS-378 | A pencilled-in session takes a soft answer — Yes, Maybe or No on “could you make it?” — with no reminder and no calendar entry; the answers carry over when the GM confirms | member | #659 lane 3 backfill (D50) | pencilled in; confirmed with answers carried over | SESS-1 + SESS-2 |
| IS-379 | Every version of a session’s summary is listed under it — when, and what made it (first write, rewrite after corrections, a GM’s edit) — and any version can be put back | GM | #659 lane 3 backfill (D51); `API-024` | one version; several; putting one back | SESS-4 |
| IS-380 | Find at the table searches tonight’s cards, the wiki and the game’s rules in one box; a result opens as a preview card in the side panel — an article or a stat block — with Spotlight, Show the table and Add to the shelf | GM | #659 lane 4 backfill (D53) | nothing typed; results in three sections; no matches; a preview open | TABLE-1 |
| IS-381 | A quick note at the table, each line stamped with the recording time, saved into the GM’s “just me” notes for the session | GM | #659 lane 4 backfill (D54) | recording; not recording (no stamp) | TABLE-1 + SESS-7 |
| IS-382 | Who “Add someone” and “Attach to an account” can find is an instance setting — anyone on this server, or only people the GM has played with — and the line under the search box says which is in force | admin | #659 lane 2 backfill (D56); #702 | anyone on this server; people you have played with | CAMP-8 + ADMIN-1 |
| IS-383 | The owner can step down as GM and keep ownership, but only while another member is GM | owner | #659 lane 2 backfill (D57) | another GM exists (offered); sole GM (absent) | CAMP-8 + CAMP-11 |
| IS-384 | The front door: signed out, `/` is a public page about Quest Board — what it is, how a night runs (plan, play, keep), who runs this server, and the way in — with links to Help, Accessibility, Privacy and Licences & notices | public | #659 owner review 2026-09-20 (D62) | desktop; phone; a signed-in visitor goes to Home | PUB-11 |
| IS-385 | A few live numbers from this server on the front door — campaigns running, sessions played, how long it has been running — which About this server can turn off | public | #659 owner review 2026-09-20 (D62) | shown; turned off; a server too new to have any | PUB-11 + ADMIN-15 |
| IS-386 | Sign in is a page behind the front door, reached from it and from any page of your own; it keeps the two states that need a page of their own: a session that ran out, and the goodbye after deleting an account | public | #659 owner review 2026-09-20 (D62) | from the front door; a session that ran out; after deleting your account | PUB-1 + PUB-11 |
| IS-387 | The privacy policy: what this server keeps (accounts, recordings, transcripts, summaries, the wiki), for how long, who can see it, and how to have it removed; a standard text every server starts from, which its administrator can add to | public | #659 owner review 2026-09-20 (D63) | the standard text; with the administrator's own words; the retention lines follow the server's settings | PUB-12 + ADMIN-15 |
| IS-388 | How to reach whoever runs this server — a name, an address, and a link if there is one — on the front door, the privacy page and the licences page | public | #659 owner review 2026-09-20 (D63) | set; not set, and the page says so | PUB-12 + PUB-11 + PUB-6 + ADMIN-15 |
| IS-389 | About this server: the server's name, who runs it and how to reach them, the privacy policy's own words, and whether the front door shows this server's numbers | admin | #659 owner review 2026-09-20 (D63) | a fresh server's defaults; saved; not saved | ADMIN-15 |
| IS-390 | The server administrator's guide is not in the app: it lives in the project's docs and wiki. Admin's index and About this server link to it, and Help says where it is | admin | #659 owner review 2026-09-20 (D63) | — | ADMIN-15 + PUB-5 |
| IS-391 | Licences & notices lists nothing this server has loaded: a general statement that Quest Board carries no rules content and that servers load packs under their publishers' licences, and where to write if something here is yours (API-016) | public | #659 owner review 2026-09-20 (D64) | a notices address set; not set, so it falls back to the server's contact | PUB-6 |
| IS-392 | Each pack's required attribution appears where the content is read, to members only: at the foot of the rules chapter and in the campaign's Content packs settings — never on a public page | member, GM | #659 owner review 2026-09-20 (D64) | — | WIKI-15 + CAMP-15 |
| IS-393 | Full-page stops — not found, a page that crashed, could not start, sign-in failed, a dead invitation, not for you — open with one line in the world's voice, then say plainly what happened, what is kept and the way out; inline field errors stay plain | public, user | #659 owner review 2026-09-20 (D65) | each stop; the plain banner beside it for comparison | SH-7 + PUB-7 + PUB-2 + PUB-3 |
| IS-394 | Instance-wide Discord never posts: Admin checks the bot by reading who it signs in to Discord as and how many servers it is in, and posts to no channel | admin | #659 owner review 2026-09-20 (D67) | signed in, in n servers; the token was refused; not answering | ADMIN-4 |
| IS-395 | A campaign with no channel of its own gets nothing on Discord — there is no instance-wide fallback — and Admin's Campaigns lists it as None | GM, admin | #659 owner review 2026-09-20 (D67) | — | ADMIN-2 + CAMP-12 |
| IS-396 | Uploaded images — maps, portraits, handouts — are not in the scheduled backup today (IS-081, checked: the backup is the database and the audio volume; OPERATIONS.md documents a manual tar of the media volume). The Backup page says so; including the media volume is a proposed server change | admin | #659 owner review 2026-09-20 (IS-081 checked) | not included, said plainly (today); included | ADMIN-7 |
| IS-397 | Proposed: one account owns the server — the first administrator from setup — and cannot be removed as an administrator or deleted while it does; it hands the server on to another administrator deliberately, as a campaign is handed on (offer and accept) | admin | #659 owner review 2026-09-20 (open question, recommended) | the owner's own row; another administrator's view of it; handing the server on | ADMIN-1 + ADMIN-15 + PUB-8 |
| IS-398 | Every price is an instance setting on the hosted service — the slot price per month, the credit price, and the credit cost of each AI feature — set in Admin → Plans & entitlements and read by Plan & billing, never typed twice | admin | #659 owner review 2026-09-21 (D71) | hosted: the prices form, saved, not saved; self-hosted: no section | ADMIN-12 + HOME-7 |
| IS-399 | Two pages that would share a name each carry their kind after it — "Kettlebridge (town)", "Kettlebridge (boat)" — and the bare name becomes a disambiguation page listing them, so a saved link still lands somewhere useful | GM, member | #659 owner review 2026-09-21 (D72) | making the second page (the first is renamed, and says so); the disambiguation page; a link to the bare name | WIKI-7 + WIKI-3 |
| IS-400 | A stat block is a full, system-specific character sheet, opened from the page by "Edit stat block": every field of the standard and extended sheet, for an NPC or a player character | GM, char-owner | #659 owner review 2026-09-21 (D73) | lane 9, research first: per game system; NPC and player character; the standard sheet and the extended one | WIKI-19 |
| IS-401 | Items, weapons, spells and the like are added to a sheet from the loaded content, with their full descriptions and stats, and appear on the page too | GM, char-owner | #659 owner review 2026-09-21 (D73) | lane 9: searching the loaded content from the sheet; an item added; nothing loaded | WIKI-19 |
| IS-402 | Prose such as a backstory lives as a field on the wiki page and is pulled into the sheet on the fly, so it is written once | GM, char-owner | #659 owner review 2026-09-21 (D73) | lane 9 | WIKI-19 |
| IS-403 | Rolling for stats, and the other rolls of character creation, on the sheet itself | GM, char-owner | #659 owner review 2026-09-21 (D73) | lane 9: per game system | WIKI-19 |
| IS-404 | The sheet is a document of its own, at reading width, its pages in the Contents (Statistics; Abilities & inventory; Notes & actions; Spells, for a caster); reached from Open the sheet on the page and from Members & characters | GM, char-owner; member reads | #659 lane 9 (D74), `docs/design/character-sheets-spec.md` §6.1 | desktop; phone one column; loading; would not load | WIKI-19 |
| IS-405 | Every computed value shows its derivation from the definition — AC "10 + Dex 4 + Prof 8 + Item 1 = 23" — computed on the server and in the browser from one definition; source values are the only truth stored | member | #659 lane 9 (D74, D80), `docs/design/character-sheets-spec.md` §4, §5 | on tap on a phone; a status penalty in the sum while a condition lasts | WIKI-19 |
| IS-406 | The sheet saves itself, like Prep: Saving; Saved at; Not saved (your changes are still here, and on this device; Try again); Changed elsewhere with See what changed | GM, char-owner | #659 lane 9 (D74, D40), `docs/design/character-sheets-spec.md` §6.2 | no overwrite: both sets of changes shown before merging | WIKI-19 |
| IS-407 | Visibility per field with the one audience picker: a character sheet is the party's to read unless a field says otherwise; a creature block is GMs only until shown; a field a player keeps for themselves and the GM wears the GM colour; the GM can lock a field (Level & XP) so its player reads and cannot change it | GM, char-owner | #659 lane 9 (D77), `docs/design/character-sheets-spec.md` §4.4, §6.2 | locked by the GM; the five audiences | WIKI-19 |
| IS-408 | Who edits: a character's own player edits their sheet (source values, entries, resources); the GM edits any sheet or block; other members read what the party sees, with no Edit and no banner (D295) | GM, char-owner, member | #659 lane 9 (D77), `docs/design/character-sheets-spec.md` §4.4 | fields are inputs where the reader may edit and text where they may not | WIKI-19 |
| IS-409 | Add to the sheet: search the loaded content by name and kind, the entry's card beside the results (numbers, traits, source and licence), quantity and where, then Add | GM, char-owner | #659 lane 9 (D79), `docs/design/character-sheets-spec.md` §6.2 | nothing loaded; nothing found; a kind the sheet does not take | WIKI-19 |
| IS-410 | An entry row keeps its provenance — pack, entry, kind — with the pack's numbers beside the sheet's own quantity, where it is (held, worn, stowed, invested), prepared or expended, and notes; each row opens the pack entry | member | #659 lane 9 (D79), `docs/design/character-sheets-spec.md` §4.2 | a weapon becomes a strike with the sheet's arithmetic; bulk and wealth totals | WIKI-19 |
| IS-411 | A row whose pack is disabled or removed under a notice degrades to its name and last numbers, marked "no longer in the loaded content", and the sheet says why; nothing on a sheet depends on a pack staying loaded | member | #659 lane 9 (D79), `docs/design/character-sheets-spec.md` §4.2 | removed under a rightsholder notice; turned off by the admin | WIKI-19 |
| IS-412 | Spells by rank: slots are resources ("2 of 3 slots left", expended, Cast), cantrips, focus points with Refocus; the page appears only for a caster and resets on a daily rest | GM, char-owner | #659 lane 9 (D76), `docs/design/character-sheets-spec.md` §5 | prepared and spontaneous casters; no spells | WIKI-19 |
| IS-413 | Conditions are entries with modifiers: Frightened 1 lowers every check by a status penalty and every derivation shows it while it lasts; Off-guard lowers AC; add a condition from the game's list or by name, and remove it, with its duration | GM, char-owner | #659 lane 9 (D80), `docs/design/character-sheets-spec.md` §5 | a stacking rule per bonus type (the highest of a type applies) | WIKI-19 |
| IS-414 | Resources change hot, with no version snapshot: HP with −5, −1, +1, +5 and Full HP, temporary HP, hero points, dying and wounded tracks, from the sheet or from a card at the table; a player changes their own from their phone and the GM sees it at once | GM, char-owner | #659 lane 9 (D84), `docs/design/character-sheets-spec.md` §4.1, §6.5 | at the table on a phone; the GM's card and the player's sheet agree | WIKI-19 + TABLE-1 |
| IS-415 | Prose from the page (Appearance, Backstory) is shown on the sheet with Edit on the page; it is written once and never copied into the sheet | member | #659 lane 9 (D81), `docs/design/character-sheets-spec.md` §5 richtext | a page whose sections are still empty | WIKI-19 + WIKI-7 |
| IS-416 | Start a character: the system's own steps in its order (Pathfinder 2e: Concept, Ancestry, Background, Class, Attributes, Skills, Equipment, Details; 5e: Class, Origin, Ability scores, Alignment, Details), from Members & characters or an empty sheet; finishing makes the page with its prose sections named and empty | GM, player | #659 lane 9 (D78), `docs/design/character-sheets-spec.md` §6.3 | a step that cannot continue until a choice is placed; Back at every step | WIKI-19 + CAMP-8 |
| IS-417 | Generators per field, each drawn: a standard array to assign; point buy with a budget and the cost table; boosts by source with the cap; 4d6 drop the lowest with the dice shown and the dropped die struck through; a fixed value; re-rolling only where the method allows | GM, player | #659 lane 9 (D78), `docs/design/character-sheets-spec.md` §5 generators | the dice are kept with the sheet | WIKI-19 |
| IS-418 | Hit points at a new level, the first step of Level up: roll the class die or take the fixed value, per the system; every roll is kept with the sheet | GM, char-owner | #659 lane 9 (D78), `docs/design/character-sheets-spec.md` §5 generators; built in lane 11 PR 16 | a system with no roll (Pathfinder 2e) | WIKI-19 |
| IS-419 | The creature block on the page in the system's canonical order (Monster Core: name and level, traits, Perception, languages, skills, attributes, items, defensive abilities, AC and saves, HP, speed, strikes, spells, offensive abilities), a projection computed from the stored values; a legend marks GM-only and what the party may see | GM; member sees what was shown | #659 lane 9 (D75), `docs/design/character-sheets-spec.md` §4, §6.4 | the projection the page, the search index and the bot read | WIKI-19 + WIKI-3 |
| IS-420 | Show the table…: reveal a block by field (names only or attack and damage; GM notes never) to the players' table view and to Discord where a target can work | GM | #659 lane 9 (D77, D36), `docs/design/character-sheets-spec.md` §6.4 | no Discord channel: no Discord target | WIKI-19 + WIKI-3 + TABLE-1 |
| IS-421 | Project a character to a block: one way, a copy in the creature definition's order, for a former player character or a statted ally | GM | #659 lane 9 (D75), `docs/design/character-sheets-spec.md` §4.3 | the copy does not follow the sheet | WIKI-19 |
| IS-422 | The block is the card's face at the table: Find's preview and a shelf card show it with HP, conditions, Spotlight, Show the table and Add to the shelf; the player side of the card carries what Show the table ticked and nothing else; no roll buttons, since rolling during play is Foundry's (D85) | GM, player | #659 lane 9 (D84, D85), `docs/design/character-sheets-spec.md` §6.5 | GM side; player side | WIKI-19 + TABLE-1 |
| IS-423 | Saved against an older definition: "Update to version 2", with What changes; migrations are offered and never forced; definitions are deprecated, never deleted, so an old sheet always reads | GM, char-owner | #659 lane 9 (D83), `docs/design/character-sheets-spec.md` §4.5 | a migration that cannot map a field asks · deferred to phase 2 (D200) | WIKI-19 |
| IS-424 | Stats for another system than the campaign's: Convert them into the campaign's system as a draft to check (the summariser, with a confidence per field, landing in Suggested wiki updates), or keep them as they are, read-only | GM | #659 lane 9 (D5 amended), `docs/design/character-sheets-spec.md` §6.6 | no definition for the campaign's system: the generic sheet · deferred to phase 2 (D200) | WIKI-19 |
| IS-425 | The generic sheet for a system with no definition loaded: rows for attributes, resources, tracks, saves and skills as tags, inventory, formulas kept as text; no computed fields; promoted through the pack's map when a pack for the system is loaded | GM, char-owner | #659 lane 9 (D76), `docs/design/character-sheets-spec.md` §5 generic | Add a row | WIKI-19 |
| IS-426 | A page kind with no sheet (a place, a thing, a group) says so and offers none; a reader who may not edit reads what the party sees | member | #659 lane 9 (D77), `docs/design/character-sheets-spec.md` §6.6 | the numbers a place has are facts in the margin (WIKI-3) | WIKI-19 |
| IS-427 | Import from Foundry: the actor through the pack's map, a report of what was read and what was not mapped and why, and an update rather than a duplicate when the actor was imported before | GM, char-owner | #659 lane 9 (D82; today `IS-062`), `docs/design/character-sheets-spec.md` §5 imports | a feat not in the loaded content kept by name; private notes kept on the page · deferred to phase 2 (D200) | WIKI-19 |
| IS-428 | Export: Quest Board JSON with provenance; a Foundry actor through the pack's map; Print the sheet | GM, char-owner | #659 lane 9 (D82), `docs/design/character-sheets-spec.md` §5 exports | a generic sheet exports JSON only · split: Quest Board JSON and Print stay; the Foundry-actor half deferred to phase 2 (D200) | WIKI-19 |
| IS-429 | Import from Pathbuilder 2e: paste the export; an importer only — the sheet is Quest Board's afterwards | GM, char-owner | #659 lane 9 (D82, phase 2), `docs/design/character-sheets-spec.md` §7 | feats, lores and equipment become entries where the loaded content has them · deferred to phase 2 (D200) | WIKI-19 |
| IS-430 | Content packs lists a pack's sheet definitions with their versions, which sheets are still on an old version, and its fixture results; the upload report shows the validator's result before anything is activated — an error stops the definition and the content can still go in | admin | #659 lane 9 (D76, D83), `docs/design/character-sheets-spec.md` §4.6 | first-party; community; a definition with warnings | WIKI-19 + ADMIN-11 |
| IS-431 | The definition is data, one JSON file per definition and no code: fields with types, tables, entry schemas, modifiers, generators, views (sheet and block), imports, migrations, reminders, fixtures; validated on upload (every path and ref resolves, no cycles, no dice in computed fields) | admin, pack author | #659 lane 9 (D76), `docs/design/character-sheets-spec.md` §5 | first-party Pathfinder 2e and 5e; the generic definition | WIKI-19 |
| IS-432 | Instant NPC: Save as a page, with a block — a drafted block for the campaign's system from the summariser, landing as a draft to check | GM | #659 lane 9 (D75), `docs/design/character-sheets-spec.md` §6.7 | no definition for the system: a page without a block | WIKI-19 + PREP-2 |
| IS-433 | A rules result: Add to a sheet ▾ lists the characters and blocks the reader may edit and adds the entry with provenance | GM, char-owner | #659 lane 9 (D79), `docs/design/character-sheets-spec.md` §6.7 | a reader with nothing to edit: no menu | WIKI-19 + WIKI-15 |
| IS-434 | Reminders: the printed rules a sheet shows once, from the definition, never per character (the proficiency table, the action icons, hero points) | member | #659 lane 9 (D76), `docs/design/character-sheets-spec.md` §5 reminders | at the foot of the sheet | WIKI-19 |
| IS-435 | Versions: every save is a version of the sheet and any version can be put back, as a page's can; resource changes are not versions | GM, char-owner | #659 lane 9 (D74, D69), `docs/design/character-sheets-spec.md` §4.1 | an import as a version | WIKI-19 |
| IS-436 | A group or party sheet (a Blades crew, a Fate ship, a Cypher band) as a third definition kind | GM | #659 lane 9, `docs/design/character-sheets-spec.md` §7 phase 3 | deferred: the vocabulary allows it; nothing drawn | WIKI-19 |
| IS-437 | Level up on the sheet: when XP reaches the threshold, or the GM says so in a milestone campaign, the header offers Level up and the sheet walks the definition's levels table for the new level in order — hit points, the class's own features, feats and choices from the loaded content, skill increases, boosts — then shows What changes (every value before and after, with why) before Reach level n; a version is kept first so it can be put back | GM, char-owner | #659 owner review 2026-09-21 (D78 amended), `docs/design/character-sheets-spec.md` §5.5; built in lane 11 PR 16 | waiting in the header; a step with nothing to choose; an option outside the rank rules, disabled; only feats that can be taken now are listed (D291): none for another class or ancestry, above the level, with a prerequisite unmet or already on the sheet; a skill at its rank cap is disabled with why; Back at every step; 5e's improvement or feat | WIKI-19 |
| IS-438 | The server's own line about itself, on the front door: one sentence its administrator writes, read after the server's name and who runs it - "Amberwake is run by Dana, for a few groups of friends". Separate from the privacy policy's own words (IS-387), and shown to anyone signed out | admin | #728 lane 2 build: the drawing's front door carries the clause and nothing stored it, so every server would have shown Amberwake's | written; not written, and the sentence simply ends after who runs it | ADMIN-15 + PUB-11 |
| IS-439 | "Add a card" opens a small menu: "Find something…" opens Find, and a hit is filed into the current scene when added; "Write a note" takes a title and text and creates a note card, written on the shelf itself, filed into the current scene when opened from "Add a card to it" | GM | #731 lane 5 scoping (D119); the drawing puts [+ Add a card] in the shelf head, the empty shelf and an empty scene, and a note card that reads text, but no row described the action and the server had nowhere to store a note's title or text | opened from the shelf head; opened from an empty scene ("Add a card to it"); the note card's text shown on the board and, once revealed, at the table | TABLE-1 |
| IS-440 | How early recording may start: a minutes-before-confirmed-start field in Recording, retention & AI, default 30, ranging 0–1440; an in-progress session is never blocked, whichever door the start comes through (the web panel, Table mode, or Discord's `/record start`) | GM | #731 lane 5 scoping (D123, amending D116); before lane 5 nothing checked this at all, so a "test" start days early attached audio, a transcript and a draft summary to a game not yet played | at the default; a campaign that opens the window wider or to zero; the refusal, naming when it opens | CAMP-13 |
| IS-441 | A session note's menu gains "Make this a wiki page": opens a new page carrying the note's text and the session it was written for; a "Just me and the GM" note becomes a block for the writer, a GMs-only note becomes a GM block, and a table note is plain text; the note itself stays | player, GM | #733 lane 8 scoping (D97, D199); promised with the notes decision but never drawn | opened from a private note; opened from a GMs-only note; opened from a table note | SESS-7 + WIKI-7 |
| IS-442 | "Suggest the next beat": an AI tool that reads what you want, the beats so far, the last recap and the open arcs and quests, and proposes one beat under Beats, with Add and Another; nothing goes in without Add | GM | #732 lane 6 scoping (D184); the button was drawn in Beats and in the Story arcs drawer with no tool behind it | busy; a proposed beat; nothing to suggest from yet | PREP-1 + PREP-2 |
| IS-443 | "Test the bot" in campaign Settings → Recording, retention & AI, under the start window in "Starting a recording": one line of what it does, a fixed 30-second sample in the campaign's voice channel, "Afterwards: Delete the results when I close them" (the default) or "Keep them as a test run", and Test the bot; the audio is always deleted once transcribed; not in Table mode, not in Admin | GM | #824, #736 lane 10 PR 0 (D124, D146, D149, D150); drawn in `lane8.html?only=testbot` | ready; keeping the results; asking the bot; the section in its page; on a phone | CAMP-13 |
| IS-444 | Test the bot's refusals, said in words: no Discord server for the campaign, the bot not set up on this server, or too old to run a test (the button off, naming who runs the server, D146); nobody in the voice channel; the bot already recording a session or a test in this Discord server; the bot didn't answer | GM | #824 lane 10 PR 0 (D124, D146) | each drawn as the foot of the box | CAMP-13 |
| IS-445 | A test running, as four stages that fill in: Recording "0:18 of 0:30" with who is heard, who is in the channel and silent, and anyone not linked to Quest Board, with Stop early; Handing over; Transcribing, "2 of 3 voices"; Summarising; the GM can leave the page and it carries on; D171's warning when the announcement couldn't be posted | GM | #824 lane 10 PR 0 (D124, D150, D171) | recording; transcribing; summarising; the announcement not posted | CAMP-13 |
| IS-446 | A test's result: each stage ticked, or marked where it stopped, with its time; what it heard, voice by voice; the summary; a failure in plain words naming who can fix it — the GM for the campaign's own models, the server's administrators for the server's (D146), and "you run this server" with a way into Admin when the reader is one of them (D223); a test the bot died during is marked stopped, with nothing posted in Discord (D229); "Deleted when you close this" or "Kept in Test runs below"; Stop early still transcribes and summarises what was heard | GM | #824 lane 10 PR 0 (D124, D146, D150, D221, D223, D229) | worked; worked and kept; stopped at transcription; stopped at the summary; nothing heard; stopped early; read by an administrator; the bot died | CAMP-13 |
| IS-447 | Test runs: the tests a GM chose to keep, each with when, who ran it, how many voices or where it stopped, Worked or Stopped, Open (the result again) and Delete; Delete confirms that the transcript and summary go for good (D12); a run belongs to no session: no number, not in analytics or exports | GM | #824 lane 10 PR 0 (D150) | three kept; none kept; deleting one | CAMP-13 |
| IS-448 | A test in Discord: "● Recording a test · The Amberwake Accord — Dana is testing the bot in 🔊 The Accord (voice) for 30 seconds. Nothing from a test reaches the table.", posted wherever a recording's announcement would be (D171), and afterwards "Test finished · The results are with Dana in Quest Board." | GM; members in the channel | #824 lane 10 PR 0 (D124, D171) | announced; finished | EXT-2 |
| IS-449 | The session page's recording panel offers Test the bot, opening the section in Settings, only while Start is refused because the start window hasn't opened ("Recording opens at 7:30 PM."); once it opens the offer goes; while a test holds the bot, Start is off and says who started it and how long it has left | GM | #824 lane 10 PR 0 (D149, D123) | before the window opens, in its page and alone; once it has opened; a test running | SESS-2 + TABLE-4 |
| IS-450 | A recording announcement nobody could post (D171): the bot tries the campaign's channel, then the voice channel's own chat; if neither takes it, it records anyway and warns the GM — "Recording — but I couldn't post the announcement. Tell the table it's being recorded." — on the recording panel while it records, and privately in Discord after `/record start`, whose private reply also says when the voice chat was used instead | GM | #853, #842 (D171; built before it was drawn) | on the session page; the panel; posted in the voice channel's chat; the two private replies | TABLE-4 + EXT-1 + EXT-2 |
| IS-451 | "Stop these emails" (`/email/stop`), a page outside sign-in opened from an email's footer: it names the one kind the email was — sessions, recaps or calendar invites — and the address, with one Stop button (opening it never acts, because mail scanners open links), then Undo; it never touches Discord or the bell; a run-out or made-up link says so plainly; the mail app's own one-click Unsubscribe (the List-Unsubscribe header) stops the kind with no page | recipient, signed out | lane 10 PR 0 (D154) | stop; stopping; stopped, with Undo; undone; from a recap; run out; on a phone | EXT-5 |
| IS-452 | "Are you in?" (`/email/answer`), a page outside sign-in opened from a session email's I'm in / Maybe / I can't: the session, its time in the reader's zone and Where, the answer chosen from the button, and Confirm, which records it the way the session page does; it works until the session starts; a time vote's email opens the session instead, since a vote is several answers | recipient, signed out | lane 10 PR 0 (D155) | from I'm in; confirmed; already answered; didn't go through; the session has started; cancelled; run out; on a phone | EXT-5 |
| IS-453 | The notification grid's Discord DM column, shown once the bot can send direct messages and the account is linked; GM tasks × Discord DM starts on for a GM who links Discord (D151); "One star, one wish" as the player's own sub-row under Sessions, by email or DM, its In Quest Board cell reading "On Home" because Home asks in the bell's place (D161, D225, D232) | user | lane 10 PR 0 (D36, D48, D151, D161, D225, D232) | — | HOME-6 + EXT-4 |
| IS-454 | "Discord can't reach you" on the notification grid: the last direct message was refused because DMs are closed to the server's members, or because the person no longer shares a server with the bot; the switches stay as they were, and the next message that gets through clears it | user | lane 10 PR 0 (`lane10-survey` §3.2) | DMs closed; no shared server; on a phone | HOME-6 |
| IS-455 | "Voice channel" in Settings → Discord, beside the server and the channel: chosen from a picker (D226, IS-457), or typed as a channel ID for a GM who hasn't linked Discord, which the bot confirms by name; it gives posts, DMs and calendar events their Where and is the channel a recording started from Quest Board joins; blank leaves Where out and the bot joins the busiest channel, as today | GM | lane 10 PR 0 (D159, D226) | chosen; None; typed, and seen by the bot; typed blank; typed, not a voice channel the bot can see | CAMP-12 |
| IS-456 | "Where" on the confirmation and reminder posts, a DM and a calendar event: the campaign's voice channel, as a Discord channel mention in Discord and as the event's location in a calendar; left out rather than guessed when no voice channel is set | member | lane 10 PR 0 (D159) | a post; a DM; a calendar event; no voice channel set | EXT-2 + EXT-4 + EXT-6 |
| IS-457 | Choosing the campaign's Discord server, text channel and voice channel from pickers in Settings → Discord, replacing typed IDs for a GM whose Discord is linked: the server picker lists only the Discord servers that GM belongs to, through their linked account, where the bot is present — never another group's — and each channel picker only the channels the bot can see in that server, the voice channel's with None; the lists come from the bot, since the backend never calls Discord; "Type IDs instead" stays | GM | lane 10 PR 0 (D226) | set; each picker open | CAMP-12 |
| IS-458 | The pickers' states: loading ("Asking the bot…"); Discord not linked, which says to run /link and keeps the typed IDs; the bot in none of the GM's servers, with nothing to choose and typing still possible; a saved channel the bot can no longer see, marked on the picker with what to do | GM | lane 10 PR 0 (D226) | loading; not linked; the bot in none of your servers; the saved channel gone | CAMP-12 |
| IS-459 | Actions on the sheet's Notes & actions page: the character's actions and activities, from feats, class features and the rules' basic actions, each with its action cost (one, two, three, reaction, free) and its full text; a basic-actions fold; no roll buttons (D85) and no explanatory lines (D208) | GM, char-owner | lane 11 PR 0 (D209, D85, D208) | Ossian's, PF2e; the basic actions fold closed and open; on a phone | WIKI-19 |
| IS-460 | "Rest…" on the sheet header's bar (Open the page, Versions, Export and Make a block… sit under More): 5e's short rest and long rest, PF2e's daily preparations and Refocus; a small dialog says what the rest restores (hit dice, spell slots, focus, and what else the game's rules name) before Rest is pressed; it is a quick change with no version; hero points refill when a session starts, not by a rest | GM, char-owner | lane 11 PR 0 (D209) | PF2e: daily preparations; Refocus; 5e: short rest; long rest | WIKI-19 |
| IS-461 | "Levels by XP" or "by milestone" in Settings → General: an XP campaign takes each character's XP from the campaign's XP ledger and offers Level up when it reaches the threshold; a milestone campaign has no XP and the GM says when (D204) | GM | lane 11 PR 0 (D204); built in lane 11 PR 16 | by XP; by milestone; changed after characters have XP | CAMP-9 + WIKI-19 |
| IS-462 | Reaching a level adds a milestone ("Ossian Vale reached level 7") tied to the campaign's last played session and shown on the campaign's history as milestones are today; the recap is not promised to say it (D210) | member | lane 11 PR 0 (D210); built in lane 11 PR 16 | a level reached; no session played yet | WIKI-19 |
| IS-463 | "Make a sheet" on a person's or a creature's page that has none, from the page and from its sheet address: the GM on any of them, a character's own player on theirs; it opens the sheet it makes (IS-426 says what a page with no sheet says) | GM, char-owner | lane 11 PR 10 (D202, IS-426); built in lane 11 PR 10 | the button; making; refused by the server, with Try again | WIKI-19, WIKI-3 |
| IS-464 | "Carry on with …" on Members & characters: a character begun and left, kept for 30 days and offered under the person it is for, the GM seeing every one; the same on the page a sheet is being started for, where the sheet is not shown until it is finished (Q7) | GM, player | lane 11 PR 15 (Q7, D202); built in lane 11 PR 15 | a character with a name; one with none yet; cleared after 30 days | WIKI-19, CAMP-8 |
| IS-465 | A transcript in the bin: on the Review tab, where the transcript and its speakers would be, a line saying it is in the bin, the day it is deleted for good and that nobody can read or search it until then, with **Restore**; after a restore, that it is restored, and whether the campaign's window will bin it again (#680) | GM | #680; built without a drawing, in the words of SE-057's state line. A GM restores it, where trashed audio needs an admin: the window is the campaign's own setting | in the bin, with its date; restoring; restored; restored and going back unless transcripts are kept for longer; a restore that failed | SESS-4 |
| IS-467 | A milestone campaign's GM hands the next level to the player: beside Level up in the sheet's header, a second, quieter choice, "Let Priya level up", marks the character's next level as waiting; once said, the header reads "Level 4 is waiting for Priya" with **Take it back**. The GM can still level the character, and reaching the level either way clears the mark. One level at a time, no version of the sheet, nothing to Discord (D255) | GM | #1007 (D255), on IS-437; built without a drawing, from the header's own pieces (the "Level n is waiting" chip and its ghost buttons) | not said: Level up and "Let Priya level up"; saying it; said: "Level 4 is waiting for Priya", Level up and Take it back; a character nobody plays, the last level, or an XP campaign: Level up alone; refused, in the server's words, with Dismiss | WIKI-19 |
| IS-468 | A milestone campaign's player, once the GM has said so: the same "Level 4 is waiting", Level up and Not yet that an XP campaign's player sees at the threshold, and a row in the bell, "Level 4 is waiting for Tam Ridley", that opens the sheet (the bell's only: never an email or a Discord message). Until the GM says so, and after it is taken back, Level up says "In this campaign the GM says when a character reaches a level."; a lock on Level stops the player all the same (D255, D256) | char-owner | #1007 (D255, D256), on IS-437; built without a drawing: the player's state is IS-437's own | waiting; Not yet; not said, or taken back: no cue, and the sentence on Level up; Level locked by the GM; the bell's row while it waits; the bell's row once the level is reached or taken back ("A level was waiting for Tam Ridley", read) | WIKI-19 + SH-5 |
| IS-469 | After an import, under "Imported …": the sheets that did not come over, when there are any. A plain sentence (their pages came, each with the stat block it printed; the sheets need rules this server does not have; once an administrator has loaded them as a content pack, importing the file again brings them) and a short list, each page with the rules it needs. Nothing is shown when every sheet came (#991) | user, admin | #991; built without a drawing, in the import form's own banner and the shared list. The import puts a sheet only under the definition it was made under and installs none (owner answer L9), so this is the one place the importer learns a sheet stayed behind | none left out (nothing shown); one sheet; several | HOME-2, ADMIN-9 |
| IS-470 | When a recording goes, on the on-disk table's row: "Kept 90 days, as the campaign asks: until 23 November", and the same sentence for the instance's setting and for a campaign narrowed to the instance cap; "Kept for good" where nothing removes it; "Waiting to be approved." and, once approved, that it goes at the next clean-up, under bin-once-approved. The date is the one the nightly sweep acts on (#872) | admin | #872; the first sentence is drawn on ADMIN-6; the other wordings are built without a drawing, in its shape | campaign's own days; the instance's; capped; kept for good; waiting for approval; approved; none for a recording in the bin, in flight or with no audio | ADMIN-6 |
| IS-471 | Admin → Campaigns on a server with no campaigns says so ("No campaigns on this server yet.") where the table would be, rather than drawing a table with only its header (#872) | admin | #872; built without a drawing | no campaigns | ADMIN-2 |
| IS-472 | A result in the Rules & bestiary drawer or the Wiki drawer can be read before it is inserted: its title opens Find's own preview (IS-380) in the drawer, in the results' place — the page as the GM reads it, a creature as its block, a rule as its text — with Insert (Keep, on Planning) still there and "Back to results"; Escape goes back too, and focus returns to the result it was opened from; typing in the search box is another way back (#1020) | GM | #1020, the owner's review ("no way to preview rules or items"); built without a drawing, as Table mode's preview panel (IS-380) at the drawer's width | results; a preview open, loading; a preview open; a preview that would not load, with Try again; inserted from the preview; in the phone's Tools sheet | PREP-2 |
| IS-475 | "Delete" beside "Rename" on each scene in the prep sheet's Shelf section: the delete Table mode's Scenes panel has (IS-318), at once and with an Undo (D12). The scene's cards stay on the shelf, under "No scene yet", and the undo files them back. And a card's "File it in" menu there offers every scene, the one it is in marked, then "No scene" (#1020) | GM | #1020; built without a drawing. The sheet could make and rename a scene but not delete one, and a card's menu left out the scene it was in | deleted, with Undo and how many cards went to "No scene yet"; an empty scene deleted; not deleted, with Try again; an undo refused because the name was taken since | PREP-1 |
| IS-476 | A played session's way back to its table, for the GM, on Read and on Review alike: "Sweep the shelf" while any card from the session is still on its shelf, with how many, and "Open the table" always — Table mode does not close when a session ends, and the evening's board, scenes and what was shown are there as they were left. In Table mode the sweep is reached by the same name, "Sweep the shelf…", in the bar and at the foot of the phone face. The sweep itself is as drawn: each row settles on its own, and "Done" closes it (#1020) | GM | #1020; "Sweep the shelf" was at the foot of Review's checklist only (lane 3's drawing, D28), and nothing on a played session's page led to its table. A player has neither: what the table was shown is Read's "Shown at the table" | cards left on the shelf (both links, with the count); nothing left (Open the table alone); a player (neither) | SESS-3 + SESS-4 + TABLE-5 |
| IS-480 | The party page's XP and gold show their figures and a small "History" beside each, which opens the full entries (newest first, with the same Remove and its Undo) in a dialog titled "XP history" / "Gold history"; no History when there is none; Award XP and Add gold stay on the page (#1020: "only the current numbers shown and maybe a small history link") | member, GM | #1020; lane 8 P5 (D6) | the figure with History; the history dialog; none yet, no control | WIKI-12 |
| IS-481 | A thread marks the posts that were unread when the reader opened it: a dot and the word "New" beside the name (colour is not the whole of it), and a "New since you were last here" line above the first, for someone who has opened it before. They stay marked for that visit (a refresh on focus does not clear them, and adds what arrived since) and are read on the next; the reader's own posts and, for a player, hidden ones never count; nothing scrolls to them (D237). The server says which: `is_new` on each post and `read_through` on the thread (#1020: "I didn't see any indicator of which posts were unread") | member | #1020; lane 7 (the board's unread count, IS-295's pattern) | opened with some unread; none unread; never opened before (marks, no line) | CAMP-20 + WIKI-4 + SESS-6 |
| IS-482 | The page behind the search panel's "All 14 in Wiki" and "See all 23 results" (the drawing's "Three per kind, then a way into the rest"), at `/campaigns/:id/search?q=…`: every match of the query, grouped by kind in the panel's order, each group headed with its name and how many there are, each row as the panel draws it (the query marked, "GM only" and "Spoken" said by a chip). A row of links narrows it to one kind — "All", then each kind that has matches with its count, the current one marked — and the kind is in the address (`kind=wiki`; several with commas, which is what the wiki's own box means by "See all"). The page has no search box: the app bar's is the only one (#593), and Enter in it comes here. A GM gets the panel's "Look inside transcripts" switch, kept in the address; a player never does, and is sent nothing a player may not see. A kind with more than 200 matches lists the first 200 and says "The first 200 of 340, best matches first." The panel's counts are the true ones (it said "Rules · 10" over more) (#1033) | member, GM | #1033; #667 left the panel's two links unbuilt (`shell/AppFrame.jsx`: "No results page yet"), so a kind stopped at ten with no way to the rest; `webapp/frontend/src/pages/SearchResults.jsx` | fewer than two letters ("One more letter…"); no query; loading; nothing found, naming the campaign; a named kind with nothing; error with retry; many results; more than the page lists; one kind; several kinds; transcripts on (GM); player vs GM; phone (one column) | SH-9 |
| IS-483 | Choosing a rules hit opens the rule where you are — a dialog named for the rule, with its text or, for a creature, its block (Find's own preview, IS-380, as the prep drawers use it, IS-472), "GM only" when it is, and Close; Escape closes it too, and focus goes back to the row it was opened from. From the app bar's panel, from the wiki's own box, and from the page of results, where a rule's row is a button and every other row a link. Before this a rules hit had nowhere to go (`href: null`) and choosing one did nothing (#1033) | member, GM | #1033; #667 (the server sends a rule no address: the app has no page for a rules entry); `webapp/frontend/src/components/rulePeek/` | loading; open; a rule that would not load, with Try again; GM-only rule (GM) | SH-9 + WIKI-1 |
| IS-486 | The largest file an import takes, as a setting on Admin → Import a campaign, under the import itself: a section "How large a file" with one number field, "Largest import", in megabytes, and Save. Its hint says the range (100 to 4,096), that a bigger export file is refused here and on Home's import, and what the limit is now, in megabytes and gigabytes ("Now 1,024 MB (1 GB)"). 1 GB until it is set. A number that is not whole, or is outside the range, leaves Save off and says what would do ("Type a whole number from 100 to 4,096."). Saving says "Saved" and what an import now takes, and the field shows the number the server stored; a failed save says "Not saved" and keeps what was typed. The change is in the audit log (#991 part 2, D273) | admin | #991 part 2; built without a drawing. Before it the limit was 100 MB, fixed in code; `webapp/frontend/src/pages/admin/AdminImport.jsx`, `GET\|PUT /api/admin/settings/import-limit` | loading; loaded; saving; saved; not saved; not a whole number, or outside the range (Save off, with why); the limit would not load, with Try again (the import above still works) | ADMIN-9 |
| IS-487 | An import that the server refuses says why, in the server's own words, under "The file was not imported": a file over the largest import ("This file is larger than the 1,024 MB this server takes in an import. An administrator can raise that in Admin, under Import a campaign."), and a file it would not read (not a zip, password-protected, made by a newer Quest Board, a part that is not what it should be). A file a proxy in front of the server turned away, which comes with no words, says "The file is larger than this server accepts. Nothing was imported." Anything else still says it went wrong on our side. Before this every failure said that, whatever the server had answered (#991 part 2, #1054) | user, admin | #991 part 2; the same banner on Home's import and Admin's (`components/ImportCampaignForm.jsx`, `ImportFailedBanner`). AD-132 draws one refusal, "Not a Quest Board export"; these are the rest | over the limit (the server's sentence); refused as unreadable (the server's sentence); refused with no words (a proxy); our fault | HOME-2, ADMIN-9 |
| IS-484 | On the GM's phone, "Take it back" sits on the stage beside "Show the table" while the card on stage is up on the table, and is not there otherwise; one button, the call and the words of the desktop's "Shown to the table" list. Busy while it works; if it fails, the card's name and "is still up on the table" with Try again, beside the stage. When it is done the button goes and "Show the table" is offered again. A card shown by its stat block from the page has every showing of it taken down, as each row of that list would be (D271, #1020: "is there a way to take it back from the phone?") | GM | #1020, Q143; D34 and D122 kept the phone face to four acts, and the desktop's list of what is shown (TB-053 to TB-056) has no room on it | not shown (no button); shown; taking it back; it did not work, with Try again; shown by field | TABLE-1 |
| IS-485 | A phone held sideways gets the phone face, not the desktop board squeezed into its height: the phone face applies when the window is narrow (640px), or short (500px) on a touch screen. A desktop window that is merely short keeps the board, and so does a tablet on its side. Turning the phone swaps the face and nothing else: the card on stage stays on stage, and an open Show the table or sweep stays open; a dialog or panel only the board has (Find, a note, Copy from, Scenes, the keys) is closed (D272, #1020) | GM, member | #1020, Q144; D34 chose the phone face by width alone, so 844 x 390 got the board in 390px of height | the phone face on a phone upright; the same on its side; the board on a short desktop window; the board on a tablet on its side | TABLE-1 |
| IS-488 | After an import, under "Imported …": the files that did not come over, when there are any. A plain sentence (everything else came over: each page or map below is here, without the file; and, when a limit was the reason, that an administrator can raise a server's import limit in Admin, under Import a campaign) and a short list, each page or map by name with what the file was (the page's picture, a file on the page, the map's picture), its size where known, and why: the export left it out to stay within the import limit of the server that made it; with it this import would have gone over this server's limit; it has more pixels than this server checks; it is larger than a server takes for one file of its kind; or the export file holds more of these than one import brings. Beside the sheets' list (IS-469) when both have something to say. Nothing is shown when every file came (#991 part 2, D273) | user, admin | #991 part 2 (D273: a file over the limit is left out and listed, with its page); built without a drawing, in the import form's own banner and the shared list (`components/ImportCampaignForm.jsx`, `ImportedBanner`). The export says the same in its `README.md`; this is where the importer learns of it | none left out (nothing shown); one file; several; left out by the export; left out by this import; a picture with too many pixels, a file over a server's cap for one file, a map or attachment past the count (none of them with a word about the limit); with sheets left out as well (two lists) | HOME-2, ADMIN-9 |
| IS-489 | A map that came in an import, on its page, for the GM. Until the server has checked the map's picture the map has none and the page says its tiles are being cut, as after an upload, and shows the picture as soon as it has passed, without waiting for the tiles. If the picture does not pass, the banner is headed "The map's picture couldn't be used" and says why in the server's words (it came in an import and couldn't be read as an image, or the server couldn't finish checking it, so the map has no picture; add its picture again), and does not say "It still shows, just more slowly", which is only true of a map whose tiles failed (#991 part 2) | GM | #991 part 2; built without a drawing, on IS-080's banner. A map's picture is checked after the import, in the worker, because decoding it does not fit in the backend | waiting for the check (no picture, "Cutting … into tiles"); passed, tiles still being cut (the picture shows); the picture could not be used (the banner, no picture); tiles failed on a map with a picture (the old banner, unchanged) | WIKI-11 |
| IS-490 | A map's picture that a GM uploads, on "Add a map" and on the map's page. The form refuses at once, under "The map didn't upload.", what the server can tell without opening the picture, in the server's own sentence: over the size cap, not a picture a map takes, more than one frame, or more pixels than the server checks (the sentence says the picture's size in pixels and the largest taken: 8192 × 6144, about 50 million). Otherwise the map is added and waits as an imported one does (IS-489): no picture and "Cutting … into tiles" until the server has checked it, then the picture, then its tiles. If the picture does not pass the check, IS-489's banner says why in the server's words, ending "The map has no picture. Add its picture again." (#1074) | GM | #1074; built without a drawing, on IS-080's banner and IS-489's states. A map's picture is checked in the worker, not while the upload waits, because decoding a large map does not fit in the backend | refused by the form (the sentence under "The map didn't upload."); waiting for the check; passed, tiles still being cut; the picture could not be used (the banner, no picture) | WIKI-11 |
| IS-491 | After an import, under "Imported …": what became of the campaign's rules, when it had any. A rule on the shelf, a pinned rule, a rule in a prep sheet, a wiki page made from a rule and (since #1095) a row of a character sheet or stat block that came from a pack each point at an entry of a content pack, and the import finds that entry again on this server by the pack's name and the entry's. When every rule found its entry, one quiet line: "3 rules are linked to their content packs again", each opens its entry in the pack as it did before. When some did not, a warning headed "2 rules are not linked to a content pack": each came over with its own copy of the rule and reads as it did, and cannot open the pack's entry; then why, with a count where the reasons differ: this server does not have the content pack (once an administrator has loaded it, import the file again and the rules are linked), or the content pack here has no entry by that name; then how many other rules were linked. Either way, a sentence when a linked rule found a pack that is not known to be the version the campaign used, so its entry may read differently. A pack an administrator has disabled reads as one this server does not have. A sheet's row that is not linked reads from its own copy on the sheet, marked as removed, as it does when a pack is taken away (IS-411). Nothing is shown when the file had no rules, or was made before export schema 19; a file made before schema 20 counts no sheet rows (#1070, #1095) | user, admin | #1070; built without a drawing, in the import form's own banner (`components/ImportCampaignForm.jsx`, `ImportedBanner`, `ruleLinksNote`). Before it every rule came over standing alone and the import said nothing | no rules (nothing shown); all linked, one and several; one left alone with no such pack; several left alone with no such entry; both reasons and some linked; linked to another version of the pack; with sheets and files left out as well (three banners) | HOME-2, ADMIN-9 |
| IS-492 | An import whose file the server is still reading, on the import form, between the upload and its answer. The server takes the file and answers at once; its worker reads the file in the background (D281), so the form has a state it did not have: the file is in and the import is not over. One plain status line with a spinner in place of the file field and the Import button, and no percentage, because the server does not know one. Two sentences, by where the import has got to: "The file is in, and waiting to be read. You can leave this page: the import carries on." while it waits its turn (the server reads one import at a time, and not while it is checking a map's picture), and "Reading the file. You can leave this page: the import carries on." while it is read. The form asks again every two seconds, not while its tab is hidden, and ends on what it always ended on: the imported banner with what did not come over (SH-060, IS-469, IS-488, IS-491), or "The file was not imported" with the server's sentence (IS-487), which can now also be that the server stopped while reading the file, was busy for too long to read it, or ran out of room. Coming back to the form finds the import again: one still under way shows its status line (and Home's New campaign opens on "Import a file"), and one that ended meanwhile shows its answer once, in that browser, for up to a day. While an import of theirs is under way the person can still choose another way to start a campaign; a second import is refused in the server's words (IS-487: "You already have an import in progress") (#1054) | user, admin | #1054, D281; built without a drawing, in the import form's own components (`components/ImportCampaignForm.jsx`, `ImportUnderWay`; `components/useCampaignImport.js`). Before it the form's button said "Importing…" until the whole import had been read inside the request | sending the file (the button is busy, as before); waiting to be read; being read; done (the imported banner); refused by the worker (the refusal banner, the file field back); the server stopped or was busy (the same banner, its sentence); came back with one under way; came back to one that ended (shown once); the tab hidden (no asking) | HOME-2, ADMIN-9 |

## Surfaces found

Every SKELETON.md surface a row above was placed on:

- **SH:** SH-1 (app bar), SH-3 (Contents: campaign variant), SH-4 (account menu), SH-5 (notifications panel), SH-7 (shared patterns), SH-8 (campaign-wide banners)
- **HOME:** HOME-1 (Needs you), HOME-2 (new campaign), HOME-5 (Profile), HOME-6 (notification settings), HOME-7 (Plan & billing)
- **CAMP:** CAMP-1 (This week), CAMP-6 (Storyline/timeline), CAMP-8 (Members & characters), CAMP-9 (Settings: General), CAMP-11 (Settings: Ownership), CAMP-13 (Settings: Recording, retention & AI), CAMP-14 (Settings: Wiki), CAMP-15 (Settings: Content packs), CAMP-16 (Settings: Foundry), CAMP-17 (Settings: Archive/export/clone/delete), CAMP-18 (Table rules & safety), CAMP-19 (Discussions board), CAMP-20 (Discussion thread)
- **SESS:** SESS-1 (proposed), SESS-2 (confirmed), SESS-3 (after/reading view), SESS-4 (after/GM review), SESS-6 (Talk tab), SESS-7 (session/my/GM notes)
- **TABLE:** TABLE-1 (GM face), TABLE-2 (player face), TABLE-3 (shared screen), TABLE-4 (recording controls/source), TABLE-5 (end-of-session sweep)
- **PREP:** PREP-1 (prep sheet), PREP-2 (prep tools), PREP-3 (generation history)
- **WIKI:** WIKI-1 through WIKI-17, all used (front page/search, browse, article Read/Talk/History/More, editing, new article, draft review, suggested updates, map, party, quest, handouts, rules, wiki health, recent changes)
- **ADMIN:** ADMIN-2 (Campaigns), ADMIN-5 (Recording & retention), ADMIN-7 (Backup), ADMIN-11 (Content packs)
- **PUB:** PUB-3 (Join), PUB-6 (Rules licences), PUB-8 (First-run setup)
- **EXT:** EXT-1 (slash commands), EXT-3 (voting), EXT-4 (DMs), EXT-5 (Email)
- **New surfaces suggested (not in SKELETON.md):** `DEV-1` (component library / style guide docs, developer-facing), `PUB-9` (accessibility statement)

## NO FIT

- **IS-291** — Design-system documentation/style guide page: SKELETON.md's surfaces are all *end-user* app pages; a component-library reference is a developer artifact (likely a docs site, not part of the signed-in app). No PUB/ADMIN/SH surface fits an internal style guide. Suggest `DEV-1`.
- **IS-293** — Accessibility statement page: #367 never names this explicitly, but a stated WCAG 2.2 AA target commonly ships with a public statement page, the way #553 has a licences page (PUB-6). No existing PUB entry covers it. Suggest `PUB-9`.
- **IS-297** — Native voice/video/text chat (#127): the issue is a research/investigation deliverable only (a report with a go/no-go recommendation), not a scoped feature. If a "go" is ever reached, it would need a new live call/room surface with no analogue in SKELETON.md today — closest is TABLE-3 (the shared screen), but that is a display-only surface for an in-person table, not a multi-party remote call.

## Notes for the designer

- #593's 2026-09-15 comment defines **one audience model** (GM + any mix of everyone/a party/chosen players/chosen characters) that has to retroactively cover GM blocks, visibility blocks, map-marker visibility, reveals, handouts, and Discussions/notifications — build the audience picker once, not five times, and make sure every mockup that shows a "who can see this" control uses the same widget.
- #654's rumour-confirmation flow **explicitly replaces** #593's original "players post a rumour for the GM to confirm" (IS-106) — don't draw both; draw the Rumour thread type instead.
- #123 (handouts) is **fully reshaped** by #593: no separate `Handout` table or `revealed_at` column — a handout is a document article revealed through the existing `shelf_reveals` feature, and player-uploaded handouts are now in scope, reversing the original issue's exclusion.
- #12 (notification preference granularity) is folded into #655; #11 (weekly digest) survives only as a **delivery option** inside #655's settings, not its own opt-in column — don't mock up a standalone digest toggle on Profile.
- #656 records the owner's 2026-09-15 decision that **nothing gets built until every surface — old and new — has a mockup, reviewed with the owner.** This catalogue is step one of that gate; the mockup pass is the next issue.
- Design A has **no drawn place yet** for #121 (safety tools) or #124 (downtime) — #656 only *proposes* homes (a "Table rules & safety" Contents entry; a party-page section beside "What we carry"). Treat IS-204/205/206 as proposals awaiting an owner decision, not settled placements.
- The account menu, the bell, sectioned Settings, member-visible "Members & characters", article Read/Talk/History tabs, and the session Talk tab are all **accepted** (2026-09-15, #656) but **not yet drawn anywhere** — they are committed requirements for the next mockup pass, not optional polish.
- #642 (hosted billing) is a design record, not a build; per this sweep's scope only its user-facing surfaces are catalogued (Plan & billing, the lapsed banner, the downgrade dialog) — the entitlement-service/enforcement plumbing behind it has no UI of its own.
- #553's rules lookup already has a **shipped backend** (content packs: import, search, export, the Content Packs screen) through Phase 1. The screens catalogued here under Phase 2/3 (Table mode look-up, a Shelf reference card, the licences page, "ask the rules") are still open work, not yet built.
- #424's GM correct-and-regenerate flow **already shipped** its API and today's event-log UI (PR #602, on main). Only the *Review-screen presentation* in the rebuild (verified events beside the summary) is still open — don't treat the strike/rewrite/regenerate interaction itself as undesigned.
- #422's backend (per-session character override) has existed since #330 with **zero frontend** — this is pure UI work on a capability that already works end-to-end via the API.
- #237 (The Shelf Listens) and #127 (native voice/video/text chat) are both explicitly **deferred/research-only**. #127 in particular has no code path even if greenlit next — its only committed deliverable is a written go/no-go report.
- #17 (Matrix) and #16 (Foundry Phase 4) are marked speculative, but #656 already assigns them surfaces if they're ever built (Matrix mirrors the existing Discord touchpoints with no new web UI; Foundry Phase 4 lands on Table mode's GM bar).
- Pronouns (#653) mostly **already exist in the data model** (`lore_entries.pronouns`, `campaign_characters.pronouns`) — the gap is a new player-level field plus consistent display and consistent prompt-building, not new storage. Don't over-scope this as a bigger feature than it is.
- "Map images must be included in backups" (IS-081) is flagged in #593 as an **open verification item**, not a confirmed yes — worth confirming against the admin Backup surface (ADMIN-7) before a mockup implies it's already covered.

