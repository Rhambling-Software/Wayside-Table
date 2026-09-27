- **[webapp] Email grew a one-click stop, answering "Are you in?" without signing in,
  and a proper recap timing (D154, D155, D162, O7, O8, O15, #736).** Every outbound
  email now goes through one template, with `List-Unsubscribe`/`List-Unsubscribe-Post`
  headers (RFC 8058) and a footer link to `/email/stop` (`POST /api/email/stop`, with an
  undo). Session-confirmed and reminder emails carry "I'm in / Maybe / I can't" buttons
  that record an RSVP through `/email/answer`, good until the session starts. Calendar
  invites carry the session number in `SUMMARY` and a `URL:` back to it, no longer ask
  for a reply (`RSVP=FALSE` — nothing read the old one), and put a cancellation's reason
  at the top of `DESCRIPTION`. The post-session recap now sends when the GM approves the
  summary, not the moment it is first written, and never twice. A developer-only
  `GET /api/dev/email-preview/{kind}` (behind `ENVIRONMENT=development`) renders every
  template from invented fixture data, for reviewing them without real mail.
- **[webapp] The star-and-wish ask is its own row under Sessions in notification
  settings (D232, O29, #736).** It used to share the "Sessions" cell; existing
  preferences carry over as the new row's starting value (migration `10d4e5f6a7b8`).
