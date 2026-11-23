# The play record from Foundry (v5.0.0, #1382 phase A)

What happened in Foundry during a recorded session, kept beside the recording:
rolls, attacks, spells, saves, initiative, combat rounds and turns, typed chat,
and bookmarks. Phase A builds capture, storage, the session timeline and the
summariser's use of it (#1382 items 1–3, 13, 16). Everything else in #1382 is
later. The connection is v5.0's (`foundry-connection.md`, `foundry-push.md`).

Decided: D352 (#1382 accepted, travel excluded), D353 (a bookmark is a pivotal
moment: the events around it are essential, #607, and its quotes lead the
highlights), D354 (an actor's portrait becomes its page's picture by default,
later phase). **Answered 2026-11-13, all (a):** Q266–Q269 are D358 (typed chat), D359 (dice
versus transcript), D360 (who sees the timeline) and D361 (who bookmarks),
marked **[FR1]**–**[FR4]** below.

## Rules that hold everywhere

- **Only while a session is being played.** An event is kept only when the
  campaign has a session `in_progress` at the moment it arrives. Otherwise it
  is dropped and nothing is stored.
- **A name the players can't see is hidden, not the event (D366, Q274 (a)).** The
  speaker (its token, else its actor) and each resolved target are checked.
  An event that names a creature the players can't see (a hidden token, or one
  whose name they can't see, such as pf2e's unidentified creatures) stays
  `public`. The server builds two readings and stores both: the GM's, with the
  real name, and a public one with "a creature" in its place ("A creature's"
  where the speaker starts the line). Players, the "What the dice said" block,
  typed chat and the summariser read only the public one. Blind rolls and
  whispers stay `gm`, and so does the turn of a hidden token; a visible token
  whose name players can't see gets a public "A creature's turn (round N)".
- **A target that is the speaker is dropped** before any name check (pf2e puts
  the roller in `flags.pf2e.context.target.actor` on a save): it neither names
  nor hides the event. A token's UUID matches by token id; a plain actor UUID by
  actor id.
- **Only a message a person wrote is chat.** An adapter declares marker paths
  (pf2e: `flags.pf2e.appliedDamage`, and `flags.pf2e.context`, which with no
  roll is a game card); the module sends such an object as `true` and nothing
  more, and the adapter's `is_system_message` says so. The server never stores
  that message as `chat`. The generic adapter has no markers.
- **Audience is kept.** What Foundry showed only to the GMs (blind rolls,
  whispers to a GM, GM-only rolls) is GM-only in Quest Board. A whisper is
  `audience: gm`, and also readable on `GET /sessions/{id}/play` by the members
  who sent it or were sent it, through the Foundry users linked to them (D368,
  "Foundry users" below). A blind roll, and a whisper whose people are not
  linked, are the GMs' alone. A whisper never reaches the transcript or the
  summary, which read public events only.
- **Compact facts, never chat HTML.** The module sends what it read, typed and
  capped; the server re-checks it. Flavour text is stripped to plain text and
  cut to 300 characters.
- **System-specific reading lives on the server.** As with member sync, the
  server's adapter sends the module the paths it wants from each chat message
  (pf2e: `flags.pf2e.context.type`, `.outcome`, `.target.actor`, …). The module
  reads only those paths, and the adapter turns them into an event kind. A
  system without an adapter gets the generic reading: "a roll with a total".

## The clock

Events need to land on the recording's timeline to within about a second.
- **Recording t0 in UTC.** The bot already has one monotonic t0 per recording.
  It now also takes `time.time()` at the same moment, and sends it as `t0_utc`
  (epoch seconds, float) on the audio handoff (`POST /bot/sessions/{id}/audio`).
  The field is additive, so no `BOT_CONTRACT_VERSION` bump: an older bot omits
  it. The backend stores it as `sessions.recording_t0` (timestamptz, null). The
  bot and backend run on the same host, so their clocks agree.
- **Event time.** The server stamps each event when it arrives (`received_at`).
  For an event the module buffered while disconnected, the module sends its own
  `at` (ms since epoch) and the clock offset it last measured from the socket's
  ping and pong. The server then uses `at + offset` when that is within the
  session's span, and `received_at` otherwise. (The server's `ping` frame
  carries `t`, its clock in ms; the module's offset is `t` minus its own clock
  when the ping arrives, and rides on each `play` batch as `offset_ms`.)
- **Never the message's own time.** A chat message's `timestamp` is set by whoever
  created it, so a player (or a wrong clock) could place it anywhere; the module
  stamps every event with the holder's clock when the holder sees it.
- **Offset on the timeline** = event time − `recording_t0`, or − `started_at`
  when there is no t0 (an older bot, or a session played without recording).

## Data

One migration.

**`foundry_events`**
- `id` uuid pk; `campaign_id` fk `ON DELETE CASCADE`; `session_id` fk sessions
  `ON DELETE CASCADE` (indexed with `at`); `world_id` fk foundry_worlds
  `ON DELETE SET NULL`.
- `source_id` text: Foundry's message, combat or bookmark id plus a suffix for
  sub-events; unique `(session_id, source_id)`, so a re-sent event is a no-op.
