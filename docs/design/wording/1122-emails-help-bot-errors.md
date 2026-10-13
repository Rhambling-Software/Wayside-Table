# Wording pass, part 2c: emails, Help, bot messages, error sentences (#1122)

Final wording as decided by the owner on the review page, 13 Oct 2026.

Follows `1122-campaign-and-account-pages.md` and `1122-wiki-prep-talk-admin-sheets.md`
and uses their rules: cut filler and restated context, keep the one thing the
reader must know or do. Consent, privacy, audience, retention, deletion and
irreversible-action wording is untouched (see the last section). Only real
changes are listed. Paths are under the repository root.

## Emails

Almost every email is already a bell line plus a link. Few strings changed.

| Where | Before | After |
|---|---|---|
| `webapp/backend/app/tasks/reminder_tasks.py`, calendar invite body | Add this session to your calendar with the attached invite. Answer in Quest Board. | Add this session to your calendar with the attached invite. RSVP in Quest Board. |
| `webapp/backend/app/routers/users.py`, admin test email body | SMTP is configured correctly. Notifications will be delivered to this address. | SMTP works. Notifications will arrive at this address. |
| `webapp/frontend/src/pages/EmailAnswer.jsx`, session started | So this link doesn’t work any more. What happened is in Quest Board. | The session has begun, and this link has expired. |
| `webapp/frontend/src/pages/EmailAnswer.jsx`, answer failed | That didn’t go through: Quest Board didn’t answer. Nothing has changed; try again. | That didn’t go through. Nothing has changed; try again. |
| `webapp/frontend/src/pages/EmailStop.jsx`, stop failed | That didn’t go through: the server did not answer. Nothing has changed — try again. | That didn’t go through. Nothing has changed; try again. |

## Help

`webapp/frontend/src/help/joining-a-campaign.md` and `running-your-first-campaign.md`.
Headings, section order and the link targets are unchanged (the wide-screen
journey counts the "On this page" links).

