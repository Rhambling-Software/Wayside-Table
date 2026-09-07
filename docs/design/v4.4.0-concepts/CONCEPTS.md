# v4.4.0 wireframe concepts — the specs

Seven concepts plus the as-built baseline. Each takes one coherent position on
the five questions the audit posed. Renderers draw the six structural surfaces
(home, campaign, session, prep, table, review) at desktop and phone width from
the spec below; the secondary surfaces are placed by the table at the end of
each concept and are not drawn.

## The product, for anyone rendering it

Quest Board runs a tabletop RPG group. A **campaign** has a GM (sometimes two)
and players. It holds **sessions**, each of which moves through a lifecycle:
`proposed` (a vote on candidate times, in the web app's voting grid and as a
Discord poll) → `tentative` / `confirmed` (a time; everyone answers **Are you
in?** Yes / Maybe / No and the roster shows who has) → `in progress` (the
Discord bot records each speaker; the GM runs the **Shelf**, a board of
generated cards and pinned wiki entries with a spotlight and **Reveal to
table**; players watch the **Table view** of revealed cards and keep private
notes) → `completed` (a six-item **Post-session processing** checklist:
transcript & summary, suggested wiki updates, campaign storyline, journal
entry, next-session title ideas, recap email; the GM reviews the transcript and
summary and **approves** — nothing is published before that; highlights are
approved per line; suggested wiki updates wait in a review queue). The
**Wiki** is the campaign's encyclopedia (NPCs, places, factions, items, player
characters; entries link, carry structured fields, a timeline and version
history; search box). **Highlights** are the approved quotable lines.
**Prep** is the GM-only workspace: a Session Prep sheet grounded in the
campaign (notes for the session, a one-shot "what I want from this session"
box, the generated sheet, Save to this session, Add to shelf), plus tools
(Story Arcs, Quests, NPCs, Names, At the Table: read-aloud descriptions, rumour
mill, random tables, loot parcels, instant NPC, NPC voice cues, series titles,
arc suggester) and a Generation History rail. The dashboard has **Needs you**
(open votes, missing RSVPs, sessions in progress, and for GMs transcripts to
review and suggested wiki updates) and the campaign list. **Profile** holds
standing weekly availability, absences, a calendar feed, display name, Discord
link status. **Admin** (instance admin) holds AI provider settings, hardware
profile, AI usage, recordings/trash and retention, users, bot settings. Public
surfaces: `/join/<code>` (invite landing), `/help` guides, `/login`, a shared
analytics link.