- `at` timestamptz; `kind` text with CHECK `IN ('roll', 'attack', 'damage',
  'save', 'skill', 'spell', 'initiative', 'combat_start', 'combat_end',
  'round', 'turn', 'chat', 'bookmark')`.
- `audience` text, CHECK `IN ('public', 'gm')`.
- `actor_name`, `user_name` text, at most 100 characters each, both nullable.
- `summary` text, at most 300: the line a person reads ("Mira's Strike against
  the bandit: 24, a critical hit").
- `data` jsonb, at most 4 KiB: `{total, d20, outcome, target, damage_type,
  round, turn, text}`, only the keys that apply.
- `public_summary`, `public_actor_name` text and `public_data` jsonb, all null
  unless the event names a creature the players can't see (D366): what a
  player, the dice block and typed chat read instead of `summary`,
  `actor_name` and `data`. Null `public_summary` means the plain columns are
  the public reading. Migration `c8005a1b2c3d`; its downgrade marks such rows
  `gm` before dropping the columns.
- **`sessions.recording_t0`** timestamptz null.

Members' erasure (D94) removes their `chat` events' text with their recordings;
rolls are game data and stay, words typed on them included (D364, Q272 (b)).
A chat event keeps its speaking actor's Foundry id (`actor_document_id`, at most 64 characters), and its author's Foundry user id (`author_user_id`). Erasure finds a member's typed chat by either: the author's Foundry user linked to the member (D368), or the actor linked to one of the member's characters. Retention follows the transcript's.

## The socket

- **server → module (holder):** `{"type": "request", "name": "events", "chat":
  [{"key": "type", "path": "flags.pf2e.context.type"}, …]}` on becoming the
  holder, and again whenever the campaign's session starts or stops being
  `in_progress` (with `"name": "events_off"` when it stops). The module captures
  only between `events` and `events_off`.
- **module → server:** `{"type": "event", "name": "play", "data": {"events":
  [ … up to 20 … ], "offset_ms": n}}`. Each event is `{id, kind_hint, at,
  audience, actor, user, flavor, rolls: [{formula, total, d20: [..]}],
  values: {key: value}, hidden_names?: ["actor", "target"]}`. `hidden_names`
  lists the names the players can't see (the speaker as `actor`, or a field
  key); absent when none.
  - `kind_hint` is the module's core reading: chat, roll, combat_start,
    combat_end, round, turn or bookmark.
  - `values` are only the requested paths, holding primitives only.
  - Sent at most once a second, batched. Up to 200 events are buffered while
    disconnected; past that, the oldest go first.
- **Capture hooks:** `createChatMessage` (the holder sees whispers too, since
  Foundry shows GMs every whisper), `combatStart`, `updateCombat` (round and
  turn changes), `deleteCombat`, and the bookmark macro.
- **The bookmark macro:** the module adds a "Mark this moment" macro (and a
  `game.modules.get("quest-board").api.bookmark(label?)` call). **[FR4]**
  decides who may use it. A player's press reaches the holder over the module's
  socket channel. The label is optional, at most 100 characters.

## Server

