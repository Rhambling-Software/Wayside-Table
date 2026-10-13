- **[bot] Every post that shows a session time now names the campaign's
  timezone.** The poll, a time added, "On", the reminders, cancelled, short-handed,
  the vote count, the Discord DM and the RSVP nudge read like `Tuesday 13 October
  at 8:00 pm CEST (8:00 pm your time)`: the campaign's zone, then the reader's own
  as a Discord timestamp. A campaign without a zone, or one the bot cannot resolve,
  keeps Discord's own timestamp.
- **[webapp] Bot events carry the campaign's timezone as `extra.timezone`.** An
  additive field on every event with a session time, and on the Discord DM;
  `BOT_CONTRACT_VERSION` is unchanged.
