# Player-side surfaces, and the in-person table — the specs

Companion to `CONCEPTS.md`. Read that file's "The product, for anyone
rendering it" section first (product model, sample names, journeys). This file
adds two things: **the in-person table** as a constraint every concept must
satisfy, and **the four player surfaces** to draw per concept for the players'
review page.

## The in-person table

Quest Board was built around an online table: everyone on Discord voice, the
bot recording each speaker, every player with a phone or laptop open. The
redesign must also work when the table is **in one room**. Between sessions
nothing changes (scheduling, RSVP, recap, wiki are the same). During a session,
three things do:

1. **Capture.** There is no Discord voice channel. A room microphone (a phone
   or tablet in the middle of the table, a laptop, a dedicated recorder) makes
   *one* mixed track, so who-said-what has to be worked out afterwards
   (speaker separation on one track, then the GM assigns "Speaker A" to a
   person). That pipeline is a later milestone. What the design must leave room
   for now: a **recording source** on the Recording panel (Discord voice · this
   device's microphone · an uploaded file), and a transcript review that can
   show "Speaker A / B / C" with a GM control to name them (the per-session
   character pin from #422 is the seed of that control).
2. **The shared screen.** At an in-person table the players' view is *one*
   screen everybody looks at — a TV on the wall or a tablet propped against a
   book — not each player's phone. It must be readable from two or three
   metres (very large type, one thing at a time or a small grid), it has **no
   controls of its own** (it is driven by the GM's device: Reveal pushes to
   it), and it must be paired simply (a short code shown on the screen, typed
   on the GM's device). Players who also have a phone keep the phone Table
   view.
3. **Players without a device.** Some players have nothing open at the table.
   Their interface during play is the shared screen and the GM. So **no step
   of play may require every player to hold a device**: a reveal must also
   exist somewhere they can find afterwards (the recap, the wiki), a vote or a
   safety tool must have a spoken fallback, and the session page must make
   sense to someone who opens it for the first time the next morning.

The GM is at the table with a laptop or tablet, often standing, in dim light,
one hand busy. Everything on the GM's live surface is thumb-sized and glanceable.

Later-milestone features that must **not** be precluded (do not draw them, do
not design around them, just leave the seam): room-mic recording with speaker
separation; the shared-screen pairing flow; an initiative or turn tracker on
the shared screen; printed handouts from a reveal; the table safety tools
(v4.5.0) on the shared screen.

### Where the shared screen lives in each concept

- **C0 Today:** the only option is a laptop showing the player Table view —
  a newest-first list in 14 px text. Recording is Discord-only.
- **C1 Campaign Desk:** the Table view page gains a **Big screen** toggle:
  the latest reveal full-bleed, earlier reveals as a strip; the Recording panel
  gains a Source selector.
- **C2 Session First:** the Play tab has **Show on the table screen**: a
  presentation mode of the reveals, the Now bar as a big header; the phone Play
  tab remains for players with phones.
- **C3 Console & Companion:** a third face, the **Table screen** — a
  display-only shell (no navigation, reveals, who's here, the recording
  indicator) that the Console drives; the Companion is optional at the table.
- **C4 The Feed:** a **Live board** mode of the feed: only reveals and
  highlights, at big type. Works, but a feed is text-dense and the mode has to
  strip most of it.
- **C5 Command Deck:** a **Present** panel that opens in a second window on the
  TV; the panel model already treats a second screen as one more panel.
- **C6 Book & Table:** Table mode gains a **third face** for the shared screen
  — dark, one spotlight at a time, who's here, the clock — paired by code.
  The strongest fit: the mode already exists and the face is a variant.
- **C7 Timeline:** the now card, full screen, on the TV; reveals appear on it
  as they happen.

## The four player surfaces

Draw these per concept, in this order, with these `data-surface` values:
`home`, `session`, `table`, `after`. Players are on phones far more often
than at a desk, so **the phone frame is the primary drawing** on every surface
and the desktop frame is the secondary — except on `table`, where the desktop
frame is repurposed as **the shared table screen** (label it so in the
caption: "Left: the shared screen at an in-person table. Right: a player's own
phone."). Nothing GM-only appears on these pages; where a concept's player view
is a subset of a GM view, draw only the subset. Use `<span class="pl">player</span>`
only where it clarifies that a region is the player's own (my notes, my RSVP).

1. **home** — what a player sees after signing in: where "is anything waiting
   on me" lives in this concept, and how the next session is found.
2. **session** — the session as a player, across its states in one frame:
   the vote (when proposed), **Are you in?** and the roster (when confirmed),
   the time in the campaign's zone and the player's own, Add to calendar, my
   private notes, the GM's shared notes, "Previously on". Show the confirmed
   state as the main drawing and the vote as a `.cond` region.
3. **table** — during play. Phone: the player's own phone (revealed cards as
   they arrive, my notes, a recording indicator, whatever else the concept
   gives a player live). Desktop-as-shared-screen: the in-person face from the
   list above — huge type, the current reveal, who's here, the clock or
   recording indicator, no controls; use `.fs` for the concepts whose table is
   dark, a plain frame with `.h1` sized content for the others.
4. **after** — finding out what happened: the recap of the last session, the
   highlights, the wiki entry for someone met last time (Keeper Halloran, with
   "Appears in: S11, S9" where the concept has it), and how a player reaches
   the wiki search.

Callouts: two to four per surface, written **for a player** — plain words, no
product internals ("the app tells you here whether anyone is waiting on you",
not "the attention surface"). One `.hi` per frame on the thing this concept
does differently for a player. Sample data as in CONCEPTS.md; the viewer is
**Idris** (player character Idris Vale) in **Ashes of Varn**, GM Mara.

### Per-concept notes for the player surfaces

- **C0 Today:** from the inventory: dashboard (Needs you, campaign cards),
  session page as a player (Are you in? at the top of the middle column, then
  the sections in DOM order that a player sees; no Recording panel), the Table
  view (single column, newest first, "Connection lost, retrying…" honesty),
  the campaign page's completed-session row → session summary; Highlights page;
  wiki article. Shared screen: the Table view on a laptop, as is.
- **C1:** home = Needs you + This week + campaigns; session = the session
  page with the sticky action row (Are you in? · Table); table phone = Table
  view; shared screen = Big screen toggle; after = campaign Sessions list →
  recap; Highlights via More; wiki article with the drawer.
- **C2:** home = This week cards + Recently; session = the Plan tab (player
  version: no prep panel); table = the Play tab full-screen (player face) and
  the presentation mode on the shared screen with the Now bar as header; after
  = the Review tab read-only (recap, highlights, my notes) + the wiki via the
  campaign container.
- **C3:** the Companion only: home = **Next** tab; session = the session
  sheet opened from Next; table = **Table** tab; shared screen = the Table
  screen face; after = **Recap** tab and **Wiki** tab. The desktop frame for
  home/session/after is the companion centred in a 480px column (draw a
  narrow `.body` inside `.cols` with empty siblings).
- **C4:** home = the feed with the vote / RSVP items actionable inline;
  session = the session page as a side panel over the feed (desktop) / a page
  (phone); table = the Live card pinned + reveals streaming into the feed
  (phone) and the Live board on the shared screen; after = the recap item in
  the feed + the Wiki tab.
- **C5:** players mostly see one panel: home = Home panel (Needs you, This
  week); session = the Session panel (Plan group open, Play/Review collapsed);
  table = the Table view panel (phone: one panel) and the Present panel on the
  shared screen; after = Sessions → S11 panel → recap; ⌘K search for the wiki.
- **C6:** home = the Book home (Needs you list + campaign paragraph-cards);
  session = the session document (Schedule · Notes · Previously on) with the
  Contents sheet on phone; table = Table mode's **player face** on the phone
  and the **shared-screen face** on the desktop frame; after = Sessions →
  S11 as prose at reading width, the wiki article as a reading column.
- **C7:** home = campaign timeline heads; session = S12's card expanded on
  the timeline (player version); table = the now card full screen (phone) and
  on the TV; after = scroll to S11 → recap; the index → Halloran.

---

**Amendment (2026-09-07, owner's decision):** the players' review page no longer
carries the in-person material. Its `table` surface shows the phone frame only,
and the in-person note and question are gone. The shared-screen frame each
player fragment still contains is shown on the **GMs'** page instead, as a
seventh section per concept, so GMs give the feedback on it. The fragments are
unchanged; `assemble_audience.py` does the split.
