# Surface summaries: instructions for header writers (#657)

The catalogue lists every feature of Quest Board under the surface it belongs to. Each surface
also needs a **short summary at its top**, so whoever draws its mockup knows the essentials
before reading its rows.

You are given the draft catalogue, or a chunk of it. Each `### ID · Name` section holds
that surface's feature rows. Write one summary per surface in your chunk.

## Format

Write to your output file, one block per surface, in chunk order, exactly like this:

```
### CAMP-8
- **Who:** every member reads it; GM and owner get inline controls (add, remove, make GM, transfer).
- **Devices:** phone and desktop; players mostly check it on a phone.
- **Reached from:** Contents → Members & characters; a name in "Are you in?"; Settings → Ownership.
- **In Design A:** not drawn (A reduces members to one row in Settings; #656 gap 4 makes this its own surface).
- **States to mock:** one member (new campaign); many members with several characters each; pending approval requests; an unlinked member without an account; a player viewing (no controls).
- **Opens:** remove member (confirm), erase member recordings (typed name), transfer ownership (offer and accept), character form.
- **Watch for:** heard-as aliases and pronouns sit on the character form today; the owner badge is separate from GM.
```

Rules:
- **Base every statement on the rows under that surface** (including "Also shown or reached
  here"), on the Design A facts below, and on the ledgers' "Notes for the designer" sections.
  Do not invent features.
- **"States to mock"** is the most important line. List the concrete states a mockup must draw:
  - empty / loading / error
  - every lifecycle stage
  - every role variant (player, GM, owner, admin, signed out)
  - phone versus desktop where they differ
  - long or many items
  - in progress / stale

  Pull them from the rows' "States, variants, notes" column.
- **"Opens"** lists the dialogs, menus, sheets and drawers the surface launches. Write "nothing"
  if none.
- **"Watch for"** holds 1–3 things easy to lose or get wrong in a redesign, taken from the rows
  or the designer notes. Omit the line if there is nothing real.
- **For a surface with no rows,** still write the block from the skeleton's Today and Notes,
  and say plainly that nothing is placed on it yet and why (e.g. "introduced by Design A; no
  feature exists yet").
- Each block is **at most 8 bullet lines**, plain English, no marketing tone, and no
  "seamless" or "robust".
- Refer to other surfaces by ID (e.g. "see SESS-4").

## Design A facts (the redesign's base)

**Shell:**
- Desktop app bar: brand, breadcrumb, (bell #655), identity disc opening the account menu (#656).
- Phone app bar: brand, page title, a "Contents" button opening a sheet.
- The Contents is a left rail on desktop and a bottom sheet on phone.
  - **Home Contents:** Home, Needs you, the campaigns list (it is the campaign switcher), You (Profile, Help).
  - **Campaign Contents:** This week, Sessions, Highlights, Storyline, Analytics, Settings; group "The wiki" (Front page & search, People, Places, Groups, Things, Events, Lore, Quests, The map, The party, Handouts, Rules, Wiki health for GMs); GM group "Running it" (Prep · Session n, Suggested wiki updates); "← All campaigns".
  - **Additions accepted in #656:** Members & characters (all members), Discussions (#654), Table rules & safety (#121 proposal).
- A live-session bar appears on campaign pages while a session is in progress.

**Screens drawn in the mockup:**
1. Home: Needs you, and campaign cards with This week / Last time and a recap line.
2. This week: next session, "Are you in?" with roster and count, time, Add to calendar, Still needed, GM prep card, "Open the table", Last time.
3. At the table (Table mode, dark):
   - **GM desktop face:** recording bar, spotlight card, shelf card grid, look-up box with a peek card (article and stat block), quick note, who's here.
   - **Player phone face:** revealed cards, look-up, my notes, who's here.
4. After the session: recap, "What happened" event log with filters, quotes, attendance, loot & XP, recording facts, GM wiki card, next.
5. GM prep (desktop, GM only): where we left it, what I want, beats, generated, rules & bestiary, shelf, generation history. A margin of 7 tool drawers: Story arcs, Quests, NPCs, Names, At the table, Rules & bestiary, Wiki.
6. Wiki front page: search, where the party is, recently revealed or updated, people met, browse by group, GM "Waiting for you" (suggestions preview, #656 gap 6), wiki health fold.
7. An article: head, body with GM blocks, relationships, appearances, mentioned in, timeline, facts sidebar with stat block, "Edit this page", GM "See it as" toggle.
8. Editing: split source and preview on desktop, one section on phone; states for typing a link, someone else saved, and editing one section.
9. The map.
10. The party: what we carry, who has been in it, handouts, where we stand (reputation).
11. A quest and the quest log, with rumours awaiting the GM.

**Coded in the mockup but not drawn:** Sessions, Highlights, Storyline, Analytics, Settings (a placeholder), a new-article stub.

**Not drawn at all:** sign in, join, help, profile, admin, draft review, voting, GM review mode, shared screen, recording source.

**Accepted shell decisions (#656):**
1. Account menu.
2. Bell.
3. Settings in sections.
4. Members & characters visible to all.
5. Articles get Read · Talk · History tabs plus a More menu; sessions get a Talk tab.
6. Suggested wiki updates keeps its own page.

**Designer notes:** each ledger ends with "## Notes for the designer". The ledgers are in `../ledgers/`: `ledger-SH.md`, `ledger-CA.md`, `ledger-SE.md`, `ledger-TB.md`, `ledger-PR.md`, `ledger-WK.md`, `ledger-AD.md`, `ledger-EX.md`, `ledger-API.md`, `ledger-IS.md`. Read the notes sections of the ledgers relevant to your chunk.
