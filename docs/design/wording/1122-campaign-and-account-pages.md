# Wording pass, part 2a: public, account, campaign and settings pages (#1122)

Follows part 1 (`1122-busiest-pages.md`). Same rules: cut filler and restated
context, keep the consequence in a confirmation (D12), keep names of things as
other pages and Help use them, no explanatory callouts on frequent pages (D20).
Part 1's owner correction applies: a sentence that only explains goes, even if
what is left is short. Only real changes are listed. Privacy, consent,
recording, retention, deletion and legal wording is in "Considered and left"
unless it was shortened with the promise unchanged; those are marked **(privacy)**.

## Public pages

| Where | Before | After |
|---|---|---|
| `Front.jsx`, Play step | Press record when you start. Everyone’s voice is kept on its own track, so the transcript knows who said what. | Press record. Each voice gets its own track, so the transcript knows who said what. |
| `Front.jsx`, Keep step | The next morning there is a summary, the full transcript for the GM, and a wiki that fills itself in: names, places, loose ends. | Next morning: a summary, the full transcript for the GM, and a wiki that fills itself in with names, places and loose ends. |
| `Login.jsx`, lead | Signing in happens with the account you use for Discord or your provider; Quest Board never sees your password. | Sign in with your Discord or provider account. Quest Board never sees your password. |
| `Login.jsx`, signed-out banner | Your session ran out. Sign in again and you will come back to where you were. | Your session ran out. Sign in again to pick up where you were. |
| `AuthError.jsx`, no reason given | Something went wrong on the way in, and we were not told what. Try again; if it keeps happening, tell whoever runs this server. | Sign-in failed and we were not told why. Try again; if it keeps happening, tell whoever runs this server. |
| `NotFound.jsx`, plain line | The link may be old, or mistyped. Nothing has gone wrong. | The link may be old or mistyped. |
| `JoinCampaign.jsx`, dead invitation | It may have been used up, withdrawn, run out, or the campaign may be gone. Ask whoever sent it for another. | It may be used up, withdrawn, expired, or its campaign gone. Ask whoever sent it for another. |
| `JoinCampaign.jsx`, why it says no more | It says no more than that on purpose: otherwise anyone could try codes and learn which ones are real. | It says no more, so nobody can try codes to learn which ones are real. |
| `JoinCampaign.jsx`, asked-to-join banner | This campaign lets its GM approve who joins. You will hear when they have. | Its GM approves who joins. You will hear when they do. |
| `JoinCampaign.jsx`, signed out | You will come straight back here afterwards. | You will come straight back here. |
| `PublicAnalytics.jsx`, too few sessions | Two played sessions are needed before an average means anything. This campaign has one. | An average needs two played sessions. This campaign has one. |
| `PublicAnalytics.jsx`, footnote | Counted only from sessions made after each person joined, so nobody starts at nothing. | Counted only from sessions made after each person joined. |
| `Privacy.jsx`, intro **(privacy)** | Quest Board records people. That is the point of it, so this page says exactly what is kept on this server, for how long, and who can see it. | Quest Board records people, so this page says exactly what this server keeps, for how long, and who can see it. |
| `Privacy.jsx`, settings did not load | These two lines are read from the settings rather than typed, so rather than guess at them the page says nothing. Ask whoever runs this server. | These two lines come from the settings, and the page will not guess at them. Ask whoever runs this server. |
| `Privacy.jsx`, unknown setting | This server is set to something this page does not know how to describe. Ask whoever runs it. | This server is set to something this page cannot describe. Ask whoever runs it. |
| `Accessibility.jsx`, intro | …and how to tell us about something that is not listed. | …and how to report something not listed. |
| `Accessibility.jsx`, list note | This list is kept honest as the rebuild lands: if something here is fixed, it goes; if the rebuild breaks something, it is added. | This list is kept current: fixed items go, new problems are added. |
| `Setup.jsx`, retention step lead | Every campaign starts from these. The consequence of each is beside it, because this is the one page in setting up a server that is about audio of real people. | Every campaign starts from these. The consequence of each is beside it. |

## You

