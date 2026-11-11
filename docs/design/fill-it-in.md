# Fill it in, slice 2: the engine in Quest Board, the editor's dice, the company (v4.8.0)

The build contract for #1328, slice 2. The decisions: D327 (one mechanism for every
page type), D328 (one level deep, listed before saving), D329 (the company template:
the owner's trades and jobs), D346 (neutral family names until names have gender,
#1376). The drawing: `tools/feedback-site/static/prototype/lane6k.html`
(`editor`, `bundle`, `company`; `names`, `table` and `tables` are later slices or
review notes). The recipes were rated by the owner on the feedback site (all 8 rated
trades up, 2026-11-09); the one note is D346.

**In this slice:** the first way in (Q222): the wiki editor's die on each empty
suggested fact, "Roll the rest", the draft bundle, and the company template.
**Later slices:** "Make it a page" from the name generator (lane 6k `names`), the
table and Prep quick NPC as a shelf card (lane 6k `table`), and gendered names
(#1376). Stat blocks for rolled people stay out (Q225).

## What exists today (read from the code, 2026-11-09)

- **The recipes and the company engine** live on the feedback site:
  `tools/feedback-site/static/fill-data.js` (23 trades, the jobs list, relations,
  traits, secrets, wants, fears, rumours, and `FACT_VALUES` tables for 12 page
  types) and `fill-engine.js` (`roll(opts)` for a whole company, `eligibleJobs`,
  `personStyles`, `nearlySame`). Rolled 136,750 times by
  `tests/fill_engine_check.js` with 0 failures after this slice's data fixes.
- **The engine rolls whole companies only.** `FACT_VALUES` holds a table per
  value fact (npc Role, Status; settlement Size, Population, Known for; business
  Trade, Prices, Hours; and 9 more page types), and `FACT_NOT_TABLES` lists the
  19 facts that are another page (Home, Allegiances, Owner, Staff, Ruler, ...)
  and the free ones. **No JS code rolls a single fact from those tables yet.**
  The port adds that function; it is small (a weighted pick, `dependsOn`).
- **The names are already ported** (#1257): `app/names/` (`generate(style, n,
  rng=, exclude=, place=)`, 44 styles, `styles_for_kind`), tested on properties
  (fixed seed gives the same set, clean draws, set rules), not by running the JS.
- **Facts on a page** (#1279): `lore_entries.sidebar_fields` rows
  `{id, label, value, visibility | audience, related_entry_id, start_session_id,
  end_session_id}` (`LoreSidebarFieldInput` in `routers/campaigns.py`). **A fact
  that is another page links by `related_entry_id`**, checked to be in the
  campaign by `_normalise_sidebar_fields`; the value holds the page's title.
  `wiki_facts.list_for(system, entry_type)` gives the suggested facts per
  system (`suggested_facts.json`); known values (D320) are computed per reader
  and never stored.
- **Making a page:** `POST /api/campaigns/{id}/lore` → `lore_service.create_lore_entry`.
  The route checks `wiki_edit.create_right` (a GM always; a player only where
  the campaign lets players suggest, and then as a proposal), settles a name
  another page already has (D72, `_settle_name`, a 409 the writer answers), and
  the service **commits by itself** and then queues the AI one-line summary
  (`enqueue_lore_entry_summary`). `wiki_links.index_page` parses links from the
  **body** only.
- **The editor:** `webapp/frontend/src/pages/wiki/Editor.jsx` and
  `EditorParts.jsx` hold the facts editor (#1279) where the dice go.

## Pieces

| Piece | Where |
|---|---|
| The recipes, ported word for word | `webapp/backend/app/fill/data.py` (generated from `fill-data.js`, see "The port") |
| The engine | `webapp/backend/app/fill/engine.py`: `roll_company`, `roll_fact`, `roll_page` |
| Rolling (stateless) and saving a bundle | `webapp/backend/app/services/fill_service.py`, routes in `routers/campaigns.py` beside the wiki routes |
| The editor's dice, Roll the rest, the bundle list, the company questions | `webapp/frontend/src/pages/wiki/` (Editor, EditorParts, a new `FillBundle.jsx`), `src/api/fill.js` |

No new table and **no migration**: a roll is stateless and the draft lives in the
editor until Save, as the drawing says ("Discard leaves nothing behind").

## Where the engine runs: the server

Python, beside `app/names`, for four reasons:
- **One engine:** later slices (Prep's quick NPC, "Make it a page") and v5.0's
  Foundry push read rolled pages server-side.
- **The names it needs are already there** (`app/names`), so there's no second
  copy of 44 styles in the browser.
- **It's testable at volume** in pytest, like `fill_engine_check.js`.
- **The browser never decides what is saved:** the save route re-checks every
  page it is sent, whatever the client did.

The cost is a round trip per die press. That's fine: a roll is pure CPU, no
database read except the campaign's system and, for "one you have", a page list.

## The port

- **Data:** `fill-data.js` is the source of truth until Fill it in leaves the
  feedback site. `scripts/port_fill_data.py` reads it (via `node -e` printing
  `JSON.stringify(window.QB_FILL)`) and writes `app/fill/fill_data.json`, which is
  committed. `app/fill/data.py` loads the JSON. A test re-runs the export when node is
  present and fails if the committed JSON differs (in the spirit of
  `tools/feedback-site/tests/test_names.py`, which holds the server's style list to
  the page's), so the two can't drift.
  Word for word: no text is retyped.
- **Engine:** a line-by-line port of `fill-engine.js` `roll()` (people, kin, in-laws,
  traits without repeats, the name pattern with the D346 family-name rule, the
  what-it-does lines with `nearly_same`, secret, want, fear and rumours, the
  location), using `app.names.generate` for names and one `random.Random` passed in
  (the names port's pattern), so a fixed seed gives a fixed company.
- **Parity:** not byte-identical randomness, since JS and Python RNGs differ. Instead
  `tests/fill/test_engine.py` runs every check `fill_engine_check.js` runs, over
  every trade at every size, 300 rolls each in CI (2,000 locally with an env var):
  required jobs, headcount, eligible jobs, max per job, no repeated trait or name,
  the name carries the owner, blood kin share the surname, in-laws don't, a family
  name only with blood kin, no gendered family name, the place suits the trade, no
  unfilled slot, the line counts, and the two lines not nearly the same. Plus:
  every job reached at least once, and magic switched off never yields the magic
  trade.

## The engine's calls

- `roll_fact(system, entry_type, label, *, rng, context) -> Rolled`: a value fact from
  `FACT_VALUES` (weights; `dependsOn` reads `context`, e.g. a settlement's
  Population from its Size), or, for a link fact, a **new page**
  `{entry_type, title, facts}` from the right generator (Home: a settlement;
  Allegiances: an organisation or business; Owner and Staff: an NPC; Ruler and Leader:
  an NPC; Notable places: a business or geography). Its own value facts are rolled
  **one level deep** (D328) and its own links stay empty. Free facts are never rolled.
- `roll_page(system, entry_type, *, rng, filled, known)` (Roll the rest): every
  suggested fact that is empty in `filled` and not a known value (D320: never rolled
  over) and is a table or link.
- `roll_company(*, size, trade, magic, styles, place, rng)`: the template. It returns
  the business page's facts (Trade, Owner, Staff, Location; Prices and Hours from
  their tables), its title, the what-it-does lines, and the people as new NPC
  pages (role, trait and relation as facts; a secret, want and fear on the owner;
  the two rumours). A location is either an existing page id the client passed, or a
  new settlement page.

## HTTP (errors `{"detail": "..."}`)

All under `/api/campaigns/{id}/wiki/fill`. Who may call: **the people who may make
pages** (`wiki_edit.create_right`). A GM always; a player only where the campaign
lets players suggest, and then Save makes **proposals** for the GMs' queue, exactly
as a hand-made page does. Rate limit (the existing limiter): 60 rolls a minute per
user, 10 saves.

`POST …/fill/roll` → 200. Stateless; nothing is written.
```json
// request
{ "entry_type": "npc", "fact": "Status" | null,   // null = Roll the rest
  "filled": { "Role": "Harbourmaster" },         // what the editor already has
  "context": { "title": "Brenna Hask" } }
// response
{ "facts": [ { "label": "Status", "value": "Alive", "kind": "value" },
             { "label": "Home", "kind": "page", "new": {"key": "n1", "entry_type": "settlement",
               "title": "Ickhurst", "facts": [{"label": "Size", "value": "Village"}]},
               "existing": [{"id": "uuid", "title": "Kettlebridge"}] } ] }
```
`existing` offers up to 8 of the campaign's pages of the fitting type that the
reader can see (the "One you have…" menu), never one they can't.

`POST …/fill/company` → 200. Stateless.
`{"size": "small|medium|large|null", "trade": "smithy|…|null", "location_id": "uuid|null"}`
(null means Surprise me). The response is the business page's draft
`{title, facts, does, pages: [...]}` in the same shape, its people and any new
place under `pages` with keys `p1…`.

`POST …/fill/save` → 201. **One transaction.**
```json
{ "page": { "id": "uuid | null", "entry_type": "business", "title": "Hask's Forge",
            "body": "…", "facts": [ {"label": "Owner", "page_key": "p1"},
                                    {"label": "Location", "related_entry_id": "uuid"},
                                    {"label": "Trade", "value": "Smithy"} ] },
  "pages": [ { "key": "p1", "entry_type": "npc", "title": "Hask Pennick", "body": "",
               "facts": [ {"label": "Role", "value": "Owner and smith"} ] } ] }
```
- **`page.id`** set means the editor's page already exists, so only its facts are
  written. Null means a new page from the editor; the editor's own Save then
  continues as today for the text.
- **`pages`** are the kept new pages (Dropped ones are simply not sent). Each fact
  that points at one uses `page_key`, and the server resolves keys to the new ids
  after a flush.
- **Limits:** at most 12 new pages per save, 40 facts per page, the title and value
  lengths of the existing schemas, and text through the wiki's own text checks. Every
  `related_entry_id` must be a page of this campaign the reader can see.
- **D72 name clashes:** checked for all titles before anything is written. A clash is
  a 409 `{"detail": "…", "clashes": [{"key": "p1", "title": "Hask Pennick",
  "existing_id": "uuid"}]}`. The editor then offers Roll again or Use the one
  you have for that row; it never silently renames.
- **Saving:** a new service `lore_service.create_lore_entries_draft(...)` that does
  what `create_lore_entry` does without committing, with the same audience default
  (D166, everyone at the table), `index_page(..., fresh=True)`, and the audit and
  appearance steps. The route commits once.
- **Summaries:** a rolled page's one-line summary is queued after the commit like a
  hand-made page's, but **only for a page with body text**. A rolled NPC with facts and
  no text has nothing to summarise (open question 2).
- **Response:** `{"page": {...LoreEntryResponse}, "made": [{"key": "p1", "id": "uuid",
  "title": "…"}]}`.

## UI (proposed strings, for wording review; the drawing's words where it has them)

**In the editor (WIKI-9):**
- A die on each empty, rollable suggested fact: the aria-label "Roll {fact}", or
  "Roll {fact}: a new page or one you have" for a link fact.
- A rolled value is marked "Rolled, not saved yet", with a "Roll again" button.
- A link fact shows "New: {title}" with the menu "One you have…".
- Above the facts: "Roll the rest". It never touches a known value (greyed, lane 6i) or
  a filled one.
- When nothing is rollable, the die is absent (D36). Only on a page type and system
  that has tables.

**Before saving (the bundle):**
- "This will also make", then per row "{title} {Type} · for {fact}" with Keep and
  Drop (aria-labels "Keep {title}", "Drop {title}").
- "Each gets its own values rolled. Their own links stay empty until you fill them in."
- Save reads "Save, and make 1 page" or "Save, and make {n} pages"; Discard reads
  "Discard leaves nothing behind."
- Dropping a row empties the fact that pointed at it.
- A clash: "{title} is already a page." with "Roll again" and "Use the one you have".

**The company (a Business page):**
- "Size": Small, Medium, Large.
- "Trade": the 23 trades from the data, plus "Surprise me". Magic & enchantments only
  where the system sells magic (open question 3).
- "{die} Roll the company"; and "Fill it in myself", the drawing's way out.
- The result shows the name, "Business · {Size} · {Trade}", the what-it-does lines,
  "Owner and staff · {n}" or "Owner, manager and key people · {n}", one line per
  person ("{name} new {role} {trait}"), and "Location · {place} (one you have)" or
  "(new)".

**Errors:** "Couldn't roll that just now. Try again." (5xx), and the API's `detail`
for 4xx.

## Security

- **Campaign scope:** every query is scoped to the campaign, the `existing` offers
  and every `related_entry_id` are limited to pages the reader can see
  (`wiki_audience`), and the page type is allowlisted against `LoreType`.
- **The client's draft is not trusted:** Save re-validates every page against the
  existing create checks (lengths, the text checks, audience rules: a player can't
  set an audience). It doesn't check that values came from a roll; a GM may edit a
  rolled value before saving, as with any fact.
- **Caps:** 12 new pages per save, 40 facts per page, and the rate limits above.
- **Text:** everything rolled is plain text from the reviewed data; titles and
  values go through the same validators as hand-written ones, and nothing is
  rendered as HTML.
- **No AI:** no prompt reads a rolled page except through the existing summary path,
  which renders through `wiki_text` as today.

## The guards this touches

- **`tests/wiki/test_title_readers.py`:** the clash check and the `existing`
  offers read `LoreEntry.title`. Register them (a clash compares true titles, GM
  or not, as `_settle_name` does; the offers use `title_for(viewer)`).
- **`tests/wiki/test_body_readers.py`:** Save writes bodies and doesn't read them.
  If the summary-or-not check reads a body, it reads the request's text, not a
  stored body.
- **`tests/test_enqueue_off_loop.py`:** the summary enqueue goes through the existing
  helper. Don't name a new function `enqueue`.
- **Export ledger** (`tests/export/test_export_bin.py`): no new table, so no entry.
- **`tests/test_task_session_hygiene.py`:** no `AsyncSessionLocal` outside the
  allowed files.
- **Migration head:** unchanged.
- **CATALOGUE:** WIKI-9 rows for the dice, Roll the rest, the bundle and the company
  template, marked built in #1328.

## Tests

- **`tests/fill/test_data.py`:** the committed JSON equals the export of
  `fill-data.js` (when node is present; CI has it); 23 trades; no gendered family
  pattern; `inLaw` on the in-law relation.
- **`tests/fill/test_engine.py`:** every `fill_engine_check.js` check, ported (see
  "The port"); `roll_fact` for every table in `FACT_VALUES` (a value from its list,
  `dependsOn` honoured); link facts give a page of the right type, one level deep;
  `roll_page` never rolls a known or filled fact; a fixed seed is repeatable.
- **`tests/fill/test_routes.py`:**
  - auth: GM, player in a "players suggest" campaign (proposals), player where GMs
    write (403), non-member (404 or 403 as the wiki does);
  - `existing` offers only visible pages;
  - Save: one transaction (a failure in the 3rd page leaves nothing), keys resolved
    to ids, `related_entry_id` set on the facts, a clash returns 409 with the
    clashing keys, caps enforced, a summary queued only for pages with text.
- **Frontend (vitest):**
  - the die shown or absent;
  - Roll, then Roll again;
  - Roll the rest skipping known and filled facts;
  - Keep and Drop emptying the pointing fact;
  - Save's label count;
  - Discard leaving nothing;
  - the clash row's two choices;
  - the company questions with Surprise me;
  - accessibility names and the 390 px layout.

## Open questions for the owner

**Answered 2026-11-09:** all four as recommended (D347 name styles, D348 summaries, D349 magic, D350 where things go). The backend is built to them (`app/fill/policy.py`).

1. **Name styles for rolled people.** Recommended: from the campaign's game system,
   for pf2e the human styles plus the core ancestries in rough proportion. A "names
   for this campaign" setting is a later, small addition (#1328's comment
   mentioned it). Alternatively, ask the styles on the company form each time.
2. **Should a rolled page get the AI one-line summary?** Recommended: only when it has
   body text (a rolled NPC is facts, not text). Alternatively, always, as a
   hand-made page, which costs one AI call per rolled page.
3. **Magic & enchantments.** Recommended: offered where the system sells magic (pf2e,
   dnd5e), with a per-campaign "low magic" switch later. Alternatively, a checkbox on
   the company form now.
4. **Where a business's what-it-does lines and the owner's secret, want, fear and the
   rumours go.** Recommended:
   - what it does goes in the business page's text;
   - the secret goes in a `:::gm` block on the owner's page;
   - want and fear are facts on the owner (GMs only);
   - the rumours go in a `:::gm` block on the business page.

   Alternatively, everything visible to the table, for the GM to hide.

## Not in this slice

"Make it a page" from the name generator, the table and Prep quick NPC, gendered names
(#1376), a campaign setting for name styles or magic, menus, cargo and shop stock
(Q226 "later"), and stat blocks for rolled people (Q225).
