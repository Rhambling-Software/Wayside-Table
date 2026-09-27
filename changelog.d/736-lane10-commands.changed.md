- **[bot] Commands, and a private way to raise a concern (lane 10, EXT-1, #736).**
  `/recap` now also takes a session's number (`/recap 13`), resolved to the right
  campaign in a server that binds more than one (O9); `/next`, `/quests`, `/history`
  and `/ask` resolve the same way, and every one of them offers a `campaign:` picker
  when it needs to ask. `/history` and `/ask` now answer privately, `/history` lists
  numbers instead of session IDs, and `/ask` names the sessions its answer was drawn
  from — worked out by Quest Board, never the model (O16). `/next` shows RSVP counts.
  `/note` and `/help`'s words follow D97/D106. A new `/concern` opens a private
  Discord form, in a server or a DM, that reaches only the campaign's GMs through the
  same anonymous queue as the web's Table rules & safety flag (O13, D160) — nothing it
  carries is ever echoed into a channel, logged, or stored with a sender. All
  additive: `BOT_CONTRACT_VERSION` stays at 2.
- **[webapp] The server side of the above (#736).** `GET
  /api/bot/guilds/{id}/sessions/by-number/{n}` resolves a session by number within a
  guild's campaign; `channel_id`/`campaign_id` are new optional parameters on
  `/next-session`, `/quests`, `/sessions/list` and `/sessions/ask` for the same
  resolution, returning 409 with the campaign names when a server holds more than one
  and neither narrows it. `/sessions/ask`'s response gains `sources`. A new `POST
  /api/bot/safety/submissions` is `/concern`'s door into the existing, sender-less
  safety queue, kept out of the access log the same way the web route is. No
  migration.
