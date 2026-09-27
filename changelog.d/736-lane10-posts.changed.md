- **[bot] Every Discord post has one shape (lane 10, EXT-2, #736).** A coloured edge
  for its kind (six tones that read on Discord's light and dark themes), a title in words
  with the kind first and the session by number ("On: Session 14", "Cancelled: Session
  14", "Recording saved · Session 14"), the facts as fields — When, **Where** (the
  campaign's voice channel, D159) and **Who's in** — one link back to Quest Board and
  none on a server with no public address, and Discord timestamps throughout. All built
  in one place, `questboard_bot/faces.py`. A time added to an open vote is now also
  posted on its own ("A time was added · Session 14"); a cancellation says who and why
  (D101); the approved summary is the only summary post and says who approved it (D96);
  no post promises a summary "when it is ready" any more, and a `session_summarised`
  event still queued from before D96 is dropped rather than posted. The "Recording
  stopped" line is gone: the table hears once, after the handoff. The bot's status reads
  "Recording · /help" while any recording runs (D158). `tests/test_faces.py` pins every
  face, and `python -m questboard_bot.preview --channel <id> --yes` posts every one,
  from invented examples, into a channel of the developer's own test server (D164, O17).
- **[webapp] Bot events carry what the posts need (lane 10, #736).** Every session event
  adds `number` and `voice_channel_id`; the poll adds `closes_at`, the reminder `rsvp`,
  the cancellation `cancelled_by`, the played post `duration_s`, the approval
  `approved_by`, and a slate change says whether a time was `added` and by whom. The
  bot's `/api/bot/sessions/{id}/timeslots` adds `number`. All additive; the bot contract
  stays at 2.
