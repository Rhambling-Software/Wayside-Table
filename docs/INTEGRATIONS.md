# Quest Board Integrations

This guide covers OIDC authentication setup, the Discord bot, and webhook-only Discord notifications.

It is written for whoever runs the deployment. The guides for the people *using*
Quest Board live in the app itself, at `/help/gm` ("Running your first campaign")
and `/help/player` ("Joining a campaign") — both public routes, so you can send a
player the link before they have an account. Their source is
`webapp/frontend/src/help/`.

---

## OIDC Setup

Quest Board uses OIDC for authentication and does not store local passwords.

Required environment variables:

- `OIDC_DISCOVERY_URL`
- `OIDC_CLIENT_ID`
- `OIDC_CLIENT_SECRET`
- `OIDC_REDIRECT_URI`

The redirect URI must match:

```text
https://your-domain/auth/callback
```

### Authentik

1. Create an OAuth2/OpenID Connect provider application.
2. Set the redirect URI to `https://your-domain/auth/callback`.
3. Copy the client ID and client secret into `.env`.
4. Set `OIDC_DISCOVERY_URL` to the application's `.well-known/openid-configuration` URL.

### Other providers

Any compliant OIDC provider should work. Use the provider's discovery URL and standard scopes like `openid profile email`.

---

## Discord Bot Setup

### 1. Create the bot in Discord

In the Discord Developer Portal:

1. Create a new application.
2. Add a bot user.
3. Under **Bot → Privileged Gateway Intents**, enable **Server Members Intent**
   and leave the other two off. Server Members is what lets the bot resolve a
   voice stream back to the person speaking, so per-speaker transcripts do not
   work without it. **Message Content is not required** — every command is a
   slash command and the bot never reads message text.
4. Copy the bot token into `DISCORD_BOT_TOKEN`.
5. Invite the bot with `bot` and `applications.commands` scopes.

Recommended permissions:

- View Channels
- Send Messages
- Send Messages in Threads
- Embed Links
- Read Message History
- Add Reactions
- Connect
- Use Voice Activity

### 2. Configure Quest Board admin settings

After the stack is running:

1. Go to `Admin -> Bot Settings`.
2. Set `Bot URL` to `http://bot:8080`.
3. Ensure the Bot API key matches `BOT_API_KEY` from `.env`.
4. Configure runtime transcription and LLM settings if needed.

### 3. Configure each campaign

Per campaign, set:

- Discord guild ID
- Discord notification channel ID

---

## Discord Account Linking

Players should link their Discord identity so reactions and bot commands map to the correct Quest Board account.

Typical flow:

1. Run `/link` in Discord.
2. Follow the DM link from the bot.
3. Sign in to Quest Board if needed.
4. Confirm the link.

If it does not work, the page you land on says why and what to do: an expired
link means running `/link` again, and "already linked" means the Discord account
is on another Quest Board account — sign in as that account, run `/unlink`, then
link again. The bot DMs the same answer, and falls back to a short self-deleting
note in the channel if your DMs are closed.

After linking:

- reaction voting works
- attendance RSVP reactions work
- account-bound bot commands work

---

## Discord Commands

| Command | Purpose |
|---|---|
| `/help` | List every command, one line each |
| `/next` | Show the next confirmed session |
| `/quests` | List the campaign's active, player-visible quests |
| `/history` | List recent completed sessions with their IDs |
| `/recap <session_id>` | Show the stored recap for a session |
| `/ask <question>` | Ask about campaign history |
| `/note <text>` | Add to your notes on the next session; your GM can read them (a GM's go to the GMs' note) |
| `/link` | Connect your Discord account to Quest Board |
| `/unlink` | Disconnect your Discord account |
| `/record start <session>` | Start voice recording (GM; the session argument autocompletes) |
| `/record stop` | Stop recording and upload processing results (GM) |

Some commands require a linked account. This table is checked against the bot's
own `/help` list by the bot test suite, so the two cannot drift apart.

Slash commands are registered **globally**, and Discord propagates a global command
set on its own schedule — up to an hour after the bot starts. A freshly invited
bot whose commands have not appeared yet is not broken; the welcome it posts on
join says so.

### Recording and restarts

`/record start` offers the server's upcoming and in-progress sessions as you type;
a session that does not exist is refused at start rather than at stop. The active
recording is also recorded in Redis (`qb:bot:recording:<guild_id>`), so if the bot
restarts mid-session the channel is told what happened to the audio — recovered and
being transcribed, kept and awaiting a retry, or never captured — instead of being
left with a "Recording started" message that never gets an ending.

---

## What the Bot Posts

Quest Board sends the bot an event, and the bot renders it as an embed in the
campaign's notification channel. Events travel over a durable Redis stream with an
HTTP `/notify` fast path, deduplicated by event id, so an event raised while the
bot is down is delivered when it comes back rather than lost.

| Event | Posted when |
|---|---|
| `session_proposed` | A vote-mode session is created; the bot seeds reaction emoji for each time slot |
| `session_confirmed` | The GM confirms a time |
| `session_reminder` | Each configured reminder offset falls due |
| `session_vote_reminder` | A vote-mode session still has non-responders |
| `session_cancelled` | A session is cancelled |
| `session_completed` | A session auto-transitions to completed |
| `session_at_risk` | A confirmed session is likely below quorum |
| `session_summarised` | No longer sent since D96. It posted a draft summary, with 👍/⚠️/❌ accuracy reactions, when processing finished |
| `session_summary_approved` | The GM approves the summary — since D96 the first and only time a summary is posted |
| `vote_update` | A vote is cast, or all members have voted |
| `shelf_reveal` | The GM reveals a Session Reference Shelf card to the table |

`shelf_reveal` carries **only the card's player-safe layer**. The GM-only side of a
shelf card never leaves Quest Board, and the bot posts the text verbatim without
enriching it from any other source. See the
[Session Shelf API](API.md#session-shelf) for how that layer is derived.

Adding an event is additive and does **not** require a `BOT_CONTRACT_VERSION` bump —
that version governs the `/api/bot/*` request/response shapes, not the event
vocabulary. An older bot simply logs and ignores an event type it does not know.

---

## Webhook-Only Notifications

If you do not want the full bot, Discord webhook notifications can still be used.

### Per-campaign webhook

Set a webhook URL directly in that campaign's settings. There is no
instance-wide fallback (D67): a campaign with neither its own webhook nor a
bot guild gets no Discord post.

---

## Integration Notes

- `QUESTBOARD_PUBLIC_URL` is used for Discord link flows and usually matches `APP_URL`
- `BOT_API_KEY` must match between the webapp and the bot
- internal bot/webapp service URLs should stay on Docker-internal addresses rather than public ones

---

## Related Docs

- [README.md](../README.md)
- [OPERATIONS.md](OPERATIONS.md)
- [DEVELOPMENT.md](DEVELOPMENT.md)
