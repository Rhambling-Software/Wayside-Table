- **[bot] Reactions and taking things back (lane 10, EXT-3, #736).** Reacting to a
  confirmed session gains ❔ ("I might make it", D50) alongside ✅ and ❌, with mutual
  exclusion between the three enforced on the message (Manage Messages permitting); the
  confirmed post's footer says so. Voting on a proposed session now names the voter's
  whole slate in the acknowledgement ("A and C work for you"), not only the option that
  just changed. Taking a revealed card back down in Quest Board (O10) now deletes the
  bot's own Discord post too, and tells the campaign's other GMs (`reveal_taken_back`, a
  new bell kind). All additive: `BOT_CONTRACT_VERSION` stays at 2.
- **[webapp] The reveal message, and its removal (#736).** `POST
  /api/bot/reveals/{id}/message` records where a `shelf_reveal` embed landed
  (`shelf_reveals.discord_message_id`/`discord_channel_id`, migration
  `10b2c3d4e5f6`); `revoke_reveal` now publishes `reveal_taken_back` for the bot to
  delete it, and notifies the campaign's GMs other than the one who took it back.
  `BotAttendanceRequest.attended` is now optional alongside a new `rsvp` field
  (`yes`/`maybe`/`no`); the vote endpoint's reply carries the voter's `your_answers`.
