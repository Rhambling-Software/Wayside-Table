- **[webapp] Admin follow-ups and the demo seed's own surfaces (lane 9 PR 6, #879).**
  `GET /admin/settings/bot/identity` passes through the bot's own reason for
  a disabled Discord connection, so the Discord section says "Discord
  refused the token" separately from "No Discord token set" instead of one
  generic message. Instance health's "Campaigns' own keys (N)" line is real:
  the secrets audit now counts every campaign's own transcriber/summariser
  key and how many this host's `SECRET_KEY` can no longer read. `AdminAi`
  and `AdminRecording` regain the test coverage the legacy Admin page's
  deletion (#735) didn't carry over — gap severity ordering, a provider
  guessed from the address, the retention form's defaults and caps together,
  and the wiki pipeline's mode change and error states.
- **[repo] The demo seed gains two thin campaigns purely for Admin's own
  pages (#879, D145).** The Salt Crown (archived) and Brinewatch (a
  one-shot, binned), both owned and GM'd by an invented person who has not
  signed in since — a stale owner, a failed recording, a transcript kept
  "for good" for the retention cap-confirm to name, a second campaign pack
  disabled after a content notice, and nine more audit-log events. Nobody
  plays these two tables; see `webapp/backend/demo/README.md` for why they
  stay that thin.