| Where | Before | After |
|---|---|---|
| Joining, Getting in | It tells you which campaign you are being invited to and who invited you, and gives you a button to join. If you are not signed in yet it asks you to sign in first and then brings you straight back to the invite, so you only have to click the link once. | It shows which campaign you are invited to and who invited you, with a button to join. If you are not signed in it asks you to sign in first, then brings you straight back to the invite. |
| Joining, Getting in | …your group's identity provider — the same account… | Signing in uses your group's OAuth provider. There is no separate Quest Board password. |
| Joining, Getting in | Your GM chooses how long each one works and how many people can use it… it has expired, been used up or been withdrawn — ask your GM for a new one. | Invite links expire. The GM sets how long each works and how many people can use it, and can withdraw one at any time. If yours says **This invite link doesn't work**, it has expired, reached the maximum number of uses, or has been withdrawn. Ask your GM for a new one. |
| Joining, Connect your Discord account | Follow it, sign in if it asks, and that is that. | The bot sends you a link. Follow it, and sign in if needed. |
| Joining, Connect your Discord account | Until you do, Quest Board has no way of knowing that the person reacting to a poll in Discord is you. Reactions will not count as votes, RSVP reactions will not register, and `/note` will not have anywhere to put your note. | Until you do, Quest Board will be unable to register your votes in polls on Discord. Reactions will not count as votes or RSVPs, and `/note` has nowhere to put your note. |
| Joining, Say when you can play | There are two different questions, and they get asked at different times. | Quest Board will ask you twice about your availability. The first helps set a time for the session, and the second confirms you plan to attend. |
| Joining, Say when you can play | Neither of these is attendance. Attendance is what your GM records afterwards about who actually turned up. | Neither of these are attendance. Attendance is recorded after a session by your GM. |
| Joining, Home | …is the short answer to "is there anything waiting on me?" — a vote you have not cast… a session running right now… When there is nothing pending it is simply not there. | **Needs you**, at the top of Home, answers "is anything waiting on me?" These may be a vote you have not cast, a session that needs your RSVP, or a session running now. Every line takes you straight there. When nothing is pending it is not shown. |
| Joining, Keeping the calendar honest | Your display name — if you want to be called something other than what your sign-in provider says. | Your display name, if you want something other than what your sign-in provider says. |
| Joining, Finding out what happened | …keep their history, so you can look up who that merchant was three sessions ago. There is a search box. | - **Wiki** — the campaign's encyclopedia: NPCs, places, factions, items, and the player characters. Entries link to each other and keep their history, and everything is searchable. |
| Running, intro | It goes in the order you will actually need things: get the campaign set up, get everyone in, get a session on the calendar, then the parts that only matter once you have played a session or two. | In the order you will need things: set the campaign up, get everyone in, get a session on the calendar, then the parts that matter once you have played a session or two. |
| Running, 1 Make the campaign | A name is all that is required. The game system is optional — if you type something Quest Board recognises, it offers to link it to its built-in system, which is what lets it read stat blocks later. You can link or unlink that at any time. | Only a name is required. The game system is optional: if Quest Board recognises what you type, it offers to link its built-in system, which lets it read stat blocks later. You can link or unlink it at any time. |
| Running, 2 Timezone | This is worth doing before you schedule anything. Without it, every session time is shown in whatever timezone the person looking at it happens to be in, which is fine until someone is travelling. | Do this before you schedule anything. Without it, each person sees session times in their own timezone, which is fine until someone travels. |
| Running, 3 Invite | You can give it a label, like "for Sam", so you can tell your links apart later. | Choose how long the link lasts. By default, links expire after 7 days, but can also be set to 1 day or 30 days. You can also set how many times the link can be used: once, 5, 10, or unlimited. You can add labels to tell links apart; the labels are not visible to anyone using the link. |
| Running, 3 Invite | …a button to join — signing in first if they need to, and coming straight back to the invite afterwards. | You get a link that looks like `https://your-quest-board/join/xxxxxxxxx`. You can send this to your players; whomever opens it can see the campaign's name, who invited them, and a button to join. They do not need a Quest Board account before they click it, but they may need an account with your OAuth provider in order to sign in. Links can also be pasted into the **Join a campaign** dialogue on Home. |
| Running, 3 Invite | Each link in the list shows how long it has left and how many of its uses are gone. When a link expires or runs out it stops working… **Revoke** stops a link immediately — do that if… | Each link in the list shows when it will expire and how many uses are left. An expired or used-up link stops working and says so in the list; anyone trying to use it is told to ask you for a new one. **Revoke** stops a link immediately. If a link is posted somewhere you did not intend, revoke it and make a new one. There are no permanent links: a link pasted into a chat once should not stay a way into your campaign's transcripts forever. |
| Running, 3 Invite | …you do not need to pass the instance code along as well — but the link has to still be working when they finish signing in. | …you do not need to pass the instance code too, but the link must still work when they finish signing in. |
| Running, 4 Discord | Skip it if your group does not use Discord — everything below still works in the web app. | Skip it if your group does not use Discord: everything below still works in the web app. |
| Running, 4 Discord | If delivery does start failing later, a red banner at the top of the campaign page says so and takes you back to the field. | If delivery fails later, a red banner at the top of the campaign page says so and links back to the field. |
| Running, 5 Schedule | That is separate from attendance, which is what you record afterwards about who actually turned up. | That is separate from attendance, which you record afterwards. |
| Running, 6 Prep | If none is, the panels say so rather than failing quietly. | These tools need an LLM configured for the server or campaign. If an LLM is not configured, the page will show an error. |
| Running, When something is not working | Nine times in ten it is the channel ID. | Usually it is the channel ID. |

## Bot messages

Fixed strings only. `rsvp_nudge`, `vote_nudge`, `CONFIRMED_FOOTER`, the
timezone rendering, `plain_name`, `safe_url` and every structure in `faces.py`
are unchanged. Paths are under `bot/questboard_bot/`.

