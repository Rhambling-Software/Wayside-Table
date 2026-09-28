- **[webapp][bot] Taking a handout back deletes its Discord post or DMs** (D157,
  D238, #896). The handout path never recorded where it landed, so its own
  Undo neither told anyone nor deleted anything — this closes both gaps.
  - A handout reveal now records where it went: the campaign's channel post
    reuses lane 10's `shelf_reveals.discord_message_id`/`discord_channel_id`
    (`POST /api/bot/reveals/{id}/message`), and a `chosen` audience's DMs each
    get a row in a new `shelf_reveal_messages` table via a new, additive
    `POST /api/bot/reveals/{id}/dm-message`. Migration `8c9d0e1f2a3b`, on top
    of lane 8's map. The reveal is now committed before the bot is asked to
    post it, so the bot's report of where it posted can never beat the row.
  - A handout's Undo and a shelf card's take-back are now one code path
    (`shelf_service.take_back`): stamp it, tell the campaign's other GMs
    (D238), commit, then publish `reveal_taken_back` carrying every recorded
    post or DM as `extra.messages`, so the bot deletes each — best-effort,
    silent on a message already gone. Lane 10's single-post fields stay in the
    event for an older bot. `BOT_CONTRACT_VERSION` stays 2.
  - Handout embeds are ported to `faces.handout`, the bot's one post shape
    (EXT-2), with a golden row in `test_faces.py` and a dev-preview specimen.