- `app/services/foundry_play.py`: validate (counts, lengths, kinds, the 4 KiB
  `data` cap, NUL-free text via `clean_text`), pick the campaign's in-progress
  session, ask the adapter for the kind, summary and data, then insert with
  `ON CONFLICT DO NOTHING`. A bad batch is refused and logged as counts only,
  and never drops the socket (the #1398 lesson).
- **Adapters:** `play_fields()` (the chat paths) and `play_event(raw) ->
  PlayEvent | None`. pf2e first. Generic: a chat message with rolls is a `roll`
  with its total, otherwise a `chat`.
- **Bot:** `t0_utc` on the audio handoff, plus the backend column and the
  handoff route storing it (an additive change on both sides, in one commit).

## The timeline (waits for [FR1], [FR3])

- `GET /api/sessions/{id}/play` returns events in order, each with `offset_s`
  (seconds into the recording, or null), filtered by audience for the reader
  **[FR3]**.
- The session page shows a "Foundry" timeline beside the transcript: each event
  is a line at its time, and a bookmark is a marker. Selecting a line jumps the
  transcript to that second.
- **[FR1]:** public typed chat as transcript lines, or timeline only.

## The summariser (waits for [FR2])

- The extractor gets the play events of each window beside the transcript
  lines: kind, actor, target, outcome and totals, plus bookmarks.
- **[FR2]:** for numbers and outcomes the dice win, and the beat validator
  checks a beat's claims against the events and corrects them.
- **Bookmarks (D353):** beats within ±60 s of a bookmark are marked essential
  (#607), and quotes within ±10 s go to the top of the highlight candidates.

## Tests

- Adapter: pf2e `play_event` for attack, damage, save, skill, spell and
  initiative, each with its outcome, plus missing and bad values. Generic.
- Service: an in-progress session gets the events and none get dropped; an
  event with no session in progress is dropped; a resend is idempotent;
  audience; caps; NUL; a bad batch keeps the socket.
- Clock: `t0_utc` stored; offsets with t0, with only `started_at`, and with a
  buffered `at` plus an offset.
- Socket: `events` on becoming the holder and on the session's start, and
  `events_off` on its end; a non-holder's batch is ignored.
- Module: hook capture, the path read, the buffer cap, batching, the bookmark.

## Phase A, the second half (built after D358–D361)

**`GET /api/sessions/{id}/play`** (`get_session_for_member`): the session's events
in time order, `{id, kind, at, offset_s, actor_name, user_name, summary, data,
audience}`. `offset_s` is seconds from `recording_t0` (or `started_at`), and
null when neither is set. A non-GM reader gets only `public` events (D360), each in its public
reading (D366); a GM reads the real names. An
empty list means no Foundry play was recorded.

**Typed chat in the transcript (D358).** When `process_audio` builds the merged
transcript, it adds the session's **public** `chat` events whose offset falls
within the recording. Each is a line spoken by `"[typed] {actor_name or
user_name}"` at its offset, with the event's text. The lines are never run
through the hallucination filter, and are kept in `transcript_segments` with
no `track_owner_id`. A reprocess includes them again. GM-only chat (whispers)
never enters the transcript.

**Grounded summaries (D359).** The extractor's prompt for each window gains a
"What the dice said" block. It lists the window's **public** events (not chat),
one line each: time, summary, outcome. Only public events are used, because
players read the summary. The instruction is that numbers and outcomes come
from this block when it covers them, and that what people said and decided
comes from the transcript. This phase grounds the prompt only; it does not
add a beat validator that rewrites numbers.

**Bookmarks (D353).** After beats are extracted, a beat whose time is within
±60 s of a bookmark is marked essential (#607's mechanism). When highlights are
proposed, quotes within ±10 s of a bookmark go first.

**Player bookmarks (D361).** The module registers a keybinding, "Quest Board:
Mark this moment" (no default key, set in Foundry's Configure Controls), and a
small button in the chat panel's controls, visible to every user while capture
is on. Both call `api.bookmark()`, which reaches the holder over the module
socket with the limits above. Neither needs Foundry's script permission.

**The session page.** When the session has events, a "From Foundry" section
appears, either beside the transcript on a wide screen or below it on a phone:
- each event is a line with its time (`1:03:56`), a small mark for its kind, and
  its summary;
- a bookmark stands out, with its label if it has one;
- GM-only lines carry the app's "GMs only" chip, and only GMs see them;
- selecting a line's time moves the transcript to that second, in the same way
  a quote's time does today.

The strings go to the Wording Review as part "aj".

## Foundry users in the play record (#1427, D368)

The module sends, with each chat or roll event, `author_id` (the writing
user's plain Foundry id) and, for a whisper that is not a blind roll,
`whisper_ids` (the recipients' plain ids, at most 20). The server re-checks
both with the same plain-id rule. `foundry_events` gains `author_user_id`
(varchar 64) and `whisper_user_ids` (jsonb, only on a `gm` event that had
recipients). Migration `d9006a1b2c3d`.

**Resolved when read or erased, not frozen into the event.** The member an
author or recipient is can be corrected by a GM at any time, and a link made
after the event was stored should still count. Freezing member ids into events
would make a later correction leave old events with the wrong person. The cost
is that unlinking someone also unlinks them from what they wrote; erasure
guards that by reading the member's Foundry user ids when the erase is queued
(`foundry_user_ids` on the task, like `foundry_actor_ids`), so a member removed
or unlinked before the task runs is still covered.

- **Whispers.** `GET /sessions/{id}/play` returns, to a non-GM member, the
  public events plus the whispers they are party to. Fails closed: a `gm` event
  is a non-GM's only if it is a whisper with a non-empty recipient list (SQL
  `NULL` when none: the column is `none_as_null`, and a JSON null or `[]` is
  refused too) and one of the member's Foundry users with `whisper_access`
  (see foundry-members.md: a GM's link, never one resting on names alone) wrote
  it or was sent it. A blind roll, a GM-only roll and a whisper to nobody we
  know are the GMs' alone, even for the person who rolled them. A whisper that
  names a creature the players can't see gets its public form, built like a
  public event's (D366), and its parties read that; if the public form can't be
  built the whisper's recipients are not stored (the GMs' alone). GMs read the
  real names.
- **Erasure.** A member's typed chat is the chat events whose author is linked
  to them, or whose speaking actor is linked to their character. An event whose
  author is linked to a different member is that member's: someone typing as
  this member's character is not erased with them. An unlinked author falls
  back to the actor, as before.
- **Typed transcript lines** (`track_owner_id`): the author's member when
  linked, else the actor's member as before. Resolved when the transcript is
  built; a link made afterwards reaches the events (erasure) but not an
  already-stored transcript row, until the session is reprocessed.
- **Speaker spoofing.** When the author is linked to member A and the speaking
  actor is linked to a character of member B, the line is A's: owned by A, and
  labelled `[typed] <A's Foundry user name>`, never with B's character name,
  so the transcript cannot be made to say that B's character spoke. The same
  member typing as their own character keeps the character's name. The event
  itself still shows the actor name on the timeline (it is what Foundry showed).
