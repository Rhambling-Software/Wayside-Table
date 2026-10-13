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
- **[bot] One message names only the people who haven't answered, and a
  reaction on it counts.** Linked accounts are mentioned, others are named in
  an embed with the way to link, and ✅ ❌ ❔ on the message answer as they do
  on the confirmed post. The bot lists the new `rsvp_nudge` feature, so an
  older bot is never sent the event.
