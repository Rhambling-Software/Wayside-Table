# Quest Board Integrations

This guide covers OIDC authentication setup, the Discord bot, and webhook-only Discord notifications.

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
3. Enable the required intents.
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

After linking:

- reaction voting works
- attendance RSVP reactions work
- account-bound bot commands work

---

## Discord Commands

| Command | Purpose |
|---|---|
| `/next` | Show the next confirmed session |
| `/recap <session_id>` | Show the stored recap for a session |
| `/note <text>` | Add a private note |
| `/ask <question>` | Ask about campaign history |
| `/record start <session_id>` | Start voice recording |
| `/record stop` | Stop recording and upload processing results |

Some commands require a linked account.

---

## Webhook-Only Notifications

If you do not want the full bot, Discord webhook notifications can still be used.

### Global webhook fallback

Set:

```text
DEFAULT_DISCORD_WEBHOOK_URL
```

### Per-campaign webhook

Set a webhook URL directly in that campaign's settings.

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
