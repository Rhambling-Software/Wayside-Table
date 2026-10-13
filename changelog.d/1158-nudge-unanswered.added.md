- **[webapp] A GM can remind the people who haven't answered "Are you in?",
  and a confirmed session does it by itself 48 hours before.** The session
  page's "Are you in?" has a "Remind who hasn't answered" button while
  anyone but the GM is unanswered; it can be used once per session every 12
  hours, shared with the automatic nudge, and says "Reminded 5 people at
  8:02 pm." afterwards. A group with no Discord is emailed instead, with the
  answer buttons. Settings → General has "Nudge people who haven't
  answered", with the time or off. Nothing is sent for a pencilled-in
  session, a vote, or a cancelled, started or played one. Adds migration
  `e1158a1b2c3d` (the campaign's time, default 48 hours, and two markers on
  the session). No `BOT_CONTRACT_VERSION` change.
- **[bot] One line in the channel mentions only the people who haven't
  answered, with the session's time in the campaign's zone, and a reaction on
  it counts.** For example "Are you in for Session 14, Tuesday 13 October at
  8:00 pm CDT (your time beside it)?". The line holds no title or name. ✅ ❌ ❔
  on it answer as they do on the confirmed post. The bot lists the new
  `rsvp_nudge` feature, so an older bot is never sent the event.