Session page contents today, in one list (the concepts rearrange these):
status and time (campaign timezone and the viewer's), RSVP control and roster,
the voting grid (proposed sessions), Prep this session (GM), Add to calendar
(.ics / Google), private notes, GM-shared notes, "Previously on" cold-open
recap (open quests visible to the viewer), Recording panel (clock, per-speaker
capture, present-but-silent, Start/Stop, connection-lost honesty), Post-session
processing checklist, Transcript & Summary (editable summary, transcript,
Approve / Retry / Resubmit, elapsed timer while processing), Highlights (approve
per line, echo to Discord), attendance (Present / Absent per member), Loot &
XP ledger (award / delete), Shelf link, Table view link. New in this milestone:
a per-session **character pin** for members with more than one character
(#422) and **verified events** behind the summary — the time-ordered beats the
summary was composed from, each attributed and traceable to transcript lines,
failures shown with their reason (#424).

Sample names to use everywhere (consistent across concepts): campaign **Ashes
of Varn** (GM: Mara; players: Idris, Wren, Tobiah, Kestrel, Juno), sessions
**S11 "The Amphora"** (completed, transcript ready for review), **S12 "Under
the Saltworks"** (confirmed, Tue 19:30, 4 of 6 RSVP'd), **S13** (proposed,
vote open, 3 candidate times). Second campaign **Saltmarsh Irregulars** (user
is a player). Wiki entries: *Keeper Halloran* (NPC), *The Drowned Chapel*
(place), *Order of the Lantern* (faction), *Idris Vale* (player character).

Journeys the concepts are walked through (J1–J6):
J1 GM's first campaign · J2 player: notified → vote → RSVP → sees the confirmed
session · J3 GM prepping · J4 live session · J5 after-session review and
approval · J6 player finding the recap.

---

## C0 — Today (v4.3.0 as built)

The baseline. Rendered faithfully from the surface inventory, not improved. Top
nav bar (brand, campaign switcher, Sessions · Prep · Wiki · Highlights inside a
campaign, name/profile); dashboard = Needs you + campaign cards; campaign page
= the long single column in its real DOM order (from the inventory: header and
edit form, first-run card, delivery banner, next-session countdown, session
list, members with per-member character forms, invite panel, suggested wiki
updates row, storyline/wiki links, export/archive/delete); session page = the
long list above in its real order; prep = tool palette (six jobs) + panel +
Generation History rail, with `hidden sm:` controls noted; table = the Shelf
board with absolutely positioned cards cascading past the right edge, header
controls hidden on phone, plus the player Table view (single column, fine);
review = WikiProposals queue and the WikiArticle page with its fixed 256px
aside. Callouts point at the audit's findings (unreachable cards, DOM order,
39px article column) rather than at virtues.

Position: attention = Needs you on the dashboard only; spine = top bar +
campaign switcher; primary object = campaign; GM/player = mirrored with
role-conditional sections; table = three partial screens.

---

## C1 — Campaign Desk

**Thesis.** The v4.3.0 structure is right; what it lacks is a layout system.
Keep the campaign as the container and the top bar as the spine, add a real
second level of navigation, and rebuild every page with a consistent
two-column desktop / ordered single-column phone grammar.

**Position.** Attention: Needs you on home + count badges on the second-level
nav (Sessions · Prep · Wiki · Review). Spine: top bar (brand, campaign
switcher, me) + inside a campaign a **left sidebar** on desktop / a **bottom
tab bar** on phone: Sessions · Prep (GM) or Table (player) · Wiki · Review (GM,
badged) · More (Highlights, Analytics, Members, Settings). Primary object:
campaign. GM/player: mirrored, role density — GM sections appear inline,
tagged. Table: the Shelf becomes a responsive card grid with a horizontal
spotlight lane, the Table view stays.

**Home.** Desktop: two columns — left Needs you (grouped by campaign) and
"This week" (next session per campaign as a row with state + one action);
right: campaign cards, New/Join, Help links. Phone: Needs you, This week,
campaigns, in that order.

**Campaign.** Desktop: sidebar + main. Main order: header (name, system, GM
chips, Edit as a button not an inline form), **Next session** card (time in
both timezones, RSVP roster summary, Prep this session GM), **Sessions** list
(upcoming, then past, each row: title/date, status pill, RSVP count or recap
snippet), then a **Party** strip (avatars + "6 members · Invite"). Aside:
first-run checklist (new campaigns), delivery banner target, storyline link,
suggested updates count, quick links. Members with character forms move to
**More → Members** (own page). Phone: header, next session, sessions, party
strip, then a "More" list (Members, Wiki, Highlights, Analytics, Settings) —
tab bar at the bottom.

**Session.** Desktop: main + aside. Main: title, status pill, time (both
zones), **Are you in?** + roster; vote grid (proposed); notes (mine / GM
shared); Previously on; Recording panel (if confirmed or in progress);
Post-session checklist (completed); Transcript & Summary; Highlights;
Verified events (GM, beside the summary as a toggle "Show the events behind
this"); Attendance + character pins (GM). Aside: Add to calendar, Prep this
session (GM), Open the shelf (GM) / Table view (player), Loot & XP, links.
Phone: the same order with the aside's actions as a **sticky action row**
under the title (Are you in? · Shelf/Table · Prep).

**Prep.** Desktop: sidebar (Prep tools as the second level: Session Prep ·
Story Arcs · Quests · NPCs · Names · At the Table · History) + main: session
picker at top (defaults to next), notes box, "What I want" box, Generate,
result with Save to this session / Add to shelf. Phone: tool picker as a
horizontal chip row, then the same stack; History behind a chip.

**Table.** GM desktop: Shelf as a grid of cards (spotlight lane across the
top: the spotlit card large + Reveal to table button; below, cards in a
responsive grid grouped by type; a search field; the recording clock in the
topbar's nowbar). GM phone: nowbar with the clock and Stop; spotlight card
full-width with big Reveal; then the grid as a two-column list; find/switch
as a bottom sheet (fab "Find"). Player: Table view unchanged (single column
of revealed cards, my notes at the bottom, "recording" indicator).

**Review.** Desktop: Review is a second-level page: a queue with three tabs —
Transcripts awaiting approval · Suggested wiki updates · Highlights pending
— each row with Approve / Review merge… / Discard inline, busy states. The
wiki article page: article column first (max 65ch), the category rail becomes
a left sidebar on desktop and a **drawer** on phone ("Browse" button).
Phone: tabs as chips; rows stack their buttons.

**Secondary.** Highlights, Analytics → More; Profile → me menu; Admin → me
menu (admin); Join/Help/Login → unchanged public pages restyled.

**Journeys.** J1: New campaign → first-run checklist in the aside → Members
page for invites. J2: Needs you → session → vote grid → later RSVP on the same
page → This week row shows "confirmed". J3: Prep tab → Session Prep defaults
to S12 → Save → Add to shelf. J4: Session → sticky row → Shelf grid; players
→ Table. J5: Review tab (badged) → transcript → approve → suggested updates.
J6: Campaign → Sessions → S11 row recap → article links.

**Trade-offs.** Lowest risk, most reuse; keeps every URL. Does not resolve
"prep, shelf, recording and review are all about one session but live in four
places" beyond links. Review as a queue is new surface area.

**Borrowable.** The Review queue; the sticky action row on phone; the sidebar
/ tab-bar pairing; Members as its own page.

---

## C2 — Session First

**Thesis.** The unit of play is the session. The app should open on *this
week* and every session should be one page with three phases — Plan, Play,
Review — instead of a long list that interleaves all three.

**Position.** Attention: a persistent **Now bar** under the top bar showing
the campaign's current session, its state, and the one action wanted from
you; Needs you on home. Spine: top bar (brand, campaign switcher, me) + a
**session strip** (← S10 · S11 · **S12** · S13 →) at the top of every
campaign page. Primary object: session. GM/player: same page; the Review
phase is GM-only, the Play phase shows GM tools or the player Table by role.
Table: the Play phase, full-screen on phone.

**Home.** Desktop: "This week" — one large card per campaign for its current
session (in progress → next → last): title, state, time (both zones),
countdown, RSVP roster dots, and the action (Vote / Are you in? / Open the
table / Review transcript); below, "Recently" — the last recaps across
campaigns. Right column: campaigns list (small), New/Join. Phone: the same
cards stacked, campaigns list at the bottom.

**Campaign.** Desktop: the **session strip** (horizontal, scrollable, the
current session emphasised, each chip carrying its state) above a two-column
body: left = the current session's Plan summary (time, roster, what is
needed) and the list of all sessions; right = the campaign container: Wiki
(search box inline), Highlights, Storyline, Analytics, Party, Settings, as a
tidy link panel with counts. Phone: strip, current session card, sessions
list, container links.

**Session.** Tabs: **Plan · Play · Review**, default = the tab that matches
the state. Plan: time (both zones), voting grid or Are you in? + roster, Add
to calendar, notes (mine / GM shared), Previously on, and **Prep this
session** (GM) which opens the prep sheet *inside* the Plan tab as a panel
(notes, what I want, generate, save; Add to shelf). Play: Recording panel,
Shelf (GM) or Table view (player), quick notes. Review (GM): Post-session
checklist across the top as steps, Transcript & Summary with **verified
events beside the summary** in a split view, Highlights pending, attendance
+ character pins, Loot & XP, suggested wiki updates for this session.
Players' Review tab is read-only: recap, highlights, their notes. Phone: the
tabs become a segmented control under the title; each tab is a single
column.

**Prep.** The per-session prep sheet lives in Plan. The campaign-level tools
(Story Arcs, Quests, NPCs, Names, At the Table, History) live under the
campaign container as **Prep tools** — a simple palette page with the
generator panel. Desktop: palette left, panel right, history in an aside.
Phone: chips + panel.

**Table.** The Play tab. Desktop GM: split — Recording panel (clock,
captured speakers, Stop) left; Shelf right as a grid with the spotlight on
top; Reveal to table. Phone GM: **full-screen** (`.fs`) — clock top,
spotlight card centre with a big Reveal, a deck of cards to swipe, quick
note, Stop, and "Leave the table". Phone player: full-screen Table view —
revealed cards as a deck, my notes.

**Review.** The Review tab is the review surface for a session. The
campaign-wide **Suggested wiki updates** queue remains a page under the
container (entries + relationships; Approve / Review merge… / Discard; busy
states), and wiki articles are the standard article page with the rail as a
drawer on phone. Desktop: queue as a list with a preview aside. Phone: rows.

**Secondary.** Highlights, Analytics, Storyline, Party, Settings → campaign
container; Profile, Admin → me menu; public pages unchanged.

**Journeys.** J1: New campaign → an empty strip with "Schedule your first
session" as the only card → its Plan tab. J2: Now bar says "Vote" → Plan tab
grid → later Now bar says "Are you in?" → same tab. J3: S12 Plan → Prep this
session → sheet inline → Add to shelf. J4: Now bar → "Open the table" → Play
full-screen. J5: Now bar → "Review transcript" → Review tab, checklist steps
guide the order. J6: Home "Recently" → S11 Review (read-only) → recap.

**Trade-offs.** The strongest answer to the "four places for one session"
finding. Tabs hide content from a phone scroller (a state must be obvious).
Campaign-level things (wiki, highlights) become second-class; the wiki needs
its own strong entry (search in the container). Prep splits into
per-session (Plan) and campaign tools.

**Borrowable.** The Now bar; the three-phase session page; the session strip;
verified events beside the summary.

---

## C3 — Console & Companion

**Thesis.** A GM and a player are different users with different devices.
Give players a phone-first companion and GMs a desktop console, and stop
compromising each for the other.

**Position.** Attention: role-specific — the companion's **Next** tab *is*
the player's attention; the console has a **Queue** (everything awaiting a
GM across sessions). Spine: companion = bottom tab bar (Next · Table · Recap
· Wiki · Me); console = left sidebar (Campaign · Sessions · Prep · Queue ·
Wiki · Highlights · Analytics · Settings) + a command palette (⌘K). Primary
object: for players the next session; for GMs the campaign. GM/player:
separate shells; the campaign switcher swaps shells by role. Table: the
companion's Table tab; the console's **Table mode** (a full-screen live
view).

**Home.** Companion (phone): **Next** — the next session card (time in both
zones, Are you in? Yes/Maybe/No large, roster, Add to calendar), a vote card
if one is open, and "Since last time" (recap snippet). Desktop for a player:
the companion centred in a 480px column. Console (desktop): Campaign home —
Queue summary (transcripts to review, suggestions, highlights pending),
Next session, recent sessions, party, delivery status. Console on a phone:
the same sidebar collapses to a menu; the console is usable but not
optimised — the point of the concept.

**Campaign.** Companion: no campaign page — the campaign is the tab bar's
context (switcher in the top bar). Console: Sessions as a **list + detail**
two-pane page (sessions left, the selected session's summary right).

**Session.** Companion: a session sheet opened from Next or Recap: time,
RSVP, notes, Table (if live), recap (if done), highlights. Console: the
session detail pane in the two-pane layout: status, time, roster, notes,
Recording, checklist, Transcript & Summary with verified events, Highlights,
attendance + character pins, Loot & XP, Prep this session.

**Prep.** Console only: three-pane — tools rail · working panel · reference
aside (the wiki search + pinned entries + Generation History). Session Prep
sheet is the default tool with the session picker. Companion: not present
(players do not prep). GM on a phone: the console's Prep collapses to one
pane at a time.

**Table.** Companion **Table** tab: revealed cards as a deck, recording
indicator, my notes, "Ask the GM" is *not* included (out of scope). Console
**Table mode**: full-screen dark: Recording clock + speakers, Shelf as a grid
with spotlight and Reveal, quick note, party presence, Exit table mode. GM on
a tablet gets this; GM on a phone gets the same full-screen with a deck.

**Review.** Console **Queue**: a single work list across all sessions —
transcript ready (S11), 3 suggested wiki updates, 2 highlights pending — with
inline Approve / Review merge… / Discard, each opening a detail pane on the
right. Wiki article: console = article + rail sidebar; companion **Wiki** tab
= search box + list, article as a single reading column.

**Secondary.** Companion: Me (profile, availability, absences, calendar feed,
Discord link). Console: Analytics, Highlights, Settings (campaign edit,
members, invites, retention), Admin via the me menu. Public pages unchanged.

**Journeys.** J1: Console → New campaign → Settings → Invite (link) →
Sessions → New. J2: Companion Next → Vote card → later Are you in? → the
Next card shows confirmed. J3: Console Prep three-pane with the wiki beside
the sheet. J4: Console Table mode / Companion Table tab. J5: Console Queue.
J6: Companion Recap tab.

**Trade-offs.** Best fit per role and device; two shells to build and keep
consistent (the design system carries the load). A GM who is a player in
another campaign hops between shells. Players lose the campaign overview
(sessions list, party) unless added to Me or Recap.

**Borrowable.** The Queue; the companion's Next tab; Table mode; list +
detail panes for sessions.

---

## C4 — The Feed

**Thesis.** The truest record of a campaign is the stream of things that
happen — proposed, voted, confirmed, reminded, recorded, transcribed,
suggested, recapped. The bot already posts it to Discord; show the same
stream in the app, make every item actionable, and let entity pages open
from it.

**Position.** Attention: unread markers on the feed + a "Waiting on me"
filter (which is Needs you, in place) + a bell that lists the same items.
Spine: a **campaign rail** on the left (one entry per campaign, unread
counts) and the feed; inside a campaign, tabs across the top: Feed ·
Sessions · Wiki · Highlights · More. Primary object: the event; sessions and
articles are what events point at. GM/player: one feed, GM-only events
(transcript ready, suggestions) shown only to GMs; inline actions by role.
Table: a **Live** mode of the feed — the recording status pinned at the top;
reveals arrive as feed items for players; the GM opens the Shelf as a panel.

**Home.** Desktop: rail + the feed of the selected campaign (the first with
unread). Feed items are cards: "S13 proposed — vote" (with the grid inline),
"S12 confirmed for Tue 19:30 — Are you in?" (inline Yes/Maybe/No), "Recording
started S12" (live), "S11 transcript ready — Review" (GM), "3 suggested wiki
updates" (GM, with inline Approve on each), "Recap: S11 The Amphora" (with the
summary), "Juno RSVP'd yes". A "Jump to now" control. Right aside: next
session card, party presence, links. Phone: rail becomes a campaign switcher
in the top bar; the feed is the page; the tabs sit under the top bar.

**Campaign.** = the Feed tab. Sessions tab: the plain list. More: Storyline,
Analytics, Party, Settings.

**Session.** Opens as a **side panel** over the feed on desktop (the feed
stays visible; the panel has the session in its familiar order: time, RSVP,
vote grid, notes, Previously on, Recording, checklist, Transcript & Summary,
verified events, Highlights, attendance + pins, Loot & XP). On phone it is a
page. Its own feed items ("what happened around this session") are listed at
the bottom of the panel.

**Prep.** A page under More → Prep (GM), standard palette + panel + history;
prep output posts a feed item visible only to the GM ("Prep sheet saved for
S12"), so the feed is also the GM's own log.

**Table.** Live mode: when a session is in progress the feed pins a
**Live** card at the top (clock, who is captured, Stop for GMs) and new
items are reveals (for players: the revealed card inline), notes, and
highlights marked live. GM: "Open the shelf" opens the Shelf as the side
panel (desktop) or a full-screen page (phone) with the spotlight and Reveal.
Player phone: the feed itself is the table view — reveals stream in.

**Review.** GM-only feed items carry the review actions inline: the transcript
item opens the Transcript & Summary panel; suggested updates are individually
approvable inline with "Review merge…" for changes to existing articles; the
Wiki tab is the standard wiki home with search and the article page (rail as
a drawer on phone).

**Secondary.** Highlights tab; More → Storyline, Analytics, Party, Settings,
Prep; Profile and Admin via me; public pages unchanged.

**Journeys.** J1: New campaign → an empty feed with three setup items
(timezone, invite, Discord) as actionable cards. J2: the feed's vote item →
inline grid → the confirmed item → inline Are you in?. J3: More → Prep. J4:
Live card + Shelf panel; players: reveals in the feed. J5: transcript item
→ panel → approve → suggestion items. J6: the recap item is the feed; the
wiki tab for more.

**Trade-offs.** Gives non-Discord groups exactly what Discord groups get, from
the event stream that already exists. Requires an in-app event store and read
markers (backend work: modest, the events exist). A feed buries structure —
finding "the session on the 14th" needs the Sessions tab. Density on phone is
high; inline actions must stay big.

**Borrowable.** The Live card; inline actions on notification items; the
campaign rail with unread counts; setup items as feed cards for J1.

---

## C5 — Command Deck

**Thesis.** A GM's real work is cross-referencing: the prep sheet against the
wiki, the transcript against the summary, the shelf against the recording.
Let anything open *beside* anything, and make search the primary way to get
anywhere.

**Position.** Attention: badges on the rail + a Home panel with Needs you; a
"context bar" at the top always names campaign · session. Spine: an
**icon rail** (Home · Sessions · Prep · Wiki · Review · Highlights ·
Analytics · Admin) + a **command palette** (⌘K: sessions, articles, tools,
actions — "Reveal Keeper Halloran", "Start recording"). Primary object:
whatever is open; the campaign is context. GM/player: same shell, players
have fewer rail items and mostly one panel. Table: Shelf panel + Recording
panel side by side; phone = two swipeable panels.

**Home.** Desktop: rail + a Home panel (Needs you, This week, campaigns);
the palette is the search field in the context bar. Phone: the rail becomes
the bottom tab bar (Home · Sessions · Wiki · More), the palette is a search
field at the top.

**Campaign.** The context bar's campaign switcher; the Sessions panel (list)
and a Campaign panel (party, storyline, settings) that opens beside it.

**Session.** A panel: header (title, status, time both zones, actions), then
sections as **collapsible groups**: Plan (RSVP/vote, notes, Previously on),
Play (Recording), Review (checklist, Transcript & Summary, Highlights,
attendance + pins, Loot & XP). "Open beside" on the summary opens the
Verified events panel to the right; on the transcript, the summary; on a
name, the wiki article. Desktop shows two or three panels; phone shows one
with a **panel strip** at the bottom (like tabs) to switch between open
panels.

**Prep.** The Prep panel (palette + generator) with the Wiki panel beside it
by default; Generation History as a third narrow panel or a drawer. Session
picker in the panel header. Phone: one panel, strip to switch.

**Table.** Desktop: Recording panel (clock, speakers, Stop) beside the Shelf
panel (spotlight, Reveal, grid, search). A third panel can be the Table view
preview (what players see). Phone GM: Recording and Shelf as two panels in
the strip, each full-height; a big Reveal on the Shelf panel. Player: the
Table view panel alone.

**Review.** The Review panel (queue across sessions: transcript ready,
suggestions, highlights) opens the item beside it; Review merge… shows the
existing article beside the draft (the two-panel model is exactly what a
merge review wants). Wiki article panel: article column with the rail as a
"Browse" panel beside it.

**Secondary.** Highlights, Analytics as rail panels; Admin rail item (admin);
Profile via me; public pages unchanged (no rail).

**Journeys.** J1: Home → New campaign → Campaign panel (settings) beside the
Sessions panel. J2: Home Needs you → Session panel → grid → RSVP. J3: Prep
beside Wiki. J4: Recording beside Shelf. J5: Review panel → transcript beside
verified events → approve → suggestions beside the article. J6: Sessions →
S11 panel → recap; ⌘K "Halloran".

**Trade-offs.** Strongest for a GM at a desk; weakest for a player on a
phone, where "panels" reduce to pages with a strip. Panels are hard to make
accessible and hard to test; state (which panels are open) needs a URL
scheme. Highest build cost.

**Borrowable.** The command palette; "open beside" for merge review and
verified events; the context bar.

---

## C6 — Book & Table

**Thesis.** Between sessions the product is a book you read and write; during
a session it is a table you operate. Two modes, each honest about its job:
Book is document-like and calm; Table is full-screen, dark, and made of
targets a thumb can hit.

**Position.** Attention: in Book, a per-campaign **This week** page (the
session that matters and what it needs) and Needs you on home; in Table,
nothing but the session. Spine: Book = a persistent **table of contents**
(left on desktop, a "Contents" sheet on phone) that lists the campaign's
sections and, within a session, its parts; Table = none (one "Leave the
table" control). Primary object: campaign in Book, session in Table.
GM/player: mirrored in Book; Table has two faces (GM, player). Table is
entered automatically when a session is in progress (with a one-tap way back)
and manually via "Open the table".

**Home.** Book: a reading column — Needs you as a short list, then each
campaign as a paragraph-card: name, "This week: S12 Tue 19:30 · 4 of 6 in",
last recap's first line. Phone: same column.

**Campaign.** Book: TOC = This week · Sessions · Wiki · Highlights ·
Storyline · Analytics · Party · Settings. **This week** page: the current
session's time (both zones), Are you in? + roster, what is needed, Prep this
session (GM), Open the table (if in progress). Sessions: a list in reading
order (upcoming, then past with recap lines). Phone: the TOC is a "Contents"
button in the top bar opening a sheet.

**Session.** Book: a document with a running TOC: Schedule (time, RSVP, vote
grid) · Notes · Previously on · Recording (status, "Open the table") · Review
(GM: checklist, Transcript & Summary, Verified events, Highlights,
Attendance + character pins, Loot & XP). Prose-first: the summary is the
centrepiece, set at reading width. Phone: the same document, TOC in the
Contents sheet, a sticky "Open the table" when in progress.

**Prep.** Book: the prep sheet is a **document with tools in the margin** —
the session's notes and "What I want" at the top, the generated sheet as
prose, and the tools (Story Arcs, Quests, NPCs, Names, At the Table) as
margin buttons that insert into the sheet or open a side sheet; Generation
History in the TOC. Phone: tools as a bottom toolbar over the document.

**Table.** Full-screen (`.fs`), dark. GM: clock and captured speakers across
the top with Stop; the **spotlight card** large in the middle with Reveal to
table and Next; a **deck** of cards to swipe (search by typing); a quick note
field; "Who's here" dots; Leave the table. Player: the revealed cards as a
deck, the recording indicator, my notes, Leave. Desktop GM: the same in a
wide layout (cards grid instead of a deck).

**Review.** Book: the session's Review section (above) plus a campaign-level
**Suggested wiki updates** page in the TOC (queue with Approve / Review
merge… / Discard, busy states). Wiki article: a reading column with the
article's own TOC (fields, timeline, relationships, history) and the
category rail behind a "Browse the wiki" link on phone.

**Secondary.** Highlights, Storyline, Analytics, Party, Settings via the TOC;
Profile and Admin via me; public pages are Book pages.

**Journeys.** J1: New campaign → This week says "No session yet" with the
setup steps as a checklist. J2: Needs you → This week → vote → later Are you
in? on the same page. J3: Prep document. J4: in progress → the app offers
the Table; the GM's Table face; players' Table face. J5: Session → Review
section in reading order, checklist first. J6: Sessions → S11 → summary as
prose.

**Trade-offs.** Two modes are easy to explain and each can be excellent on
its own terms; the seam (entering and leaving Table) must be flawless. Book's
prose-first layout suits recaps and wiki but makes dense GM data (attendance,
loot, queues) feel out of place. Automatic mode entry needs an obvious exit.

**Borrowable.** The Table mode; This week; the running TOC on long pages;
the prep sheet as a document with margin tools.

---

## C7 — Timeline

**Thesis.** A campaign is a story in time. Navigation is scrolling the story:
future sessions above the fold, "now" in the middle, the past below, and
every session expanding in place into its full page.

**Position.** Attention: the **now marker** on each campaign's timeline
carries what is needed; Needs you on home. Spine: top bar + a **jump rail**
(Now · Next · Last · Wiki · Highlights · More). Primary object: the session
in time. GM/player: mirrored; GM actions appear in the expanded card. Table:
the "now" card expands to full screen.

**Home.** Desktop: each campaign as a short timeline head — the next session
(with its state and action) and the last recap — stacked; Needs you on top.
Phone: the same.

**Campaign.** The timeline. Desktop: a wide centre column with the vertical
timeline (S13 proposed · S12 confirmed Tue ← **now** · S11 completed · S10 ·
…); between sessions, small entries ("2 articles updated", "3 highlights",
"Arc: The Drowned Chapel opened"); a right aside = the **index**: wiki search
and the entities that appear in the sessions on screen (Keeper Halloran ·
The Drowned Chapel · Order of the Lantern), Party, Settings. Phone: the
timeline alone, the index as a tab (Story · Index).

**Session.** A card on the timeline that **expands in place**: schedule (time
both zones, RSVP + roster, vote grid), notes, Previously on, Recording,
checklist, Transcript & Summary (with Verified events beneath as a small
timeline of its own — time-ordered beats), Highlights, attendance + pins,
Loot & XP. Deep links open the timeline scrolled to that card, expanded.
Phone: the expanded card is the page.

**Prep.** Attached to a future session's card: "Prep" expands a prep panel
inline (notes, what I want, generate, save, add to shelf); the tools palette
is a drawer from the jump rail (More → Prep tools) with the standard
generator panel and history.

**Table.** The now card's "Open the table" expands it to full screen
(`.fs`): clock, speakers, spotlight card + Reveal, deck, quick note, Stop,
Back to the story. Player: the same card shows revealed cards as they
arrive, plus my notes.

**Review.** The completed card carries the Review section; the campaign-wide
suggested updates queue is reached from the index ("3 suggested updates") and
from Needs you; wiki article pages are standard with "Appears in: S11, S9"
links back to the timeline; category rail as a drawer on phone.

**Secondary.** Highlights, Analytics, Party, Settings, Prep tools → More;
Profile, Admin via me; public pages unchanged.

**Journeys.** J1: New campaign → an empty timeline with "Schedule your first
session" at the now marker and the setup steps below it. J2: Needs you → the
timeline scrolled to S13 → vote grid in the card → later S12's card → Are you
in?. J3: S12 card → Prep inline. J4: now card → full screen. J5: S11 card →
Review section; index → suggested updates. J6: scroll down to S11 → recap;
index → Halloran.

**Trade-offs.** Makes chronology — the thing this product is about — the
literal structure. Wiki and prep are secondary; long campaigns need
virtualised scrolling and a jump rail; expanding cards are hard to make
accessible and deep-linkable but not unusual.

**Borrowable.** The index aside ("who appears in this session"); expand in
place; the verified events as a mini-timeline; the jump rail.

---

## Addendum (2026-09-06): the in-person table

Added after checkpoint A was first published. Every concept must also work when
the table is in one room: a recording source other than Discord voice, a
**shared screen** readable from across the table and driven from the GM's
device, and no step of play that requires every player to hold a device. The
full model and each concept's answer are in `CONCEPTS-PLAYERS.md`, section
"The in-person table". Renderers of the GM surfaces need not redraw; the
player pages carry the shared-screen face for every concept.
