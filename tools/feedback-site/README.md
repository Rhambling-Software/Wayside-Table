# Wayside Table redesign feedback site

A small, self-hosted site for collecting feedback from beta testers. It began
as the v4.4.0 design review (#361, #362, #535). It has round one's players' and
GMs' concept pages with a short form under each concept, round two's two
full-scale mockups with a much shorter reaction form, a page for rating the
name generator and a page for rating the "Fill it in" company recipes. It also
has an admin readout and a JSON-file store. It exists because the beta testers
don't have claude.ai accounts and so can't open the review artifacts. It isn't
part of Wayside Table and shares nothing with it.

Round one asked people to rate eight wireframe concepts, and most didn't finish
because the wireframes were too abstract. Round two replaces them with two
complete-screen mockups and five questions, instead of eight ratings plus four
essay questions. Round one's data and pages are unchanged and still work. The
site stores, validates and reads back the two rounds separately.

## Run it

```sh
cd tools/feedback-site
cp .env.example .env
# fill SHARE_KEY and ADMIN_KEY, each from: openssl rand -hex 16
docker compose up -d --build
curl -s http://localhost:18090/health   # → ok
```

Then send testers the link with the share key on it:

- round two (send this one, it's the active round): `https://<host>/mockups?k=<SHARE_KEY>`
- players (round one): `https://<host>/players?k=<SHARE_KEY>`
- GMs (round one): `https://<host>/gms?k=<SHARE_KEY>`
- names (the name generator, #1257): `https://<host>/names?k=<SHARE_KEY>`
- companies (the "fill it in" recipes, #1328): `https://<host>/companies?k=<SHARE_KEY>`
- or the front page, which passes the key on to whichever page they pick: `https://<host>/?k=<SHARE_KEY>`

The page keeps the key on the tester's device after the first visit and strips it from the address bar. Without a key the page still renders, but it can't save and offers "Copy my answers" instead.

**To send the link to a different group of people**, such as outside reviewers, without mixing their answers with your own group's, add a labelled key to `.env`, as `SHARE_KEYS=external:<openssl rand -hex 16>` (comma-separate more than one). Recreate the container, and send them the same URL with that key instead. The server records the label of the key that saved each response, not the page, so nobody can relabel their own answers. Responses through `SHARE_KEY`, including every one saved before labels existed, read as `group`. Removing a labelled key later turns that one link off without touching the others.

The two round-two mockups themselves need **no key at all**. They're static pages at `/mockups/a` and `/mockups/b`, meant to be opened in their own tab by anyone the link reaches, including people outside the project. The CSP's `frame-ancestors 'none'` means they can never be iframed. Only *saving* the reaction form needs the share key, as in round one.

## Read the answers

- **In a browser:** `https://<host>/admin`, paste the admin key. Round one:
  ratings by concept (count, average, distribution, top-two picks), a filter
  by audience, every response in full. Round two: A-vs-B preference counts,
  the three ratings per mockup (count, average, distribution), and every
  response in full, in its own section so it never mixes with round one's
  view. A link filter above both sections narrows everything to one link
  (`group`, `external`, …), and each response carries its link as a badge.
  One CSV download covers both rounds (see below).
- **From a shell on the host:** every response is one file in the volume.

  ```sh
  docker compose exec feedback sh -c 'cat /data/*.json'
  # round two only:
  docker compose exec feedback sh -c 'cat /data/round2-*.json'
  ```

- **Over the API:** `GET /api/responses` or `GET /api/export.csv` with the
  header `X-Admin-Key: <ADMIN_KEY>` (or `?key=` on the CSV link). Both rounds
  come back together, distinguished by the `audience` field
  (`players`/`gms`/`round2`); the CSV keeps round one's original columns in
  their original order and appends round two's columns
  (`choice`, `rating_a_find`, `rating_a_table`, `rating_a_wiki`,
  `rating_b_find`, `rating_b_table`, `rating_b_wiki`, `comment_a`,
  `comment_b`, `round2_change`, `round2_wiki`) at the end, then `source`, the
  link each response came through, last of all. A script or spreadsheet
  already reading round one by column position is unaffected.

## What it stores

One JSON file per respondent, `<audience>-<id>.json`. The id is minted by the
browser and kept in its localStorage so the same person can come back on the
same device and edit. No accounts, no cookies, no IP addresses. Writes are
rate-limited per client address, capped in size, and validated per audience.
An unknown rating key is rejected either way, but the allowed set differs:

- **`players` / `gms`** (round one): name, ratings 1–5 per concept
  (`C0`–`C7`), per-concept comments, up to two top picks, four answers.
- **`round2`** (round two): name, `choice` (`a`, `b`, or `both`; the one
  required pick alongside the name), ratings 1–5 for `a_find`, `a_table`,
  `b_find`, `b_table` (*"I could find what I needed"* / *"I would want to use
  this at the table"*, once per mockup) and for each mockup's wiki (`a_wiki`,
  `b_wiki`), one comment per mockup (`a`, `b`), one free-text answer (`change`)
  for "if you could change one thing, what?" and one about the wiki (`wiki`).
  Everything but the name and `choice` is optional.

## Names

`/names` (#1257) is a rating page for the built-in name generator, which is
plain word lists and rules with no AI. A tester draws sets of 12 names in
one style (the ids are in `static/name-styles.js`), marks each name
👍 (sounds right) or 👎 (sounds wrong), and leaves a note per style. The
generator is a straight port of the prototype, running in the browser; the page
needs no key to open or to draw, and only saving is gated by the share key, as
on the other pages.

- **The link to send:** `https://<host>/names?k=<SHARE_KEY>` (or a labelled key
  from `SHARE_KEYS`, to tell a group apart). Under the proxy that is
  `https://questboard-dev.rhoving.com/feedback/names?k=<key>`.
- **What it stores:** one file per rater, `names-<id>.json`, written by
  `PUT /api/responses/names/<id>` and saved automatically about 1.5 seconds
  after a change. Shape: `{name, votes: [{style, name, vote}], notes: {style: text}}`
  with `name` required (up to 120 characters), at most 3000 votes, `vote` one of
  `up`/`down`, each `(style, name)` once, and notes of up to 2000 characters per
  style. Anything else is a 422. The server adds `source` (the label of the
  key used), `id`, `firstSeenAt` and `receivedAt`. The rater's id lives in the
  browser's localStorage, so coming back on the same device keeps editing the
  same document.
- **How to read results:** the "Names" sections at the bottom of `/admin`
  (honouring the link filter) show, per style, each name's 👍 and 👎 counts
  sorted by net score then name, then every rater's notes per style. The raw
  documents are in `GET /api/responses` (`audience` is `names`) and in
  `/data/names-*.json`. They are deliberately **not** in the CSV export, whose
  columns are unchanged.

## People names

`/names-people` (#1376) is the rating round for gendered names: the names
Wayside Table's own generator makes for each of the 17 person styles, in three
columns, "Reads feminine", "Reads masculine" and "Reads either way". Unlike
`/names`, nothing is generated in the browser: `static/names-people.js` is
written by `scripts/export_people_names.py` from `webapp/backend/app/names`
(a backend test fails if it is stale), so what is rated is exactly what Wayside
Table makes. Each reading is drawn with its family word, so Northmarch shows
-sdottir, -sson and -sbur.

- **The link to send:** `https://<host>/names-people?k=<SHARE_KEY>`; under the
  proxy, `https://questboard-dev.rhoving.com/feedback/names-people?k=<key>`.
- **What it stores:** the same names document as `/names` (same rater id, same
  route): a mark under `<style>-feminine`, `<style>-masculine` or
  `<style>-either`, and a note under `<style>-people`. Each page loads and
  re-sends the other's marks.
- **How to read results:** the Name sampler tab of `/admin` has a tab per style
  and reading ("Human: Hearthland · reads feminine").

## Companies

`/companies` (#1328, slice 1 of "Fill it in") is a rating page for the company
recipes that fill in a Business page offline. A tester picks a trade and a
size (or "Surprise me" and "Any"), rolls a company, and marks the **trade** 👍
(rings true) or 👎 (doesn't), with an optional note. The recipes are data, in
`static/fill-data.js` (jobs first: every job once, with the trades it works in;
a trade says its sizes, headcount, who runs it and which jobs it must have), and
the roller is `static/fill-engine.js`. People's and places' names come from the
names page's own generators, which now live in `static/name-engine.js` so both
pages share them. Nothing here reaches Wayside Table until the owner has rated it.

- **The link to send:** `https://<host>/companies?k=<SHARE_KEY>` (or a labelled
  key from `SHARE_KEYS`).
- **What it stores:** one file per rater, `companies-<id>.json`, written by
  `PUT /api/responses/companies/<id>`. Shape: `{name, marks: {trade: "up"|"down"},
  notes: {trade: text}}`, with `name` required, trades from the 23 ids in
  `COMPANY_TRADES` (`tests/test_companies.py` checks they match `fill-data.js`),
  notes up to 2000 characters. Anything else is a 422. The server adds `source`,
  `id`, `firstSeenAt` and `receivedAt`, as for names.
- **How to read results:** the "Company roller" tab of `/admin` (honouring the
  link filter) shows who has rated and, per trade, the 👍 and 👎 counts and every
  note. `GET /api/export-companies.csv` (admin key) has one row per trade marked or
  noted. The documents are left out of the round CSV, whose columns are unchanged.
- **Tests:** `tests/test_companies.py` covers the store; it also runs
  `tests/fill_engine_check.js` in node, which rolls every trade at every size it
  comes in 2,000 times (required jobs, headcount, no repeated trait, the
  company's name agreeing with the rolled owner, kin sharing the surname and no
  one else, the place suiting the trade, magic off leaving the magic trade out)
  and checks every suggested fact has a table, a page link or free text. Needs
  `node` on the path (CI has it; a machine without it skips those tests).

## Exposing it

It's reached at **`https://questboard-dev.rhoving.com/feedback/`**. A Caddy `handle_path /feedback/*` on the dev hostname strips the prefix and proxies to this container, so the app itself serves at its root. The pages
derive their base path from the address they are served at, so the same build
works at a root or under a prefix.


The container listens on 8000 and publishes `FEEDBACK_PORT` (18090 by
default) on the host. Put it behind the usual reverse proxy with TLS; on this
project's infrastructure that is one entry in `caddy-ansible`'s site list
pointing a hostname at `<docker host>:18090`. The app sends a strict
Content-Security-Policy (self plus Google Fonts).

Saves are limited to 60 a minute for each address. Set `FORWARDED_ALLOW_IPS` in
`.env` to the reverse proxy's address, as this container sees it, so each
visitor counts separately. Without it the headers are ignored and everyone
behind the proxy shares one count. Never set it to `*`: anyone who can reach the
port could then choose the address they are counted under.

## The prototype area

The redesign proper lives under `/prototype`, alongside round two, sharing
nothing with it. Like `/mockups`, none of it needs a key. These are static
review pages, and only the reaction form's write endpoint needs one.

- `/prototype`: a short landing page explaining the area, linking to the
  look switcher below.
- `/prototype/look`: the three look directions for Design A (color, icons,
  type, shape), side by side with a switcher for look, theme and a contrast
  panel that computes WCAG ratios live from the CSS. See
  `docs/design/redesign-surfaces/look/DIRECTIONS.md` for what the three
  directions are and why.
- `/prototype/shared/{name}`: static assets for the pages above (`.css`,
  `.js`, `.svg`, `.json` only; the file must exist directly inside
  `static/prototype/shared/`). One route rather than one per file, because
  this folder grows as the redesign does, unlike `/mockups/shared/`, which
  is frozen at round two's two files.

## Rebuilding the pages

`static/players.html` and `static/gms.html` are generated from the design
sources under `docs/design/v4.4.0-concepts/` by
`assemble_audience.py <players|gms> --target self`, which swaps in the
fetch-based save script. Do not edit the built pages by hand.

`static/mockups.html` (the round-two landing page, at `/mockups`) is
hand-written, not generated. The two mockups themselves live at
`static/mockups/a-book-and-table.html` and `static/mockups/b-session-first.html`,
with `static/mockups/shared/kit.css` and `static/mockups/shared/data.js`
shared between them via relative links. That's why they're served at
`/mockups/a` and `/mockups/b` (no trailing slash): the relative path
`shared/kit.css` only resolves to `/mockups/shared/kit.css` from there.

## Tests

CI runs these on every push and pull request (the "Feedback site tests" step of the "Quick checks" job).
To run them yourself:

```sh
cd tools/feedback-site
docker run --rm -v "$PWD:/app" -w /app python:3.12-slim \
  sh -c "pip install -q -r requirements-dev.txt && python -m pytest -q"
```

`requirements.txt` holds the pinned runtime versions and is what the image
installs; `requirements-dev.txt` adds pytest and httpx on top. Installing
unpinned here would mean CI, the image and a local run were three different
environments, which is how #673 shipped a lane page with no route.

Covers: a round-one document (as already on disk in production) still loads
and exports; a round-one write still succeeds; a round-two write with a valid
share key succeeds and reads back; the same write without the key is refused;
a round-two write missing the required `choice` is refused; a rating key from
the wrong audience (a round-one concept key sent as `round2`, or vice versa)
is rejected; and `/mockups`, `/mockups/a`, `/mockups/b`, and the two shared
assets answer GET and HEAD with no key.

Also, for the prototype area: every `static/prototype/*.html` answers at its
route and every file in `static/prototype/shared/` is reachable. Both checks are derived
from the folder rather than a list, so adding a page without its route fails
here instead of 404ing in front of a reviewer. Plus the path-traversal and
name-whitelist cases on `/prototype/shared/{name}`.
