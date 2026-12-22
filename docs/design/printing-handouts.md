# Printing a handout (#1554)

v5.4.0 "In-Person Tables" (D396). Drawn in lane 4 (`?only=print`): the printed
page, Print from a shown handout, and "Print tonight's handouts?". This file is
the contract between the backend and the frontend. Wording follows
`docs/design/wording/FRAMEWORK.md`.

## What prints

A handout prints **as the players saw it**: the reveal's frozen `title` and
`player_text`, and its kind ("Handout", "Stat block"). Nothing else of the card
or the page: no GM notes, no snapshot fields. The server builds the list from
the reveal rows, so nothing GM-only can reach paper through a print stylesheet.
Reveals carry no image today, so a printed handout is text only.

One handout per sheet, black on white, with "{campaign} · Session {n}" at the
foot. A reveal that was taken back doesn't print.

## API (GM only: `get_session_for_gm`; errors `{"detail": ...}`)

`GET /api/sessions/{id}/handouts/print`
- `?reveal=<uuid>` (repeatable): those reveals of this session, in the order
  they were shown. A reveal of another session, or taken back, is left out.
- no `reveal`: every reveal of the session that wasn't taken back, in order.
- `?card=<uuid>`: one card on this session's shelf that hasn't been shown yet,
  from its player layer (`shelf_cards.player_text`, and its title). 409 "There's
  nothing for the players to see on this card yet." when it has no player text.

Answer: `{campaign_name, session_number, session_title, handouts: [{id, kind,
title, player_text}]}` (`session_number` may be null). 404 when nothing
matches.

## Frontend

- Route `/sessions/:id/print` (signed in, GM; no app chrome), reading the same
  query (`reveal`, `card`, or nothing for all). Screen view: a toolbar with
  **Print** and **Close**, then the pages as they'll print. `@media print`:
  white page, black text, the toolbar hidden, `break-after: page` between
  handouts. It calls `window.print()` once, when loaded.
- **Print** in a shown handout's window ("Shown at the table" on the session
  page, and the Shown strip at the table): opens the print route for that
  reveal in a new tab.
- **Print** on a shelf card's menu at the table (cards with player text).
- After play, "Shown at the table" offers **Print tonight's handouts** when it
  lists 2 or more, behind the drawn confirmation ("Print tonight's handouts?",
  "{n} handouts, one per page: …. Only what the players were shown is
  printed.", **Print {n} handouts**).