| Where | Before | After |
|---|---|---|
| `Profile.jsx`, display name | Signed in as {name}, the name your sign-in gives. | Signed in as {name}. |
| `Profile.jsx`, Discord not linked | …it sends you a link to finish here. An ID cannot be typed in by hand. | …it sends you a link to finish here. |
| `Profile.jsx`, calendar hint (email on) | Emailed invites, which update themselves when a session moves, are a row under Notifications. | Emailed invites, which update when a session moves, are under Notifications. |
| `Profile.jsx`, calendar hint (no email) | This server sends no email, so there are no emailed invites; the link above is the way. | This server sends no email; use the link above. |
| `Profile.jsx`, cannot delete while owner | An account that owns a campaign cannot be deleted, or the campaign would have no owner. Hand it on first: | An account that owns a campaign cannot be deleted. Hand it on first: |
| `Notifications.jsx`, settings did not load | Nothing has changed in them. | Nothing has changed. |
| `ui/Bell/index.jsx`, empty panel | Nothing needs you. / Questions, votes and finished summaries turn up here. | Nothing needs you. |
| `shell/StatusBanners.jsx`, offline | Nothing here can load or be saved until you’re back. What you see is what was already on screen. | Nothing can load or be saved until you’re back. What you see was already on screen. |

## New campaign

| Where | Before | After |
|---|---|---|
| `NewCampaign.jsx`, weekly template | The same night every week as a series; a reminder the day before and two hours before. | The same night every week as a series, with reminders a day and two hours before. |
| `NewCampaign.jsx`, no game systems | No game systems are set up on this instance, so it is a name only. | No game systems are set up, so it is a name only. |
| `NewCampaign.jsx`, game linked | Rules linked: stat blocks and look-ups know this game. | Rules linked. |
| `NewCampaign.jsx`, one-shot time | Pencilled in, not fixed: the table can still move it. | Pencilled in: the table can still move it. |

## Sessions, session form, series

| Where | Before | After |
|---|---|---|
| `Sessions.jsx`, played tab (player) | No sessions played yet — the recaps turn up here afterwards. | No sessions played yet. |
| `Sessions.jsx`, list did not load | Nothing in this campaign has changed. | Nothing has changed. |
| `Sessions.jsx`, mark as not played | …stay exactly as they are. | …stay as they are. |
| `SessionForm.jsx`, tentative | A time with a question mark on it. People can give a soft answer, nobody is asked to commit, and it goes in nobody’s calendar. | A time with a question mark. People answer softly, nobody has to commit, and it goes in nobody’s calendar. |
| `SessionForm.jsx`, page would not come | Nothing has been changed. It may just be the moment — try again. | Nothing has changed. It may just be the moment — try again. |
| `SessionForm.jsx`, GM only | Putting a session up is the GM’s: it is how the table is told when to come. | Putting a session up is the GM’s job. |
| `SessionForm.jsx`, editing hint | …Moving it has its own control on the session page, because moving it tells people. | …Moving it is on the session page, because it tells people. |
| `SessionForm.jsx`, vote warnings | The warnings come from the standing availability people set on their profile. They are a nudge, not a block. | Warnings come from the availability people set on their profile. They are a nudge, not a block. |
| `SessionForm.jsx`, save failed | …Nothing was saved, so it is safe to try again. | …Nothing was saved; try again. |
| `SeriesManager.jsx`, nothing to move | There is nothing upcoming left for it to move. | Nothing upcoming is left to move. |
| `SeriesManager.jsx`, no timezone | In UTC — this campaign has set no timezone, so that is the clock the series keeps. | In UTC, because this campaign has no timezone. |
| `TitleIdeas.jsx`, hint | From the last session’s recap. Pick one to use it. | From the last session’s recap. |
| `TitleIdeas.jsx`, did not answer | The model did not answer, so these are still the ideas you had. | The model did not answer; these are the earlier ideas. |

## Members & characters