| Where | Before | After |
|---|---|---|
| `cogs/linking.py`, linked | ✅ Your Discord account is now linked to Quest Board! Your emoji reactions on session messages will be recorded as votes. | ✅ Your Discord account is linked to Quest Board. Your reactions on session messages now count as votes. |
| `cogs/linking.py`, link expired | The Quest Board link expired before it was used. Run `/link` again whenever you're ready. | The link expired before it was used. Run `/link` again. |
| `cogs/linking.py`, already linked elsewhere | Running `/link` again without doing that will give the same answer. | (removed: the message now ends after “then run `/link` again.”) |
| `cogs/linking.py`, the DM | Click the link below to connect your Discord account: … This link expires in **10 minutes**. If it expires, run `/link` again. | **Link your Quest Board account**<br>Use this link to connect your Discord account:<br>{link_url}<br>This link expires in **10 minutes**; after that, run `/link` again. |
| `cogs/linking.py`, DMs closed | I couldn't send you a DM. Please enable DMs from server members and try again. | I couldn't DM you. Allow DMs from server members and try again. |
| `cogs/voting.py`, reaction with no link | …isn't linked to Quest Board yet, so your vote wasn't recorded. Run `/link` in the server to connect your accounts — it only takes a moment! | Your reaction was noted, but your Discord account isn't linked to Quest Board, so your vote wasn't recorded.<br>Run `/link` in the server to connect your accounts. |
| `cogs/voting.py`, RSVP not saved | Quest Board couldn't record your RSVP just now, so **it wasn't saved** — your reaction on the message doesn't reflect it. Try reacting again in a minute, or set it in Quest Board. | Quest Board couldn't record your RSVP, so **it wasn't saved**. Try again in a minute, or set it in Quest Board. |
| `cogs/voting.py`, vote not counted | …just now, so **it wasn't counted** — your reaction on the poll doesn't reflect it. Try reacting again in a minute, or vote in Quest Board directly, before voting closes. | …so **it wasn't counted**. Try reacting again in a minute, or vote in Quest Board before voting closes. |
| `cogs/sessions.py`, several campaigns | Say which one with `campaign:` — it fills in as you type. | Say which one with `campaign:`; it fills in as you type. |
| `cogs/sessions.py`, `/recap` fetch failed | Could not fetch that session from Quest Board. Check that the session ID is correct and try again. | Could not fetch that session. Check the session ID and try again. |
| `cogs/sessions.py`, summary awaiting approval | It will be here once they approve it in Quest Board. | This session's summary is waiting for the GM's approval. It will be available once it's approved. |
| `cogs/sessions.py`, nothing recorded | No transcript or table notes have been recorded for this session yet. Use `/record start` during a session to generate a summary automatically. | No transcript or table notes yet for this session. Use `/record start` during a session to get a summary. |
| `cogs/sessions.py`, `/history` failed | Could not fetch session history from Quest Board. Please try again shortly. | Could not fetch session history. Try again in a moment. |
| `cogs/sessions.py`, `/note` not linked | …not linked to Quest Board yet, so there is nowhere to save it. Run `/link` first; it takes a minute. | Your Discord account is not linked to Quest Board, so there is nowhere to save a note. Run `/link` first. |
| `cogs/sessions.py`, `/note` next session failed | Could not fetch the next session from Quest Board. Try again shortly, or specify a session ID explicitly. | Could not fetch the next session. Try again shortly, or provide a session ID. |
| `cogs/sessions.py`, `/note` no upcoming | No upcoming session found for this server. Specify a session ID explicitly if you want to add a note to a past session. | No upcoming session for this server. Specify a session ID to add a note to a past session. |
| `cogs/sessions.py`, `/note` save failed | Could not save the note to Quest Board. Please try again shortly. | Could not save the note. Try again in a moment. |
| `cogs/sessions.py`, `/ask` nothing summarised | No session recordings have been summarised for this campaign yet, so there is no campaign memory to search. … I'll be able to answer questions about it once it has been transcribed. | No session recordings have been summarised, so there is nothing to search.<br>Record a session with `/record start`, and I can answer questions about it once it is transcribed. |
| `cogs/notifications.py`, bad channel id | That notification channel ID isn't a Discord channel ID — it must be digits only. | That isn't a Discord channel ID: it must be digits only. |
| `cogs/notifications.py`, not a text channel | That ID points at something that isn't a text channel — a voice channel or a category, most likely. | That ID is not a text channel (it's probably a voice channel or category). Notifications can only be posted to a text channel. |
| `cogs/notifications.py`, handout too large | This file is too large to attach here — read it in Quest Board. | This file is too large to attach. Read it in Quest Board. |
| `cogs/recording.py`, cannot verify | Could not verify your permission to do that right now — Quest Board is unreachable… | Could not verify your permission: Quest Board is unreachable, or no campaign is linked to this server. … Otherwise, try again in a moment. |
| `cogs/recording.py`, session not found | I could not find that session in Quest Board, so there is nothing to attach a recording to and I have not started one. | I could not find that session in Quest Board, so I have not started a recording. |
| `cogs/safety.py`, send failed | Could not send that to Quest Board. Please try again shortly. | Unable to send your concern. Please try again in a moment. |
| `cogs/help.py`, footer | Reactions on a session poll are votes — link your account with /link so they count. | Reactions on a session poll are votes. Link your account with /link so they count. |
| `faces.py`, test post | Posts for {campaign} will arrive in this channel. | Posts for {campaign} will arrive here. |
| `faces.py`, kept, not yet sent | …I will send it again by myself the next time I start. | …I will send it again the next time I start. |

