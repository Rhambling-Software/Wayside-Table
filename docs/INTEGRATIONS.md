# Wayside Table integrations

This guide covers signing in, the Discord bot, webhook-only Discord notifications and the Foundry VTT connection.

It's for whoever runs the deployment. The guides for the people *using*
Wayside Table are in the app, at `/help/gm` ("Running your first campaign")
and `/help/player` ("Joining a campaign"). Both are public, so you can send a
player the link before they have an account. Their source is
`webapp/frontend/src/help/`.

---

## Signing in

People sign in with an emailed code or a passkey, with your identity provider, or with either. Wayside Table never stores passwords. `SIGN_IN` chooses:

| `SIGN_IN` | How people sign in |
| --- | --- |
| `provider` | Your identity provider only. The default when the OIDC settings are filled in |
| `email` | A code by email, or a passkey. The default when all four OIDC settings are blank |
| `both` | They choose |

Wayside Table doesn't start when `SIGN_IN` names a provider and an OIDC setting is missing.

### Emailed codes

Codes need a mail server: set one up in **Admin → Email**. A code has 8 digits. It works once, for 10 minutes, in the browser that asked for it, with 5 tries. An address gets at most 3 codes in 15 minutes and 10 a day, and one network address 20 an hour. **Admin → Email → Sign-in codes an hour** limits the whole server (200 unless you change it).

**The first account.** A new server has no mail server yet. While it has no accounts, the code goes to the backend's log instead of an email:

```bash
docker compose logs backend | grep "first account"
```

Sign in with it, then make that account an administrator (see [OPERATIONS.md](OPERATIONS.md)).

**When email stops working,** make a code at the server. Run this, then ask for a code on the sign-in page with the same address and enter the one it printed:

```bash
docker compose exec backend python -m app.cli sign_in_code --email you@example.com
```

**Accounts are never joined because their addresses match.** Someone whose account came from your identity provider keeps signing in that way, and is told so if they ask for a code. Once signed in, they can add an address in **Profile → Signing in** and use either.

**Someone who has lost their email** can be given a new address in **Admin → Users**: open their row and choose **Set a new address**. Check who is asking: whoever has the address can open the account. Their passkeys are removed. The server's owner can't be given one there. If that is you, make yourself a code with the command above, then change the address in Profile.

### Passkeys

A server that emails codes also has passkeys: people sign in with their device's fingerprint, face or PIN. Wayside Table offers one after the first code, and **Profile → Signing in** adds and removes them. There is nothing to set up, but:

- **Browsers need HTTPS** for passkeys (or `localhost`), and `APP_URL` needs a name, not an IP address. Otherwise people aren't offered them.
- **A passkey belongs to the host name in `APP_URL`.** If you change it, the passkeys stop working. People sign in with a code and add new ones.

`INVITE_CODE` applies to codes and to the provider. A passkey only opens an account that exists.

### An identity provider (OIDC)

Required environment variables:

- `OIDC_DISCOVERY_URL`
- `OIDC_CLIENT_ID`
- `OIDC_CLIENT_SECRET`
- `OIDC_REDIRECT_URI`

`OIDC_NAME` is optional: the name on the button, as in "Sign in with Amberwake ID".

The redirect URI must match:

```text
https://your-domain/auth/callback
```

#### Authentik

1. Create an OAuth2/OpenID Connect provider application.
2. Set the redirect URI to `https://your-domain/auth/callback`.
3. Copy the client ID and client secret into `.env`.
4. Set `OIDC_DISCOVERY_URL` to the application's `.well-known/openid-configuration` URL.

#### Other providers

Any compliant OIDC provider should work. Use the provider's discovery URL and standard scopes such as `openid profile email`. The provider must return a signed ID token: Wayside Table won't sign anyone in without one.

---

## Discord bot setup

### 1. Create the bot in Discord

In the Discord Developer Portal:

1. Create a new application.
2. Add a bot user.
3. Under **Bot → Privileged Gateway Intents**, turn on **Server Members Intent**
   and leave the other two off. Server Members lets the bot match a voice
   stream to the person speaking, so per-speaker transcripts don't work without
   it. **Message Content isn't required.** Every command is a slash command, and
   the bot never reads message text.
4. Copy the bot token into `DISCORD_BOT_TOKEN`.
5. Invite the bot with `bot` and `applications.commands` scopes.

Recommended permissions:

- View Channels
- Send Messages
- Send Messages in Threads
- Embed Links
- Read Message History
- Add Reactions
- Manage Messages
- Connect
- Speak
- Use Voice Activity

Without Add Reactions the bot can't put the reactions on a vote or an RSVP post: players can add them themselves or answer in Wayside Table, and the campaign page says what is wrong. Manage Messages lets the bot take back a reaction it turned down or replaced. Speak is for the chime.

### 2. Set up the bot in Wayside Table

After the stack is running:

1. Go to Admin → Discord.
2. Under **The bot**, set **Where it runs** to `http://bot:8080`, then choose **Check it**. Wayside Table asks the bot who it's signed in to Discord as.
3. Make sure the bot's API key matches `BOT_API_KEY` from `.env`. **Make a new key** there replaces it.
4. If you want transcription and summaries, go to Admin → AI models and set the Whisper and LLM endpoints.

### 3. Set up each campaign

In each campaign's Settings, set:

- the Discord server (guild) ID
- the Discord notification channel ID

---

## Discord account linking

Players link their Discord account so that reactions and bot commands go to the right Wayside Table account.

The usual steps:

1. Run `/link` in Discord.
2. Follow the DM link from the bot.
3. Sign in to Wayside Table if needed.
4. Confirm the link.

If linking fails, the page you land on says why and what to do. An expired link means running `/link` again. "Already linked" means the Discord account is on another Wayside Table account: sign in as that account, run `/unlink`, then link again. The bot sends the same answer by DM, or posts a short self-deleting note in the channel if your DMs are closed.

After linking:

- reaction voting works
- attendance RSVP reactions work
- account-bound bot commands work

---

## Discord commands

| Command | Purpose |
|---|---|
| `/help` | List every command, one line each |
| `/next` | Show the next confirmed session |
| `/quests` | List the campaign's active, player-visible quests |
| `/history` | Privately list the last 10 played sessions, with their numbers |
| `/recap <number>` | Show a session's stored recap, by its number (`/history` lists them) |
| `/ask <question>` | Privately ask about campaign history, with the sessions it drew on |
| `/note <text>` | Add to your notes on the next session; your GM can read them (a GM's go to the GMs' note) |
| `/link` | Connect your Discord account to Wayside Table |
| `/unlink` | Disconnect your Discord account |
| `/record start <session>` | Start voice recording (GM; the session argument autocompletes) |
| `/record stop` | Stop recording and send the audio for transcription (GM) |

Some commands require a linked account. This table is checked against the bot's
own `/help` list by the bot test suite, so the two cannot drift apart.

`/concern` isn't in `/help` or the table above on purpose. It opens a private Discord form, works in a campaign's server or in a DM with the bot, and reaches only the campaign's GMs, through the same anonymous queue as the Table rules & safety flag on the web. Wayside Table never posts what it carries into a channel, logs it, or stores it with a sender.

Slash commands are registered **globally**, and Discord spreads a global command set on its own schedule, up to an hour after the bot starts. A newly invited bot whose commands haven't appeared yet isn't broken. The welcome it posts when it joins says so.

### Recording and restarts

`/record start` offers the server's upcoming and in-progress sessions as you type. It refuses a session that doesn't exist at the start, not at the stop. The bot also saves the active recording in Redis (`qb:bot:recording:<guild_id>`). If the bot restarts mid-session, it tells the channel what happened to the audio: recovered and being transcribed, kept and waiting for a retry, not sent because the session already has a transcript, or never captured. The channel isn't left with a "Recording started" message that never ends.

If someone takes the bot out of the voice channel, the recording ends there and what it captured is sent as at any other stop. If the connection is lost instead, the bot tries to rejoin for up to 15 minutes; the time away is silence in the recording. If it can't get back, the recording ends the same way.

`/record` is for the Discord path only. A table in one room records from the session page in Wayside Table, from a device microphone or a file, and doesn't need the bot. That path needs the WhisperX server with voice separation (ASR API v3).

---

## What the bot posts

Wayside Table sends the bot an event, and the bot renders it as an embed in the
campaign's notification channel. Events travel over a durable Redis stream with an
HTTP `/notify` fast path, deduplicated by event id, so an event raised while the
bot is down is delivered when it comes back rather than lost.