| Where | Before | After |
|---|---|---|
| `Members.jsx`, only you | …or add someone who already has an account. | …or add someone with an account. |
| `Members.jsx`, "Also heard as" | Other names people use for {name} at the table, separated by commas. The transcript counts them as {name}, rather than as somebody new. | Other names people use for {name}, separated by commas. The transcript counts them as {name}. |
| `Members.jsx`, offer ownership | Owning it means archiving, deleting and handing it on, and choosing who is GM. It does not change who runs the table: you stay GM unless the new owner changes that. They have a week to accept, and nothing changes until they do. | Owning it means archiving, deleting, handing it on and choosing who is GM. You stay GM unless the new owner changes that. They have a week to accept; nothing changes until they do. |
| `Members.jsx`, waiting to be approved | They are not members until you say so, and they cannot see anything in the campaign meanwhile. | They are not members, and see nothing, until you approve. |
| `Members.jsx`, imported members | This came in with the campaign file. It is a character and a name, with no account behind it — attach it to someone and it becomes an ordinary member, keeping the wiki pages the file said were theirs. | This came in with the campaign file: a character and a name, with no account. Attach it to someone and it becomes an ordinary member, keeping its wiki pages. |
| `Members.jsx`, step down as GM | …You stay the owner, and can make yourself GM again whenever you like. | …You stay the owner and can make yourself GM again. |
| `Members.jsx`, erasure/step failure | Nothing has changed, so it is safe to try again. | Nothing has changed; try again. |

## Highlights, Storyline, Analytics

| Where | Before | After |
|---|---|---|
| `CampaignHighlights.jsx`, load failed | Nothing in them has been lost. | Nothing is lost. |
| `CampaignStoryline.jsx`, load failed (story, timeline) | Nothing in it / on it has been lost. | Nothing is lost. |
| `CampaignStoryline.jsx`, no story, GM, none ready | No story yet. It is written from summarised sessions, and none has been played and summarised yet. | No story yet. It is written from summarised sessions, and there are none yet. |
| `CampaignStoryline.jsx`, nothing new | Nothing new to add: every played session is in the story already. | Nothing new to add: every played session is in the story. |
| `CampaignAnalytics.jsx`, share (no link) **(privacy)** | No link yet. Anyone with a link can see this page without signing in — the whole table, as you see it here, not the player’s view. | No link yet. Anyone with a link can see this page without signing in: the whole table, more than a player sees in Quest Board. |
| `CampaignAnalytics.jsx`, share (link made) **(privacy)** | Anyone with this link can see this page without signing in — the whole table, as you see it here, which is more than a player sees in Quest Board. | Anyone with this link can see this page without signing in: the whole table, more than a player sees in Quest Board. |

## Settings