## Error sentences

The `{"detail": "…"}` text people can see in the UI. Status codes and shape
are unchanged. Paths are under `webapp/backend/app/`; the import sentences are
also echoed in three frontend test fixtures, which were updated to match.

| Where | Before | After |
|---|---|---|
| `routers/sessions.py`, lore generation could not be queued | Could not queue lore generation right now — the task broker is unreachable. Nothing was lost; try again shortly. | Could not queue lore generation. Nothing was lost; try again shortly. |
| `routers/sessions.py`, regenerate could not be queued | Could not queue the regenerate right now — the task broker is unreachable. Nothing was changed; try again shortly. | Could not queue the regenerate. Nothing was changed; try again shortly. |
| `routers/sessions.py`, note changed elsewhere | This note was changed somewhere else since you opened it. Reload to see the current version before saving. | This note was changed somewhere else since you opened it. Reload to see the current version before saving. (kept as it was, by the owner's decision) |
| `routers/campaigns.py`, nothing to test on that side | …to test on that side — it is using the instance default. An admin tests that one from Admin → Bot Settings. | This campaign has no endpoint of its own, and it uses the instance default. An admin can test the endpoint in Admin → Bot Settings. |
| `routers/campaigns.py`, old bot | The running bot is older than this Quest Board and has no server picker. Upgrade the bot image, or type the server ID. | The bot is older than this Quest Board instance, and has no server picker. Upgrade it, or manually specify the server ID. |
| `services/archive_zip.py`, too slow | The upload was arriving too slowly to finish and was stopped. Nothing was imported. Try again on a faster connection. | The upload was too slow to finish and was stopped. Nothing was imported. Try again on a faster connection, or try again later. |
| `services/archive_zip.py`, stopped partway | The upload stopped partway and was not received in time. Nothing was imported. Try again. | The upload stopped partway. Nothing was imported. Try again. |
| `services/archive_zip.py`, too large | …larger than the 1,024 MB this server takes in an import. An administrator can raise that in Admin, under Import a campaign. | …larger than the 1,024 MB limit on imports. An administrator can raise it in Admin → Import a campaign. |

## Considered and left

- Recording: the announcement text (the bot's “has started recording” post and
  the `UNANNOUNCED_WARNING` “Tell the table it's being recorded”), “Each voice is
  kept as its own track”, “Nobody spoke while I was in the voice channel…”, the
  Help section “Being recorded” and the Running guide's “Nothing is published
  from a recording until you approve it” and “no per-session opt-in” paragraphs.
- Privacy, audience and retention: the Concerns reply “This reaches the GMs
  without your name”, `DM_FOOTER` (“You get these here because you chose Discord
  DM…”), the footers' why-you-got-this lines, “Only you can see them” on private
  notes, the voting grid being visible to everyone, the “no single permanent
  link” reason, the audio-deletion post (“goes for good”, “the only copy”), the
  interrupted-recording reply (“nothing has been thrown away”), “The audio is
  kept until you approve” and the Retention and Delete bullets in Help.
- Warnings before irreversible actions: the Delete bullet's “type the campaign's
  name first”, the account-deletion refusals, and every “Nothing was imported”
  reassurance in the import errors.
- Notification sentences (`notification_service.py`): already one short line
  each, shared with the bell, and pinned by many tests. Nothing to cut.
- Email footers (“Sent by Quest Board because something you asked about
  changed.”) and the stop page's “Other emails, the bell… are unaffected”: they
  say why the reader got the mail and what a click will not do.
- `rsvp_nudge`, `vote_nudge` and `CONFIRMED_FOOTER`: another change is editing
  them.
- Error sentences a developer or only the bot sees (`routers/bot.py`, audio
  state checks, `mode must be …`), and authorisation refusals, which already
  say who may do the thing.
- Bot log lines, the `welcome` post and the slash-command descriptions: already
  one sentence each.
