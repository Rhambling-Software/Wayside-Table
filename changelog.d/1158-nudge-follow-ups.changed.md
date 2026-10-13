- **[webapp] The "Remind who hasn't answered" button is on This week too, and
  the nudge's time travels with a campaign.** A GM sees the same button under
  the next confirmed session's "Are you in?" on the campaign's This week page,
  with the same rules as on the session page (only while a player is
  unanswered, the 12-hour limit as its disabled reason). The This week
  payload gains `gm.rsvp_nudged_at` and `gm.unanswered_players`, for GMs only.
  A campaign's export now carries `rsvp_nudge_minutes` and an import reads it:
  "off" stays off, and a file made before this imports with the default 48
  hours. The export schema version stays 20. A player who has not linked Discord
  is reminded in Quest Board instead (a session reminder in their bell).
When every unanswered player has not linked Discord, nothing
  is posted there and the button says "None of
  them has linked Discord, so they were reminded in Quest Board." (the
  response's `via` is then `app`). No migration.
- **[bot] The nudge says how many people it could not ping.** When some
  unanswered players have not linked Discord, the line ends with "2 others
  have not linked Discord: `/link` connects your account, so your reactions
  count." (or "1 other has"), in the vote reminder's words. It counts and
  never names; the count comes from the backend's `extra.unlinked_count` (an
  additive field, no `BOT_CONTRACT_VERSION` change), is ignored unless it is a
  non-negative whole number, and stops at "99+".
