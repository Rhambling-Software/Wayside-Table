# Turns (#1553) and lines and veils on the shared screen (#1555)

v5.4.0 "In-Person Tables". Decisions D398–D401. Drawn in lane 4: `?only=turns`
and `?only=safetyroom` (the "table's own words" field there is dropped, D400).
Builds on the shared screen (#1552, `docs/design/shared-screen.md`). This file
is the contract between the backend, the Foundry module and the frontend.
Wording follows `docs/design/wording/FRAMEWORK.md`.

## Turns

One fight at a time per session. The GM keeps it in Wayside Table, or, while the
session's connected Foundry world is running a combat, Foundry does (D398).

### Data (one migration with #1555's column, revising `f1552a1b2c3d`)

`session_fights`: `id` UUID PK; `session_id` FK sessions ON DELETE CASCADE,
unique; `source` TEXT CHECK `quest_board`/`foundry`; `foundry_combat_id` TEXT
NULL; `round` INT NOT NULL DEFAULT 1; `current` TEXT NULL (an entry id);
`entries` JSONB NOT NULL DEFAULT `[]` — `[{id, name, initiative (number or
null), hidden (bool), kind ("character"|"creature"|"name"), character_id?,
name_hidden? (bool, a Foundry fight only)}]`,
kept in turn order (highest initiative first; ties keep their order);
`started_at`, `updated_at`. A row exists only while a fight runs; ending it
deletes the row.

### API

| Method and path | Who | Body | Answer |
|---|---|---|---|
| `GET /api/sessions/{id}/turns` | member | | `Fight` or `{active: false}` |
| `POST /api/sessions/{id}/turns` | GM | `{}` | 201 `Fight` — starts a fight with the party's active characters (initiative empty) |
| `PUT /api/sessions/{id}/turns` | GM | `{entries, round, current, expected_updated_at?}` | `Fight` — add, remove, rename, set initiative, hide or show, reorder |
| `POST /api/sessions/{id}/turns/next` | GM | | `Fight` — next entry; after the last, round + 1 and back to the first |
| `DELETE /api/sessions/{id}/turns` | GM | | 204 — ends the fight |

`Fight` = `{active: true, source, round, current, entries}`. For a player,
entries that are `hidden` are left out (D399), and so is `current` when it
points at one. An entry with `name_hidden` keeps its place and is named "A
creature" for a player and on the shared screen (D366); only the GM gets the
real name and the flag, and `updated_at`. `PUT` replaces the whole fight, so the
page sends the `updated_at` it last saw as `expected_updated_at`; a fight changed
since answers 409 and the page reads it again and repeats its one edit (#1640).
While `source = foundry`, the write routes answer 409 "Foundry
is running this fight. Change it in Foundry."

Starting and changing a fight need a confirmed or in-progress session. Ending one
works whatever the session's status. A session that completes or is cancelled
ends its fight. Disconnecting the Foundry world ends the fights it was running,
and a Foundry fight can be ended here when no world is connected (#1640).

### Foundry (the module, `webapp/backend/app/foundry/module`)

The module reports the active scene's combat to Wayside Table as a play event,
the way it reports other events: on `createCombat`, `updateCombat`,
`updateCombatant`, `createCombatant`, `deleteCombatant` and `deleteCombat`,
debounced, only by the holder (as the other reports are). Payload
`{combat_id, round, turn, combatants: [{id, name, initiative, hidden,
name_hidden, defeated}]}` in turn order; `deleteCombat` (or a combat with no combatants)
ends it. The backend writes it into `session_fights` with `source = foundry`
for the session being played, replacing a Wayside Table fight. When Foundry's
combat ends, the fight row is deleted. `hidden` is Foundry's combatant
`hidden`; `name_hidden` is true when the token's name setting keeps its name
from the players, and a change to a token's name or that setting reports again.
Each new `// CHECK:` Foundry API use is listed in the module.

### Screens

- **The GM's table bar:** **Turns** opens the drawn panel (round, current,
  initiative fields, Hidden/Shown per creature, Add from the shelf, Add a name,
  Next turn as the primary, End the fight). While Foundry runs the fight the
  panel is read only with "Foundry is running this fight."
- **The players' Table view:** one line, "Round 3 · Ossian Vale's turn",
  "Next: Wren Halloway" (hidden entries skipped).
- **The shared screen:** `GET /api/screens/me` gains `turns: {round, current,
  next: [names]} | null` (names only, hidden left out). While a fight runs and
  nothing is being shown, the screen shows the drawn turns face; when a reveal
  is showing, a one-line turn strip sits at the bottom.

## Lines and veils on the shared screen (#1555)

- `sessions.screen_lines_shown_at` TIMESTAMPTZ NULL (same migration).
- `POST /api/sessions/{id}/screens/lines` (GM) puts them up; `DELETE` takes
  them down. 409 while no screen is paired.
- `GET /api/screens/me` gains `lines: {lines: [..], veils: [..]} | null`: the
  campaign's lines and veils from Table rules & safety, only while shown.
  While shown they take the screen, over a reveal and turns.
- The GM's table bar: **Show lines and veils** / **Take them down**, only
  while a screen is paired.
- No "stop a scene without a device" field (D400).

## A break on the shared screen (#1555)

- `sessions.break_started_at` TIMESTAMPTZ NULL (`f1555a1b2c3d`).
- `POST /api/sessions/{id}/break` (GM) starts one, `DELETE` ends it. 409
  unless the session is confirmed or being played. Starting the recording, from
  Wayside Table or with `/record start`, ends it too.
- `GET /api/screens/me` gains `paused: true | false`. It is true while the
  break is the newest thing the GM did: a card, or the lines and veils, put up
  during a break is shown, because the GM asked for it.
- The screen says **Paused for a break**, "The GM starts the game again when
  everyone is back."
- The GM's table bar and phone face: **Pause for a break** beside "Stop and end
  the session" while recording (it stops the recording, as before). With nothing
  recording it is there only while a screen is paired. On a break it is **End
  the break**.
- Nobody else needs a device: a player says "can we stop?" and the GM presses it.
