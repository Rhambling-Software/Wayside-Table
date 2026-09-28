- **[webapp] Settings → Discord chooses its server, channel and voice channel from
  pickers, once Discord is linked (D226, D159).** The bot answers two new internal
  routes — the Discord servers it shares with a given user, and the text/voice
  channels it can see in one of them — and the backend asks them only for the
  *signed-in GM's own verified Discord link*, never a Discord id from the client. A
  GM with no verified link, whose bot can't be reached, or who just prefers to, keeps
  typing IDs, exactly as before.
- **[bot] `GET /discord/guilds` and `GET /discord/channels`**, bot-auth and additive
  (`BOT_CONTRACT_VERSION` stays 2): list a user's shared servers, and the channels the
  bot can see in one of them. Both re-check that the given user is actually a member
  of the guild in question before answering.