| Event | Posted when |
|---|---|
| `session_proposed` | A vote-mode session is created; the bot seeds reaction emoji for each time slot |
| `session_confirmed` | The GM confirms a time (any proposed time can be confirmed) |
| `session_reminder` | Each configured reminder offset falls due |
| `session_vote_reminder` | A vote-mode session still has non-responders |
| `rsvp_nudge` | A GM presses "Remind who hasn't answered", or the campaign's automatic nudge falls due (default 48 hours before). One message naming only the unanswered who have linked Discord, and counting the rest (`extra.unlinked_count`, never names); ✅ ❌ ❔ on it count as answers. Not sent at all when none of them has linked. Offered only to a bot whose `/identity` lists `rsvp_nudge` |
| `session_cancelled` | A session is canceled |
| `session_completed` | A session is marked played |
| `session_at_risk` | A confirmed session is likely below quorum, **and no GM of the campaign can be told by DM** (D151) — otherwise it goes only to the GMs |
| `audio_deletion_pending` | A trashed recording is about to be deleted for good, with the same rule as `session_at_risk`. A transcript in the trash (#680) is warned about in Wayside Table only, and never posts here |
| `notification_dm` | Not a post: one person's notification, sent to them as a Discord DM (see below) |
| `session_summarised` | No longer sent since D96. It posted a draft summary, with 👍/⚠️/❌ accuracy reactions, when processing finished |
| `session_summary_approved` | The GM approves the summary. Since D96, this is the first and only time a summary is posted |
| `vote_update` | A vote is cast, or all members have voted |
| `shelf_reveal` | The GM reveals a Session Reference Shelf card to the table, and chose Discord as a target |

`shelf_reveal` carries **only the card's player-safe layer**. The GM-only side of a
shelf card never leaves Wayside Table, and the bot posts the text verbatim without
enriching it from any other source. See the
[Session Shelf API](API.md#session-shelf) for how that layer is derived.

Adding an event is additive and does **not** need a `BOT_CONTRACT_VERSION` bump. That version covers the `/api/bot/*` request and response shapes, not the event names. An older bot logs and ignores an event type it doesn't know.

### Times and text in posts (#1166, #1167)

**Times.** Every event that carries a session time also carries the campaign's
IANA zone as `extra.timezone` (additive; no contract bump). The bot shows the
time in that zone with its abbreviation, then the reader's own in parentheses:
`Tuesday 13 October at 8:00 pm CEST (8:00 pm your time)`, the second time being a
Discord timestamp each reader sees in their own zone. Wayside Table resolves the zone's name and never prints it. A zone that's missing or unknown leaves Discord's own timestamp, as before. A poll's times are one wide line each, with the parenthesis on every line (about 70 characters, so ten slots stay under 800).

**Text a person wrote.** The bot doesn't escape Discord's markdown, because five reviews showed escaping never settles. Instead:

| Where it lands | Rule |
|---|---|
| A plain-text post that pings (the vote reminder, the RSVP nudge) | No person-written text at all. The session is named by number ("Session 14", or "the next session"), never by title (D304). People who haven't linked Discord are counted ("2 others haven't linked Discord"), never named. |
| A person's name in a description or field (who is in, added by, cancelled by, a speaker) | Passed through `faces.plain_name`, an allow-list: letters, digits, spaces and `' - .`, at most 40 characters, "Someone" when nothing is left. |
| GM-written prose in a description or field (the approved summary, the recap excerpt, a cancel reason, handout and reveal text, thread titles, a campaign name or session title in a sentence) | **Trusted.** It's the GM's own post to their own channel and keeps its markdown. There are two guards: Discord's length limits, and collapsing to one line where the post expects one. |
| The "Open in Wayside Table" link | Built only from a URL that is http or https, has no whitespace or `<>()[]`, and (when `QUESTBOARD_PUBLIC_URL` is set) is on that host; otherwise the field is left off. The URL is never encoded or patched. |
| An embed title or footer | Plain text in Discord, so person-written text can stay there unchanged. This includes the session's own title. A post that names a session in its embed title reads "Session 14 · The Lantern Market at Dusk" (D304, #1184), cut with an ellipsis to keep the whole title within Discord's 256 characters. A description or field still names it by number only. |

`bot/tests/test_faces_text.py` lists every function in `faces.py` against these rules. A new post without a row fails it.

### Direct messages (#736)

A person who links and verifies their Discord account can choose **Discord DM** for any row of their notification settings. GM tasks by DM is on by default, so a GM who links Discord gets their warnings privately from then on (D151).

- **What a DM says** (D152): the same line as the bell, a link to the page, and for session news the time (in the campaign's zone, with a Discord timestamp beside it, so it also reads in the reader's own). Never a summary, a transcript or a wiki suggestion.
- **How it travels:** a `notification_dm` event on the same durable stream as every post. Wayside Table claims it before sending, so a retry never sends it twice.
- **Only to a bot that can.** The bot lists what it can do in `features` on its `GET /identity` (`["dm", "record_test"]`, where `record_test` is Test the bot, D124). Wayside Table offers the DM column, and sends `notification_dm`, only to a bot that lists `dm`. With an older bot, the settings page says "The bot needs updating to send DMs".
- **When Discord refuses.** A bot can DM only someone who shares a server with it and accepts DMs from its members. The bot reports a refusal to `POST /api/bot/users/discord/{discord_user_id}/dm-status`. The settings page then says "Discord couldn't deliver your last message", and the next DM that lands clears it. A GM whose DMs are refused no longer counts as reachable, so the GM's warnings go back to the campaign's channel.

### A group without Discord (D153)

For a campaign with no Discord channel (no bot channel and no webhook), Wayside Table **emails session news to every member** who has an address, unless they turned Sessions email off. Session news covers a time vote, a confirmed session, reminders and a canceled session. Everywhere else, email follows each person's settings. Times in emails use the reader's zone, else the campaign's, else UTC, always with the zone's abbreviation.

---

## Webhook-only notifications

If you don't want the full bot, you can still send Discord notifications through a webhook.

### Per-campaign webhook

Set a webhook URL in that campaign's settings. There's no instance-wide fallback (D67). A campaign with neither its own webhook nor a bot guild gets no Discord post.

---

## Foundry VTT

Wayside Table pairs with a Foundry world through a module that the backend serves itself. The guide for GMs is **Connecting Foundry** in the in-app Help (`webapp/frontend/src/help/connecting-foundry.md`). This section is what the person running Wayside Table needs to know.

- **https.** Foundry connects to Wayside Table over a WebSocket at `/api/foundry/ws`. The frontend's `nginx.conf` already upgrades that path. A reverse proxy in front of it must pass WebSocket upgrades through too.
- **The module comes from your server.** The backend serves its manifest and zip at `/api/foundry/module.json` and `/api/foundry/quest-board.zip`. A GM copies the manifest link from Settings → Foundry into Foundry's Setup. When you update Wayside Table, GMs update the module from the same manifest, and Wayside Table says where a feature needs the latest module.
- **Pairing.** A GM chooses **Get a code** in Settings → Foundry and types the code into the module in Foundry. The code works once, for 10 minutes. Each GM who opens the world pairs once. One GM's open world holds the link at a time, and another takes over if that GM closes Foundry.
- **A world on a home network.** For a world on a private address, an administrator turns on trust for that world under Admin → Discord, "Foundry worlds on your network". Without it, Wayside Table doesn't fetch that world's character portraits.
- **What flows.** Wayside Table sends NPCs, creatures, wiki pages and characters to Foundry, and keeps linked character sheets in step both ways (Pathfinder 2e, D&D 5e and Honey Heist). While a session is played, the module sends rolls, attacks, saves and chat, and Wayside Table keeps them as the session's play record. It also sends the world's clock and maps.
- **Combat becomes Turns (#1553, D398).** The module reports the viewed scene's combat to Wayside Table when a combat or combatant is created, changed or deleted. It waits a moment between changes, and only the GM whose browser holds the link sends it. The module only reports. It never starts, advances or ends a combat. Wayside Table writes the report as the turn order of the session being played, replacing a fight the GM started in Wayside Table. While Foundry runs the fight, Table mode shows it read only, and the GM changes it in Foundry. When Foundry's combat ends or has no combatants, the fight ends. This needs the 5.4.0 module.
- **Hidden creatures stay off the screen (D399).** A combatant that Foundry marks hidden is left out of the turn order that players and the shared screen see. The same goes for a hidden creature's name in the play record, which players read as "a creature" (D366).

The contracts are in `docs/design/foundry-connection.md`, `foundry-sync.md` and `turns-and-lines.md`.

---

## Integration notes

- `QUESTBOARD_PUBLIC_URL` is used for Discord link flows and usually matches `APP_URL`
- `BOT_API_KEY` must match between the web app and the bot
- Internal bot and web app URLs should stay on Docker-internal addresses, not public ones

---

## Related docs

- [README.md](../README.md)
- [OPERATIONS.md](OPERATIONS.md)
- [DEVELOPMENT.md](DEVELOPMENT.md)