| Where | Before | After |
|---|---|---|
| `CampaignSettings.jsx`, index lead | {Count}. Each says whose it is, so nobody has to find out by clicking. | {Count}. Each says whose it is. |
| `CampaignSettings.jsx`, GM-only stop | …What a member reads of it — the name, the game and what it is about — is on This week. | …Members read the name, the game and what it is about on This week. |
| `CampaignSettingsGeneral.jsx`, time zone | Session times are set in this zone — “Monday, 8 pm” means a Monday evening here — and everyone sees them in their own. It is not your timezone, it is the table’s. | Session times are set in this zone (“Monday, 8 pm” means a Monday evening here), and everyone sees them in their own. It is the table’s zone, not yours. |
| `CampaignSettingsGeneral.jsx`, no registry systems | The rules registry has no systems on this server yet, so this is plain text for now. It can be linked later. | The rules registry has no systems yet, so this is plain text. It can be linked later. |
| `CampaignSettingsGeneral.jsx`, nothing to convert | An article whose stat blocks come from a different game turns up here to be converted. | An article with stat blocks from another game appears here to be converted. |
| `CampaignSettingsInvites.jsx`, link not made | The link was not made, and nothing has changed. | The link was not made. |
| `CampaignSettingsInvites.jsx`, approval toggle | They wait in the member list until you say yes, and see nothing in the campaign meanwhile. | They wait in the member list, seeing nothing, until you say yes. |
| `CampaignSettingsInvites.jsx`, approval not saved | That was not saved, so joining still works the way it did. | That was not saved; joining works as before. |
| `CampaignSettingsInvites.jsx`, label hint | Only you see this. It is how you tell two links apart later. | Only you see this. It tells your links apart. |
| `CampaignSettingsOwnership.jsx`, members pointer | …on Members, where the rest of what you can do to someone already is. | …on Members. |
| `CampaignSettingsOwnership.jsx`, offer | The person you choose gets an offer and has seven days to take it. Nothing changes until they do. Afterwards they can archive it, delete it and hand it on, and you cannot — everything else you do here stays the same. | The person you choose has seven days to accept. Nothing changes until they do. Then they can archive it, delete it and hand it on, and you cannot; everything else stays the same. |
| `CampaignSettingsArchive.jsx`, archive blurb and dialog | …you can bring it back whenever you like. | …you can bring it back any time. |
| `CampaignSettingsDiscord.jsx`, not linked | Link your Discord to choose your server and channels from a list — run /link… | Link your Discord to pick from a list: run /link… |
| `CampaignSettingsDiscord.jsx`, servers failed | Could not ask the bot which of your Discord servers to list. Type the IDs below, or try again. | Could not get your server list from the bot. Type the IDs below, or try again. |
| `CampaignSettingsDiscord.jsx`, channels failed | Could not ask the bot which channels it can see in that server. Type the ID below, or try again. | Could not get that server’s channels from the bot. Type the ID below, or try again. |
| `CampaignSettingsDiscord.jsx`, test failed | That test did not run — the server did not answer. Nothing has been changed. | That test did not run: the server did not answer. |
| `CampaignSettingsRecording.jsx`, export failed | That export did not start. Nothing has been changed. | That export did not start. |
| `CampaignSettingsRecording.jsx`, providers back on | What this campaign had set is back in use, as you left it. Nothing had to be set up again. | What this campaign had set is back in use, as you left it. |
| `CampaignSettingsRecording.jsx`, own providers | …yours — and the bill is yours too. The two halves are separate: your own summariser and the instance’s transcriber is an ordinary way to set this up. | …yours, and the bill is yours too. The two halves are separate: you can use your own summariser with the instance’s transcriber. |
| `CampaignSettingsRecording.jsx`, settings unreadable | …whatever is configured. Nothing has been lost. | …whatever is configured. |
| `CampaignSettingsRecording.jsx`, "previously on" | Skipped until a session has been approved, so the first one never opens with a blank. | Skipped until a session has been approved. |
| `recording-test/TestTheBot.jsx`, no kept runs | None kept. A test you choose to keep turns up here. | None kept. |
| `contentPacksShared.jsx`, loading in background | It is big enough to take a few minutes. It shows in the list above as it goes… | It takes a few minutes. It shows in the list above as it goes… |
| `contentPacksShared.jsx`, address hint | …It has to be reachable from the server, which is not always the same as from your desk. | …It has to be reachable from the server, not just from your desk. |

(`contentPacksShared.jsx` also renders on the admin Content packs page; both
edits read the same there.)

Journey files edited: `webapp/frontend/e2e/j4b-test-the-bot.spec.js` (the "None
kept." line, three assertions). Not run here.

## Considered and left

- **Privacy, consent and recording (privacy):** the join page's "This table records its sessions and keeps the summaries. Everyone who plays here has said yes to that."; Privacy's what-is-kept, who-can-see and having-it-removed sections; the front door's "Yours, on your server" line; Test the bot's launch text, announcement banner and "audio is deleted as soon as it's transcribed"; the whole of the retention sections in Recording settings and Setup (the lines saying what an instance keeps and what a campaign may keep).
- **Deletion statements:** the Profile delete-account body ("What you said in recorded sessions stays in their transcripts…"), the delete and archive dialogs on Archive export & delete, the sign-in page's "Everything of yours has been deleted. Nothing is kept." Each is one consequence already.
- **Sign-in "Nothing has changed" tails** on failed joins ("That did not go through… Nothing has changed — try again.") and the notes-merge failure: the half-sentence says nothing was half done.
- **Crash page** ("Nothing you were doing is lost; it is still on the server."): a promise.
- **Licences & notices:** the takedown instruction and the operator-notice contact lines; every clause is a commitment.
- **Setup:** the first-administrator statement of what an administrator can and cannot see; the encryption-key warnings.
- **Merge-notes and ownership confirmations** stating a consequence.
- **Import (`ImportCampaignForm.jsx`)** is also the admin import page; its report is itself the consequence, so it was not touched.
- **Notification category sublabels** (Sessions, One star one wish, Wiki…): names other pages and Help refer to.
- **Names of tabs, buttons and sections** (Members & characters, Invites & joining, Recording retention & AI, Content packs, Archive export & delete, Test the bot).
- **Design reference pages** (`ui/*/states.jsx`) hold the Bell and Menu demos' own copy; not user-facing.
- Help guides, backend notification text, emails and the bot: out of scope.
