# Quest Board surface catalogue

Every page and surface anyone can see in Quest Board, and every feature, current and planned,
placed on one of them. It is the checklist for the redesign's mockup round: nothing gets built
until every surface below has been mocked up for the people who use it and reviewed (#535,
#656). Tracked in #657.

**Written:** 2026-09-15, from `main` at the time.

**Structure:** Design A, "Book & Table" (#363), with the six shell decisions accepted on #656:
1. an account menu on the identity disc
2. the notifications bell
3. Settings in sections
4. Members & characters visible to every member
5. Read · Talk · History tabs and a More menu on articles, and a Talk tab on sessions
6. a separate Suggested wiki updates page

This is a list, not a verdict. It does not check that features work, and it implements nothing.

## How it was built

Ten read-only sweeps each listed every thing a person can see or do in their area, and placed
each one on a surface. Each sweep's full list, with the files it read and what it found, is in
[`ledgers/`](ledgers/).

| Sweep | Area | Rows |
|---|---|---:|
| SH | Shell, sign-in, invite, help, public analytics, Home, Profile | 167 |
| CA | Campaign page and its panels, Highlights, Analytics | 243 |
| SE | Session page through its lifecycle, recording panel | 157 |
| TB | Shelf (the GM's live board) and the players' Table view | 112 |
| PR | Prep and all thirteen generation tools | 158 |
| WK | Wiki front page, articles, editor, draft review, suggestions | 199 |
| AD | Admin (every tab) and content packs | 151 |
| EX | Outside the web app: Discord bot, email, calendar, installed app, backend pages | 55 |
| API | Server capabilities that no screen uses | 27 |
| IS | Planned features from open issues and design records | 297 |
| | **Total** | **1,566** |

**Every row sits on exactly one primary surface,** and some also appear on others. The
**Coverage check** at the end is generated from the rows, so a dropped feature would show as a
mismatch.

## How to read a surface

- **The summary** under each heading: who sees it, on which devices, where it is reached from,
  whether Design A draws it, the states a mockup must show, what it opens, and what to watch for.
- **Built today:** what exists in the app now, with the file it lives in.
- **Built on the server, no screen yet:** the backend can already do it, but no page offers it.
- **Planned:** from an open issue.
- **"Also shown or reached here":** features whose main home is elsewhere but which this surface
  must link to or show.
- **Who:**
  - `public`: not signed in
  - `user`: any signed-in user
  - `member`: any campaign member
  - `player`
  - `GM`
  - `owner`: campaign owner (#644)
  - `admin`: instance admin
  - `char-owner`: the player who owns a character
- **Row references** (e.g. `CA-112`) point into the sweep's ledger.

## Decisions

The sweeps found these choices that the mockups could not make on their own. **The owner accepted every proposal on 2026-09-15.** Each affected surface carries its decision in its summary.

| # | Question | Decision | Surfaces |
|---|---|---|---|
| D1 | **The NPC tracker** is live on the server (campaign export; the automatic "X reappeared" milestones) but has no screen, and it duplicates the wiki's People articles. | Fold it into People articles, which already record appearances, and retire the separate tracker. | WIKI-2, WIKI-3, CAMP-6 |
| D2 | **Safety tools (#121)** have no home in Design A. | A "Table rules & safety" Contents entry for the lines and veils registry, plus a flag button in Table mode and on This week. | CAMP-18, TABLE-1, TABLE-2, CAMP-1 |
| D3 | **Downtime (#124)** has no between-sessions area. | A section on the party page beside "What we carry". | WIKI-12 |
| D4 | **An accessibility statement page** is implied by #367's WCAG 2.2 AA target, but no issue names it. | Add it: the target, known gaps, how to report a barrier. | PUB-10 |
| D5 | **Stat conversion** is split across three places today: link a system in the campaign's info, a convert queue panel, and approval in draft review. | Link the system in Settings → General; convert from an article's More menu, or in bulk from a Prep tool; approve in draft review. | CAMP-9, WIKI-6, PREP-2, WIKI-9 |
| D6 | **Loot & XP and the quest log** are full editing panels on today's campaign page; Design A moves them to the party page and quest articles. | Move all of their editing, not just the display, and keep a player's right to add loot where the campaign allows it. | WIKI-12, WIKI-13 |
| D7 | **Native voice, video and text chat (#127)** is research only. | No surface unless the research says go; if it does, it needs its own. | TABLE-3 |
| D8 | **Recording retention is set in two admin tabs** with different settings: a policy on Data retention, and trash days on Recordings. | One "Recording & retention" section. | ADMIN-5, ADMIN-6 |
| D9 | **A cancelled session** still shows loot, notes, recording controls and the calendar link, because almost nothing on the session page checks for "cancelled". | Cancelled shows the title, when it was, why, and "merge notes into another session"; nothing else is actionable. | SESS-5 |
| D10 | **Recording controls** appear in every session state, including completed and cancelled. | Only while confirmed or in progress. | TABLE-4, SESS-2, SESS-3 |
| D11 | **"Reopen for voting"** (deletes every vote) sits beside **"add an option"** (keeps them). | Make reopening the secondary action, with a confirmation that says the votes will be lost. | SESS-1 |
| D12 | **How strongly to confirm** each destructive action has no rule today: typed names, browser `confirm()`, or nothing (removing a shelf card, "Copy from"). | Typed name for irreversible deletes that reach a whole campaign, account or member; a confirmation that states the consequence for other irreversible actions; an undo for reversible ones. Written into #364. | SH-7 |
| D13 | **Install and update prompts** don't exist: the installed app updates itself silently, and install is left to the browser. | Add a quiet "Updated — reload" notice; leave installation to the browser. | EXT-7, PUB-7 |

Seven more were decided while lane 1 and lane 2 were being drawn, and five more while lane 2b was scoped.
All twelve are recorded here with the rest.

| # | Question | Decision | Surfaces |
|---|---|---|---|
| D14 | **Campaign Analytics shows every member's attendance and vote-participation rate, by name and colour-coded, to every member.** Nobody chose that; it is what the page happens to do. Found while drawing lane 1 (#659). | Keep the page for everyone, but a player sees the campaign-wide numbers and **their own row only**. The GM keeps the full table. The session counts and the cadence figure are genuinely useful to a player; a league table of who turns up is not. | CAMP-7 |
| D15 | **What belongs in the footer.** Two catalogued pages — the accessibility statement (D4) and the rules licences and notices (#553) — have no door anywhere else in the app. | Five things: the version, a link to the project, Help, Accessibility, and Licences & notices. Not shown in Table mode. | SH-1, PUB-6, PUB-10 |
| D16 | **Campaign search now exists twice.** Lane 1 put a search box in the app bar covering sessions, people, wiki and rules (#667); the sessions list keeps its own "Session Search" panel, which holds the only transcript search in the product. #593's rule is one box. | The sessions list keeps a **filter** — narrowing the list already on screen, which is a different act from searching a campaign. Searching the campaign is the app bar's job. **GM transcript search (`CA-094`) moves into the app-bar search as a switch**, off by default, absent entirely for a player. | SH-9, CAMP-2 |
| D17 | **Session times were to be shown in the campaign's zone and the reader's, side by side (`IS-003`).** Two times make the reader work out which one is theirs. | **One time, always the reader's own**, always carrying its timezone abbreviation — the abbreviation is what tells a traveller their device has moved. When the reader's *day* differs from the table's, a line reconciles the two ("the table calls this Monday's session"); it appears only when there is something to reconcile. Supersedes `IS-003`. | CAMP-1, SESS-1, SESS-2, SESS-3 |
| D18 | **The "no GM" banner was drawn for the owner only**, since only the owner can fix it. | Show it to **every member**, and name who can put it right. A player whose campaign has quietly stopped working is owed the reason and the right person to ask — the same shape the Discord-delivery banner already uses. Only the action stays owner-gated. | SH-8, CAMP-11 |
| D19 | **The live-session bar's reach (`IS-308`).** Design A says "on campaign pages", which leaves a live session invisible from Home and from the reader's other campaign. | Keep it **inside the campaign it belongs to**. A bar on every page is charming once and an interruption by the fourth Tuesday, and anyone who needs telling that a session started is reached on Discord, where they already are. | SH-6 |
| D20 | **Explanatory callouts on surfaces people open constantly.** Lane 2 had grown several — "shown in your timezone, change it in your profile", ".ics works with Apple Calendar and Outlook", "change it any time before Monday". Each is true, each is read once, and each is clutter on every visit after that. | **On a frequently-viewed surface, don't explain and don't point at Settings.** Assume someone who needs to change a thing will look in Settings, or in Help. This applies to This week, the sessions list, the session page, Table mode, the wiki's article view and Home — anywhere a person lands repeatedly. It does **not** apply to settings forms, one-off flows (creating a campaign, importing, a destructive confirmation) or a statement that changes whether someone acts at all, such as "anything you raise here is anonymous" — those earn their words. | CAMP-1, CAMP-2, SESS-2, SESS-3, TABLE-1, WIKI-3, HOME-1 |
| D21 | **How a person moves between the nine settings sections.** Lane 2 settled one page of nine sections and drew the index plus two of them. It never drew the way back, and Settings had never been drawn on a phone at all — where there is no rail to go back through. `IS-199` asks for "labelled sections" and stops. | **The Contents opens into the nine**, the shape a wiki article's headings already use: it says where you are without your having to read the page. Each section keeps its own address, which is also what makes D22 possible. On a phone the same sub-list arrives in the Contents sheet, and the section carries a ‹ Settings back bar as well, because there is no rail on screen to go back through. | CAMP-9 to CAMP-17, SH-3 |
| D22 | **Leaving a settings section with unsaved edits.** Nine forms with Save and Cancel, and a navigation between them. Today Settings is one form on one page, so the question could not arise; splitting it creates it. | **Ask before leaving.** `SH-036`'s in-app prompt already does this — but only on a change of *pathname*, so nine sections built as tabs of one page would lose an edit silently with the guard sitting right there. This is the practical argument for D21's real addresses. | CAMP-9 to CAMP-17, SH-7 |
| D23 | **Invites moved into Settings, where a player cannot go** — and CAMP-8's primary "Invite players" button now points across the app at a page most members cannot open. | **Split it.** Getting a link stays on Members, in the compact single-link-and-Copy form `CA-225` already describes. Managing links — expiry, use limits, revoking — lives in Settings. The common act stays one tap; the rare one moves to the cupboard. | CAMP-10, CAMP-8 |
| D24 | **A campaign can set a longer retention than the instance.** `get_effective_retention` lets any non-null campaign value win, bounded only below by `max(1, …)`. The instance setting is a default in name and nothing in practice. | Instance retention becomes **two** numbers: a **default** every campaign starts from, and an **absolute cap** no campaign may pass. A campaign lands anywhere between them, and the form names both, so a GM can see the room they have. | ADMIN-5, ADMIN-6, CAMP-13 |
| D25 | **Turning off per-campaign AI makes the panel vanish.** `CA-076` removes it entirely when the instance switch is off, while the model keeps every override and restores it if the switch comes back on. A GM sees no panel and no explanation. | **Say so instead of disappearing.** The panel states that the campaign's own endpoints and keys are kept, are not being used, and will apply again if an admin turns the switch back on. Nothing is lost; it should not look as though it was. | CAMP-13 |
| D26 | **“Ownership & GMs” was named for two things and held one.** Every GM control — Make GM and Remove GM (`CA-040`), the owner badge (`CA-035`), even the “Transfer ownership…” entry point (`CA-029`) — lives on CAMP-8, on the row of the person it affects. What was left here was a single transfer form. | The section is **Ownership**. Changing what someone *is* belongs next to their name, not in a cupboard on the other side of the app, so the role controls stay on Members. What belongs here is the transfer itself and a plain statement of who owns the campaign and who runs it — the one fact about a campaign visible from nowhere else. | CAMP-11, CAMP-8 |
| D27 | **GM review and the reading view are two surfaces on one page.** `SESS-4` is 68 rows of machinery — transcript approval, event corrections, regeneration, attendance — layered on top of `SESS-3`, whose job is reading. Found while scoping lane 3. | **Review is a tab.** The reading view stays a reading view; the GM gets a Review tab beside it, the same shape #656 already accepted for an article’s Read/Talk/History. Layering the machinery over the page is how the reading view ended up carrying the GM’s checklist (D28). | SESS-3, SESS-4 |
| D28 | **Every player sees the GM’s post-session checklist.** `SE-095`–`SE-102` are all `member`, so a player reads “Recap email: Sent” and “Journal entry: Queued”. Only the failure text is withheld. Nobody chose this; it is what the page does — the same shape as D14. | **The checklist is the GM’s.** A player wants to know the summary is ready, and the transcript status badge already says so. The six-row account of the machinery behind it is housekeeping. | SESS-3, SESS-4 |
| D29 | **The voting grid has no phone design.** `SESS-1` is catalogued “phone and desktop, no split called out”, but the grid is up to five slots wide by every member tall, and Design A never drew it narrow. | **Transpose it on a phone**: one slot per row, your own answer inline, everyone else’s summarised. Voting is “answer for each time”; the other people’s votes are context, not the task. | SESS-1 |
| D30 | **Three note panels on one page** — session notes, My Notes (private), GM Notes (public) — each with its own badge and its own editor, while #593 settled a single audience model for the whole product. | **One notes panel with an audience switch.** It is the same act with a different reader. Drawn in lane 3 and settled on review, 2026-09-17. | SESS-7 |
| D31 | **Event corrections live only in a browser tab.** Strikes, rewrites, relabels and emphasis are held in local state until Regenerate is pressed; a reload discards them silently, with the leave-page guard as the only net. A GM correcting a long transcript can lose the lot to a stray refresh. | **Keep the batch model, persist the pending corrections.** Regenerating once rather than eight times is right; “pending” should not mean “in this tab”. Needs a server change, so it is a new row rather than only a drawing. | SESS-4 |
| D32 | **The session Talk tab (`SESS-6`) reuses CAMP-19/20’s thread model**, which lane 6 owns and has not designed yet. | **Deferred to lane 6.** Drawing a thread here would pre-empt the lane that owns it, and being consistent with it is the whole point of the row. | SESS-6 |
| D33 | **A scene is a free-text tag on a card, and cannot be renamed, emptied or reused.** `shelf_cards.scene` is a nullable `Text` column with no scene table — a scene exists exactly as long as some card carries the string, so renaming one means retyping it on every card and having two scenes in the bar while you do. It was a good simplification for “swap the context in one tap” (#244) and it cannot carry what comes next. | **Scenes become first-class, campaign-scoped and reusable across sessions** (#689). An empty scene is legal, because #235’s premise was bundling *during prep* and today a scene with no cards does not exist. Rename and delete become operations. The deciding argument is Foundry: a scene must be able to hold a **paired map id**, in both directions, and a per-session string cannot. #235’s guardrails are kept exactly — filtering hides and never moves, positions survive a swap. | TABLE-1, PREP-1, CAMP-16 |
| D34 | **Table mode on a phone gives the GM a back link and a title.** Six header controls — session switcher, Copy from, Find, Table view, Recording, the end-of-session sweep — are hidden below `sm` with no replacement (`TB-070`). Design A calls the *player* view the model for the phone; the GM’s face has nothing. | **Desktop-first, with a real reduced surface on a phone.** The desk is where the GM is meant to be; the phone is for when the laptop has died or is needed for something else. It carries the four things a GM does mid-session without a board in front of them — **the spotlight, reveal, recording, and the sweep** — and not the freeform board, which is a desk activity. The sweep is included because it was desktop-only purely by accident: its button was one of the six hidden. | TABLE-1, TABLE-5 |
| D35 | **Recording lives on the session page, and Table mode only links to it.** `TABLE-4` is catalogued as on the session detail page, reached by a `#recording` deep link — so a GM at the table with Table mode open has to leave it to press Start. | **Both.** Start and stop where the GM is, in Table mode; the full panel — speakers, the timeline warning, the other session already live — stays on the session page, where there is room for it. D10’s gate applies in both places. | TABLE-4, TABLE-1, SESS-2 |
| D36 | **The reveal modal offers Discord whether or not Discord is set up.** Its targets are a hardcoded Players/Discord pair (`TB-048`), so a campaign with no Discord shows a checkbox that does nothing. | **A target appears only when it can work.** No Discord configured, no Discord option — not a greyed one. The same rule will cover the shared screen (`TABLE-3`) once it exists: it is a target when it is paired, and absent when it is not. | TABLE-1, TABLE-3 |
| D37 | **The shelf is freeform, and a GM may prep on one screen and play on another.** Card positions are pixels from the board’s top-left, clamped only at zero — there is no right- or bottom-edge limit anywhere in `SessionShelf.jsx`. Cards placed beyond a narrower screen’s width spill past the board, and it is the whole page that scrolls to reach them, not the board. It works by accident rather than by design, and a card off to the right mid-session gives no sign it is there. The real variable is CSS width, not monitor resolution: a 4K monitor at 200% scaling is exactly as wide as a 1080p one, while a laptop at 125% is narrower than either. | **Freeform, confirmed, and the board is a canvas that may be wider than the screen.** Scrolling sideways across it is an officially supported way to get more room, not a failure. The board scrolls within itself so the bar, the spotlight and the aside stay put; dragging a card past the edge grows the board to hold it; cards off to either side are marked at the edge; and “see the whole board” is an optional overview that scales it down, never the default. The default stays 1:1, so every card stays readable at a glance and nothing is ever moved (#235). | TABLE-1 |
