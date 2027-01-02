# Changelog

All notable changes to Wayside Table, called Quest Board until 5.5.0, are documented here.
Entries are tagged **[webapp]** or **[bot]** where the change applies to only one component.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

## [6.0.1] — 2027-01-02

A recording now **waits while the transcription server is off**, for example
during maintenance, and is processed when it is back. Wayside Table also says
when the `recordings` service isn't running.

No migrations and no new settings. `BOT_CONTRACT_VERSION` is unchanged (2). To
upgrade from 6.0.0: `make backup-now`, then `git checkout v6.0.1`, `docker
compose pull` and `docker compose up -d`. From an older version, read 6.0.0's
notes first. Tried on the dev server as `6.0.1-rc1`.

**Changed**

- **[webapp] A recording waits while the transcription server is off.** It failed after about 25 minutes, and a GM had to start it again. It now keeps trying for 24 hours, and the session page says what it is waiting for. (#1877)

**Fixed**

- **[webapp] Wayside Table says when recordings aren’t being processed.** A bot test could pass while the `recordings` service wasn’t running, and a real recording then waited with no sign of why. The test’s result now says so, and Admin → Instance health shows whether the background work is running. (#1877)
- **[webapp] A bot test says within seconds that the transcription server is off.** It took about 7 minutes. Its message now says that the server may be off or restarting, and no longer names the wrong model. (#1877)
- **[webapp] A short recording no longer gets a request for events as its summary.** When the only thing confirmed in a recording was table talk, the AI was sent an empty list and its reply became the summary. The summary is now written from the transcript. (#1882)

## [6.0.0] — 2027-01-01

Room to Grow. Each campaign has **a switch for its AI features**: while it is
off, nothing from the campaign goes to any AI, and those features don't appear.
A GM can have **a new summary written from an edited transcript**. Recordings
have **a worker of their own**, wait their turn without failing, and can be
transcribed with AssemblyAI. Administrators see what failed and how full the
server is, without seeing what people wrote.

**6 migrations** (up to `a1868b2c3d4e`). They run by themselves.
`BOT_CONTRACT_VERSION` is unchanged (2). There is **a new `recordings` service**,
which starts with the others; no new setting is needed in `.env`. To upgrade from
5.6.0: `make backup-now`, then `git checkout v6.0.0`, `make migrate-safe` and
`docker compose up -d`. If you start the services by name, add `recordings`, or
no recording is transcribed. Campaigns you already have keep their AI features
on. Tried on the dev server as `6.0.0-rc7`.

**Added**

- **[webapp] An add-on can show a line on four of the app's pages, and read a few facts.** The pages are Home, a campaign, New campaign, and deleting an account. It can also list an owner's campaigns, look up a person's name and address, email one person, and move a campaign to the trash. A server without an add-on is unchanged. (#1145)
- **[webapp] An add-on can set how much each campaign can store.** The campaign’s Files page shows the limit, and says so when less than a tenth is left. A server without an add-on has no limit, as before. (#1149)
- **[webapp] Transcribe recordings with AssemblyAI.** Choose it in Admin → AI models. It also separates the voices of a room recording. Each transcript and its audio are deleted there as soon as Wayside Table has read the words. OPERATIONS.md says what to switch off in your AssemblyAI account first. (#1150)
- **[repo] Choose how many recordings are processed at once.** Set `RECORDINGS_AT_ONCE` in `.env`; it is 2 without it. OPERATIONS.md has the times measured with 2 and 3. (#1150)
- **[webapp] Someone you add to a campaign is told.** A GM or the owner can add a person without an invitation, and that person never saw the line saying that sessions can be recorded. They now get a notification that names who added them and says so, if the campaign has AI features on. Migration `a1151b2c3d4e`.
- **[webapp] An add-on can ask which sessions are being recorded.** `being_recorded` gives them for one owner's campaigns, in Discord and in the room, and `recording.start` says with `live` if it is recorded now or is an uploaded file.
- **[webapp] Pause new accounts.** A switch in Admin → Users stops new accounts at once, without a restart. A campaign’s invite link still works, and a new person without one is told why. (#1152)
- **[webapp] How full the server is.** Admin → Instance health shows the disk, memory, processor, database connections, games being recorded and the wait for a transcript. Set `ALERT_AT_PERCENT` in `.env`, and every administrator is told when one of them passes that share, and again at 90%. The default tells nobody. There is a migration. (#1152)
- **[repo] A setting for how many processes answer web requests.** `WEB_PROCESSES` and `WEB_MEMORY_LIMIT` in `.env` let a bigger server handle more groups at once. The defaults are what they were. (#1152)
- **[webapp] An administrator can ask for a new summary of a session, or process its recording again, in Admin → Recording & retention.** A session a GM has approved is left alone. The campaign’s GMs get a notification each time an administrator does something to a session. (#1396)
- **[webapp] Admin → Problems lists what failed in the last 30 days or is stuck, in every campaign,** with a button to start it again. It shows no session titles and nothing people wrote. A recording is stuck when nothing has happened to it for 2 hours, and an administrator can then stop it or process it again. (#1396)
- **[bot] A limit on how many games are recorded at once.** `MAX_RECORDINGS_AT_ONCE` counts every recording over all Discord servers, tests of the bot included. A GM who starts one more is asked to try again in a few minutes. Recordings that are running are never stopped by it. The default is no limit. (#1451)
- **[webapp] Each campaign has a switch for AI features.** It is at the top of the campaign's Settings → Recording, retention & AI, for a GM or the owner. While it is off, nothing from the campaign goes to any AI, nobody can record, and features that need AI don't appear. Every member is told when it changes. Campaigns you already have keep AI features on; new and imported ones start with them off. (#1857)
- **[webapp] An add-on can say why a campaign can't use AI features now.** They stay on their pages, grayed out, with the reason beside them. (#1857)
- **[webapp] After a restore, delete again what people had asked to delete.** A backup brings back accounts that were deleted, and recordings that were erased, after it was made. Each of these is now written down beside the backups, with ids and no names, and sent off-site at once if off-site copies are on. `make restore` prints the command that deletes them again.
- **[webapp] Summarize the transcript again.** A GM who has edited a transcript can have the events found again and a new summary written from it, without transcribing the recording again. The session's Review page says when the transcript was edited after its events were made. (#1868)
- **[webapp] A server can link to its own terms and its own privacy policy.** Set their addresses in Admin → About this server. The terms are then at the bottom of every page and where people make an account, and the privacy page links to the policy. (#1871)
- **[webapp] Delete your account together with the campaigns you own.** Until now each had to be given to another member first. They move to the trash, where an administrator can still give one to another member, who can restore it. (#1872)

**Changed**

- **[webapp] An add-on is told which recording a question is about.** It gets the session, how long it ran, whether the campaign pays for its own AI, and whether it was recorded live and has no summary yet, so a recording that was allowed to start always finishes. Drafting a session’s plan, and Prep ideas made ahead of time, now have names of their own, for an add-on and in Admin → AI usage & speed. It can also list who owns a campaign. A server without an add-on is unchanged. (#1147)
- **[repo] Recordings have a worker of their own.** While two recordings were processed, reminders and emails waited for them. There is a new `recordings` service in `docker-compose.yml`, which starts with the others on `docker compose up -d` and uses about 250 MB when idle. A setup of your own that starts the worker without `-Q` needs no change. (#1150)
- **[webapp] The join page says that joining means agreeing to be recorded.** It links to the Privacy page. It now also appears for a campaign with no Discord server when the GM can record the room or upload a recording. (#1151)
- **[bot] Recording takes less than half the processor time it did.** The bot decodes Discord's audio directly to what the transcription uses, so one bot can record more games at the same time. Transcripts are as accurate as before. (#1152)
- **[webapp]** The server does much less work for each request a page makes. An open character sheet, the table page and the discussion counts gain the most. The GM's session page also asks about recording less often while nothing is being recorded (#1152)
- **[webapp] Admin → Recording & retention names a session by its number instead of its title,** and a recording that failed shows its reason as it is. (#1396)
- **[webapp] Setting up a server now ends in Admin.** The last button opened a new campaign, while anything skipped was waiting in Admin. (#1848)
- **[webapp] "Process the recording again" on a session's Review page is now "Transcribe the recording again",** beside the new "Summarize the transcript again". (#1868)

**Fixed**

- **[webapp] A recording no longer fails because many others were ahead of it.** It gave up after about 2 hours of waiting for the transcription server. Now it waits up to 24 hours, isn’t shown as stuck while it waits, and still has all its tries if the connection fails later. (#1150)
- **[webapp] Recordings are processed in the order they came in.** When several waited for the transcription server, any of them could go next, and the first could be the last. The wait shown on the session page counts the ones ahead too. (#1150)
- **[webapp] Help says correctly who can read what.** It said that only you can read your notes, but your GMs can too. It said that nothing from a recording is shared before a GM approves it, but players can already read the summary; approval is what sends it to Discord. It also said that the audio is kept until approval, but the recording settings decide that. The privacy page says more plainly that joining a campaign means its GMs can record you.
- **[webapp] A recording that takes more than 8 hours to process is no longer marked as failed while it is still being worked on.** (#1396)
- **[webapp] Administrators no longer see players’ names or session titles in recording problems.** An administrator also can’t restart AI work in a campaign that is in the trash.
- **[repo] A server without the Discord bot can keep recordings and import content packs.** Their shared folder belonged to the wrong user unless the bot had started first. An empty folder is corrected when you update. (#1849)
- **[webapp] Tidier pages without AI.** The note about why AI features are gray is said at the top of Review, no longer beside each part of it, and has room around it everywhere. With AI features off, Prep and the table no longer mention the tools or recording. (#1857)
- **[webapp] Turning AI off now also stops work that is already running.** Before, a recording that was being transcribed or summarized went on being sent to the AI until it was done, and only then was thrown away.
- **[webapp] Try again no longer transcribes over an edited transcript.** When a new summary failed, or an ordinary summary failed twice, Try again transcribed the recording again and replaced the transcript with its edits. It now goes on from the transcript. (#1868)
- **[repo] A working worker no longer shows as unhealthy on a busy host.** Its health check has 30 seconds to answer instead of 10. (#1872)

**Security**

- **[webapp] One person can’t keep the server busy with uploads, searches or AI.** Each has a limit, counted for each person and far above what people do. Whoever reaches one is told when to try again. (#1149)
- **[webapp] Asking for many made-up invite links no longer fills the server’s memory.** The server’s metrics kept every address asked for. They now count by route.

## [5.6.0] — 2026-12-29

The Hosted Groundwork. People can **sign in with a code by email or a passkey**,
so a server no longer needs an identity provider. A wiki page's History shows
**what each save changed**, compares any two versions and restores one. A server
can also run **an add-on**, a separate package with its own pages and rules, and
the unused plan and billing pages are gone.

**6 migrations** (up to `a1435b2c3d4e`). They run by themselves.
`BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from 5.5.0: `make
backup-now`, then `git checkout v5.6.0`, `make migrate-safe` and `docker compose
up -d`. Signing in stays as it is until you set `SIGN_IN` in `.env`: see "Signing
in" in `docs/INTEGRATIONS.md`. Tried on the dev server as `5.6.0-rc1`.

**Added**

- **[webapp] A server add-on can be told what happens.** It hears when a campaign
  or account is made, changed or deleted, and what each AI run used. A server
  without an add-on writes nothing. (#1143)
- **[webapp] A server can run one add-on,** a separately installed package named
  in `QB_ADDON`, with its own routes, jobs and tables. Wayside Table comes with
  none, and nothing changes without one. See `docs/OPERATIONS.md`, "Add-ons"
  (#1143).
- **[webapp] An add-on can have pages of its own.** They open inside Wayside Table,
  from the account menu or from Admin, and a refusal can link to one. A server
  without an add-on shows nothing new. (#1143)
- **[webapp] An add-on can say no.** Wayside Table asks it before a campaign
  becomes active, someone joins, a recording starts, AI is used, a file is
  stored or an account is made, and shows its reason. If the add-on can't
  answer, recording starts anyway. Nothing is asked without an add-on (#1143).
- **[webapp] A server add-on can make a campaign read-only.** Its members can
  still read it, export it, leave it, archive it and delete it. They can't change
  it, and a line at the top says why. Meanwhile Wayside Table deletes none of its
  recordings and doesn't empty its trash. A server without an add-on has no read-only campaigns. (#1143)
- **[webapp] Admin → AI usage & speed counts every AI feature.** Prep tools, wiki
  drafts and suggestions, converted character sheets, title suggestions and `/ask`
  now show what they used, beside recordings. Only use from this version on is
  counted. (#1143)
- **[webapp] Sign in with a code by email.** A server no longer needs an identity
  provider: Wayside Table can email people a code instead, or offer both.
  `SIGN_IN` in `.env` chooses, and a server that has a provider changes nothing
  until you set it. Codes need a mail server (Admin → Email). See "Signing in" in
  `docs/INTEGRATIONS.md`. (#1148)
- **[webapp] Passkeys.** On a server that emails codes, sign in with your device's
  fingerprint, face or PIN. Wayside Table offers a passkey after the first code, and
  Profile → Signing in lists, adds, renames and removes them. They need HTTPS, and
  belong to the host name in `APP_URL`: if that changes, people use a code and add
  new ones. (#1148)
- **[webapp] Profile → Signing in.** See how you sign in, change your address or
  add one, and sign out of every device at once. The old address is told about a
  change and can undo it for 7 days. Changing the address, deleting your account,
  and handing over a campaign or the server now ask for a code when your last one
  is more than 10 minutes old. An administrator can give a new address to someone
  who has lost theirs. On a server that emails codes, only its owner can change the
  mail server. Making or removing an administrator, deleting someone's
  account and giving their campaign to another person ask too. A person with only an
  identity provider isn't asked for codes, and signs in there again before adding an
  address or a passkey. (#1148)
- **[webapp] [bot] `/ask` has a daily limit for each person.** It's 20 questions
  a day. An admin can change it, or turn it off with 0, in Admin → AI models.
  Past the limit, the bot says when you can ask again. A question that gets no
  answer isn't counted (#1820).
- **[webapp] Read, compare and restore any version of a wiki page.** A page's
  History now says what each save changed. You can open any old version as the
  page it was, and see what changed between any two versions: the text word by
  word, the facts and the timeline. **Restore** is offered once you've seen the
  version, and has an Undo. A player's History still holds only what they can
  see of the page (#1825).

**Changed**

- **[webapp] "Put back" is now "Restore".** The versions of a page, a summary,
  a transcript and a sheet, and everything in the trash, now all use the same
  word (#1825).
- **[repo] Dependency updates**, among them FastAPI 0.168.3, Uvicorn 0.58,
  python-multipart 0.0.37, Authlib 1.9.12, Vite 8.4.4 and Playwright 1.66.1.

**Removed**

- **[webapp] Plan & billing and Admin → Plans & entitlements.** Only a hosted server
  would have shown them, and there has been none. A server add-on can bring pages
  like these. `QB_ENTITLEMENTS_PROVIDER` does nothing now: take it out of `.env`. (#1143)
- **[webapp] `GET /api/campaigns/{campaign_id}/loot-totals` is gone.** Nothing
  used it, and it added gold across currencies (#1820).

**Fixed**

- **[webapp] Paragraphs before and after a GMs-only block no longer run together**
  for players when text follows the block with no blank line (#1820).
- **[webapp] When an AI request fails, a GM is told what to do.** They were
  shown the AI provider's own error text, which can name the server or the
  account. That text is now in Admin → Audit log, under "AI requests" (#1820).
- **[webapp] A wiki page's summary or draft is tried again when the AI service
  is busy or away,** up to two more times, before it says it failed (#1820).
- **[webapp] Asking for title ideas or wiki suggestions with no AI model set
  says so,** where it used to look as if it had started (#1820).
- **[webapp] A gold or loot change that can't be passed to Foundry at once is
  tried again.** It was only logged. Changes also no longer risk being sent
  before they are saved (#1820).
- **[webapp] Leaving with something unsaved asks first** on Admin's forms, and
  on a discussion while a reply or an edit is typed (#1820).
- **[webapp] After the browser blocks the microphone, you can choose Discord or
  a file** without reloading the page (#1820).
- **[webapp] "Everything that happened" says when it couldn't load,** with a way
  to try again. It used to show nothing (#1820).
- **[webapp] A GMs-only edit no longer shows players that something changed.**
  When a GM added a GMs-only block to a page, the blank lines around it could
  add a "changed" line to a player's History and Recent changes. The text itself
  was never shown (#1825).

## [5.5.0] — 2026-12-26

The Full Review & the New Name. Quest Board is now **Wayside Table**. This
release also fixes what a review of the whole codebase found. Recordings survive
crashes, dropped connections and short outages. Erasing a person's data reaches
everything it should. Summaries, notices and page history no longer tell players
what the GM has hidden. Typing isn't lost during a save, and scheduled backups
run when they say they do.

**17 migrations** (up to `f1555a1b2c3d`). They run by themselves, and one drops
five old columns that nothing has read since 4.x, so back up first.
`BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from 5.4.0: `make
backup-now`, then `git checkout v5.5.0`, `make migrate-safe` and `docker compose
up -d`. Read "Upgrading to 5.5.0" in `docs/OPERATIONS.md` first: the images and
the repository have new names, the checkout's directory must keep its name, and
an older install may have two tables to hand over afterwards. Then update the
Foundry module from its manifest in Setup. Tried on the dev server as
`5.5.0-rc1` to `5.5.0-rc3`.

**Added**

- **[webapp] The shared screen says when the table is on a break.** **Pause for a break** in Table mode now also puts "Paused for a break" on the paired screen, until the GM ends the break, starts recording again, or shows something. With a screen paired, the GM can pause without recording. (#1555)

**Changed**

- **[docs] Every document follows the wording framework, and every feature and endpoint is documented (#1573).** The operations guide covers room recording (WhisperX voice separation, upload limits, the microphone header), the shared screen (rate limits, the forwarded-address rule for a proxy) and upgrading to 5.4.0, and its Admin labels match the reworked Admin pages. The API reference now covers every route the backend serves, 285 more than before. The README, architecture and integration guides describe v5.4.0, and Help explains recording a room, the shared screen, turns, printing handouts and confirming another time.
- **[webapp] [bot] Messages say what to do in plain words, and name things as the pages do.** Errors about AI models and the bot now send you to **Admin → AI models** and **Admin → Discord**; they named a page that no longer exists. Deleted things wait in the **trash** everywhere (some pages said "bin"). Spelling is American throughout, and messages that quoted a field's internal name now say what's wrong. The statement you agree to when you import a content pack is spelled the same way, so its version is now `2026-12`; packs you already imported keep the version you agreed to. (#1574)
- **[docs] The API document has every route**, and a test keeps it that way. The operations guide names the settings for upload sizes and sign-in length, and the developer notes match the code again. (#1576)
- **[docs] The operations guide's section on exports, imports and pictures** is short enough to read before you need it. What was measured to set each limit moved to `docs/design/import-and-picture-limits.md`.
- **[webapp] The instance's limit on recordings applies to unapproved ones too.** Under "Bin it once approved", a recording nobody approved was kept for as long as that took. If an administrator has set a limit in days, the recording now goes to the trash when it is that old. The usual warning still comes before it is deleted. (#1590)
- **[webapp] Every request to an AI provider goes out through one module (#1669).** Summaries, questions, structured answers and the connection test each had their own copy for each provider. What is sent is unchanged.
- **[repo] The largest backend files are divided by what they do (#1669).** Background jobs, campaign and wiki routes, and transcription and summaries each had one very long file. The jobs keep their registered names and every route is the same.
- **[webapp] Long lists open a part at a time** (#1670). A wiki page's history shows its newest 30 versions, and Admin's Users and Campaigns show the first 100 rows, with "Show more" for the rest.
- **[webapp] An AI provider that refuses a request isn't asked again** (#1670). A rejected key or a request the provider won't take is reported straight away. Outages are still tried again.
- **[repo] The safety steps around updates and backups are tested.** The order
  of `make migrate-safe`, the comparison at the end of the PostgreSQL upgrade,
  the refusal to write a backup that can't be restored, and the compose files'
  start order and private ports. (#1675)
- **[webapp] [bot] Quest Board is now called Wayside Table (#1798).** The app, the bot's posts, emails, calendar feeds, the Foundry module, Help and the docs all use the new name, and the footer says what it used to be called. Your address, sign-in, campaigns, saved files and paired Foundry worlds are unchanged. If you run a server, the Docker images and the repository have new names too: see "Upgrading to 5.5.0" in `docs/OPERATIONS.md`.
- **[webapp] Profile no longer offers to link a Matrix account, because nothing used it.**
  One you linked before is still listed, and can be unlinked. (#440)
- **[webapp] Pathfinder 2e sheet** says that fractions of Bulk are ignored when the total is compared with the limits.
- **[webapp] The audit log** records members added or leaving, and public analytics links made or revoked.
- **[webapp] An import** writes to the server's log how many rows it couldn't read.
- **[webapp] A player can type their own level only on a sheet filled in by hand.** On a sheet that was imported, converted or made step by step, the GM types it, or the player uses Level up when a level is waiting. (#1710)

**Removed**

- **[webapp]** The `/api/campaigns/{id}/npcs` routes (list, add, change, delete).
  Nothing in Wayside Table, the bot or the Foundry module called them: people a
  party meets have been wiki pages for a long time. NPCs already stored are
  still exported, imported and erased as before. (#1668)
- **[repo]** About 80 functions, components and labels that nothing used, and
  the exact copies of five helpers, now one of each. One of them decides who may
  see a post in Discussions, so there is a single rule for it. (#1668)
- **[repo] `scripts/seed_dev.py`**, which nothing used. The demo campaign in `webapp/backend/demo` replaces it.

**Fixed**

- **[webapp] "Too many tries" answers in the same shape as every other error**, and says how long to wait. The bot's session history request reads one campaign, and refuses when it can't tell which campaign is meant. (#1577)
- **[bot] Restarting the bot no longer deletes in-person recordings.** Any that were more than an hour old were removed, finished or not. At startup it now removes a session's folder only when nothing in it, at any level, holds anything. (#1580)
- **[webapp] Erasing one person's recordings no longer touches anyone else's words.** A name that several people have spoken under, such as "GM" when two people take turns running the game, is now matched only in the sessions where it was theirs. Where Wayside Table can't tell whose words they are, it leaves them and says so in the audit log. (#1581)
- **[webapp] Erasing one person's recordings now reaches everything it should.** It works when two erasures run together, when the person is removed or deletes their account straight after, and when a recording is still being captured or transcribed. Whoever asked is told when it's done, or that something couldn't be erased. Removing someone, or leaving, now says that recordings stay. There is a database migration. (#1582)
- **[webapp] Erasing somebody's recordings now reaches the words it used to miss.** It also takes the
  word timings behind their lines, lines and quotes under the name they chose to be called or under
  "Name (Character)", the second paragraph of a line edited by hand, quotes whose speaker was typed
  with different capitals, and their Discord nickname in the recording's own files. Leaving a campaign,
  being removed from it, or deleting a character or an account now also takes the Foundry sheet link and
  anything still queued for it. (#1583)
- **[webapp] The erase confirmation counts what the erase will really do.** It names a recording of the
  whole room that goes with everyone's voices in it, messages typed in Foundry, lines and quotes that
  will be left because they may be somebody else's, and recordings that aren't ready to erase yet.
  (#1584)
- **[webapp] One campaign can't stop the nightly clean-up for the others.** A very large number of days or months for keeping recordings or transcripts used to stop every campaign's clean-up, and Admin's list of recordings wouldn't open. Days now go up to 36,500 and months to 1,200, and both settings pages say so. If one campaign can't be cleaned up, the others still are, and it is tried again the next night. (#1587)
- **[webapp] Something restored from the trash while the nightly purge runs is kept.** The purge checks each campaign, page, map, recording and transcript again just before it deletes it. (#1588)
- **[webapp] Audio and transcripts are never deleted without the 3-day warning.** That now holds after a campaign is restored, after the trash's days are shortened and after a session is recorded again. A restored recording goes back to the state it was in, and the admin page says so if it will go back to the trash the same night. (#1589)
- **[webapp] Retention reaches every recording.** All takes of a re-recorded session are deleted together, and in-person recordings that nobody finished now go to the trash when the campaign's window for audio runs out. (#1590)
- **[webapp] A campaign in the trash stays quiet.** Its votes no longer close and announce a session, its sessions leave the calendar feed, and the Discord bot, series pages and emailed answer links treat it as gone. Its trashed pages and maps wait until it is restored or purged. (#1592)
- **[webapp] Merging two wiki pages keeps everything that belonged to both.** Files, a character sheet, map markers, quest details, treasure, party places, notes and more used to stay behind on the merged-away page, and were lost when the bin was emptied. They now move to the page you keep. Wayside Table says so, and changes nothing, when a merge would show someone a page they can't read, when the pages have different players and one holds something private, or when both have a character sheet. (#1594)
- **[webapp] A party can no longer be deleted while a map, an atlas, a map pin or something shown at the table is shown to that party only.** Deleting it used to change who could see them. A party with a trail on a map now says so instead of failing. (#1595)
- **[webapp] A wiki page's facts and events can be edited after something they link to is deleted for good.** One dead link used to stop every change to the list. It is now left out when you save, and the fact or event stays. (#1596)
- **[webapp] Pinning something again puts it back on the later shelves as it was.** Unpinning used to delete the cards on later sessions with their notes, scenes and hit points, and Undo only made empty ones. A card you took off a shelf yourself still stays off. (#1597)
- **[webapp] The Files page knows about every place a file is used.** A file pointed at from a page's facts or timeline, from a discussion, or from another page when its own page is in the trash is now listed as in use, and removing it shows you the lines that would break. A full disk no longer costs a page its old picture when you replace it. The files of pages and maps deleted for good are now cleared from the server. (#1598)
- **[webapp] A set of noble house names is varied (#1601).** No two share a first letter, like the other styles, and a set no longer takes the server up to half a second.
- **[webapp] Scheduled backups run on every instance (#1602, #1603)** — The
  admin page said backups were on, but the nightly job did nothing until
  someone pressed Save on that page. It now runs at 3:00 AM UTC unless you turn
  it off. If you never saved the page, your first scheduled backup will be the
  one after this update.
- **[webapp] Administrators are told when a scheduled backup fails (#1603)** —
  The notification links to Admin → Backup. A backup cut short by a restart is
  marked as failed instead of leaving no record.
- **[webapp] An unfinished backup no longer replaces a good one (#1602)** — A
  dump that timed out or ran out of disk was counted as the newest backup, so
  several in a row deleted the good ones. A dump now has an hour instead of
  five minutes; `BACKUP_DUMP_TIMEOUT_SECONDS` changes that.
- **[webapp] Daily and monthly jobs run on time after a redeploy (#1602)** —
  Their timers restarted with each new container, so an instance redeployed
  daily could go without them.
- **[webapp] `/metrics` reports what the worker counts (#1603)** — Failed tasks,
  failed bot deliveries and failed backups always read 0 there. It also gives
  the time of the last successful backup.
- **[webapp] Changing the folder of an off-site backup keeps its saved keys.** Editing the destination on the Backup page used to save the placeholder shown there in place of the keys, so the next backup could not be sent. If you change more than the folder, Wayside Table now asks for the whole destination again. The backup settings are also encrypted in the database from now on; if your destination has keys typed into it, the server log asks you to replace them after the upgrade. (#1604)
- **[webapp] A session's recordings are transcribed one at a time (#1608).** Two
  recordings of one session could be transcribed at once, and the last to finish
  replaced the other. The bot now keeps the second one and sends it again when it
  next starts, including when the session is being recorded in the room. A
  transcript a GM writes while a recording is being transcribed is
  kept, and the new one goes in Versions. A new transcript no longer inherits the
  deletion date of an old one in the bin.
- **[webapp] A short speech server outage no longer loses speech (#1609).** While
  the server is busy or can't be reached, the transcription waits and tries
  again. If a few clips still can't be transcribed, the session's review says how
  much speech is missing. If more than a quarter is missing, the transcription
  fails so that you can process the recording again.
- **[webapp] Naming the voices keeps your corrections to the transcript (#1610).**
  Naming voices again after editing the transcript changes who spoke and leaves
  your words alone. Lines the server couldn't match to a voice are kept, as a
  last voice of their own. Lines you took out one by one stay out, and naming
  lines one after another no longer pushes the first transcript out of Versions.
- **[webapp] An uploaded recording no longer guesses when it started (#1611).**
  Wayside Table used the time of the upload, which put Foundry's rolls and chat in
  the wrong place in the transcript. It now uses the time the session started.
  Deleting a room recording also clears its start time, so the next one gets its
  own.
- **[bot] Recording a session again after a restart no longer loses audio.** If the bot restarted while recording and you recorded the same session again, the second recording could overwrite the first, or be deleted as a leftover because Wayside Table already had an earlier one. Each recording of a session is now kept and sent separately. A restart while a recording was being saved no longer sends an incomplete one. (#1613)
- **[bot] A full disk or a lost voice connection no longer spoils a recording.** One failed write to disk used to end every speaker's track while the bot still said it was recording, and Wayside Table then refused what had been captured. The bot now keeps recording through a disk error, says so in the channel and on the recording panel, and fills what it couldn't save with silence. If someone disconnects it from the voice channel, it ends the recording, says so, and sends what it captured. (#1614)
- **[bot] A network drop no longer ends a recording.** The bot goes back to the voice channel and carries on in the same recording. It says in the channel how long it was away, and the recording panel says when it is trying to get back. The time it was away is silent in the recording. If it can't get back within 15 minutes, or if someone disconnected it, it stops and sends what it has. (#1614)
- **[bot] Changing your RSVP in Discord keeps the new answer.** The bot takes your old reaction off, and it was recording that as another answer, so a "coming" could turn into "can't make it". Taking a reaction off yourself now takes the RSVP back. (#1615)
- **[bot] Removing a time from a vote no longer moves the other letters.** Each letter keeps the time people pressed it for, and the removed time's letter is retired. (#1615)
- **[bot] Wayside Table says when the bot can't add reactions to a post.** A poll or confirmation posted without them used to ignore every answer. Now answers count if players add the reactions themselves, and the campaign page says which permission is missing. (#1615)
- **[bot] You're told when a reaction couldn't be recorded** because Wayside Table couldn't be reached. (#1615)
- **[webapp] [bot] Votes, RSVPs, notes and ratings sent from Discord follow the same rules as the ones made in Wayside Table.** They count only for members of the campaign, and an RSVP counts only while RSVPs are open. A reaction that can't count is taken off, with the reason (#1616).
- **[bot] A brief Discord outage no longer loses a post.** The bot tries again for a short while before giving up, never posts the same thing twice, and tells Wayside Table when a post did not get through (#1617).
- **[webapp] Undoing a reveal also removes a Discord post that was still on its way.** Pressing Undo while the bot was posting used to leave the message in the channel or DM (#1618).
- **[bot] A full disk no longer stops the bot from starting** when it has a recording to hand over again (#1619).
- **[webapp] A new character only picks up a wiki page that is free.** Adding a
  character links it to a page already waiting under the same name. It now does
  so only when that page belongs to nobody else; otherwise the character gets a
  page of its own. A GM can still choose any player character page, except one
  in the trash.
- **[webapp] A one-shot is always made together with its session.** If the
  session could not be made, the campaign used to be left behind without one.
  (#1624)
- **[webapp] The loot list keeps an unidentified item's real name from players even when they can't open its page.** Before, the party's name for the item was used only when the player could read the page. (#1627)
- **[webapp] Saying you're coming no longer decides whether you turned up.** A ✅ in Discord marked the player as attended before the session had happened, and any RSVP stopped the recording from filling in their attendance. The two are now separate, and the "attendance" list after a session leaves out anyone nobody has marked. Until attendance is filled in, recap emails go to the people who said they were coming. They only ever go to people still in the campaign. (#1634)
- **[webapp] Everyone hears when a session is called off, moved or put back** — Stopping a series and canceling its sessions, changing the time of a whole series, and putting a canceled session back now tell everyone, as doing it to one session already did. Changing a series' time also asks for answers again, because the old ones were about the old time. Sending a confirmed session back to a vote takes the old time off people's calendars. A campaign that posts to its own Discord webhook now gets a message when a session is canceled (#1635).
- **[webapp] A vote nobody can make no longer confirms a time, and a session you move or reopen stays the way you left it (#1636).**
  When a time vote reached its closing time with nobody free, Wayside Table confirmed the first time anyway, sometimes one that had already passed. Now the vote stays open and the GMs are told. A tie goes to the earliest time, and only times still to come count.
  - A vote you start again keeps its own closing time and reminder. The first vote's timer could close it early.
  - A session in progress that you move to a later day is confirmed again, instead of being marked as played.
  - A session you move back from completed stays there, instead of being completed again within five minutes.
  - A session still being recorded in Discord isn't completed until the recording stops.
  - One session that fails to update no longer holds up everyone else's.
- **[webapp] Taking a session out of its series no longer leads to a second one at the same time.**
  A series that can't be worked out no longer stops new sessions being made for
  the others, a session you titled yourself keeps its title when you rename the
  series, and a series can't be saved with a required part missing or with its
  last date before its first. (#1637)
- **[webapp] A time zone is checked when it is saved.** The older names some
  browsers still report, such as Asia/Calcutta, are understood. (#1637)
- **[webapp] Removing every reminder from a campaign turns reminders off.** It used
  to bring back the usual three (7 days, 24 hours and 1 hour), and a campaign that
  had never chosen showed none in its settings while three went out. (#1638)
- **[webapp] A reminder that came due while the server was away for up to an hour is
  sent when it is back,** saying how long is really left. If several were missed, only
  the nearest is sent. (#1638)
- **[webapp] Reminders posted through a Discord webhook say the right time left** for any
  reminder time, not only the usual three. (#1638)
- **[webapp] "Add to calendar" works for any session title,** including one with a curly
  apostrophe, an accent or an emoji. (#1639)
- **[webapp] The turn order can be edited after Next, and a fight can always be ended.** That includes a fight from Foundry after Foundry is disconnected. Completing a session ends its fight, and two GMs changing the turn order at once no longer overwrite each other. (#1640)
- **[webapp] Two people starting a fight, adding the same card to the table, or moving the same character to a party at the same moment no longer get a server error.** (#1640)
- **[webapp] A highlight a GM adds after approving the session is shown to players.** (#1641)
- **[webapp] One person's weekly digest failing no longer stops everyone else's,** and a
  digest missed at its usual hour is sent later the same day. (#1641)
- **[webapp] A page's History starts where the page was shared (#1644).** When a GM shares a page with players, they see the versions from then on, and GMs keep all of them. Versions saved before this release have no record of who could read them, so a player sees those only on a page they made or had already edited.
- **[webapp] History uses a page's current name for players when the old one is a former name they can't see (#1644).**
- **[webapp]** **A page's summary no longer tells players what you've just hidden.** When you hide or remove text, rename a page, or change the name players see, the old summary goes at once and a new one is written. A summary that was being written while you made the change is thrown away. (#1646)
- **[webapp] Saving and opening a very long wiki page no longer slows Wayside
  Table down for everyone.** Pages with thousands of blank lines, or long runs
  of spaces in a heading or a footnote, took far longer to read and compare
  than they should. (#1647)
- **[webapp] Accepting a draft of a wiki page no longer undoes edits made after
  the draft was written.** If the page has changed, Wayside Table says so and
  shows it as it is now before the draft can replace it. A rename made in the
  meantime is kept, and a stat block draft leaves the page's text alone. The
  same goes for a suggestion being merged into a page while someone edits it.
  (#1648)
- **[webapp] A wiki page's History and the Recent changes list now include
  renames and timeline edits.** A change that only GMs can see is no longer
  announced to players after a later edit. (#1649)
- **[webapp] A campaign's export can be imported again.** An import refused the
  file when two sessions had no title, or when two wiki pages had the same
  title, because their text files got the same name. Each now gets its own name,
  and exports made before this fix can be imported too. A long campaign's
  export could also be larger than an import reads. It no longer holds each
  transcript twice, and if it is still too large, the oldest versions of
  transcripts and summaries are left out and the README lists them. (#1652)
- **[webapp] An imported campaign keeps its settings and its ledger.** An
  export now carries every campaign setting, such as how long recordings and
  transcripts are kept, the quorum and the transcription language; before, most
  came back as the server's defaults, so a transcript a GM had chosen to keep
  could be deleted. Loot, gold and milestones keep their dates, and loot held by
  an NPC or a place stays with them. What a character held goes to the party's
  pool with a note of who had it. Something shown only on the shared screen no
  longer appears in every player's list. (#1653)
- **[webapp] A campaign file's settings are checked when it is imported.** A time zone,
  reminder time or voting setting that the settings page would refuse is left at its
  default; before, it was stored as it was or the import failed with a server error. (#1654)
- **[webapp] One campaign whose reminders can't be sent no longer holds up reminders for
  the others,** and a reminder can be at most 30 days before a session. (#1654)
- **[webapp] "Start from this" copies what it can and says what it couldn't.**
  One content pack that couldn't be copied used to cost the new campaign its
  other packs and every invitation, while the page said it was done. Now only
  that pack is left out, and the page names it before it opens the new
  campaign. (#1655)
- **[webapp] Cards on the GM's table stay up to date.** A card you already have now picks up changes made elsewhere, so hit points and a co-GM's notes no longer go stale. If somebody else changed a card's notes while you were writing, Wayside Table says so instead of saving over them, and two hit point changes at the same moment both count. (#1659)
- **[webapp] Anything shown on Discord can be taken back.** What you show the table is saved before it is sent to Discord. If it can't be sent, Wayside Table says so and nothing counts as shown. (#1660)
- **[webapp] Everyone sees whether their own session is being recorded (#1661, #1757).**
  When two campaigns share a Discord server, only the one being recorded says so.
  When a microphone in the room is recording, players are told as well as the GM.
- **[webapp]** **A reputation change recorded without a session no longer stays the current one for good.** It used to count as later than every session's. It now takes its place after the sessions recorded before it, so the next change you record becomes the current standing. (#1662)
- **[webapp] The database is tidied, and checked against the app's own description of it** (#1666). Twenty-two indexes that repeated another are gone, four useful ones are added, and a test now fails if a migration and the app disagree. The upgrade also drops five old columns that held each member's character from before a player could have several: the app moved that data in an earlier release and hasn't read them since. Downgrading past 4.5.0 works again. On an older install where the administrative database role still owns the two NPC tables, the upgrade leaves one index out and says so: see "Upgrading to 5.5.0" in `docs/OPERATIONS.md`.
- **[webapp] A GM can record where the party stands, and change a party** (#1667). The party page showed standings but had no way to add one. Now you can record a standing with an organization, change it as the story moves on, correct or remove a line (with Undo), and choose who sees it. You can also rename a party, set its home base and page, correct someone's place in it, put back someone who left, and delete a party nobody has been in.
- **[repo] Restoring a backup is one command and can't damage the database
  (#1671)** — `make restore FILE=backups/…` restores beside the live database,
  checks the result, then swaps the two. The steps in the operations guide
  failed when an update had added tables since the backup, and left a mixture
  of old and new data.
- **[webapp]** **An update lets running jobs finish.** `docker compose up -d` now waits up to 5 minutes for the worker instead of 10 seconds. (#1673)
- **[webapp]** **The scheduler's health check notices a scheduler that has stopped working.** The container counted as healthy as long as it ran, even if reminders, backups and clean-up had stopped. (#1673)
- **[webapp]** **A vote on session times closes when it said it would, even if Wayside Table was updated or restarted in between.** So does the reminder for people who haven't voted. Before, either could arrive days late if the update came while a transcription was running. Changing how long votes stay open now affects the next vote and leaves an open one alone. (#1673)
- **[repo] A release tag is checked before anything is published.** The tag
  must be the version in the code, CI must have passed on that exact commit, and
  a final release must have its changelog section. `:latest` moves only to the
  newest final release, so a patch to an older version no longer takes it back.
  (#1674)
- **[repo] CI no longer skips what a failed or cancelled run left untested.** A
  push is compared with the last push run that passed on its branch. A backend
  change to the text the frontend tests read now runs those tests too. (#1674)
- **[repo] The dependency audit stops when it can't read its results**, instead
  of passing. (#1674)
- **[repo] The Foundry module's tests run in CI again.** The step passed without
  finding a single test; it now fails when it runs none. (#1674)
- **[repo] The Playwright image and package can't drift apart.** The image is
  named once, and the version check compares the two. (#1674)
- **[webapp] An empty number box in the settings is an error, not a 1.** Clearing
  how many backups to keep, or how long recordings and transcripts stay, and
  saving stored 1, so the next nightly run removed far more than anyone chose.
  Backup, Recording & retention, Email, Plans & entitlements and the setup pages
  now say what to type, and save nothing until the box holds a number the
  setting can take. (#1678)
- **[webapp] Clearing an AI address or model in Admin now clears it.** The page
  said "Saved" while the server kept the old one, so recordings went on being
  sent there. The form is now redrawn from what was stored. (#1679)
- **[webapp] Saving AI models or Email saves everything or nothing, and says
  why it was refused.** A refused value could leave half the form stored, and
  the page blamed the connection. An emptied number box is now an error on that
  box, and a context window nobody typed is no longer stored as if someone had.
  (#1622)
- **[webapp] A saved key or email password belongs to the server it was entered
  for.** Changing to a different server removes it, the page says so before you
  save, and a key can be removed on its own. (#1623)
- **[webapp] A page that couldn't load something now says so, instead of showing it as empty.**
  Weekly times, time away and the calendar link in Profile offer Try again, and can't be saved over or replaced until they have loaded.
  An invitation or an email stop link is only called dead when it is; anything else offers Try again.
  Ownership, and Users, Campaigns and Plans in Admin, no longer stay on a busy sign when a request fails. (#1680)
- **[webapp] Setup and Admin no longer report what they haven't checked.**
  A setup step whose settings never loaded isn't marked done, and Admin's front page says when work is waiting for the AI, instead of always "Nothing stuck". (#1680)
- **[webapp] When something can't be saved, the page says why.**
  The server's own reason is shown when it refused, and "didn't answer" only when it didn't. A refused field no longer reads `[object Object]`. (#1681)
- **[webapp] Failures that went unsaid are now shown.**
  Turning off a calendar link, replacing or turning off an analytics link, leaving a campaign, shortening how long recordings stay and deleting a test of the bot each say so in the dialog when they fail. (#1681)
- **[webapp] Weekly times that run past midnight are explained, and a channel ID can be typed when the bot can't list the channels.** (#1681)
- **[webapp] What you type while a settings form is saving is kept.**
  Resetting a wiki template no longer puts its text in another kind's box, and opening another character's form on the People page asks before it discards the one you were writing. (#1682)
- **[webapp] Admin's Health, recordings and backup tables keep their rows while they refresh.** (#1682)
- **[webapp] Handing on a second campaign no longer keeps the person picked for the first.** The dialog in Admin → Campaigns showed one person and sent another. (#1683)
- **[webapp] Changing a series to end on a date, or after a number of sessions, asks for the date or the number.** Left empty, the series used to repeat for ever. (#1684)
- **[webapp] Settings, Profile, Setup and Admin work better by keyboard and with a screen reader.** "Saved", "Copied" and test results are read out. When the button you pressed goes away, the keyboard moves to what took its place, instead of the top of the page. Row buttons in Admin say whose row they open. (#1686)
- **[webapp] Admin's Users and Campaigns tables keep their rows while they refresh.** (#1686)
- **[webapp] A worker that stops in the middle of an AI job no longer blocks
  the queue.** Opening the queue page in Admin could leave the lost job first
  in line for good, so no summary or transcription ran after it. (#1688)
- **[webapp] A long transcription keeps its place in the queue**, so a second
  job no longer starts on the same GPU beside it. (#1688)
- **[webapp] An AI rewrite that was cut off is no longer offered as finished.**
  Approving one replaced the rest of the page with nothing. The draft now fails
  and says why, and the page stays as it was. (#1689)
- **[webapp] A handout that can't be posted to Discord isn't shown either.**
  Wayside Table could say a handout failed after players had already been shown
  it. It now checks for a Discord channel first, takes the handout back if
  Discord can't be reached, and says so. The "post to Discord" choice appears
  only when the campaign has a channel. (#1700)
- **[webapp] A handout can only show a file from its own page.** (#1699)
- **[webapp] A map's new picture shows straight away.** After a GM replaced a
  map's picture, browsers could keep showing the old one for up to an hour.
  (#1701)
- **[webapp] Taking back what is on the shared screen clears it (#1703).** The thing shown before it used to come up again.
- **[webapp] Smaller map and scene fixes (#1703).** Two people naming a scene the same at the same moment are told the name is taken, instead of seeing an error. A new map can open only from a marker in its own campaign, and a marker can't be placed at a position no map has.
- **[webapp] Pathfinder 2e sheets work out Bulk and Strike damage by the
  rules.** Light items no longer tip a character over their Bulk limit, thrown
  weapons add Strength to damage, and being enfeebled lowers it. Weapon
  specialization can be switched on under Strikes. (#1705)
- **[webapp] D&D 5e sheets handle low scores by the rules.** Heavy armor ignores
  a negative Dexterity modifier, and every level adds at least 1 hit point.
  (#1705)
- **[webapp] Putting back an older version of a sheet no longer undoes what has happened since (#1708).** Uses spent, spells cast and rests taken stay as they are now, and so does damage: levelling up, putting the sheet back and levelling up again used to add hit points each time. A field you have hidden since stays hidden, and one that was hidden then is hidden again.
- **[webapp] Editing a list on a sheet no longer gives back uses spent in the meantime (#1708).** A list is saved whole, so a page that had been open for a while put its old counts back.
- **[webapp]** **Saving a wiki page no longer writes over someone else's work.** (#1715)
  "Keep mine" while editing one section finds that section again if the page has changed, and never replaces another.
  After someone else saves, facts, pronouns and other fields you didn't change keep their newer values, and the page says what you both changed.
  "Save, and make pages" now notices when someone else has saved, and pressing Ctrl+S twice saves once.
- **[webapp] Words typed while a picture uploads are kept.** The picture goes in
  where it was asked for, in the text as it now is. A new wiki page that was
  never created is offered again the next time you open the editor on the same
  device, where before the kept copy was wiped. (#1716)
- **[webapp] A player's suggestion says everything it changes.** A change to the
  facts or the timeline is named beside the text, on the list of suggestions and
  on the page where the GM reads it. A player suggesting a change to a page is no
  longer offered dice that make new pages, which the server always refused.
  (#1717)
- **[webapp] "Add a chapter" adds one to a story you have edited (#1718).** Nothing was ever added to an edited story,
  although the page said the chapter was being written. The new chapter now goes after your text, which stays as it is.
  The page also waits until the chapter or the rewrite has really arrived, says so when it takes too long, and no
  longer closes and reopens the story each time it checks.
- **[webapp] The world calendar's date picker saves the date it shows.** Choosing
  another month or year takes the chosen day along. In the calendar editor,
  typing a new week length no longer wipes the names of the days, and leap-year
  rules with large numbers get an explanation where they used to freeze the page.
  (#1719)
- **[webapp] Moving a map marker stays on its own map.** Opening another map puts
  down the marker being added or moved, so a click there can't save that map's
  position. (#1720)
- **[webapp] "Link all" links names in ordinary text only.** Notes for one
  person, headings, code, footnote marks and web addresses are left alone, and
  names with accented letters are found. Links and emphasis in a heading now show
  as they do in the text. (#1721)
- **[webapp] Wiki pages say when they couldn't load.** The editor, drafts,
  suggestions, wiki health and handouts used to say "Loading…" for good if the
  list of campaigns failed. They now show what happened with a "Try again"
  button, and so do the campaign's settings. (#1722)
- **[webapp] The wiki and calendar pages work better with a keyboard and a
  screen reader.** Focus moves to the next sensible place when something is
  removed, linked, put back or saved, and lists stay on the page while they are
  read again. What is wrong is tied to its box, and a search says how many
  results it found where it used to read out the whole list. (#1723)
- **[webapp] Leaving the session page no longer stops a microphone recording
  (#1726)** — the recording carries on while you use Wayside Table's other pages,
  and every page says it is running, with a way back to it. Signing out and
  deleting your account wait until it is stopped and sent. A session that runs
  long isn't marked played while its microphone is still recording.
- **[webapp] Canceling an uploaded recording removes that file only (#1727)** —
  it no longer deletes what the microphone recorded for the same session. A
  canceled upload stops even while it is starting, and Wayside Table says when it
  couldn't cancel. Resuming an upload with a different file is refused, so 2
  files can't be joined into one. A session marked played before its microphone
  recording was finished now shows that recording, with a button to end it.
- **[webapp] Recording in the room holds up with two devices, a phone call and a bad connection (#1728).** A second device says the session is being recorded and offers only "Take over", instead of calling it stopped. The device that was taken over stops and says what it hadn't sent. A muted microphone is said on every page. A send that hangs is tried again, a refused one can be tried again without stopping, and a finish whose answer was lost no longer shows an error.
- **[webapp] You stay signed in for as long as you are using Wayside Table.** Sign-in used to end eight hours after you signed in, even in the middle of a session or a recording. It now ends eight hours after you last used it. (#1729)
- **[webapp] A repeating session needs the campaign's time zone.** Without one, the sessions were set up in UTC, hours away from the time that was typed. The form now asks for the time zone first and links to the setting. Series you already have are unchanged. (#1731)
- **[webapp] Typing quickly on a session no longer loses text.** This covers initiatives and session notes. If someone else changed the session while you were editing it, **Try again** now works, and saving a summary or transcript warns you instead of overwriting their version. (#1732)
- **[webapp] Updating a content pack keeps everything linked to it.** Wiki pages,
  prep and pinned cards stay linked to their rules when a newer version is
  loaded. While a large file is being read, and if it fails, the version you have
  stays in use. A sheet the new version no longer has isn't offered for new
  characters, and loading a pack under another game system now warns. (#1739)
- **[webapp] A content pack that an administrator turns off stays off.** Loading
  its file again doesn't turn it back on, and the campaign's GM can't replace,
  export or remove it. Its character sheets are turned off with it, also when
  that happens through a rightsholder notice, and wiki pages stop showing facts
  from it. (#1740)
- **[webapp] Rules show the credit their own license asks for.** An entry with
  its own license shows it beside the text, and a pack lists every license its
  entries carry. License notices from 5etools files are kept complete. Import a
  5etools pack again to get the full notice. (#1741)
- **[webapp] Imported D&D rules keep their higher-level text and weapon damage.**
  Open5e spells say what they do at higher levels, and Open5e creatures list
  reactions, legendary actions and the rest under their own headings with their
  limits. Attacks from current Foundry D&D packs have their damage. Import a
  pack again to get these. (#1742)
- **[webapp]** After "Update from Foundry" or "See what's different" failed,
  "Try again" sent the Wayside Table sheet to Foundry and wrote over the changes
  made there. It now repeats what failed. A send Foundry doesn't answer within
  30 seconds now says so and offers "Check again". (#1747)
- **[webapp] Character sheets and prep sheets no longer lose what you type during a save.** Leaving the page mid-save, putting a value back, and typing after a refused save all keep your last edit, and **Draft the plan** waits until the sheet is saved. (#1748)
- **[webapp] Leaving a hit point box you didn't change no longer undoes damage somebody else recorded.** (#1749)
- **[webapp] A reply you are writing stays on screen when the thread is locked.** You can read and copy it, and the page says why it was not posted. Acting on a reply somebody else has just deleted no longer replaces the whole discussion with "This thread isn't here". (#1750)
- **[webapp] A rumor can be posted in a campaign with no quests.** The page said it could start without one and then refused to post it. When the list of quests can't be loaded, the page now says that instead of saying there are none. (#1751)
- **[webapp] Prep sheets keep links and results with what they belong to.** Deleting or adding a line in the drafted plan no longer moves shelf cards and wiki links to the next scene or NPC, and voice cues or read-aloud text stay with the article they were made for after you pick another. (#1752)
- **[webapp] Sheets and discussions keep your place on the keyboard.** Casting a spell, marking a slot, changing a condition, removing a row and editing a reply no longer send you back to the top of the page. A screen reader is told when hit points, slots and conditions change, how many articles a search found, and which box an error is about. (#1754)
- **[webapp] An app update no longer reloads a page with unsaved text in it.** It waits for text boxes in every open tab, and the update message no longer promises that nothing will be lost when something could be. A short network failure no longer shows as an update. (#1755)
- **[webapp] Search stays in the campaign you are in.** After you went to another campaign, the same words could show the results of the one you had left. A GM who had been searching transcripts could also find that search stopped working in a campaign where they only play. (#1758)
- **[webapp] An offer to take over the server shows on the home page.** It was counted among the things waiting for you, and its row was missing. (#1759)
- **[webapp] Signing in takes you to the page you were opening.** Links from email and Discord, and the page you were on when your sign-in ran out, are no longer swapped for the dashboard. The sign-in page also says when your sign-in ran out. (#1760)
- **[webapp] The keyboard ring and the edges of controls are easier to see.** The ring stands out on the top bar and the Contents, and search boxes and switches have a stronger outline. Tabs with nothing chosen can be reached with the keyboard, errors under a box are read out as they appear, and the recording clock is no longer read out every second. Bringing a campaign back takes you to it, and if that fails, the message says what went wrong. (#1761)
- **[webapp] An invite link is called dead only when it is** (#1764). If Wayside Table couldn't check a link, Home now says why instead of saying the link doesn't work. "Not now" and "Skip" also say when they failed, and a star or wish that had already been sent counts as sent.
- **[webapp] Calendar feeds and pictures opened in the browser load from the server**, not from the installed app's stored copy, and links to a section with an accent or a space in its name go to that section. (#1764)
- **[webapp]** After a GM kept Foundry's version of a character, every later
  update and portrait from Wayside Table was refused in Foundry. They now go
  through. The same is fixed for a character whose first "Use Wayside Table's"
  send failed. Portraits need the updated Foundry module. (#1765)
- **[webapp]** A character whose first send to Foundry was interrupted, by a
  closed tab or a lost connection, stayed in Foundry without most of its items.
  The next send now finishes it. When the link moves to another GM's browser
  during a send, the first browser stops, so items are no longer made twice.
  Needs the updated Foundry module. (#1766)
- **[webapp]** What Foundry keeps from the players now stays with the GM in
  Wayside Table. Secret blocks and GM-only notes are left out of handouts, rolls
  and chat, and a creature whose name the players can't see is "A creature" in
  the turn order, on the players' view and the shared screen. Needs the updated
  Foundry module. (#1768)
- **[webapp] A build sent to Foundry isn't reported as changed there before Foundry has reported it back** (#1772). When Foundry took a build without sending a copy back, the sheet compared it with an older report. It now waits for the next one.
- **[webapp] Sending to Foundry says what really happened** (#1776). "Send to the live scene" no longer reports success when the same NPC was already on its way without a token. A failed send goes from Settings once the thing has been sent, a handout that ran out of time isn't said to have waited 14 days, and trying again after Foundry didn't answer can't make a second copy.
- **[webapp] A linked character's sheet says when Foundry isn't keeping it up to date** (#1776): when the character is gone from the world, or when more than 20 are linked. Its hit points and spells can then be changed in Wayside Table. A character with more than 100 ledger items says how many aren't in Foundry.
- **[webapp] The Foundry module keeps a working pairing when a new code is mistyped**, says when the browser refuses the connection, shows a handout that was saved but never shown, and leaves pages the GM wrote in a handout's journal alone. Its whispers say whether something was added, updated or taken back. (#1776)
- **[webapp] Unpairing a world also unties its maps from the campaign's scenes**, "Previously on" goes out when another GM's browser takes over, and an old "no longer in Foundry" suggestion can't take an item from whoever holds it now. (#1776)
- **[webapp] A creature's stat row keeps its words in Foundry** (#1776). "115, regeneration 20" fills in the hit points, and the whole line goes in the notes.
- **[webapp]** Erasing someone's recordings now covers in-person recordings that
  are being transcribed, and says so when one is still waiting to be. (#1785)
- **[webapp] "Revealed" in the wiki's recent changes** lists pages again: showing a GMs' page to anyone, or a page to the whole table, is now recorded. Pages shown before this release aren't listed.
- **[webapp] Character import preview** shows lists as words, and no longer leaves out a change near the end of a long list.
- **[webapp] Level-up** no longer offers an empty feat list when a feat on the sheet has an unreadable rules link.
- **[webapp] A slow message broker** no longer stalls requests when a gold or loot change is queued for Foundry.
- **[webapp] Lost connections and server errors** show a plain sentence instead of "Failed to fetch" or "Internal server error".
- **[webapp] Admin pages** no longer say "Saved" after you change the form again, and backup sizes use the same units as other file sizes.
- **[webapp] An open "Update to version" dialog** no longer closes when the sheet saves, and "Confirm the session" can't be pressed twice.
- **[webapp] A prep tool's run** isn't called failed after one missed check, older discussion threads that couldn't load say so, and a deleted page in the wiki's recent changes says it was deleted.
- **[webapp] A struck event** says "struck by a GM" instead of "struck by you", since another GM may have struck it.
- **[webapp] Trying a failed recording again** is recorded in the audit log, and is refused for an approved session or a transcript in the trash.
- **[webapp] Changing your name** also updates it in the campaign's story.
- **[webapp] A rate-limited AI service** no longer leaves a page waiting while Wayside Table tries again.
- **[webapp] Error messages** in Admin, the health check, wiki suggestions and content pack warnings no longer show internal error text.
- **[webapp] Admin:** the system user can't be made an administrator, a price can't be zero, and the bot's status page copes with a reply it can't read.
- **[webapp] Command-line admin and owner changes** are recorded in the audit log, and find an email address whatever its capitals.
- **[webapp] A rewritten summary** keeps the notes about how much of the transcript was read, and a chapter without a title shows the right session number.
- **[webapp] [bot] A malformed key or request** between the bot and the app gets a 401 or 400 instead of a 500.
- **[webapp] The recording panel** says again when the bot didn't answer.
- **[webapp] Adding a quick note from Discord** no longer replaces a note another GM creates at the same moment.
- **[webapp] Putting back a canceled session whose time has passed** no longer says that everyone is told.
- **[webapp] Errors from Discord tests, the bot, PDFs and pictures** no longer show technical text.
- **[webapp] The last two administrators can't both leave at once,** which left
  a server without one. A deleted account is also forgotten by the campaign's
  linked Foundry world. (#1585)
- **[webapp] Lost background jobs are found one by one.** An error in one kind no
  longer leaves the others stuck, a lost summary regenerate is released too, and a
  Workbench run that couldn't be queued says so at once. (#1697)
- **[webapp] Eight more languages reach OpenAI-style transcription servers:**
  Basque, Galician, Georgian, Malayalam, Norwegian Nynorsk, Persian, Telugu and
  Urdu. (#1697)
- **[webapp] An AI job no longer writes over a GM's edits.** A summary edited
  while it is being regenerated is kept, and the page says so. A wiki draft can't
  be edited while it is being written, and a job delivered twice does its work
  once. (#1694)
- **[webapp] AI cost estimates use the price of the model that ran.** The price
  table matched on the start of a model's name, so a newer model was priced as
  the older one its name begins with, sometimes many times too low. Names now
  have to match, a longer prompt is charged at the vendor's higher rate where
  there is one, and the prices were read again on 24 December 2026. Runs already
  recorded keep the estimate they were given. (#1711)
- **[webapp] Refused and cleared suggestions stay away.** A suggested fact a GM
  refused isn't offered again when the session is processed again, and wiki
  suggestions cleared after a summary changed don't come back from a run that was
  still going. (#1696)
- **[webapp] Renaming someone called Will or May leaves the ordinary words
  alone,** as in "Will the party survive?" and "the 3rd of May". (#1696)
- **[webapp] An AI answer with nothing in it counts as a failure.** The Workbench
  offers another try instead of keeping an empty table or an apology, and a wiki
  draft whose rewrite fails can still be approved as it was. (#1695)
- **[webapp] A page no longer shows old content right after a save or a sign-out.** A
  request already on its way could be reused afterwards. (#1756)
- **[webapp] A slow transcription server is no longer mistaken for an old one.** If the server took more than 5 seconds to say what it can do, a room recording failed with "can't separate voices", and Discord recordings lost their exact word timings and your campaign's names for the next 10 minutes. Wayside Table now asks again. A room recording waits and retries, and says so if the server never answers.
- **[webapp] The audit log filters and campaign search take % and _ as typed.**
  They matched anything before. Backup, bot key, Foundry world and recording
  clean-up events now appear under their headings in the audit log. (#1632)
- **[webapp] Verifying a backup reads all of it.** Only the list at the front of
  the database dump was read, so one that was cut short passed. It is now
  unpacked from start to end, and a damaged recordings or pictures archive is
  reported instead of failing the check with an error. (#1632)
- **[webapp] The recordings bin shows the wait it really uses.** The clean-up
  never waits less than 7 days, but a smaller number could be saved and shown.
  The smallest is now 7. (#1632)
- **[bot] `/quests`, `/ask`, `/link` and handouts handle the awkward cases.** Long
  quests are shortened to fit, `/ask` waits for a slow answer, running `/link`
  again no longer sends contradictory messages, and answers meant for one person
  are private. A handout sent as a direct message says when its file is too
  large, and a file name in any language keeps its extension. (#1629)
- **[bot] Recording recovers better when something goes wrong.** The bot leaves
  the voice channel if a recording can't start, two people can stop at once, and
  a recording that was sent is no longer reported as unsent. After a crash,
  someone whose microphone was silent all session is listed as not recorded, and
  the bot keeps answering while it saves a long recording. (#1629)
- **[webapp] Mistakes in campaign, loot, XP and member requests get a clear answer.**
  A missing value, a number that is too large, an unknown person, or two people
  joining or approving at the same moment ended in a server error. A campaign
  also always needs a name now. (#1633)
- **[webapp] Two GMs can change campaign settings or story arcs at the same time.**
  The General and Recording settings now save only what was changed. A story arc
  that someone else has changed isn't written over: the page says so and offers
  their version. An arc's notes can be cleared again. (#1633)
- **[webapp] A content pack that can't be read says why.** A damaged, locked or
  very deeply nested file, an address that isn't one, and two people adding the
  same pack at once each get a sentence instead of an error page, and characters
  that can't be stored are taken out of a pack's text. A large file is now named
  after itself when it doesn't say what pack it is, and an import that stopped
  part-way is ended after six hours so it can be tried again. (#1744)
- **[webapp] Content packs are read more completely.** A pack exported from Wayside
  Table keeps line separators in its text, an OrcPub or Dungeon Master's Vault
  export of every source at once is read source by source, and Pathfinder
  conditions such as Stupefied lower what they should. (#1744)
- **[webapp] "Make it ours" carries the rules entry's text.** The new page starts
  with the text and where it came from, is filed as the right kind of page, and
  must have a name. (#1744)
- **[webapp] The Discord warning is about the channel the campaign uses.** Testing
  a channel that wasn't saved could mark a working campaign as failing, and
  changing to a working channel didn't clear an old warning. The list of pages
  to convert to stat blocks no longer counts pages in the bin. (#1633)
- **[webapp] A batch of smaller faults in the campaign export.** A former name shown only to chosen people no longer puts their account ids in the file, and comes in as the GMs' only. Footnotes that cite a session, a discussion or a post still work after an import. The readable wiki pages say who can read each fact and event. Copying a page keeps its nested lists. (#1657)
- **[repo] The development stack starts again, and a first start is steadier.** The development overlay named a volume that no longer exists, so Compose refused it. On a new install, the migrations no longer start before the database is ready, and a quote or a dollar sign in a database password no longer breaks the setup. `make migrate-safe` on an empty database explains what is wrong. (#1676)
- **[webapp] "Mark this moment" in Foundry says when a moment wasn't kept.** A second
  GM's browser could also tell everyone that recording of the table was off while
  it was on. (#1773)
- **[webapp] Sending a character leaves alone what only Foundry knows.** For D&D 5e,
  the levels of a character with two classes, hit points rolled in Foundry, single
  weapon proficiencies and half proficiency are kept. A potion added or deleted
  in Foundry now holds the automatic send. (#1770)
- **[webapp] Party treasure reaches Foundry once.** Gold and item counts could be
  added twice when Foundry's answer was lost, dropped without a word when a send
  was cancelled or expired, or given to the actor a character used to be linked
  to. A change Foundry didn't confirm is now shown to the GM. (#1769)
- **[webapp] Spent spells and used potions land on the right rows.** Prepared spells
  spent in Foundry are marked on the sheet, and several rows with the same name
  share out Foundry's counts. Large groups no longer lose play updates. (#1771)
- **[webapp] A page waiting for Foundry goes out as it is when Foundry opens.** It
  went out as it was when Send was pressed, which could be days earlier. A page
  moved to the bin in the meantime isn't sent, and a handout that was taken back
  isn't shown again. (#1767)
- **[webapp] Opening another character sheet while one is still saving no longer mixes the two** — each page now starts afresh when you go to another campaign, session, wiki page, sheet or discussion (#1745)
- **[webapp] A field or list the GM locks no longer stops the rest of a player's sheet from saving** — what is locked is dropped, the rest is saved, and the page says what could not be kept. A row the server refused saves by itself once it is put right (#1746)
- **[webapp] A button pressed the moment a list appears acts on that list.** The first press on
  a list that had only just loaded could be worked out from the empty list before it, so
  deciding one of Foundry's suggested updates took them all off the page until it was opened
  again. (#1686)
- **[webapp] Smaller faults when a map's picture is cut into tiles.** If a new picture is refused, the map keeps the old one, still in tiles, and says why. A picture that is removed while it is being cut leaves nothing behind. A map whose cut was lost is cut again by itself. A map in the trash no longer counts as using its picture in Files. (#1702)
- **[webapp] Uploaded files are served with the same browser protections as pages.**
  The page policy also covers embedded objects, the base address and forms. (#1762)
- **[webapp] OpenAI's reasoning models can be used for summaries and drafts.**
  OpenAI says several of them refuse a request that names the limit on the
  reply's length the old way, as Wayside Table did. Other servers that speak the same format still get the name
  they know. With no model chosen, an OpenAI address now uses `gpt-6-luna`:
  `gpt-4o-mini`, the default until now, stops working on 14 January 2027. (#1712)
- **[webapp] A long recording works with silence trimming off.** Each long track
  is sent to the speech server in thirty-minute parts instead of all at once, and
  a player who hardly spoke no longer fails the transcript for everyone. (#1628)
- **[webapp] An odd answer from the AI model does less harm.** Key moments that
  come back unreadable no longer replace a good quote board, a title or wiki
  suggestion that isn't text is left out by itself, and a problem while saving
  key moments no longer loses the summary. (#1628)
- **[webapp] A plain `.aac` file can be used as a session's recording.** (#1628)
- **[webapp] A recording that fails is shown as failed, and Try again picks up where it stopped (#1605, #1606, #1607).** A recording that could not be processed because it was silent, too short, or missing a file used to say it was being processed for up to a day, and then failed without telling the GMs. It now says so at once. The transcript is saved as soon as it is made, so when only the summary fails, Try again writes the summary instead of transcribing everything again. Try again on an in-person recording now runs the right job. If Wayside Table can't start the job, it says so, and you can press Try again later.
- **[webapp] The retention settings say what they will do.** Changing the
  instance's default now asks first when it would catch recordings of campaigns
  that follow it, not only a new limit. Audio whose files are gone or partly
  deleted isn't offered as restored, audio of a campaign in the trash shows no
  deletion date, and a campaign's settings name how long the trash really keeps
  audio. (#1591)
- **[webapp] An imported campaign set to keep recordings forever gets the longest
  time the server allows,** instead of the shorter default. (#1591)
- **[webapp] A summary written on a second try still says how much speech was
  missing.** When the AI service was down after a recording was transcribed, the
  retried summary had forgotten which clips could not be transcribed. (#1794)
- **[webapp] A series has its sessions as soon as you save it.** They used to appear up to an hour later, so a new series, or a finished one you had set to continue, looked empty. The message after making a series also says how far ahead they go: 4 weeks.
- **[webapp] Two notes saved at the same moment are both kept.** `/note` from two
  people at once lost a line, and two GMs could overwrite each other without
  being told. (#1663)
- **[webapp] Better keyboard and screen reader use on sessions and at the table** (#1735). The keyboard stays where you were working when an editor closes, a turn is removed or a card is swept. Errors and saved answers are read out, a player hears what has just been shown to the table, and the scene buttons are named for what they do.
- **[webapp] Smaller faults on sessions and at the table** (#1733). The sessions list is read again after a series changes and never shows a session twice. This week stays on screen while it refreshes, and says when it is out of date. Change and "couldn't save" messages work on the Review and Talk tabs too. Two quick changes to a shelf card no longer undo each other, a shared screen that gets no answer asks again, lines spoken in the same second are told apart, and an email link is only called run out when it has.
- **[webapp] Discord hears about a session only once it is saved.** A poll could
  be posted half empty, or for a session that was never saved. A poll's times
  also always come in the same order, so its letters keep their meaning. (#1629)
- **[webapp] A batch of smaller session faults.** The "everyone has voted" notice is sent once for each vote, and a former member's vote no longer counts. A session that has been played can't be canceled by mistake, which used to tell everyone it was off. When two people change a session's status at the same moment, the second is told instead of overwriting the first. A weekly time you can play may now run past midnight, such as 20:00 to 01:00. (#1643)
- **[webapp] A batch of smaller faults in settings and admin.** A new takedown notice starts empty and says what is missing. If the content-pack statement is reworded while you copy a campaign, the new words are shown. "Check it" for the Discord bot waits until the address is saved. The audit log's From and To are your own days. Removing an AI key asks first and saves nothing else you were typing. Lists that didn't load say so, and don't claim to be empty. (#1687)
- **[webapp] Smaller faults on character sheets, prep and packs** (#1753). On the printed-style sheets, death saves, slots and the shield can't be pressed when the GM has locked them or Foundry owns them. Those sheets also show every attuned item, list spells with no known level, and draw links and bold text properly. A number that is too big no longer saves its first digits. A save that is refused says why. Trying again after a lost answer no longer makes a second character or story arc. Failed searches say so instead of "nothing found".
- **[webapp] A batch of smaller faults in character sheets.** Importing a Pathbuilder character again keeps the notes you wrote on its rows, and where each item is. A character that came from Pathbuilder can still be updated from it after a campaign import. An old speed such as "25 feet, fly 60 feet" keeps the part the new field can't hold. A stat-block draft that no longer fits its page is kept and says which values to change. One broken sheet no longer costs everyone else their hero points, or stops the other stat blocks from being rebuilt. Starting a character over no longer deletes a sheet that has a history or a GM's locks. A level that is put back leaves the campaign's history. (#1706, #1707, #1710)
- **[webapp] Signing in checks more of what the identity provider sends.** The
  ID token is now required, has to belong to the sign-in that asked for it, and
  names the person. A provider that is down, or that sends someone back without
  signing them in, gets a plain message instead of an error page, and new
  signing keys are picked up at once. (#1631)
- **[webapp] A batch of smaller faults in cards, prep and discussions.** Opening a session's cards in two places at once no longer adds a carried card twice. Notes on copied cards aren't added to the wiki a second time, and every copy of a rule is copied. Two GMs moving or pinning the same prep item at once no longer get in each other's way. A GM's private note no longer moves a discussion to the top of the players' list, and a reply that arrives while you read stays unread. The limit on private safety messages from Discord counts each person instead of the whole server. (#1665)
- **[webapp] Pages in the trash are left alone.** Tonight's notes stay on the
  card instead of going into a page in the trash, and such a page can't be put on
  a shelf or merged into. A suggestion you discard keeps its full time in the
  trash. The calendar says when the page that stops a change is in the trash. (#1599)
- **[webapp] Two people deciding at once do it once.** Gold removed from two tabs
  is taken from Foundry once, and an anonymous safety suggestion accepted twice
  makes one line. (#1599)
- **[webapp] Deleting a character or a relationship says what goes.** A
  relationship now asks first, and a player's next character takes the deleted
  one's place in its party. An item's history leaves out loot that was deleted. (#1599)
- **[webapp] A session that was posted to Discord can only be cancelled,** even
  when the GM is the campaign's only member, and an answer sent while a session is
  being deleted is never lost. A campaign whose name ends in a space can be
  deleted. (#1593)
- **[webapp] Merging wiki pages and drafting with the AI work again, and other small wiki faults** (#1725). "Merge a page into this one", "Rephrase with the LLM" and the other drafts opened a dialog with no button to go ahead. Both have one now, and a merge only takes a page named in full, never the nearest match. Long groups, the front page and handouts list every page. Maps, quest facts, handouts and licenses that couldn't be loaded say so, a link to a section of a page goes to that section, and XP and gold lists name the character.
- **[webapp] A batch of smaller wiki faults.** Restoring an old version of an article after the calendar changed brings back the day it named. Two GMs saving the calendar at the same moment no longer overwrite each other. A character can't be renamed to another character's name, which could hand text kept for one player to another. Recent changes no longer skips an entry between pages, and has "Show older". Hidden characters in pasted text, or a huge time in a footnote, no longer make a save fail without a reason. (#1651)
- **[webapp] Smaller faults in the wiki editor and drafts** (#1724). A draft that can't be approved now says why. An autosave that got no answer is tried again by itself, and leaving the page asks first while words are unsaved. A single roll no longer replaces what you had typed, a suggested fact is shown to everyone who may see it, and text pasted from another page keeps its words together.
- **[webapp] The worker container no longer collects zombie processes.** Its
  health check could leave finished `celery` processes behind that nothing
  cleaned up. The container now runs an init process that does (`init: true`).

**Security**

- **[webapp] [bot] Linking a Discord account asks you to confirm first.** The link from `/link` now opens a page that names the Discord account and your Wayside Table account, and nothing is linked until you press **Link Discord account**. (#1621)
- **[webapp] A sign-in has to finish in the browser it started in.** If your identity provider opens its last step in another browser, Wayside Table asks you to start again there. (#1621)
- **[webapp] Assigning an imported member no longer hands out the GM role unless the campaign's owner does it.** For any other GM, the person joins as a player. Assigning someone also clears their waiting request to join, tells the GMs they joined, and is written to the audit log. (#1625)
- **[webapp] A wiki page or a milestone can be linked only to a session in its own campaign.** An unknown session is now refused with a clear message instead of a server error, and the list of who has seen a handout is read only within its own campaign. (#1626)
- **[webapp] An unidentified item no longer gives away the rules it is based on.** Players could be sent the link to the rules entry, and facts such as its level and price, before a GM identified the item. They now get both once it is identified. (#1645)
- **[webapp]** **Showing a wiki card to the table uses the page as it is now.** Wayside Table used the title and summary from when the card was added to the shelf, so a name or a line you had since hidden could still be shown. "Show to the table" now also opens with the words the players will see, so you can read them first. (#1658)
- **[webapp]** **The database keeps a party that something is shown to.** Wayside Table already refused to delete a party while a map, an atlas, a marker or something from the shelf was shown to it. The database now refuses too. (#1672)
- **[repo] Each container is given only the settings it uses** (#1677). The public web server had every secret in `.env` in its environment and now has none, the bot and the database get only their own, and the app no longer gets the database's administrator password or the Discord token. Nothing in `.env` needs to change. Database dumps and `.env` files in any folder are left out of image builds.
- **[repo] The feedback site limits what a visitor can send** (#1677). A saved document can be 2 MB at most, an answer that looks like a formula is plain text in the exports, a key with an unusual character is refused instead of causing an error, and visitors can no longer choose the address their saves are counted under. If you run it behind a proxy, set `FORWARDED_ALLOW_IPS` to the proxy's address.
- **[webapp] A suggested fact quotes only what the transcript still says.**
  Lines that were erased, corrected or put in the trash while the AI was
  reading no longer come back in a suggestion. (#1690)
- **[webapp] A campaign's own AI address is checked where it leads, not only as
  it is written.** Wayside Table doesn't connect when the name leads to a private
  or local address, unless your server's settings allow it. If a group uses an
  AI server on your own network by name, set `ALLOW_PRIVATE_SERVICE_URLS=true`
  or add the name to `TRUSTED_INTERNAL_SERVICE_HOSTS`. (#1691)
- **[webapp] A suggested page keeps the audience chosen for it**, and the facts
  that were turned down, when a GM approves it. (#1692)
- **[webapp] A map tells players only about pages and maps they can open.** A
  marker, a map or an atlas could name a page, map or marker its reader wasn't
  allowed to see. Players now get no link for those. A map for everyone in an
  atlas for GMs only is no longer kept in a browser's cache. (#1698)
- **[webapp] Converting a sheet keeps hidden values hidden.** A value the player
  or GM had hidden could become visible to the party when its field had another
  name in the new game system. It now stays as private as before, and the
  preview lists what stays hidden. XP waiting to be claimed survives a
  conversion too. (#1704)
- **[webapp]** **What a GM changes in a player's suggestion is what the page gets.** (#1713)
  A change to who sees a suggested fact, or to its words, was shown as saved and then left out when the suggestion was accepted.
  The review also lists the suggested timeline rows now, and any fact or row can be left out.
  A fact you've shown to fewer people since the suggestion was made stays that way when you accept it, unless you or the player chose who sees it.
- **[webapp] Notes for some readers inside a quotation are kept to those readers.** A `:::gm`, `:::for` or `:::party` block written inside a quotation (`> :::gm`) now works like any other block. It has to end inside the quotation too, with `> :::`. (#1714)
  Pages that already have one lose their stored summary, and their links and footnotes show only to GMs, until the page is next saved.
- **[webapp] Rules from a content pack no longer carry text meant only for the
  GM.** Foundry's GM-only blocks are left out of an imported pack, with a
  warning that says how many. Import a Foundry pack again to clear them from one
  you already have. Entries marked GM only on the server are shown to the GMs of
  campaigns that play that game system. Players no longer see who loaded a pack,
  from where, or why it failed. (#1737)
- **[webapp] Importing a content pack has firmer limits.** A zip can unpack to at
  most 256 MiB and 25,000 files, and must use the usual compression. Very long or
  deeply nested text is cut down before it's cleaned. The address of a pack
  fetched from the web is checked again when connecting. Pictures stored on other
  sites become links. (#1738)
- **[webapp] Foundry is sent less that players shouldn't see** (#1775). GM-only details of a creature stay out of the notes players can read, and picture links stop working for good when a world is unpaired. Worlds paired before this version keep the links they have; pair one again to get the new kind.
- **[webapp] The server's logs no longer say what happened in a session.** When an event the AI found failed its check, or the summary left one out, the log line included the event's text. It now has the time and a count.
- **[webapp] Only a verified Discord link** says whose voice a recording is.
- **[bot] A recording started from the web** keeps its audio folder private, as one started in Discord does.
- **[webapp] Adding someone to a campaign by their account** follows the server's member search setting, as the search does.
- **[webapp] A zip archive of a content pack is held to its size limits while it
  is read.** Each file in it is unpacked no further than the size the archive
  gives for it, and a player is no longer sent the name of the file a pack was
  fetched from. (#1744)
- **[webapp] A sheet definition can no longer keep the server busy without end.** Working out one sheet has a limit on steps and on the length of a text. A definition with too many fields is refused before it is expanded. (#1707)

## [5.4.0] — 2026-12-22

In-Person Tables. A table that plays in one room can record from a phone or
laptop microphone, or from a file, and the GM names the voices before the
summary is written. A TV or tablet can show handouts, the turn order, and lines
and veils, with no sign-in. The GM runs turns at the table, or follows Foundry's
combat. Handouts print for a table without devices. A GM can confirm any
proposed time, and the front page signs in with one click.

**Three migrations** (`e1541a1b2c3d`, `f1552a1b2c3d` and `f1553a1b2c3d`), all
additive. `BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from 5.3.0: `make
backup-now`, then `git checkout v5.4.0 && docker compose pull && docker compose
up -d`, then update the Foundry module from its manifest in Setup (for Foundry's
combat in Turns). Recording a room needs the WhisperX server with voice
separation (API v3) and a Hugging Face token. Tried on the dev server as
`5.4.0-rc1` to `5.4.0-rc4`, including against a live Foundry 14.

**Added**

- **[webapp] Record a table in one room from this device's microphone, or from a file, and name the voices before the summary is written (#1541).** The session's Recording panel asks where to record from: Discord, this device's microphone, or a recording you already have. The browser sends the audio to Quest Board in pieces as it records, so a closed page or a lost connection costs minutes, not the session, and "Record the rest" adds to the same recording. Quest Board has the transcription server tell the voices apart and writes the transcript as Voice 1, Voice 2 and so on. The GM names each voice from 2 short clips (a member, a guest, more than one person, or not a voice), and then Quest Board writes the summary, with the same highlights, attendance and notices a Discord recording gets. A voice that may be 2 people is marked. Erasing a member also deletes a room recording they're named in, since one shared track can't lose a single voice. Needs the WhisperX server's voice separation (iac-repo #1271) and a Hugging Face token; one migration; no bot API change.
- **[webapp] Show a handout on a TV or tablet at the table (#1552).** Open `/screen` on a TV or tablet: it needs no sign-in and shows a code. In Table mode, the GM chooses "Show on a screen" and types the code, and the screen is paired to that session. Showing a card then offers "The shared screen" beside Players' screens and Discord, and the screen shows the newest thing shown to it, large enough to read across the room. If the screen can't reach Quest Board it keeps the last thing up and says so after 30 seconds. The GM lists paired screens and unpairs them in the same dialog; a screen is unpaired 12 hours after its session is played or canceled. One migration; no bot API change.
- **[webapp] Turns at the table, and lines and veils on the shared screen (#1553, #1555).** The GM's table bar has **Turns**: round, order, initiative, Hidden or Shown for each creature, Next turn, Add from the shelf, and End the fight. While the connected Foundry world runs a combat, the turn order follows it (it needs the Foundry module from this release). Players see one line with whose turn it is and who is next; hidden creatures stay off it and off the shared screen. While a screen is paired, **Show lines and veils** puts the table's lines and veils on it. One migration; no bot API change.
- **[webapp] Print a handout for a table without devices (#1554).** A shown handout has Print, and so does a card on the shelf; after play, "Print tonight's handouts" prints every one, one per page. Only what the players were shown prints: its title and text, with the campaign and session at the foot.
- **[webapp] A GM can confirm any proposed time (#1567).** Beside Confirm, **Confirm another time** lists the other times with their points, and which are ahead, so a GM can pick between tied times, or a time behind for a reason the votes don't show.

**Changed**

- **[webapp] Sign in from the front page in one click (#1550).** The front page's Sign in now goes straight to your sign-in provider. If you're already signed in there, it takes you to your games without the extra sign-in page.

**Fixed**

- **[repo] A cancelled e2e run's stack no longer outlives it on the CI
  runner.** Every service in `docker-compose.e2e.ci.yml` now carries
  `ci.forgejo.parent: ${HOSTNAME}`, the CI job container's ID, so the runners'
  orphan sweep removes the stack within about 10 minutes of a cancel, when the
  `if: always()` teardown never runs (Rhoving/iac-repo#560). It used to hold
  RAM on the runner for up to 6 hours.

## [5.3.0] — 2026-12-21

Foundry Live: Scenes & Lore. A scene at the table pairs with a Foundry map, an
NPC can be sent straight onto the live scene, handouts go both ways, the
session shows Foundry's date, and the previous recap opens in Foundry as
"Previously on…". Honey Heist gets the full Foundry connection. A one-shot that
has been played shows how it went, and a GM can pick the Line of the Night
before approving. Every page, message and email follows the new wording
framework.

**Two migrations** (`b689a1b2c3d4` and `d1382a1b2c3d`), both additive.
`BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from 5.2.0: `make
backup-now`, then `git checkout v5.3.0 && docker compose pull && docker compose
up -d`, then update the Foundry module from its manifest in Setup. Tried on the
dev server as `5.3.0-rc1` and `5.3.0-rc2`, including against a live Foundry 14.

**Added**

- **[webapp] Foundry's clock, handouts both ways, and "Previously on…" (#1382).** A session page shows the Foundry world's date after its own story dates, "In Foundry: …", exactly as the world's own clock writes it (Pathfinder 2e's World Clock, or a calendar a system or module configured; nothing when there is none), and Quest Board never changes Foundry's clock. When Foundry's clock moved at least an hour during a session, the post-session review offers that span, in hours or days, to save or to keep ours. Revealing a shelf card also shows it in the open Foundry world as a journal for the same players, and taking the reveal back hides it again; a journal or image the GM shows to everyone in Foundry joins "Shown at the table" while a session is in progress. When a session starts with the world open, or the world opens during one, the previous session's approved recap appears in Foundry as a "Previously on…" journal, once per session. Needs module 5.3.0 and one migration.
- **[webapp] "Send to the live scene" (#152, #154, D384).** While a session is being played and your Foundry world is open, an NPC's Send to Foundry button reads "Send to the live scene": the NPC goes into Foundry's actors, and a token for it is placed on the map you have open, hidden from the players, at the middle of the map. Every send adds a new token, and Quest Board never activates a map or moves your players. "To Foundry's actors instead" sends it the ordinary way. The button then says which map got the token, or that Foundry had no map open and the NPC went to its actors. Needs the Foundry module from this release; an older module still sends the NPC but places no token. A journal page never goes to the scene.
- **[webapp] Honey Heist now has the full Foundry connection.** A bear's sheet sends to a `honey-heist` world and comes back: Bear and Criminal, descriptor, kind of bear, role, hat and the disguise rolls, with the bear's relationships added to the Foundry biography under a "Relationships" heading (a pull never reads that section back, so a GM's edits to the biography stay theirs). An NPC goes as a character actor, and Members shows each bear's Bear and Criminal. A Honey Heist campaign's world must run the `honey-heist` system, and a character needs module 5.3.0.
- **[webapp] A one-shot that has been played shows how it went (#1529).** Its campaign page no longer falls back to "Nothing scheduled yet" and the setup checklist once the session is over. It leads with the Line of the Night, then the recap, every highlight and who played, under the premise. A one-shot played over several sessions lists each one in order with its own Line of the Night. Until the GM approves a session, players see that the recap is on its way. The GM gets "Run it again".
- **[webapp] A scene can be paired with a Foundry map (#689).** In the table's scenes panel, "Pair a Foundry map" (shown only while your Foundry world is open) lists the world's maps. Pairing a map that another scene already has moves it, so one map belongs to one scene. A paired scene shows its map in the scene bar, and opening it at the table shows that map to you in Foundry, and only to you: your players are never moved by Quest Board. When you move the players to a paired map in Foundry, the table offers that scene and switches only when you say so. A scene whose map Foundry no longer has keeps its cards and lets you pair another. Needs the Foundry module from this release; an older module still works but does not list its maps.

**Changed**

- **[webapp] Choose the Line of the Night before you approve a session (#1530).** In a campaign where the GM picks it, you can now mark a draft quote as the Line of the Night while you review, so the Discord post that approving sends names it. Players see your choice once the session is approved, not before. Where the table votes, voting still opens on approval.
- **[webapp] "Fill it in" lists the trade as "Theater & entertainers".** American spelling, under the wording framework; the trade's id is unchanged.
- **[webapp] Campaign, account and settings pages follow the new wording framework.** Messages now name Quest Board as the actor, use contractions and digits, and say "trash" and "time zone" the same way everywhere.
- **[webapp] [bot] Emails, the bot's messages, Help and error messages follow the new wording framework.** Error messages, the bot's replies and slash-command text, notification lines, the Foundry module's messages and the Help guides now name what happened and what to do next, in the same plain voice.
- **[webapp] The weekly pages follow the new wording framework.** Home, This week, sessions and the table now use numerals, "Quest Board couldn’t …" errors, contractions, American spelling and button labels that name what they do.
- **[webapp] The wiki, prep, sheets, admin and Foundry screens follow the new wording framework.** Messages now say what Quest Board did and what to do next, use contractions and numerals, and give times with their zone.

**Fixed**

- **[webapp] Recording settings read correctly again.** The retention warning no longer drops its subject ("⚠ is as long as it allows") when the instance keeps things forever, and the warning icon starts its sentence. On a phone, a test run's status and buttons go on their own line, so "Delete" is no longer cut off.

## [5.2.0] — 2026-12-13

People & Names. The people Fill it in makes up have pronouns, and their names,
family words and titles follow them; the AI keeps everyone's pronouns wherever
it writes; a renamed character keeps a "Former name". Character sheets are laid
out like the official paper sheets, and Honey Heist is a supported system. The
bot chimes when it can hear the table, and a GM can process a recording again.

**Six migrations** (`a1491b2c3d4e` to `b1376a1b2c3d`), all additive except that
Honey Heist adds one `game_systems` row. `BOT_CONTRACT_VERSION` is unchanged
(2). To upgrade from 5.1.1: `make backup-now`, then `git checkout v5.2.0 &&
docker compose pull && docker compose up -d`. Tried on the dev server as
`5.2.0-rc1`; the dev bot has no Discord token, so the chimes and the audio
health checks are confirmed on the production server.

**Added**

- **[webapp] The people Fill it in makes up have pronouns, and their names,
  family words and titles follow them (#1376, D377, D378, D379).** Pronouns are
  rolled from the campaign's mix (she/her 40, he/him 40, they/them and the
  mixed sets 20 by default; neopronouns and sets of your own are opt-in), set
  in Settings → Wiki → Made-up people. A name usually suits its person's
  pronouns; "the owner's daughter", "son" or "child", "wife", "husband" or
  "spouse", and "Stable girl", "boy" or "hand" follow them; "& Sons" and
  "& Daughters" come back only with such a child in the business. The Pronouns
  field on a page and on a character has quick picks and takes another set
  once in all five forms. Being trans or nonbinary is never a generated
  secret, rumour or joke. Adds a migration (`campaigns.pronoun_mix`).
- **[webapp] A character's name change keeps the old name as a "Former name" (#1377).** When you rename a page, you now choose whether the old name is another name for the same thing (as before), a name change, or dropped. A former name is shown only to GMs until you say who knows it, never links or appears in suggestions for anyone else, and text that mentions it is left as written. Transcription still recognises it when someone says it, and summaries use the current name except in quotes.
- **[repo] The summary eval measures whether pronouns are kept (#1378).** A new score counts, for characters on they/them, neopronouns and mixed sets, how often a summary uses their own pronouns and how often it slips to someone else's.
- **[webapp] Process again, and transcript versions (#1491).** A GM can run a
  recorded session's audio through transcription and summarising again from
  **Process again…** under The recording; it is offered only when it can run
  (not once the session is approved, while the audio is deleted or in the bin,
  or while it is already processing) and says how long it takes. The current
  transcript and summary are kept as versions you can put back: every write of
  a transcript is now a version, the last five are kept, and a member's erasure
  scrubs their lines from every one. Export and import carry every version of
  both summaries and transcripts. Administrators have the same action at
  `POST /api/admin/sessions/{id}/audio/reprocess`. One migration
  (`a1491b2c3d4e`, `session_transcript_versions`).
- **[bot] Quest Board notices when a recording's audio isn't coming through (#1492).** While it records, the bot checks the last minute of audio it received. If most of it can't be decoded, the recording panel says so straight away, rather than leaving you to find a garbled transcript afterwards. The "Recording saved" post says whose audio was affected, and Test the bot reports a test that ran on garbled audio instead of calling it a success.
- **[bot] The bot chimes when it's ready to record (#1502).** Discord sometimes takes a few seconds after the bot joins before it can hear anyone, and anything said in that gap isn't recorded. Now the bot plays a soft chime in the voice channel once it can hear you, and a falling one when it stops. If the audio stops coming through mid-recording, it plays a low tone and posts in the campaign's channel. If it still can't hear the channel after 30 seconds, it says so in a post. You can turn the chimes off in Settings → Recording.
- **[webapp] Honey Heist is a supported system (#1513).** A campaign can now be set to Honey Heist. Its characters get the one-page sheet: descriptor, kind of bear and its bear skill, role, hat, and the Bear and Criminal stats that always add up to 6. Each bear writes down its relationships to the others ("Getting to Know Every-bear-dy"). The GM can turn on the optional Human Believability Score: a Disguise page where each bear picks a human outfit and gets a score the Bear Master rolls against. The sheet credits Grant Howitt and links to the game's free page on itch.io.
- **[webapp] Optional rules for a campaign's sheets (#1513).** A game can offer optional rules, and the GM turns them on or off in Settings → General → Optional rules. Sheets show the parts that belong to an optional rule only while it is on. Honey Heist's disguise rules are the first.
- **[webapp] [bot] A one-shot's premise leads (#1519).** On a one-shot's page, "About the campaign" now sits at the top, with the whole premise, instead of three lines at the foot. The Discord post for its first session (the poll, and the "On:" post when it's confirmed) includes the premise too. Long campaigns are unchanged.

**Changed**

- **[webapp] Name generator: names read the way they're offered (#1376).** From the owner's names review. A name's first piece now counts as well as its ending: a Hearthland name led by a plainly masculine piece (Brand-, Grim-, Rod-, Stan-, Gar-, God- and a few more) reads masculine even with an "either" ending, and the same holds for Dwarvish and Northmarch, where Hild-, Sif- and Ylv- lead feminine. A name whose first piece and ending pull opposite ways (Rodrun) is no longer offered for any particular reading. Some endings were also re-read: Elvish -wyn and Catfolk -sa/-ra read feminine; Elvish and Dwarvish -mir, Dwarvish -ain/-rin and Northmarch -nar/-mar read masculine; Kitsune -ta and Tiefling -ael now read either way.
- **[webapp] Changing your name changes it in past sessions too (#1377).** Your old name is replaced by the new one in the transcripts, summaries and speaker lists of sessions you spoke in, and no copy of the old name is kept. Posts already made in Discord and emails already sent keep the old name.
- **[webapp] The AI keeps everyone's pronouns, everywhere it writes (#1378).** The GM Workbench's tools, the instant NPC (which now rolls pronouns from the campaign's mix instead of inventing them), a name's one-line description, the Test the bot summary and the session title suggestions are all told the pronouns people have given. A person's pronouns now reach the AI with all five forms spelled out (for example `they/them (they, them, their, theirs, themselves)`), so it no longer has to guess "theirs" or "themself".
- **[bot] The voice encryption library stays on the version known to record (#1492).** davey is held at exactly 0.1.6; a newer version moves only after a real recording test passes on it.
- **[webapp] Character sheets are laid out like the official paper sheets (#1513).** D&D 5e, Pathfinder 2e and Honey Heist sheets now put every box where the system's own character sheet has it, without the artwork, so a player can move from pen and paper without hunting for anything. A D&D 5e campaign shows the 2024 sheet or the 2014 sheet, following its rules setting, and the 2014 sheet adds personality traits, ideals, bonds, flaws, allies and organizations, treasure, and age, height, weight, eyes, skin and hair. The rules reminders at the foot of a sheet are now folded away until opened ("Rules on this sheet"); the licence credit stays visible. On a phone everything stacks into one column.
- **[webapp] A Pathfinder prepared caster's spell slots are its prepared spells (#1514).** Casting a prepared spell marks it expended, and each rank's slots ("1 of 2 slots left", and the diamonds on the Spells page) now count the spells prepared in that rank and how many are expended. The separate slot counter is no longer used for prepared casters, so the two can't disagree. Spontaneous casters keep their slot counter as before.

**Fixed**

- **[bot] The bot no longer loses touch with Quest Board for up to half a minute at a time (#1492).** Since 5.0.0, the bot kept timing out while waiting for news from Quest Board, then paused before reconnecting, so recording starts and summary posts could arrive late. It now waits long enough.
- **[webapp] Character portraits now come across from Foundry worlds that sit behind a sign-in (#1494).** Quest Board used to download a linked character's portrait from your Foundry server itself, and a world behind a login page gave it the login page instead, so the wiki page stayed without a picture. With the updated Quest Board module, the GM's Foundry browser, which is already signed in, sends the picture over the existing connection. It still only fills a page that has no picture, still follows your campaign's picture rules, and is checked and cleaned like any upload. Large portraits are shrunk to fit. Worlds on an older module keep the old download.
- **[bot] Recording is sturdier when Discord's voice encryption has a problem (#1497).** The bot uses a better-maintained voice library: if a moment of audio can't be decrypted it's recorded as silence and counted, instead of turning into loud noise, and the bot recovers after a voice reconnect instead of failing every packet from then on.
- **[webapp] "Add someone" names every campaign you share with a person.** It used to name only the most recently created one, so a newer shared campaign (a demo, say) hid the ones you actually play together. It now lists them all, running ones first ("Plays in “A Merry Band of Thieves” and “World Quest”, with you"), and adds "and N more" after three.

## [5.1.1] — 2026-12-02

Recording fix. In 5.1.0 a dependency update (davey 0.2.0, Discord's voice
encryption library) broke how the bot reads voice: recordings came out as
noise and their transcripts nearly empty. The bot is back on the version that
recorded fine, and it's held there until a newer one passes a real recording
test. Also in this release: CI uses far fewer runner-minutes.

**No migrations.** `BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from
5.1.0: `make backup-now`, then `git checkout v5.1.1 && docker compose pull &&
docker compose up -d`. Then run **Test the bot** to confirm a clean recording.
Tried on the dev server as `5.1.1-rc1`; the dev bot has no Discord token, so
recording is confirmed on the production server.

**Changed**

- **[repo] CI uses far fewer runner-minutes per change (ci-speed audit).** A pull request now runs only the jobs its change can affect: a docs-only change runs none of the test suites, a frontend-only change skips the backend and the bot, a backend-only change skips the frontend and the bot. The rules come from what each suite actually reads, and anything unreadable runs everything. When a pull request is merged by fast-forward, the run on the branch no longer repeats the jobs the pull request already passed on that same commit. The two small "what does this change need" jobs are one job, the Foundry module tests run inside Quick checks, the end-to-end journeys no longer wait for the Docker image job, and every job has a time limit. The heavy jobs now start only after the quick checks pass, so a lint failure stops a run before it takes the shared runners, and the backend and journey matrices run at most two at a time, so one run can't fill the fleet (#1490).

**Fixed**

- **[bot] Recording works again: a session no longer comes out as noise with a near-empty transcript.** A dependency update in 5.1.0 (davey 0.2.0, Discord's voice encryption library) broke how the bot reads voice, and about 40% of the audio failed to decode. The bot is back on the version that recorded fine, and it's held there until a new one passes a real recording test (#1492).

## [5.1.0] — 2026-11-30

Foundry: D&D 5e and automatic sync. D&D 5e campaigns now go to Foundry in
full: NPCs and creatures as 5e actors, and character sheets to and from
Foundry with their class features, hit points and spells. A GM picks whether a
5e campaign plays the 2024 or the 2014 rules. A linked character now stays in
step with Foundry by itself: build changes and portraits go automatically, the
party ledger's gold and loot reach Foundry as changes, coins spent in Foundry
come back as ledger entries, and items picked up in Foundry become suggested
updates for the GM. Foundry stays the source of truth: nothing automatic
overwrites progress made there. A Pathfinder send answers Foundry's questions
from the sheet.

**Two migrations** (`d371a1b2c3d4` a campaign's 5e rules edition,
`f1464a1b2c3d` the party ledger and Foundry), both additive.
`BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from 5.0.x:
`make backup-now`, then `git checkout v5.1.0 && docker compose pull &&
docker compose up -d` (or `make migrate-safe` before `up`). Then update the
Quest Board module in each Foundry world: the new features need the 5.1
module. Tried on the dev server as `5.1.0-rc1` to `rc6`. The starter content
packs are offered from Admin → Content packs once their files are attached to
this release.

**Added**

- **[webapp] A D&D 5e campaign's NPCs and creatures now go to Foundry as full 5e actors, with stats, speed, senses, languages and notes. Members shows a 5e character's level, class, species, hit points and armour class, and the play record reads 5e attacks, damage, saves and checks.** A 5e campaign whose Foundry world runs another system keeps sending the plain NPC and journal it sent before.
- **[webapp] A D&D 5e campaign chooses its rules: the 2024 rules (SRD 5.2.1) or the 2014 rules (SRD 5.1).** It's in Settings → General, beside the game system, and starts at 2024. The rules library puts the chosen edition first where a name exists in both. Content packs say which rules they have, and one of the other edition is labelled, not blocked. There is now a 2014 starter pack beside the 2024 one (D371).
- **[webapp] A character linked to Foundry now stays in step by itself: a level-up, a new feat or spell, or a change of gear goes to Foundry without pressing Send.** It goes as soon as a GM has the world open. If Foundry has changes of its own that nobody has looked at yet, the change waits, and the sheet says so, so nothing played in Foundry is overwritten. A new picture on the character's page becomes their portrait and token in Foundry, and a portrait that came from Foundry is never sent back. When a character is first linked, keeping Foundry's version is now the recommended choice. The button is now "Send again", for sending by hand. It needs the Quest Board module from 5.1 in Foundry.
- **[webapp] The party ledger and Foundry now keep each other up to date for a linked character.** Gold given to a character on the ledger reaches their coins in Foundry, and loot they hold appears in their Foundry inventory and on their sheet. Coins spent or picked up in Foundry show up on the ledger by themselves, as "Changed in Foundry". Items picked up, dropped or handed over in Foundry become suggested updates for the GM to add to the ledger or leave, so nothing changes on the ledger without the GM's say. Foundry stays in charge of what a character really has: Quest Board only ever adds or takes away what changed, and only removes items it put there. When a character is first linked, the coins they already had in Foundry are added to the ledger once, so nothing is counted twice. It needs the Quest Board module from 5.1 in Foundry.
- **[webapp] A D&D 5e character sheet can now be sent to Foundry, and kept in step with it, as Pathfinder sheets already can.** A send gives the character their class, level, subclass, species, background, feats, gear and spells, with the class features and hit points each level grants. Foundry asks nothing while it does it. Any level whose hit points the sheet doesn't record gets the class average, and the sheet says so. Hit points, conditions, death saves and spell slots used in Foundry come back to the sheet. Anything found only in the other edition's rules (2014 or 2024) is still sent, and the sheet lists it. It needs the Quest Board module from 5.1 in Foundry.

**Changed**

- **[repo] CI runs faster and uses fewer runners (#1454).** The backend tests run in three parallel shards instead of one 50-minute job. The lint, version-sync and feedback-site checks share one job. Renovate rebases an open PR only when it conflicts, and groups patch and minor updates by kind, one PR each per Monday.
- **[repo] Each feature release is now built on its own branch (`develop/X.Y`) and merged into `main` only when it ships,** so a patch release never carries unfinished features. CI runs on those branches too.
- **[webapp] Sending a character to Foundry when nothing has changed now says "Foundry already has this."** instead of "Sent to Foundry."
- **[webapp] Sending a Pathfinder character to Foundry answers Foundry's questions from the sheet.** When Pathfinder stops to ask something the sheet already says, such as a rogue's racket or the feat Natural Ambition grants, Quest Board picks that answer for the GM. Only a question the sheet can't answer is left for the GM. Needs the Quest Board module from this release.

## [5.0.1] — 2026-11-28

Security fixes. The images now take the operating system's security updates
when they're built, so they no longer ship base packages with known, fixed
vulnerabilities (`libzstd1`, `libgssapi-krb5-2`, `libxml2`). Also updated:
authlib 1.9.10 (sign-in), and pytest 9, eslint 10.16 and Mailpit for
development and tests.

**No migrations.** `BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from
5.0.0: `make backup-now`, then `git checkout v5.0.1 && docker compose pull &&
docker compose up -d`. Tried on the dev server as `5.0.1-rc1`.

**Security**

- **[repo] The images now take the operating system's security fixes when they're built (#132).** The backend and bot images (Debian) and the frontend image (Alpine) were shipping base packages with known, already-fixed vulnerabilities (`libzstd1`, `libxml2`), because they only got fixes when the upstream base image happened to refresh. Each build now upgrades those packages first.

## [5.0.0] — 2026-11-28

Foundry: Connect & Push. Quest Board pairs with a Foundry VTT world through its
own module: NPCs, creatures and every other wiki page go to Foundry (as actors
or journals, with pictures and working links), Members shows each character's
Foundry actor and links Foundry users to members, a character's Foundry
portrait fills an empty wiki picture, character sheets go to and from Foundry
(Pathfinder 2e), and while a session is played Quest Board keeps what happened
in Foundry and grounds the summary on the dice, hiding any creature the
players can't see. A "Connecting Foundry" guide is in Help.

**Nine migrations** (`f5001a1b2c3d` the connection, `a5002b3c4d5e` the push
queue and links, `b6003a1b2c3d` Foundry characters on Members, `c6004a1b2c3d`
journals, `c7004a1b2c3d` the play record, `c8005a1b2c3d` the play record's
public form, `d9006a1b2c3d` Foundry users, `c9006a1b2c3d` a world's origin and
trust, `e9007a1b2c3d` character sheets), all additive. `BOT_CONTRACT_VERSION`
is unchanged (2). To upgrade from 4.8.x: `make backup-now`,
`git checkout v5.0.0 && docker compose pull`, then `make migrate-safe` and
`docker compose up -d`. Then install the Quest Board module in Foundry from
Settings → Foundry and pair your world; an administrator trusts a world on
your own network under Admin → Discord. Tried on the dev server as
`5.0.0-rc1` to `5.0.0-rc5`.

**Added**

- **[webapp] Character sheets and Foundry (#1249, #14; Pathfinder 2e first).** A character linked to a Foundry actor keeps its play state (hit points, conditions, hero points, spell slots, focus, expended spells and consumables) up to date from Foundry whenever the world is open, with no sheet version. A build change made in Foundry (a level-up included) shows "Foundry's build differs" with **Update from Foundry**, which saves a new sheet version you can put back. **Send to Foundry** (the character's player, or a GM) makes the actor the first time and later updates its build, never its play state. A character already in Foundry asks once: use Quest Board's sheet or Foundry's. Session start sends the hero point reset to Foundry for a linked character. Needs the Quest Board module from this release; an older one is told to update. Migration `e9007a1b2c3d`.
- **[webapp] A "From Foundry" timeline on a played session's page (#1382).** When Foundry recorded play, the session shows its rolls, attacks, saves, chat and bookmarks as lines at their time; GM-only lines are marked and shown to GMs only, and on the Review tab a line's time opens the transcript at that second.
- **[webapp] A "Connecting Foundry" guide in Help (#1426).** For GMs who play in Foundry VTT: installing the module and pairing a world, characters and Foundry users on Members, what Send to Foundry sends, character sheets to and from Foundry, what Foundry records during a session, portraits, and what to check when something isn't working. The GM guide points to it.
- **[webapp] Foundry users are linked to Quest Board members (#1427, D368).** A Foundry user who owns a character linked to a member is that member, and a GM's user is matched to a GM member by name; Members lists each link under "Foundry characters" with Change and Unlink, and a link a GM sets survives a refresh. This closes three gaps in the play record: typed chat from an actor with no linked character can now be erased per member, a whisper between two players can be read by those two players (and GMs, never in the transcript or summary), and typing as another player's character is attributed to the person who typed it. Needs the updated Foundry module. One migration.
- **[webapp] A linked character's Foundry portrait becomes its wiki page's picture when the page has none (#1428, D354).** The module sends each actor's picture path; a worker fetches it only from the paired world's own https origin (public addresses only, no redirect to another host, the usual size and type limits, re-encoded like an upload). A picture someone chose is never replaced.
- **[webapp] An administrator can trust a paired Foundry world on a home network, so its portraits arrive (#1428).** Under Admin, Discord, "Foundry worlds on your network". The approval is per world, applies only to that world's own recorded host, is withdrawn when the world is paired again, and never reaches cloud-metadata addresses.
- **[webapp] Quest Board can pair with a Foundry world.** A GM makes a pairing code
  for the campaign, types it into the Quest Board module in Foundry, and the world
  is connected over a WebSocket at `/api/foundry/ws`; only one GM's browser holds
  the link at a time and the others wait. The server serves its own module at
  `/api/foundry/module.json` and `/api/foundry/quest-board.zip`, the campaign's
  status (who holds the link, who is paired) is at `GET /api/campaigns/{id}/foundry`,
  and the owner can unpair the world or remove one GM. Tokens are stored only as a
  hash. Adds two tables (`foundry_worlds`, `foundry_tokens`) and an upgrade-header
  `location` in `nginx.conf` for the socket (#5, #6).
- **[webapp] Settings → Foundry.** A GM can pair a Foundry world with the campaign from Settings: copy this server's module link into Foundry, make a one-time pairing code, and type it in. The page then shows whether the world is connected and whose browser holds the link, lists the paired Foundry GMs (the owner can remove any, a GM the ones they paired), lets a GM make a code for another GM, and lets the owner unpair the world (#5, #6).
- **[webapp] Send to Foundry.** A GM can send a conjured NPC (name and notes), an NPC or creature wiki page (its stat block, with the page text as public notes and its GM blocks as GM notes) and a rules-library creature to the campaign's paired Foundry world as an actor. The button is only there when the world is paired and plays the same game as the campaign. It shows Sending, In Foundry, or "Waiting for Foundry" when no GM has the world open, offers Try again on a failure, and reads "Send again" once sent. Settings → Foundry says how many things are waiting for Foundry, lists them with Cancel, shows what failed in the last seven days, and says so when the world runs a different game (#9).
- **[webapp] The backend for sending things to a paired Foundry world (#9, #146, #7, #148, #151).**
  A GM can queue a conjured NPC, a wiki page or a rules-library creature as an
  actor in the campaign's Foundry world. The queue is kept in Postgres and
  delivered across both workers to the one connected GM browser, each command
  applied once, retried when unanswered and failed with a reason after 5
  attempts or 14 days. A second send updates the same actor, an unchanged one
  queues nothing, and the Pathfinder 2e adapter maps level, AC, HP, Perception,
  abilities, size and speed, with everything else kept in the actor's notes.
  New routes: `POST /api/campaigns/{id}/foundry/push`, `GET .../foundry/commands`,
  `DELETE .../foundry/commands/{command_id}` and `GET .../foundry/push-status`.
- **[webapp] Send to Foundry works for a game system with no Foundry adapter yet.** A campaign on any other system (D&D 5e, for now) can send an NPC to its paired world as an actor with the name and portrait, in the world's own NPC type, plus a GM-only journal entry in a "Quest Board" folder holding the description, the GM notes and the facts; players' text never goes. The world may run any system. Settings → Foundry says how much such a send carries. Pathfinder 2e keeps its full actor and still requires a pf2e world.
- **[webapp] Send to Foundry now sends every wiki page, and pushed NPCs get their pictures (#13, #150).** A page that isn't an NPC or a creature goes to the paired world as one journal with two pages: "For the table", which players can read when the wiki page is visible to everyone, and "GM notes" for GMs only. Players' own blocks are never sent. A stored picture reaches Foundry by a long, unguessable link that serves only that one image, and is used for the actor's portrait and its token; unpairing the world turns every link off. This adds a migration (two CHECK constraints widened, no table changes).
- **[webapp] Members shows each character's Foundry actor.** With a paired Foundry world, a linked character's line says its level, class, ancestry, HP and AC (Pathfinder 2e), and when it was last refreshed. GMs and that character's own player see it. The module sends the world's player characters when the world opens and when the GM presses Refresh. Characters are linked to their actors by name (or a "heard as" name) automatically, and the GM can link, change or unlink the rest. Unpairing the world clears the links. One migration (`foundry_actors`, and two columns on `campaign_characters`); update the Quest Board module in Foundry from its manifest (#7, #8).
- **[webapp] Quest Board now keeps what happens in Foundry while a session is played, and uses it (#1382).** While a session is in progress, the paired Foundry world's Game Master sends rolls, attacks, damage, saves, skill checks, spells, initiative, combat rounds and turns, typed chat and "Mark this moment" bookmarks, and Quest Board stores them beside the session with a time that lines up with the recording. Pathfinder 2e reads its outcomes ("a critical hit") and targets; other systems keep each roll's total. What Foundry showed only to the GMs (blind rolls, whispers) stays GM-only. The session page shows a "From Foundry" timeline beside the transcript, or below it on a phone: each event is a line with its time, a bookmark stands out, GM-only lines carry the "GMs only" chip and only GMs see them, and selecting a time moves the transcript to that second. Public typed chat joins the transcript as lines marked "[typed]"; whispers never do. The summary is grounded on the dice: for numbers and outcomes (a hit or a miss, damage, who went down) the summariser reads what Foundry recorded, and for what people said and decided it reads the transcript. Only what Foundry showed everyone reaches the summary, since players read it. A bookmark marks the moment as pivotal: the events within a minute of it are treated as essential in the summary, and quotes within ten seconds of it lead the highlights. Anyone at the table can bookmark, with a key of their own choosing ("Quest Board: Mark this moment" in Configure Controls) or a button in the chat panel that shows while a session is being captured. The bot also sends the recording's start time in UTC (`t0_utc`) with the audio, an additive field.

**Changed**

- **[repo] Celery 5.7.0, with the Redis client moved to 8.1.0 in the backend and the bot.** Celery 5.7's kombu needs redis-py 6.4 or newer, so the long-held 5.x pin had to move with it (it was held there because an older kombu needed redis-py below 6.5).
- **[webapp] A hidden creature's name typed in Foundry chat reads "a creature" to players (D366).** The play record already hid a creature the players can't see when it spoke or was a roll's target. Now, when someone types that creature's name in chat, or it appears in a roll's description, players and the summary read "a creature" there too. GMs still see the name. Needs the Quest Board module from this release.

**Fixed**

- **[webapp] Pictures and wiki links sent to Foundry now arrive correctly (#1415).** A picture's link ends in its file type (`.webp`, `.png`, `.jpg`, `.gif`), so Foundry no longer refuses it with "does not have a valid file extension". A `[[wiki link]]` to a page already sent to the same world becomes a Foundry link; every other link, and every link to a page the reader of that text cannot see, is just its words instead of raw brackets.
- **[webapp] Members: Refresh now shows a newly linked character's Foundry line without a page reload, and the Foundry block says when the world has no player characters yet (#1415).**
- **[webapp] The Foundry play record no longer hides whole events, or leaks names.** An event that names a creature the players can't see (the speaker or a target) now stays on the timeline, and players, the summary and the transcript read "a creature" in place of the name; GMs still see the real name (D366). A target that is the roller itself (a save) is no longer treated as a name, and Pathfinder's own messages ("X takes 4 damage.") are no longer recorded as something a person typed. Needs the updated Foundry module for the speaker check. One migration.
- **[webapp] A generic-system NPC's GM-only facts can link GM-only pages in its Foundry journal (#1429).** They were read with the players' links, so a GM-only page showed as plain words in a journal only the GM sees.
- **[webapp] Character sheets and Foundry: fixes from testing (#1440).**
  - **Update from Foundry** now brings in only what changed in Foundry since the last sync. It used to copy Foundry's whole sheet, which could overwrite ability scores and proficiencies Foundry never had.
  - **Send to Foundry** finds feats, spells, gear, class and ancestry in Foundry's own compendium by name when the campaign's rules don't cover them. The sheet lists anything Foundry didn't have.
  - The first-time "which version" preview no longer promises what won't change, and says what stays as it is in Foundry.
  - A character not built yet in Foundry no longer empties the sheet's hit points.
  - The list of changes reads in words ("Athletics: Trained → Expert").

  Needs the Quest Board module from this release.
- **[webapp] Sending a character to Foundry is much faster and no longer gives up partway (#1443).**
  - In testing, a character with 23 feats and items took about 2½ minutes. It now takes about 45–80 seconds, and most of what's left is Pathfinder preparing the questions it asks.
  - When Pathfinder stops to ask the GM something (a rogue's racket, a feat's choice), a notice in Foundry says so, and Quest Board waits for the answer instead of giving up and trying again.
  - Gear is found by its base name ("+1 striking rapier", "Rope (50 feet)"), and a heritage by its full name ("Versatile Human").
  - Hit points no longer show above the sheet's maximum, and the list of changes names armour and weapon proficiencies.

  Needs the Quest Board module from this release.
- **[webapp] Sending a character to Foundry keeps a weapon's or armour's runes, and an unchanged re-send is skipped (#1447).** A "+1 striking rapier" used to arrive as a plain rapier. Sending again with nothing changed no longer re-applies the whole character, and the "Foundry may ask you a few questions" notice only appears when something is actually being added. Needs the Quest Board module from this release.
- **[webapp] Foundry push fixes from the live test.** An updated creature keeps its damage (or stays at full HP at the new maximum), a speed is no longer repeated in the notes, the connect form no longer says "not paired" twice or to a paired GM on standby, and the status marker under the players list stays on one line.

**Security**

- **[repo] The daily dependency check is green again.** New advisories against build and lint tools (none in what ships): zod, fast-uri and serialize-javascript move to fixed versions, and three that only a breaking tool upgrade would clear (deepmerge, glob, minimatch, all reached only through our own config at build time) are allowlisted with their reasons, to re-check by February.

## [4.8.0] — 2026-11-13

A Living World Fills In. Fill it in rolls a wiki page's empty facts, and the
people and places they point to, and a whole company; character sheets take
Pathbuilder characters (onto a sheet, or as a new character from Members),
convert a sheet from another game as a draft, and update to a newer version of
their definition; a weekly email digest; new versions are picked up without
Reload; the table's Stop can end the session or pause for a break; and
transcripts drop the campaign's name list when Whisper echoes it back.

**Two migrations** (`b0011d1ae570` the weekly digest's settings on `users`,
`d958c0a1b2c3` the game system on each sheet version, backfilled), both
additive. `BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from 4.7.x:
`make backup-now`, `git checkout v4.8.0 && docker compose pull`, then
`make migrate-safe` and `docker compose up -d`. Tried on the dev server as
`4.8.0-rc1` to `4.8.0-rc4`. After upgrading, reprocessing a recent session
cleans hotword echoes out of its transcript, and the fact-suggestions backfill
can re-ask sessions that asked about nothing before (`force_zero_asked`).

**Added**

- **[webapp] The weekly email digest.** Turn on "Weekly digest" in Settings → Notifications (it appears wherever the instance can send mail, and starts off), pick the day of the week, and once a week, at 8am in your own time zone on that day, you get one email across all your live campaigns: the sessions coming up in the next seven days with your answer, the sessions played in the last seven days, and the time votes still waiting for you. It lists titles and links only, never a summary or transcript, skips archived, deleted and muted campaigns, and is not sent in a week with nothing to say. Every digest ends with a "Stop these emails" link, and carries the one-click unsubscribe headers so a mail app's own Unsubscribe button turns it off (#11).
- **[repo] The feedback site has a company-rating page at `/companies`.** It rolls a
  whole business offline from reviewed recipes (23 trades, about 140 jobs, with the
  names from the name generator); testers mark each trade up or down and leave notes,
  and the admin readout tallies them. It is where Fill it in's recipes were reviewed (#1328).
- **[webapp] Fill it in, in the wiki editor.** An empty fact that Quest Board can fill now has a die: press it for a value, or for a new page when the fact is another page (Home, Allegiances, Owner), with "One you have…" to choose a page the campaign already has. "Roll the rest" fills every empty fact at once and never goes over a value you wrote or one Quest Board already knows. Before saving, "This will also make" lists the new pages with Keep or Drop, and one Save makes them all together; a name that is already a page asks you to roll again or use the one you have. A new Business page can roll a whole company, with its people and where it is, from a size and a trade (#1328).
- **[webapp] Fill it in, the backend (#1328, slice 2).** The editor's dice and the company template have an engine on the server: `POST /api/campaigns/{id}/wiki/fill/roll` rolls one suggested fact or the rest of a page (a value from its table for the campaign's game system, or a new page for a link fact, rolled one level deep, with up to 8 of the campaign's own pages to pick instead), `…/fill/company` rolls a business with its owner, staff and place from the owner's trades and jobs, and `…/fill/save` saves the editor's page and every page it points at in one transaction. Anyone who may make pages may roll; under "players suggest" a save makes proposals. A name another page already has is a `409` naming the clashing pages and nothing is renamed, links can only go to pages the reader can see, and at most 12 pages are made per save. No new table and no migration (the recipes are committed as `app/fill/fill_data.json`, exported from the feedback site's `fill-data.js` by `scripts/port_fill_data.py` and checked against it by a test).
- **[webapp] Convert a sheet saved for another game into the campaign's, as a draft (#958, IS-424, D5).**
  A sheet whose system is not the campaign's says so (to the GM and the
  character's player) and offers "Convert into <game>, as a draft" or "Keep it
  as it is"; with no AI set up the button says AI is needed. The campaign's own
  AI reads the old sheet and the new definition and proposes values and
  feats, spells and items, each with how sure it was and why, which the person
  reviews, edits or leaves out before one confirm. Every value is held to the
  new definition (type, range, choices); what does not fit, and what nothing
  took, is listed as not converted with the reason; entries are matched by name
  to the new system's rules or kept as text. Nothing is saved until the
  confirm, and the model is not asked again then. Converting moves the page's
  sheet to the new definition in place and keeps the old sheet in its history
  (versions now carry their game system, and one written for the old game can't
  be put back onto the new). A GM's locks hold: a player can't convert a sheet
  whose locks the new sheet can't keep, and a GM's original locks are recorded.
  Migration `d958c0a1b2c3` adds `character_sheet_versions.system_id`
  (backfilled). `BOT_CONTRACT_VERSION` is unchanged.
- **[webapp] Import a Pathfinder 2e character from Pathbuilder.** "Import from Pathbuilder…" is in a character sheet's More menu, and beside "Make a sheet" on a player character's page that has none. Give the six-digit code from Pathbuilder (Menu, Export, Export JSON), paste its JSON or choose a .json file, or upload the character sheet PDF it fills in. A preview comes first and saves nothing: what will happen, what was not read and why, which feats, items and spells matched the loaded content, and where Pathbuilder's numbers differ from Quest Board's. Replacing a sheet that came from somewhere else asks first. Your browser fetches the code from pathbuilder2e.com, so the web server's `connect-src` now allows that one origin (#958).
- **[webapp] Pathbuilder import, the backend: a Pathfinder 2e character comes in from Pathbuilder's build JSON or its filled character-sheet PDF (#958, D82).**
  A preview first, with a report of what was read and what was not (and the
  numbers Pathbuilder worked out held against Quest Board's); then one confirm
  makes the page's sheet or, when the provenance matches, updates the same one.
  The mapping is the pack's `imports.pathbuilder` map in the Pathfinder 2e
  definition. Feats, items and spells are matched to the campaign's rules by
  name and kept as text when not found. The server never calls Pathbuilder
  (its site blocks servers): the browser fetches the JSON and posts it. The
  PDF's form fields are read, never rendered, off the event loop, with size,
  page and field limits.
- **[webapp] Character sheets: Update to version n, with what changes (#958, D83).** A sheet made under an older version of its system's definition keeps reading as it is; when a newer version exists and ships a migration, the GM sees "Saved against version 1 of the Pathfinder 2e sheet" with **Update to version 2** and **What changes** (what is renamed, moved, filled in, dropped or worked out, from and to). Nothing happens until the GM confirms, and it is the GM's alone. The sheet as it was is kept as a version first, so a dropped value is recoverable and the update can be put back from Versions (which also puts the old definition back). A definition's `migrations` are now typed and checked when a pack is uploaded: `rename`, `move`, `default`, `drop` and `compute` (the formula language, no dice), with paths checked against the version they start from and the one they arrive at; chains (v1 to v2 to v3) run in order. Every built-in definition is still version 1, so nothing offers an update yet.
- **[webapp] Make a character straight from Pathbuilder.** In a Pathfinder 2e campaign, Members has "Import from Pathbuilder…" beside "Start a character". It takes the same code, JSON or sheet PDF as the sheet's import, shows the same preview, and then makes the character's wiki page, links it to its player and makes its sheet in one go. A GM can do this for anyone at the table.

**Changed**

- **[webapp] The recording panel and Table mode now share one live recording stream per session in a tab**, instead of each opening its own; it closes when the last view of the session goes away (#1247).
- **[repo] The secret scanner no longer reports 34 known-false findings** (#132): rules-pack record keys, model names beside a provider host, and the invented Discord ids and dummy key in tests are allowlisted by exact value shape in `.gitleaks.toml`, each with its reason, so a real finding stands out.
- **[webapp] A new version is picked up without pressing Reload, at a safe moment.** When one is waiting, Quest Board applies it on your next move to another page, when the tab is hidden, or after two minutes with no input, but never with anything unsaved, while offline, on the table or on the page of a session being played. Afterwards a short notice says "Quest Board was updated." The Reload banner now appears only if the update has waited half an hour (#1341).
- **[webapp] Suggested wiki fact changes also ask about pages the transcript names, not only pages linked to the session** (#1342): every live, non-proposed page of the campaign whose title or alias is spoken in the session (and whose type has facts to suggest) is now asked about, after the linked ones and the most-named first, up to 12 a session; the rest are counted as `skipped_cap`. Titles shorter than three characters and small words are never used to find a page. The backfill task takes `force_zero_asked` to re-run sessions that asked about nothing before.
- **[repo] The backend image no longer downloads the PostgreSQL apt signing key at build time.** The PGDG key is committed at `docker/keys/pgdg.asc` (fingerprint recorded in the Dockerfile and checked by a test) and copied in, so a build no longer depends on postgresql.org being reachable. apt still verifies the repository against it. (#1346)
- **[docs] D341 records where a sheet conversion is reviewed: in the dialog, not Suggested wiki updates (#958).**

**Removed**

- **[webapp] Cleanup after the built-in name generator: the old AI names code is gone, and names runs nothing used are kept for a day, not 30 days.** The model-written names function and its prompts were no longer reached by any route; they are removed (Describe, the one line a model writes under a name, is unchanged). The daily sweep now deletes a names run older than 24 hours unless it is in a prep sheet or For later, or one of its names is now a page in the wiki. The campaign's memory of names already offered is untouched, so a name is still never offered twice.

**Fixed**

- **[webapp] Settings → Notifications no longer skips a heading level** (#1360): "Per campaign" is now a second-level heading under the page title, so screen readers navigate the page in order. It looks the same.
- **[webapp] A fact that points at a page is a link, and that page lists it under "Mentioned in".** Facts linked to a page by picking it, as Fill it in does for a settlement's Ruler or Allegiance, showed as plain words, and the page they named didn't say who mentioned it. Both now follow who may see the page and the fact.
- **[webapp] Transcripts no longer keep the campaign's name list when Whisper echoes it back as a list.** With hotwords on, quiet stretches could come back as "Dying tree symbol, Camp Timberwolves," or "The Miller, Skragg." on a line nobody said; a segment that is nothing but campaign terms, or pieces of them, joined by commas or "and" is now dropped like the other echoes. A real sentence that mentions a term, and a person's name said on its own, are kept.
- **[webapp] The notifications panel opens over a map, not behind it.** The map's layers outranked the app bar, so on a map page the panel, and the search's results, opened behind the map. The map's layers now stack only against each other.
- **[webapp] A Pathfinder 2e character's sheet offers Import from Pathbuilder again.** The sheet page checked for a system called "Pathfinder 2e", but its name is "PF2e", so the import only appeared on a page with no sheet yet. It now checks the system's key.
- **[webapp] Fill it in's "Rolled, not saved yet" sits beside the Value label.** So does the tag saying where a suggested value came from. Under the box, they pushed that box out of line with the fact's name and "Who sees it".
- **[webapp] Stopping the recording from Table mode: "Stop and end the session" marks the session played, as the session page's Stop does by default; "Pause for a break" only stops the recording, so it can start again.** Before, the table only stopped the recording and the session stayed "in session" until it was marked played by hand.

## [4.7.1] — 2026-11-06

One security fix for the bot, found by scanning the published 4.7.0 images.
No migration, and `BOT_CONTRACT_VERSION` is unchanged (2). To upgrade from
4.7.0: `make backup-now`, `git checkout v4.7.1 && docker compose pull &&
docker compose up -d`. Tried on the dev server as `4.7.1-rc1`.

**Security**

- **[bot] The bot's certificate bundle is updated** (certifi 2025.11.12 → 2026.10.23, GHSA-6q48-6c7w-9gw2): the old bundle trusted emSign root CAs whose intermediate keys were compromised. The backend and frontend images were already clean (#1343).

## [4.7.0] — 2026-11-05

Browse the Rules. The loaded rules content can be browsed, not only searched:
by kind in a campaign, in a library per game system, with each system's own
filters, and in place where it is used (the sheet's pickers, Prep's drawer and
Find at the table). Also: copies of a creature on the shelf, the wiki page's
infobox with suggested and known facts, facts the session may have changed
(suggested by the campaign's own AI, for the GM to use), names without the AI
in Prep, PostgreSQL 18, and the fixes and dependency updates since 4.6.2.
Tried on the dev server as `4.7.0-rc1` to `-rc4`.

**Upgrading from 4.6.2**

- **PostgreSQL 16 to 18, once, before starting 4.7.0** (#1245): `make
  backup-now`, copy the newest dump and `.env` off the host, `git checkout
  v4.7.0 && docker compose pull`, then `make pg-upgrade` and read the per-table
  counts it prints, then `docker compose up -d`. The `pg-upgrade-guard` service
  stops the stack until the upgrade has been done. See OPERATIONS.md,
  "Upgrading PostgreSQL 16 → 18".
- **Five database migrations** (`b1242c0d1e2f`, `d1321c0e5a7b`, `e1279a0b1c2d`,
  `f1280a0b1c2d`, `a1257b0c1d2e`), applied by `migrate` on `up`.
- **`BOT_CONTRACT_VERSION` is unchanged (2)**: the bot and backend images can
  be upgraded one at a time.
- **Optional, once, after the upgrade:** suggest facts for the sessions already
  processed: `docker compose exec -T worker celery -A app.tasks.celery_app call
  app.tasks.fact_tasks.suggest_fact_changes_backfill`. Nothing is shown to
  players, and nothing is changed until a GM uses a suggestion.

**Added**

- **[webapp] Browse the rules: the reference content can be read through, not only searched (#1240).**
  The rules page lists the kinds of record a game system has (spells, creatures, feats, equipment and so on,
  in the system's order, each with how many there are), and opens a kind as an A-Z list in numbered pages that
  reaches every record, narrowed by level, by pack and by a search. Only what the reader may already see is
  listed or counted: disabled packs, other campaigns' packs and, for players, GM-only records are left out.
- **[webapp] The rules library: anyone signed in can browse the rules loaded on this server, outside any campaign.** `GET /api/reference/library` lists each game system that has an active server pack with records, and the existing kinds, page and entry routes, called with no campaign, give a server-wide view of server packs only (never a campaign's). GM-only records show to admins and to anyone who runs a live campaign of that game system; everyone else's counts leave them out. An admin can browse one pack, switched off or not, GM-only records included, at `/api/admin/content-packs/{id}/browse/kinds`, `/page` and `/{entry_id}`.
- **[webapp] Browse the rules by each game system's own filters.** A PF2e spell has tradition, rank, cantrip, focus and rarity; a creature size, traits and rarity; an item price (in gp), Bulk, category, traits and rarity; a feat type and class or ancestry. A 5e spell has school, class, ritual and concentration; a creature CR, type and size; an item category (rarity and attunement appear once a pack has them). Each choice shows how many records it would leave, counted with the other filters applied, and a kind can sort by level, rank, price or CR as well as A-Z. The filters are declared per system in `app/sheets/builtin/<system>/browse.json`, not in code. `GET /api/game-systems/{key}/reference/filters` (and the admin pack's `/browse/filters`) returns them with their counts, and `/reference/page` takes `f_<key>` and `sort`. A new `reference_entries.facets` column holds the filter values; the worker fills it at start after the upgrade, with no manual step (`python -m app.cli refill_facets` does the same by hand). Migration `b1242c0d1e2f`.
- **[webapp] Table mode's Find can browse the rules (#1243).** "Browse the rules ›" in Find opens the kinds and a kind's list inside the same dialog; choosing a row opens it in the table's preview, where it can be added to the shelf. "‹ Back to the search" and Escape return to the search as it was.
- **[webapp] Prep's Rules & bestiary drawer can browse.** A Search | Browse switch shows the campaign's kinds with counts, then a kind as a filtered, paged list; each row previews and inserts like a search result. Creatures open at the party's range (PF2e level -2 to +3, 5e CR a quarter of the level to level + 2), taken from the active player characters' sheet levels. (#1243)
- **[bot] The "Played" post in the campaign's Discord channel now asks the
  players for one star and one wish (#1255).** When a session completes and
  Quest Board is asking anyone about it, the post the bot already makes gains a
  line asking for a star and a wish, saying when the ask closes, and its link
  goes to Home, where they are answered. It is one line in a post that goes out
  anyway, once: the channel is asked, not each player, and nothing brings it
  back. Nothing about the session's content reaches Discord.
- **[webapp] The Names drawer in Prep draws names from a built-in generator instead of asking an AI.** Forty-four styles (the peoples, places by size and kind, groups, ships, items, books, battles and festivals), ten names at a time, free and instant, in a campaign with no AI as well. A campaign is never offered the same name twice, and never a name its wiki already holds; a style that names a place can use one you give it. Describe, the one line under a name, still asks the campaign's AI and is offered only when there is one. The ready-made name prefetch and its Redis cache are gone. (#1257)
- **[webapp] A wiki page's margin is one box with suggested facts.** A page starts with the facts its type usually has in the campaign's system (Pathfinder 2e, D&D 5e or Generic), empty and never shown until filled; where Quest Board already knows a value (First met and Last seen from the sessions, a character's player and class from the campaign and the sheet, a place's region from its map, a creature's level from the rules entry it is based on) readers see it until a GM types their own. A page can show a map as its picture, with a caption, and a GM can remove a suggested fact for good. New columns `lore_entries.image_caption`, `.image_map_id` and `.facts_dismissed` (one migration); `GET /api/campaigns/{id}/wiki/suggested-facts`; the article read gains `image_caption`, `image_map` and `facts`. The campaign file carries the caption, the removed facts and the page's map.
- **[webapp] Facts the session may have changed.** After a session is summarised, the campaign's own LLM is asked, page by page, whether a status, ruler, leader, owner or allegiance changed. Each suggestion carries a quote found in the transcript that itself says the change (it names the new value and a word for it, such as "rules", "owns" or "died"), with the speaker and time of the line it came from, and waits for a GM to use it, change it or turn it down; nothing is shown to players. New table `fact_suggestions` (migration `f1280a0b1c2d`) and a task to run once after the upgrade for sessions already processed: `celery -A app.tasks.celery_app call app.tasks.fact_tasks.suggest_fact_changes_backfill`.
- **[webapp] Two of the same creature can be on a session's shelf (#1321).** Adding a rules entry that is already there with `another: true` makes a numbered copy with its own HP; a pin carries the first card forward and copies stay with their session. Cards carry `copy_number`, and a rules card `copies`.
- **[repo] The synthetic-session harness runs leg 3 in one command, and can
  send its vocabulary as `hotwords` as well as `initial_prompt` (#506).**
  `python -m evals.synthetic_session summary-leg` goes audio, ASR, merged
  transcript, LLM summary, scores through the same summarisation and scoring
  code leg 2 uses, and reports leg 3 beside leg 2 (`--baseline`); `--provider
  stub` runs it offline. `asr-leg` and `summary-leg` take
  `--vocabulary-mechanism {initial_prompt,hotwords,both}`, which sets the
  product's own `QB_ASR_VOCABULARY_STYLE` switch for the run without touching
  the provider code. The README records the measured matrix.

**Changed**

- **[webapp] New campaign → "The setup of one of yours" now opens the full copy dialog.**
  It is the same one as Settings → Archive → "Start a new campaign from this one":
  choose the pages, maps, lines and veils, packs and people to take, with the
  scheduling and reminder settings always copied. The old settings-only copy
  on `POST /api/campaigns` (`template: {"from_campaign_id": …}`) is removed.
- **[webapp] The character sheet's pickers open on what fits the character.**
  `GET /api/campaigns/{cid}/sheets/{sid}/picker` and `.../options` now answer
  `fits` (the browse filters that match the character at that step, declared as
  `fits` rules in each system's `browse.json`), `fits_label`, `filters`, `sorts`
  and `total`, and take stage 3's `f_<key>`, `sort`, `page`, `per_page` and
  `all=1`; with any of those the "belongs to this character" narrowing is
  skipped. `.../options` now answers `{results, …}` instead of a bare list.
- **[repo] PostgreSQL moves from 16 to 18, and an existing install must run
  `make pg-upgrade` before it starts the new release.** The 18 image keeps its
  data in a new place, so the database lives in a new volume
  (`postgres18_data`) and the old one cannot simply be reused: pointing 18 at
  it would start an empty database. `make pg-upgrade` (from the new release's
  checkout, before `docker compose up -d`) backs up, dumps the old database
  with its own PostgreSQL 16 tools, restores it into the new volume, and checks
  every table's row count and the migration revision. It never removes the old
  volume, which stays as the rollback and archive; the pre-upgrade dump is
  written to `./backups`. A new `pg-upgrade-guard` service stops the stack, with
  a message naming `make pg-upgrade`, if the old volume holds a database and the
  new one is empty, so a plain `docker compose up -d` cannot give you an empty
  database. A fresh install and an already-upgraded install start as usual. The
  backend image's `pg_dump` client moves to 18 with it, so `make migrate-safe`
  refuses to back up against a 16 server until the upgrade is done. Renovate
  now sees the `PG_MAJOR` in the `Dockerfile` and moves every PostgreSQL pin in
  one pull request. See `docs/OPERATIONS.md`, "Upgrading PostgreSQL 16 to 18"
  (#1245, supersedes #627).
- **[webapp] Campaign names reach the transcriber as hotwords by default.** On the bundled WhisperX server, the campaign's vocabulary list now goes in `hotwords` rather than `initial_prompt` when the server declares support; on a 100-name list this got 89–90% of names right against 80–82% (#506). A server without hotwords gets the prompt, as before, quietly. Set `QB_ASR_VOCABULARY_STYLE=initial_prompt` to keep the old behaviour.
- **[repo] Dependencies brought up to date for 4.7.0:** React and React DOM 19.3.1, authlib 1.9.1, eslint 10.13.0, @axe-core/playwright 4.14.0 (with the accessible-name fixes its stricter check found, #1244), and Mailpit 1.32 in the end-to-end stack.
- **[webapp] [bot] "GM only" is now "GMs only" everywhere it is shown.** The
  wiki's front page and recent changes, the campaign search, a hidden page's
  screen-reader label, the table's Find, character sheets, Prep's lookups,
  the copy dialog, content-pack visibility and the bot's `/help` all say it
  the way the map and the rules already did (owner's decision, 30 Oct).

**Fixed**

- **[webapp] Two reads no longer write.** The character-creations list
  ("Carry on with ...") only hides creations left untouched for 30 days instead
  of deleting them while it lists, and a page's picture stored publicly before
  #894 is served where it is instead of being moved on read. A daily
  background task now deletes the stale creations, and another moves the old
  pictures into the private store; both are safe to repeat. The only
  remaining GETs that write are the two sign-in callbacks and the content-pack
  exports (#1206).
- **[webapp] Screen readers hear what is on screen.** Prep's "File it" / "Move" button and the storyline's chapter links now have accessible names that contain their visible words, which axe 4.14's `label-content-name-mismatch` rule checks (#1229). The scene button reads "File it in a scene: …" or "Move to a scene: …".
- **[webapp] Fetching a starter content pack no longer freezes the server, and a busy server no longer signs you out.** Reading and normalising a pack ran on the web server's event loop, so fetching two packs at once could miss the health check and get both workers restarted; the work now runs in a thread. The sign-in check also treats only a 401 as "signed out": an error or dropped connection from `/api/me` keeps you waiting and retries instead of showing the sign-in page. (#1239)
- **[webapp] Prep → Names: a long "In the wiki as …" after saving no longer squeezes the name into one letter a line.** The name keeps at least 45% of the row, and the receipt wraps in its own column.
- **[webapp] Admin → Content packs reads properly.** A pack's contents say "9 ancestries", not "ancestrys"; its version no longer gains a stray "v" ("pf2e-8.6.1", not "vpf2e-8.6.1"); the licence's terms link is underlined, not told apart by colour alone; and on a phone the app bar's home link is named by the "QB" it shows (#1302).
- **[webapp] A moment without Redis now answers "try again" (503), not a server error (#1326).** Found by the live checks (#1246): a Redis restart turned signed-in requests into 500s for a fraction of a second. Nobody was signed out then, and nobody is now. The manual healthcheck checklist in OPERATIONS.md also had a worker step that couldn't work; it now stops the process from the host.

## [4.6.2] — 2026-10-30

The map, as planned: everything the map's plan had that 4.6.0 left out (#1263),
and the fixes from trying it on the dev server as `4.6.2-rc1` to `-rc4`. Maps
and atlases can be renamed, binned and restored; markers edited, moved and
linked; portals link maps, or two places on one map; the party's trail runs in
session order, with stops added, reordered and reached by portal; and a large
map opens from smaller zoom levels with its thumbnail first.

**Upgrading from 4.6.1**

- **Two database migrations** (`f1263a0b1c2d`, `a1269b0c1d2e`). Back up first:
  `make backup-now`, then `make migrate-safe`, then `docker compose up -d`.
  The second puts the trail stops already recorded in session order.
- **Then cut the zoom levels and thumbnails of the maps already uploaded,
  once:** `docker compose exec -T worker celery -A app.tasks.celery_app call
  app.tasks.map_tiles.backfill_map_thumbs`. It runs daily anyway; until it
  has, a large map loads as slowly as before.
- **`BOT_CONTRACT_VERSION` is unchanged (2).** The backend and the bot can be
  updated one at a time.
- **Starter content packs** are on this release's page too, so Admin → Content
  packs keeps offering them.

**Added**

- **[repo] The feedback site has a name-rating page at `/names`.** Testers draw
  names from the built-in generator (no AI), mark each up or down, and leave
  notes per style; the admin readout tallies them (#1257).
- **[webapp] A map marker can be edited: its label, line, kind, page, map, holding, position and who sees it (#1260).**
  `PATCH /api/campaigns/{id}/markers/{marker_id}`. A GM edits any marker; a player edits only her own, as a note, place or danger, with no links. A marker's page can no longer be one in the wiki's bin, on create or edit.
- **[webapp] Maps and atlases can be renamed, changed and deleted into a bin, and travel links and trail stops can be removed (#1263).**
  `PATCH` and `DELETE` for maps and atlases (GM only), `GET /api/campaigns/{id}/maps-bin` with restore routes, and a daily purge that removes the rows, pictures and tiles after the same grace period as the wiki bin. `DELETE` for a travel link and for a trail stop; a travel link can be GM-only. Migration `f1263a0b1c2d`.
- **[webapp] A map has a thumbnail, at most 1024 px on its longest side (#1263).**
  The worker writes it when it cuts the map's tiles, and `GET /api/campaigns/{id}/maps/{map_id}/thumb` serves it with the same audience check as a tile. A daily task writes it for maps cut before this release.
- **[webapp] The map, planned parts that were missing (#1263).** `![[Map: X]]` in
  a page now shows a small picture of that map, linking to it. Place and
  travel-link labels that would sit on top of each other no longer do: the
  more important one keeps its label and the other shows on hover or focus.
  A marker that opens a map of its own wears a "+" and says so in its name. A
  group's page says "Holdings on the map" for the markers that name it as
  holder. The party page shows where the party is and its trail, for the party
  being viewed.
- **[webapp] The map, the rest of what was planned (#1263, #1260).** A GM or a
  marker's author can **Edit** a marker (what is here, kind, a line, who sees
  it) and **Move** it; a GM also links it to a page ("The page it's about"),
  a holder ("Held by", for a holding) and a map it opens. A travel-link
  marker has **Link to another map…**, with a note and "Everyone at the
  table" or "GMs only", and each link can be removed. Every marker a player
  added says whose it is and who sees it, whatever its kind. A GM gets a
  **Maps in this atlas** list with rename, level name, who sees it, **Replace
  the picture** and delete for each map, atlas settings, and a **Bin** with
  Restore. Each trail stop links to its session and a GM can remove one or
  end the trail at a spot on the map; a campaign with two parties has a party
  switcher; a party on a map below shows on the map above; the trail is drawn
  across travel links; the party's own marker opens a small panel; the kind
  chips are remembered. Every removal asks first, and every failure shows the
  server's sentence with Try again.
- **[webapp] A trail stop reached by portal or magic has no line to it (#1273).**
  After a stop at a portal, "Add a stop" asks where the party came out: a
  marker on any map (that portal's linked exits first), a spot, or nothing
  yet, so a session can end with the party mid-portal. "No line to it: they
  went by portal or magic" marks any stop the same way. The trail is drawn
  broken there, and also where it changes map with no link to show the way.
  Two portals on the same map can now be linked, such as the ways in and out
  of somewhere with no map of its own.
- **[webapp] The party's trail: "Add a stop…", stops in an order a GM can change, and a shorter list (#1275).**
  "Where the party ended…" is now "Add a stop…". A GM moves a stop earlier or
  later within its session. The list under the map is grouped by session,
  newest first, with only the latest open.
  `POST /api/campaigns/{id}/parties/{party_id}/trail/{stop_id}/move`.

**Changed**

- **[repo] The feedback site's readout is tabbed (#1257).** The name sampler
  opens first, with a sub-tab per generator style holding its marks and notes;
  the finished redesign rounds sit under "Completed: redesign".
- **[webapp] "On this map" stays short (#1276).** The markers under the map
  are grouped by kind, folded, with a "Find a marker" search that opens every
  kind with a match.
- **[webapp] A "travel link" marker is now called a portal.** The map's legend
  says "Portals", a marker's kind is "A portal", and a marker made at the far
  end of a link is "Portal to …". Any marker can still open a map of its own.

**Fixed**

- **[webapp] The wiki editor's `[[` link menu opens under the line you are
  typing (#1261).** It stood near the top of the text box whatever line you
  were on, so on a page with text it covered the first lines and the link
  being written. It now opens under the cursor's line, stays inside the
  editor, and opens above the line when there is no room below.
- **[webapp] A map whose picture is refused is no longer made twice (#1263).**
  "Add a map" makes the map (and its atlas) once. If the picture is refused,
  Try again sends only the picture; or the map is left without one and its
  page offers "Add the picture". The `![[Map: X]]` embed loads the map's
  thumbnail, falling back to the whole picture.
- **[webapp] Removing a marker that a trail stop uses no longer fails with a server error (#1263).**
  A stop made from a marker now keeps the marker's map and position, so it stays on the trail when the marker goes. The migration fills them in for existing stops.
- **[webapp] Choosing a page in the article picker is clicking its name (#1268).**
  The separate "Choose" link is gone, and on the map's marker form the name and
  the link no longer run together as one word.
- **[webapp] The party's trail runs in session order (#1269).** Stops were
  ordered by when they were entered, so filling in earlier sessions after the
  latest one moved "The party is here" back to the last one entered. A stop
  made between sessions comes after the last session played when it was
  entered. Migration `a1269b0c1d2e` places the stops already recorded.
- **[webapp] "Where did the party end up?" finds a marker by searching its
  name, and offers every kind (#1271).** Dangers and notes were missing from
  the list, and a dropdown of every marker would not have scaled to a long
  campaign's map. With no marker chosen, it goes on to choose a spot.
- **[webapp] Embedding a map in a wiki page: the `[[` menu finds maps, and the preview draws them (#1277).**
  After `Map:` the menu offers the campaign's maps by name, not "Create" a
  page; a map whose name starts with what is typed is offered among the
  pages. The editor's preview showed the embed as a page still to be written.
- **[webapp] A large map opens in moments, not 10–15 seconds (#1282).** The
  worker now cuts each map at half size, a quarter and so on, until the whole
  map fits in one tile, and the page reads the level that fits the screen: an
  8192 × 6144 map opened zoomed out needs a few dozen tiles, not all 768. Its
  thumbnail shows at once underneath and sharpens as the tiles arrive. Maps
  already uploaded get their levels from the same backfill as the thumbnails
  (`celery -A app.tasks.celery_app call app.tasks.map_tiles.backfill_map_thumbs`),
  and daily after that.
- **[webapp] The party's trail and "Add a stop", from the 4.6.2-rc2 review (#1283).**
  An older session in the trail list says "Show", and choosing a stop's place
  on the map opens its session, so its stops' Remove and Earlier/Later are
  easy to find. The marker searches in "Add a stop" list nothing until you
  type, apart from a portal's linked exits, so the form stays short.
- **[webapp] A map sharpens as you zoom in, and fills most of a phone's screen (#1286).**
  The thumbnail shown while a map loads sat above its tiles, so zooming in
  never got sharper; it now sits underneath them. On a phone the map's box is
  most of the screen tall, not a short strip in the map's own shape.

## [4.6.1] — 2026-10-28

A point release: the map no longer goes blank while you place a marker, the GM
guide says what size of map works best, and the dependency updates since 4.6.0,
with security fixes in four packages. Tried on the dev server as `4.6.1-rc1`.

**Upgrading from 4.6.0**

- **No database migrations.** Back up, then `docker compose pull` and
  `docker compose up -d`.
- **`BOT_CONTRACT_VERSION` is unchanged (2).** The backend and the bot can be
  updated one at a time.
- **Starter content packs** are on this release's page too, so Admin → Content
  packs keeps offering them.

**Added**

- **[docs] The GM guide says what size of map works best (#1253).** A new part of
  "Prep" in *Running your first campaign* (`/help/gm`) covers where maps live,
  the shape and size that suit the map frame (landscape, 3,000 to 4,000 pixels
  on the long side), why a very large map is slow to open, and the limits on a
  map's picture, including WebP's lower one.

**Fixed**

- **[webapp] The map no longer goes blank when you press "Add a marker"
  (#1251).** Starting to place a marker wiped Leaflet's own classes off the
  map, and without them every tile shrank to nothing; the picture stayed gone
  until a reload. The map now stays visible while you pick the spot.

**Security**

- **[repo] Dependency updates with security fixes:** aiohttp 3.14.4, pypdf
  6.21.2, Pillow 13 and authlib 1.9.1, along with the routine updates merged
  since 4.6.0.

## [4.6.0] — 2026-10-18

The in-world calendar, campaign templates and cloning, pictures brought in from a
web address with a Files page for each campaign, the line of the night, choosing
who was involved in an event, and the Pathfinder 2e and D&D 5e starter content
packs. Tried on the dev server as `4.6.0-rc1` and `-rc2`.

**Upgrading from 4.5.3**

- **Five database migrations, all additive** (`a1191b0e5701`, `a1190e7e0a01`,
  `a1181f11e5a1`, `a126ca1e0d01`, `a125c0b1e5e1`). Back up first, then run
  `make migrate-safe` from the new release before `docker compose up -d`.
- **`BOT_CONTRACT_VERSION` is unchanged (2).** Update the backend and the bot
  together all the same: "In the story" and "Line of the night" on the approved
  summary post are the bot's. An older bot keeps working without them.
- **Campaign exports are schema version 21.** 4.6.0 imports older files; an
  older Quest Board cannot import a 4.6.0 export.
- **Starter content packs.** After upgrading, an administrator can fetch the
  Pathfinder 2e (ORC) and D&D 5e SRD 5.2.1 packs from Admin → Content packs.
  They come from this release's own page. Nothing is loaded automatically.
- **Pictures by address.** The page-picture "from a web address" fetch now
  takes `https` only, refuses compressed responses, checks every redirect, and
  is rate limited (30 a person and 60 a campaign in ten minutes).

**Added**

- **[webapp] The screens for bringing a picture in, and for a campaign's files (#1181).** The wiki editor offers "Bring it in" for a picture written as an outside address (and from the picture button, by address), rewriting the text to the stored copy, with the server's plain reason when a fetch is refused. Wiki health lists "Pictures still on other sites" with a "Bring it in" and an Undo. Settings → Wiki has "Who can add pictures and files", and the editor hides the picture controls the server would refuse. Settings → Files lists a campaign's stored files as a grid or a table, with previews, filters, the source address, files nothing uses, a viewer with zoom, and Remove (showing the text that would break). Admin → Files lists them across campaigns by size, and Preview and Open are separate, recorded steps; the Privacy page says so.
- **[webapp] Bring a picture in from a web address, and a Files page for each campaign and for admins (#1181).** Anyone who can edit a page can have the server download a picture once and store it as an upload (JPEG, PNG, WebP or GIF, metadata stripped, never SVG); the source address and time are kept on the file and shown to GMs and admins only. Downloads count toward the campaign's storage, and are limited to 30 a person and 60 a campaign in ten minutes. A new campaign setting, "Who can add pictures and files" (everyone who can edit, or GMs only), is enforced on every upload route and on bring-it-in. Wiki health gains "Pictures still on other sites", with a "Bring it in" per page that rewrites the text as the GM's own edit. Campaign → Settings → Files lists every stored picture, map image, handout and attachment with previews, who added it, its address and whether anything still uses it, and removes them; orphans are listed apart. Admin → Files lists the same across campaigns by size, list only: opening or previewing another campaign's file is a deliberate act and is written to the audit log.
- **[webapp] A GM can change who was involved when rewording an event.** Reword can now also set an event's people (a character, a member, or an NPC page; or nobody, for scenery or a narrated happening). The change is saved with the reword, so it is recorded like one (who and when), survives a regenerate, and the next summary is composed from the corrected people. The event log and the summary's anchors show the corrected people, and the GM still sees who the model named. A GM-only search lists the campaign's characters and members first, then NPC pages.
- **[webapp] The line of the night, on screen.** Settings, General has "Line of the night: Chosen by the GM / Voted by the table". On a session's Review tab the GM marks, moves or clears the line of the night on an approved highlight, sees when voting closes, can close it now, and picks after a tie or a vote nobody cast. Players read the line of the night first with a small label, and while voting is open vote for a line (changing or withdrawing the vote), with counts hidden until it closes. The campaign Highlights page marks the lines of the night and can show only those.
- **[webapp] The line of the night.** A session can have one highlight marked as its line of the night. A campaign setting (Settings, General) says who picks it: the GM (the default), or the table by vote. In GM mode the GM marks, moves or clears one approved highlight. In vote mode every member, GMs included, votes once and can change the vote; voting opens when the GM approves the summary and closes three days later, or when the GM closes it early. Counts stay hidden until it closes, then the most votes wins, and a tie or no votes falls to the GM. The approved-summary post in Discord names a chosen quote as the line of the night. Exports carry the setting and each session's line of the night; imports accept files without them.
- **[webapp] The Pathfinder 2e (ORC) and D&D 5e SRD 5.2.1 starter packs can be fetched from Admin → Content packs.** Each release carries them as assets and the fetch address follows the running version, so a release candidate uses its own release. The reviewed `SOURCES.md` for each pack is in `docs/content-packs/4.6.0/`. (#1200)
- **[webapp] Start a new campaign from an existing one, and save a campaign's
  setup as a file (#125).** A GM of the source campaign (an archived one is
  fine) can copy its settings, game system, calendar, wiki page templates and
  reputation levels, and the wiki pages and maps they tick, into a new campaign
  they own, as a background job like an import. The world starts ticked
  (places, organisations, deities, creatures, artifacts, concepts, historical
  events, documents, NPCs); player characters, quests and pages made from a
  session start unticked. GM-only text stays GM-only, personal notes are never
  copied, links to pages left behind become plain words, everything that points
  at a session is dropped (timeline events keep their in-world dates) and quests
  come back not started. The campaign's own content packs are copied only with
  the current affirmation, and the table's lines and veils only with "Invite the
  same people", which sends each other member an ordinary single-use invitation
  (a GM of the old campaign is invited as a GM); nobody is added directly. A
  setup file is a campaign file with `"setup_only": true`: "Start from a file"
  is the ordinary import. New routes: `GET /api/campaigns/{id}/setup`,
  `POST /api/campaigns/{id}/setup-file`, `POST /api/campaigns/{id}/clone`.
  One audit entry is written on each campaign.
- **[webapp] "A one-shot" accepts `one_shot: true`, and is stripped back
  further (#125).** Its single reminder is now the day before (it was two
  hours), the "who hasn't answered" nudge is off, and once its session has been
  played the GM gets one "Needs you" suggestion to archive it
  (`archive_one_shot`), answered with
  `POST /api/campaigns/{id}/archive-suggestion/dismiss` and never repeated.
- **[webapp] "Invite the same people" now sends each person their invitation.** Starting a campaign from another with that ticked puts "<GM> invited you to <campaign>." in each other member's bell, and emails it where their settings say so, with a link to join. Nobody is added until they accept, and a used, expired or withdrawn invitation says so instead of linking (#125).
- **[webapp] The screens for starting a campaign from another (#125).** Settings → Archive has "Start a new campaign from this one…" and "Save the setup as a file…", one dialog for both: pick the wiki pages (the world starts ticked), maps, Lines & Veils, the campaign's own packs (after affirming them again), and whether to invite the same people. New campaign has "Start from a file" beside "Import a campaign". Needs you asks "Archive it?" for a played one-shot, the bell shows an invitation to a campaign with its join link, and an invitation link says when it was for a GM.
- **[repo] The in-world calendar engine (#126, step 1; nothing user-facing yet).** A calendar definition format (months, festival days and leap days with Gregorian-style rules, an optional "outside the week" flag for festival and leap days, week, moons, era; every entry has a stable id), validated by `app/schemas/world_calendar.py`; pure arithmetic in `app/services/world_calendar.py` and, identically, `webapp/frontend/src/calendar/engine.js` (sort numbers, weekdays, moon phases, session ranges, formatting, and the check and date remapping for a calendar change). One shared file of test cases is run by pytest and vitest; `scripts/calendar_cases.py` regenerates it from brute-force enumeration (`--check` verifies it). Four generic presets.
- **[webapp] Date the story: the in-world calendar's screens (#126).** Settings gains a Calendar section for GMs: start from one of four generic shapes, copy another campaign's calendar or load a file, then edit the months, festival and leap days (placed "after" a month, with leap rules and an "outside the week" tick), the week, the moons, the era and how a date reads, with a live preview and a check before saving that lists what a change would refuse or how many dates it would move. One date picker serves everything: a month grid with a column for each day of the week, festival days as their own cells, years before year 1 ("200 before DR"), the moons' phases as text, and the arrow, Home, End and Page keys; on the wiki it also offers Day, Month or Year with "About". A GM dates a session from Manage ("In the story…": the day it started, "The next day", hours or days covered, "Ran past midnight"), and the review offers one quiet row, "Where in the story?", with one press to save. Every member sees "In the story: 3–5 Mirtul, 1492 DR" under a dated session's head and on the Sessions list, and the campaign home says where the story has got to. A wiki timeline event can carry a date or a named age ("the Age of Ash", placed by choosing what it comes after), and the Storyline can show the timeline "As we played" or "In the world", with "9 days later" between sessions.
- **[webapp] The in-world calendar's server side (#126; the screens follow).** A campaign can have one calendar (`GET`/`PUT`/`DELETE /api/campaigns/{id}/calendar`: every member reads it, only a GM writes), copied in from one of four generic presets (`GET /api/calendar-presets`), from another campaign the caller GMs, or from a JSON file (`/calendar/file`). A change is checked first (`POST /calendar/check`): removing a month or day that a session or wiki event is dated on is refused with the list of what uses it, and every other change moves the stored dates with their entries and recomputes the sort order in the same save. Sessions take an in-world start day and a span in hours or days (under 24 hours stays on the start day, plus "ran past midnight") through the ordinary session update, GM only; the session, the Sessions list and the campaign home carry the formatted range, the moons' phases on the start day, the campaign's "today", and a prefilled start for an undated session. Wiki timeline events take an in-world date at day, month or year precision (with "about"), or a named age with no year, and the Storyline's timeline read model carries each line's in-world label and sort number. The campaign export is now schema 21 and carries the calendar and every date; a version 20 file imports with no calendar. Additive migration `a126ca1e0d01`.
- **[bot] The approved summary's Discord post says where it was in the story.** When the session has in-world dates, the post gains a line "In the story: 3–5 Mirtul, 1492 DR" (additive: `extra.world_range`, no contract bump). The text comes from names the GM typed into the calendar, so it is reduced to letters, digits, spaces and a few punctuation marks before it is posted.

**Changed**

- **[webapp] Fewer read-only pages change anything when they are opened.** Making a ready-made name set is now a POST (the GET only shows what is cached), the secrets health report no longer upgrades secrets (that happens at startup), an out-of-date ownership offer is expired by a background task rather than by looking at it, and the sheet pages no longer seed the built-in definitions on read (#1178).
- **[webapp] The last gaps in stars and wishes (#122) and downtime (#124) are
  closed.** A GM sees the players' stars and wishes on the session's Review
  tab, named only where the player signed. The star-and-wish ask goes only to
  players marked as having attended, once any attendance is recorded. On the
  party page a player edits or removes their own waiting downtime and a GM any
  entry (and can approve it as they save it), with Undo after a removal. Downtime
  totals now count approved days only, show "Days since Session N" per
  character, and keep days still waiting apart as "(+3 waiting)". The downtime
  list's `totals` gain a `pending_days` figure, and their `days` no longer
  includes entries waiting for a GM.
- **[repo] Renovate moves the Playwright image and `@playwright/test` together**, in one PR, so a bump can no longer leave the journeys on an image without the browsers its version needs.

**Fixed**

- **[webapp] The page-picture "from a web address" fetch now checks every redirect (#1181).** It used to check only the address it was given, then follow redirects freely, so a public address could redirect the server to a private one. Each hop is now checked again, at most five are followed, a connection is made only to the address that was checked, and anything but a public address (carrier-grade NAT, `0.0.0.0`, IPv4-mapped IPv6 and the like) is refused.
- **[webapp] Switching a campaign to "Voted by the table" no longer reopens voting on sessions already approved.** They keep the GM's pick and show no vote; votes already cast are never deleted. "N still deciding" on This week counts players only, like the "Are you in?" line.
- **[repo] The end-to-end journeys checks are named once each ("End-to-end journeys (desktop)"), not "(desktop) (desktop)".** The job name no longer spells the matrix value, which Forgejo appends itself (#1203).
- **[webapp] The hourly import sweep no longer breaks a slow "Start a new campaign from this one".** It queued every waiting job as an import, which ended a clone with "uploaded file no longer on server". Jobs now carry a `kind` (`import` or `clone`) and a clone keeps its choices, so the sweep queues the right task. `GET /api/campaigns/import/jobs/latest` and the job responses say which kind a job is, so the import page can tell them apart (#125).
- **[webapp] Six screen fixes from the 4.6.0-rc1 render check.** Settings → Files shows each file as a stacked card on a phone and tells files on one page apart by size and date; the party page's Downtime and "What we carry" stack on a phone; the clone dialog keeps its buttons together in a footer that stays in view; the calendar date picker shows just the year when the era has no label; the review tab no longer treats "no summarisation run yet" as an error.
- **[repo] A prerelease's image job no longer reports a failure after pushing every image.** The `:latest` push was skipped with `[ … ] && …`, which made the step exit 1 for every prerelease.
- **[webapp] This week no longer counts the GM in "have answered".** Under "Are you in?" it now reads "4 of 5 players have answered", "No players have answered yet." when only the GM has, and nothing at a table with no players, the same as the session page. Both pages print one shared line, so they cannot drift apart again. (#1202)

**Security**

- **[webapp] The check on addresses the server fetches pictures from now refuses IPv6 forms that hide a private IPv4 address (#1181).** NAT64 (`64:ff9b::/96`, `64:ff9b:1::/48`), 6to4 (`2002::/16`) and Teredo (`2001::/32`) are blocked outright, and the IPv4 address inside each, and inside an IPv4-mapped one, is checked as well. `64:ff9b::7f00:1` used to pass. The same check serves the page picture's "from a web address" fetch.

- **[webapp] The server no longer decodes a compressed answer when it fetches a picture from a web address (#1181).** It asks for the file uncompressed, refuses an answer that says it is compressed (a few KB of gzip could unpack to hundreds of MB before the size limit was checked), and counts the limit on the bytes that arrive. Multicast, site-local and IPv4-compatible addresses are refused as well, and the fetch ignores proxy settings in the environment.
- **[bot] multidict moves to 6.9.1**, out of two advisories (PYSEC-2026-4244, CVE-2026-104874) that the daily dependency audit flagged on 15 and 16 Oct.

## [4.5.3] — 2026-10-14

A wiki fix: merging a session's page into an existing one merges again, and a
draft says the page's GM-only text is kept. Tried on the dev server as
`4.5.3-rc1`.

**Upgrading from 4.5.2**

- **No database migration, and `BOT_CONTRACT_VERSION` is unchanged (2).** Pull
  the new images and `docker compose up -d`.

**Changed**

- **[webapp] A wiki draft says your GM-only text is kept** (#1195). The draft shows the page as the table reads it and puts every GM-only block back where it was on approve, but never said so, so a GM-only note looked dropped. When the page has GM-only text, the draft now says: "Your GM-only text isn't shown here. It stays on the page when you approve."

**Fixed**

- **[webapp] Merging a session's page into an existing wiki page merges again, or says it couldn't** (#1195). The merge capped the AI's reply at 2,048 tokens, which a model that thinks before answering could spend entirely, and the empty answer fell back to pasting the new paragraph under the page while the draft read as merged. The reply is uncapped now, like every other wiki rewrite, and a merge draft whose AI call fails is marked failed with the page untouched, so it can be started over.

## [4.5.2] — 2026-10-14

Richer session events, session titles in bot posts, and a calmer note when a
summary was read in parts. Tried on the dev server as `4.5.2-rc1`.

**Upgrading from 4.5.1**

- **One database migration** (#1187): it adds `windows_read` and
  `prompt_truncated` to `summarisation_runs`. Additive; back up first, then run
  `make migrate-safe` from the new release before `docker compose up -d`.
- **`BOT_CONTRACT_VERSION` is unchanged (2).** Update the backend and the bot
  together: the session title in bot posts (#1184) is the bot's.
- **Summaries read differently.** The extraction prompt asks for more detail
  (#1189), so the events behind a summary are longer and there are more story
  events. Sessions already summarised keep their summary until a GM re-runs it.

**Added**

- **[repo] The eval harness reports how specific the session events are** (#1189).
  `python -m evals --detail` adds words per verified event and the names in
  them, sorted by whether the model could have read them in the cited lines,
  elsewhere in the transcript, or nowhere (invented). A report only: no CI
  threshold reads it.

**Changed**

- **[bot] A post that names a session in its title now gives the number and the session's title.** The reminder reads "In an hour: Session 14 · The Lantern Market at Dusk"; an untitled session stays "Session 14". A long title is cut so the whole title fits Discord's 256 characters. Descriptions and fields, and the two plain lines that ping (the vote reminder and the RSVP nudge), still use the number only.
- **[webapp] Bot posts carry the session's own title.** `session_facts` adds `title` when the session has one, and no event sends a placeholder such as "Untitled Session" or "Session 14" under that key any more. Additive: no `BOT_CONTRACT_VERSION` bump.
- **[webapp] The note under a session summary now says only what happened to that summary (#1187).** "Summarised in parts" appears when the transcript really was read in several parts, with no lock and no list of possible limits; a plain warning appears if the start of the transcript was detected as cut off. Everything else stays on Admin → Bot settings.
- **[webapp] Session events say more** (#1189): the AI is asked for who did what, to whom or with what, and how it turned out, taking every name and detail from the lines it cites. On a real session this roughly doubled the story events a summary is built from. Two checks that drop events wrongly are loosened, both still refusing when anyone else spoke in between: an event about a player's action is kept when it cites the GM's set-up and outcome around that player's own line, and an event about something the GM said is kept when the GM's line is within five seconds of the line cited.

**Fixed**

- **[webapp] A session event citing a moment inside a long transcript line, or its end, is no longer rejected** (#1189): the citation resolves to that line and the event keeps it, recorded as a repair.

## [4.5.1] — 2026-10-13

Fixes and follow-ups after the redesign, tried on the dev server as `4.5.1-rc1` and
`-rc2`.

**Upgrading from 4.5.0**

- **Three database migrations.** One repairs any session whose end time is at or
  before its start (#1159); two add the series' skipped dates (#1156) and the nudge
  columns (#1158). Back up first, then run `make migrate-safe` from the new release
  before `docker compose up -d`.
- **`BOT_CONTRACT_VERSION` is unchanged (2).** Update the backend and the bot
  together all the same: the nudge (#1158) and the timezones in bot posts (#1167) need
  both. A 4.5.0 bot against this backend keeps working and simply does not post nudges.
- **Pictures in wiki text.** Only pictures uploaded to Quest Board are drawn (#1138);
  an outside image address in a page's text now shows as a link. The image
  Content-Security-Policy is `img-src 'self'`.
- **Signing out is a `POST`** (#1163). A reverse proxy or script that called
  `GET /auth/logout` now gets a redirect and ends nothing.

**Added**

- **[webapp] A GM can delete a session nothing has happened on.** Manage shows
  "Delete the session…" beside Cancel while the session is empty: no answers,
  votes, notes, shelf cards, prep, recording or summary, never started, and
  nobody told about it. Deleting tells nobody, and the session's number is not
  given again. A session with anything on it can only be cancelled, as before.
  A series does not make a deleted occurrence again. New
  `POST /api/sessions/{id}/delete`; `DELETE /api/sessions/{id}` still cancels.
  One migration (`session_series_skips`); no bot contract change. Decision D298,
  #1156.
- **[webapp] A GM can remind the people who haven't answered "Are you in?",
  and a confirmed session does it by itself 48 hours before.** The session
  page's "Are you in?" has a "Remind who hasn't answered" button while
  anyone but the GM is unanswered; it can be used once per session every 12
  hours, shared with the automatic nudge, and says "Reminded 5 people at
  8:02 pm." afterwards. A group with no Discord is emailed instead, with the
  answer buttons. Settings → General has "Nudge people who haven't
  answered", with the time or off. Nothing is sent for a pencilled-in
  session, a vote, or a cancelled, started or played one. Adds migration
  `e1158a1b2c3d` (the campaign's time, default 48 hours, and two markers on
  the session). No `BOT_CONTRACT_VERSION` change.
- **[bot] One line in the channel mentions only the people who haven't
  answered, with the session's time in the campaign's zone, and a reaction on
  it counts.** For example "Are you in for Session 14, Tuesday 13 October at
  8:00 pm CDT (your time beside it)?". The line holds no title or name. ✅ ❌ ❔
  on it answer as they do on the confirmed post. The bot lists the new
  `rsvp_nudge` feature, so an older bot is never sent the event.

**Changed**

- **[webapp] The wording on the public pages, your profile and notifications, a campaign's other pages and its settings is shorter.** The front door, sign-in, invitations, Privacy, Accessibility and first-run setup lose restated context; so do Profile, the bell, Sessions, the session form, Members, Highlights, Storyline, Analytics and the campaign settings pages. Confirmations keep what will happen; the privacy, recording and deletion statements keep their meaning. Part 2a of #1122.
- **[webapp] Shorter wording in the two Help guides, the answer-from-an-email pages, the calendar invite and test emails, and the error sentences people see in the UI.**
  Part 2c of the wording pass (#1122): restated context and "try again" padding are cut, and the
  import refusals keep "Nothing was imported". Consent, privacy, retention and deletion wording is
  unchanged. See `docs/design/wording/1122-emails-help-bot-errors.md`.
- **[bot] Shorter replies from the bot's commands and reaction receipts.**
  `/link`, `/recap`, `/history`, `/note`, `/ask`, `/record`, `/concern`, the failed-vote and failed-RSVP
  receipts and the test-channel post lose repeated explanation. The recording announcement and the
  privacy and deletion wording are unchanged.
- **[webapp] Shorter wording on the wiki, Prep and Planning, Discussions, character sheets and Admin.**
  Part 2 of the wording pass (#1122): explanatory second sentences, restated context and "try again in a
  moment" lines beside a Try again button are cut. Audience, privacy, safety and Admin warning wording is
  unchanged. See `docs/design/wording/1122-wiki-prep-talk-admin-sheets.md`.
- **[webapp] A session with no title reads "Session N" everywhere a title is
  shown.** Calendar feed entries, emails, search, the admin lists, the session
  pickers and what the bot posts to Discord no longer say "Untitled Session" or
  show a blank. The series form's title hint says so. A session with a title is
  unchanged. Decision D300, #1156.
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
  When every unanswered player has not linked Discord, nothing is posted
  there and the button says "None of them has linked Discord, so they were
  reminded in Quest Board." (the response's `via` is then `app`). No migration.
- **[bot] The nudge says how many people it could not ping.** When some
  unanswered players have not linked Discord, the line ends with "2 others
  have not linked Discord: `/link` connects your account, so your reactions
  count." (or "1 other has"), in the vote reminder's words. It counts and
  never names; the count comes from the backend's `extra.unlinked_count` (an
  additive field, no `BOT_CONTRACT_VERSION` change), is ignored unless it is a
  non-negative whole number, and stops at "99+".
- **[bot] Every post that shows a session time now names the campaign's
  timezone.** The poll, a time added, "On", the reminders, cancelled, short-handed,
  the vote count, the Discord DM and the RSVP nudge read like `Tuesday 13 October
  at 8:00 pm CEST (8:00 pm your time)`: the campaign's zone, then the reader's own
  as a Discord timestamp. A campaign without a zone, or one the bot cannot resolve,
  keeps Discord's own timestamp.
- **[webapp] Bot events carry the campaign's timezone as `extra.timezone`.** An
  additive field on every event with a session time, and on the Discord DM;
  `BOT_CONTRACT_VERSION` is unchanged.
- **[repo] A pull request runs only the end-to-end journeys it can break.** None
  when it touches only the bot, docs or tools; all three projects when
  it touches the journeys, their stack or a release branch; otherwise `desktop`
  alone. A push to `main` still runs all three (#1173).

**Fixed**

- **[webapp] A campaign with a very large wiki, discussion or atlas can be exported.** The export read each kind of row with a list that held one entry for every page, post, marker or session, and the database refuses a query with more than 32,767 of them, so a campaign an import had accepted could not be exported (#1113). The export now asks for those rows by campaign instead; what it writes is unchanged.
- **[repo] The release workflow can create a release whose notes are long.**
  The notes went through a step output and an action input, which failed with
  `argument list too long` on 4.5.0 and its prereleases. They now go through a
  file and the Forgejo API; over 60,000 characters the page shows a summary
  and a link to the full text, and the job fails if the release is missing at
  the end. See `scripts/changelog.py release-notes`.
- **[webapp] Moving a series session onto a day the series already fills is
  now said before saving, and a series makes no second session on a day one
  of its own stands on.** The Move it form names the other session ("Session 16
  is already on Tuesday 20 October at 8:00 pm.") as a nudge, and the Sessions
  list marks two sessions of one campaign on the same day with "Also that day".
  Decision D299, #1156.
- **[webapp] Wiki health's “Link it” now makes the link.** It used to open the mentioning page in the editor and leave you to find the mention and Save. It now links the first plain mention in one press, as your own edit (it shows in History), and leaves a line “Linked in {page}.” with an Undo. A mention that has gone since the report says so. (#1157)
- **[webapp] A session can no longer end before it starts.** A session moved by the 4.4.1 reschedule could keep an end from before its new start. A migration repairs those (the series length, or no end), a pencilled-in session now takes its end along when its time changes, the calendar, feeds and the auto-complete poller ignore an end that is not after the start, and saving one is refused with a plain message.
- **[webapp] Opening a discussion thread no longer marks it read from the GET itself.** A link preview or prefetch could clear someone's unread dot; the page now asks with `POST /api/discussions/{id}/read` once it shows the thread. A test now lists the GET handlers allowed to write, so a new one is a deliberate choice (#1163).
- **[webapp] A confirmed session no longer says "Nobody has answered yet." beside the GM's own answer.** The count is of players and says so ("4 of 5 players have answered"); with only the GM's answer it reads "No players have answered yet.", and with no players it shows no count at all.
- **[webapp] Map: the breadcrumb buttons and the marker panel's Close button are at least 24 px square at phone width.**
- **[webapp] `/favicon.ico` serves the app icon** instead of the app's HTML page.
- **[webapp] "Remind who hasn't answered" says what is true about the bot.** An older bot gets "The bot is an older version and cannot post this yet. Ask whoever runs Quest Board to update it."; a bot that does not answer gets "The bot is not answering. Try again in a minute." (503).

**Security**

- **[webapp] A wiki page now shows pictures from this app's own uploads only (#1138, D297).**
  A picture in a page's text from an outside address (`![](https://…)`, `//host`,
  or any path that is not an upload) shows as a link to it, named by its alt text
  or the address, and the reader's browser makes no request to that server, so a
  page can no longer tell an outside server who opened it. The same rule covers the
  editor preview, suggestions and drafts, and a page's own picture; the editor's
  picture button now uploads a file. The server refuses to store an outside address
  as a page's picture and drops one from an imported campaign, imported rules text
  turns a picture into a link, and the Content Security Policy allows images from
  the app itself only (`img-src 'self'`). A page that already holds an outside
  picture shows a link in its place.
- **[bot] The vote reminder pings only the people it names.** Its mentions were
  allowed for any user, so a mention typed into a session title or a display
  name could ping that person. It now allows exactly the numeric ids the line
  mentions.
- **[webapp] Signing out is now a POST, so a link, image or prefetch to `/auth/logout` can no longer log a reader out; the old GET address just sends them home (#1163).**
- **[bot] Text a person wrote can no longer be read as a mention, a link or
  markdown in a post, by structure rather than by escaping.** The vote reminder
  names the session by number and counts the people who have not linked Discord
  instead of naming them. Names of people in a post (who is in, who added or
  cancelled, a quoted speaker) keep only letters, digits, spaces and `' - .`, up
  to 40 characters. The "Open in Quest Board" link is built only from a URL that
  passes the same check as the RSVP nudge's, and is left off otherwise. The
  GM's own prose (the approved summary, the recap, a cancel reason, reveal and
  handout text) is trusted and keeps its markdown; see `docs/INTEGRATIONS.md`.

## [4.5.0] — 2026-10-12

The redesign: every page rebuilt in twelve lanes, each reviewed and signed off by
the owner on a dev server running prereleases (`4.5.0-rc1` to `-rc12`).

**Upgrading from 4.4.1**

- **58 database migrations.** Back up first, then run `make migrate-safe` from the
  new release before `docker compose up -d`; it runs the preflight, a backup and the
  migrations from the new images and touches no running service. Rehearsed on a copy
  of a production database: all 58 applied in under a minute.
- **`BOT_CONTRACT_VERSION` goes from 1 to 2.** The backend and the bot must be
  updated together; a bot from 4.4.1 refuses to start against this backend, and says
  why. The compose files in this tag name both images at `4.5.0`.
- Old stat blocks are converted to sheets by a migration, keeping who could see them,
  and existing quests become wiki pages.

**Added**

- **Notifications leave the instance properly: Discord DMs, the GM's warnings, and
  email that reaches people** (lane 10 PR 2, #736, #840). Server and bot; no pages yet.
  - **[bot] Discord DMs.** Anyone with a verified Discord link can have any row of their
    notifications sent as a DM: the bell's line, a link, and for session news the time,
    never campaign content (D152). A `notification_dm` event on the durable stream,
    claimed before it is sent; offered only to a bot whose `GET /identity` lists `dm` in
    its new `features`. When Discord refuses (DMs closed, no server in common) the bot
    reports it to the new `POST /api/bot/users/discord/{id}/dm-status`, and the settings
    say "Discord couldn't deliver your last message" until the next DM lands.
  - **[webapp] The GM's warnings are the GM's** (D151). "Session at risk" and "audio about
    to be deleted" are GM-only bell rows (`session_at_risk`, `audio_deletion_pending`),
    DM'd per the GM's settings — GM tasks × Discord DM is on by default — and posted to
    the campaign's channel only when no GM can get a DM. The at-risk warning now runs for
    campaigns without Discord too.
  - **[webapp] A group without Discord hears about its sessions by email** (D153, #840).
    Its session news — a time vote, confirmed, reminders, cancelled — is emailed to every
    member unless they've turned Sessions email off. The old fallback, which mailed the
    server's own from-address rather than anyone in the group, is gone. Reminders are
    notifications (`session_reminder`), so they go by email or DM like the rest, and say
    what you answered ("You said you're in") or ask only if you haven't; only the last one
    before a session goes in the bell.
  - **[webapp] Times in emails are the reader's**: their zone, else the campaign's, else
    UTC, with the abbreviation — in notification emails and calendar invites.
  - **[webapp] One star, one wish by DM or email** (D161): a line under Sessions, the
    player's own choice, sent once when the session completes and never in the bell.
  - **[webapp] A campaign's Discord voice channel** (D159) can be stored and read by its
    GMs (`voice_channel_id`); what it drives follows in later PRs.
  - Migration `10a1b2c3d4e5`. Bot contract unchanged (additive).
- **[webapp] The wiki's secrets live in its text, and every page has an audience**
  (lane 8 wave 1 PR 1, #734; IS-028, IS-127, IS-128; D166, D167).
  - **Blocks.** A page's text can hold `:::gm`, `:::party` and `:::for Ossian Vale,
    @Priya` blocks (`app/services/wiki_text.py`). Each reader gets the text with every
    block they are outside removed without a trace; a GM reads it as stored. Reading
    fails closed (a name nobody has, or two characters share, is the GMs'; an unclosed
    block runs to the end); saving is strict, with the line of every refusal.
  - **Saving what you can see.** A player's save, an AI draft, a proposal's merge and
    "Make it canon" all go through one merge that puts back every block the writer
    couldn't see, where it was, and never lets their `:::` lines open, close or re-scope
    one. Property tests and a seeded fuzzer hold it.
  - **Page audiences.** A page is for everyone at the table (the default, and every
    existing page), the party, chosen people or characters, or the GMs; the list is one
    query, and a page outside your audience says "This page isn't shared with you" and
    nothing else (D167). Facts and timeline rows read as audiences too. A page the
    shelf saves starts at GMs only (D166). GMs can see a page as a player
    (`?as_user=`, `?as_character=`).
  - **The notes move in.** Migration `8a1b2c3d4e5f` moves every page's and every
    version's GM notes into a `:::gm` block at the top and a character page's private
    notes into a block at the foot, for exactly who read them before; old bodies'
    `:::` lines are escaped first. The old article page keeps working on top of it.
  - **Everything made from a page reads the table's view:** search and its excerpts,
    Discord's `/ask`, the one-line summary, a shelf card's face, Whisper's vocabulary,
    the campaign timeline, Talk's "about" chip, AI drafts and the lore pipeline's
    context. A test lists every raw read of a page's text.
  - **Export schema 14:** notes travel inside the body, with the page's audience; older
    archives still import, their notes moved into the text.
- **[webapp] Admin becomes a place with sections, not a page of ten tabs** (lane 9 page
  4a, D21, #735).
  - **The frame:** Home's Contents grows a "This instance" group for an administrator,
    the crumb reads "Admin › the section", `/admin?tab=…` redirects to the new
    addresses (paths are contracts, R1-8), and a non-administrator who types `/admin`
    gets "You have strayed from the path" (IS-377) instead of a silent bounce.
  - **The index:** every section's status in one read, grouped by what it is for, with
    D142's quiet box naming what setting up skipped and D141's banner offering the
    server to whoever it was handed to.
  - **About this server (ADMIN-15):** the name, who runs it and how to reach them, the
    privacy words, and the numbers switch, all writable for the first time.
  - **Users (ADMIN-1):** the owner's chip, "Hand the server on…", Make/Remove
    administrator as a dialog and an undo, deleting with the typed name, and D56's
    "who a GM can find by name" radio cards.
  - **Campaigns (ADMIN-2):** every campaign's owner, GMs, Discord status and retention
    override, with an immediate (never an offer) hand-on for a campaign whose owner has
    moved on or vanished.
  - **D141's server-scoped Needs you item:** `AttentionItem.campaign_id` is now optional,
    for the one kind — an offered server — that is not about a campaign.
  - Every other section not yet rebuilt keeps working at its new address, mounting
    `pages/Admin.jsx`'s existing legacy component rather than a dead tab bar; three with
    no legacy screen at all (Content notices, Instance health, Plans & entitlements)
    wait for their own PR.
- **[repo] J2 and J6 talk, and the demo seed has discussions and lines and veils** (lane
  7, #733, #726, #821).
  - **J2's question:** on the session she has just said yes to, Priya opens **Talk**
    (T1(a): a session not yet played has one too), starts a question that defaults to
    "Just you and the GM" (T10(b), D174: never a GM's name) — asserted, since that
    default is the easy one to invert — opens the picker (a dialog; Escape hands focus
    back to the pill), and asks. Dana is told in the bell, sees who can see it, and
    replies; the reply box says exactly who reads it.
    Priya is told, marks the reply as the answer, and the thread reads **Answered**.
  - **J2's Table rules & safety (#121):** in a campaign of its own, Priya suggests a veil
    with no name on it and is told **Sent**; Dana's Contents says **Table rules & safety
    1**, the bell's generic row takes her to the queue, she adds it as a veil in her own
    words, and Priya reads it.
  - **J6's "discussed" act:** the board, the thread Priya asked about Session 2 (her
    question, then Dana's answer, oldest first) and the session's Talk tab — with a
    GMs-only thread and a GM's note, both seeded, absent on the page and in the answers
    behind it — and the table's line and veil. J5 and J6 now expect a player's Read and
    Talk tabs (IS-202) where they expected none.
  - **The demo seed:** 15 threads and 51 posts on the Amberwake Accord across every kind,
    state and audience, with an answer made canon, confirmed and denied rumours, a locked
    thread, a hidden post, GM notes, Dana's question for the owner in Needs you, and four
    threads the owner cannot see; three lines, three veils and one removed; three
    anonymous submissions (day only, no sender). The Tuesday Tide is left empty on
    purpose.
- **[webapp] Discussions, on the page** (lane 7, #733, #654; CAMP-19, CAMP-20, WIKI-4,
  SESS-6).
  - **Who can see this, in the kit:** `AudienceControl`, a pill that opens a dialog with
    a sentence per choice, a Players | Characters switch and a checklist, and "The GM is
    always included" at its foot. No GM is ever named (T10(b), D174) — always "the GM"
    or "the GMs", so an added co-GM never makes an old sentence wrong; the dialog keeps
    Tab inside it, and Enter or Escape gives focus back to the pill. Lanes 8 and 11
    reuse it.
  - **The board** (`/campaigns/:id/discussions`): questions, discussions and rumours,
    filtered by the address, with "N new" on unread rows and the audience on anything
    narrower than the party. Its opening sentence shows only while it is empty, in
    place of a separate empty line (T12(a), D176). **Starting a thread**: a player
    starts at "Just you and the GM", a GM at the table; a rumour hangs on a quest;
    anything else may be about a session or an article.
  - **A thread**: posts oldest first with each person's pronouns and character; mark
    the answer (whoever asked, or a GM); Confirm it / Deny it; Follow; a GM's note for
    fewer people, refused before posting when it would reach outside the thread;
    edits marked "Edited" or "Edited by Dana" (T9(a)); hide, delete with "Hide it
    instead", lock, widen and narrow with who gains and loses, delete the thread with
    Undo, and make a table-wide answer canon (T7(a)).
  - **Talk tabs** on every session that is not cancelled (T1(a)) and on an article,
    whose Read · Talk · History bar is on today's article page too (T8(a)).
  - The Contents' **Discussions** entry with its unread count, Home's **Needs you** rows
    for questions and rumours, and the bell's four discussion kinds and
    `safety_waiting` — with a test that every kind the server sends has an entry.
- **[frontend] Table rules & safety, and the flag's four doors** (lane 7, #733, #121,
  CAMP-18).
  - **The page** at `/campaigns/:id/safety`, with its Contents entry (IS-204): the
    lines and the veils for everyone. A player gets "Suggest something, anonymously"
    — a line, a veil or not sure — with the drawn promise, "Not even the GM can see who
    sent it" (T3(a), T10(b)), and a Sent card that says a spoken word counts as much
    (IS-017).
  - **The GM's page** adds Edit, Remove (at once, with Undo) and "+ Add" on both
    lists, and "Waiting for you": the one queue of suggestions and concerns, each with
    what it is, which session and only the day it came. Adding one opens its wording
    for the GM to adjust; a concern is quoted and the GM writes the veil. Dismissing
    deletes it. The GM's Contents entry counts what waits (IS-212), from the same
    `…/talk-counts` read as Discussions' count; a player is never shown, or sent, a
    number.
  - **"Flag something to the GM"**, one dialog behind the doors: This week's Table rules
    & safety card (IS-205, about no session), a quiet "Flag a concern" at the foot of
    a live or played session's page (T2(a), IS-210, "About Session 13"), and "Flag
    something quietly" at the foot of Table mode's players' face (lane 5's redraw).
    These are a player's; the flag goes to the GMs.
  - **Table mode's GM face** shows a quiet "2 waiting in Table rules & safety ↗" where
    the drawing had a flag button (T4(a)), polled while the tab is visible and opening
    the page in a new tab. Nothing when none wait. On a phone, the same line sits under
    the stage, since a phone GM has no side panel (T15).
  - No GM is ever named (T10(b), D174): "the GM" with one, "the GMs" with more than one.
- **[webapp] Discussions tell people, reach Needs you, and become canon** (lane 7,
  #733, #654). Server only.
  - **The bell:** `thread_started` to everyone who can see a new thread (T5(a)),
    `thread_reply` to followers who can see that post, `rumour_decided` to a rumour's
    followers, and `thread_widened` to a thread's starter. Each row is rendered through
    the audience service, so a row about something the reader can no longer see reads
    "No longer available". The settings grid's Discussions row has kinds at last (it
    had none, D36) and reads "new threads, replies to you, and questions for you".
  - **Needs you (IS-152):** "A question for you" and "A question for the party" for a
    player; rumours to decide and players' unanswered questions for a GM.
  - **Make it canon (IS-146, T7(a)):** a marked answer or a confirmed rumour becomes a
    new article or a new section of one (with a version), for threads everyone at the
    table can read. The party's answers wait for the wiki lane with the narrower ones:
    the article is read by the whole table, so a party answer made canon would reach
    members outside the party (found by the lane 8 survey; lane 8's blocks widen it).
  - `talk-counts` carries `safety_waiting` for a GM.
  - **Account deletion:** posts and threads stay as "Deleted user"; follows, reads and
    audience rows naming the account go. **Export** schema 13 carries `discussions`;
    **import** narrows every audience but the table's and the party's to the GMs and
    keeps writers' names.
  - Migration `7f2d0c1a3b4e` widens the notification kind and subject CHECKs (the union
    with `safety_waiting` and lane 9 A's server-owner kinds) and adds `imported_starter` / `imported_author`.
- **[webapp] Discussions: questions, discussions and rumours, and one rule for who can
  see anything** (lane 7, #733, #654, #593). Server only; the pages follow.
  - **`app/services/audience_service.py`** is the one audience definition: everyone,
    the party (members with an active character), one player, chosen players and
    characters (whoever plays them now), or GMs only — every GM always included,
    worked out when read. It answers for one reader, for everyone, and as a SQL
    predicate, and a test holds the three equal. Lanes 8 and 11 reuse it.
  - **Threads** can be about a session that isn't cancelled, a wiki article, or (a
    rumour) a quest. A player's new thread defaults to "just you and the GMs". A GM's
    reply can be a note for fewer people, refused when it would reach outside its
    thread; a reader sees a post only inside both audiences. Questions take an answer
    (the asker or a GM), rumours a verdict (a GM). Own and GM edits are marked; only
    GMs hide, delete, lock, delete a thread (with undo) or narrow who can see one.
    Follows, read markers, the board's unread counts and the Talk tabs' counts.
  - **A thread or post you can't see is a 404**, never a 403. A crawl test walks
    every read endpoint as every kind of reader and finds nothing leaked.
  - **Never AI context**: a test pins which modules may read the tables.
  - Migration `7d15c0a1b2e3` adds `discussion_threads`, `discussion_posts`,
    `discussion_audience_people`, `discussion_follows` and `discussion_reads`.
    Notifications, Needs you, canon and export are the next PR.
- **[repo] J3, a GM preps the next session** (lane 6, #732, #726): the sheet, the tools,
  the shelf, Planning and History — on all three projects, WCAG 2.2 AA scans clean. Dana
  finds her session under Planning's Sessions ahead and starts its sheet (IS-347); "Where
  we left it" is the last recap's close. She writes what she wants and two beats (Enter
  starts the next), and the sheet saves itself — "Saving…", then "Saved", and still there
  after a reload (D40). She drafts the plan and waits for the worker to write it in (D38),
  and puts a secret on the shelf (IS-330). From the margin — the Tools sheet on the phone
  (D42) — an empty Read-aloud says what it needs and sends nothing to the model (PR-119);
  a written one goes into the sheet, a creature from the campaign's rules pack goes under
  Rules & bestiary, and a quest is added from the Quests drawer. She pins the read-aloud
  ("Pinned · carries to Session n and on"), makes a scene for the evening and files the
  creature in it (D43), and the next session's sheet carries the pin forward (IS-333).
  Planning unpins it and Undo takes it back (P8); Generation history says which sheet
  keeps the read-aloud, and deletes a run nothing keeps, with an Undo (IS-344). It runs
  in a campaign of its own, **The Saltglass Survey**, with no players and no Discord, so
  the sessions each project makes tell nobody; the e2e seed makes it with a recapped
  session, two open quests and a rules pack. **The fake AI scripts the plan, the
  read-aloud and names** from `identities.json`, recognised by each tool's output schema,
  and a new **`aiRequests()`** fixture (with `aiNow()`) reads what it was asked. J3 found
  one fault in lane 6, fixed: the worker marked the plan's run ready and wrote the plan in
  two commits, so a poll landing between them stopped asking and the sheet said "Nothing
  drafted yet" beside a plan that was already written. The run now turns ready in the
  commit that lands its plan.
- **[repo] Lane 6's rows in the dev demo seed** (#732, #821): six prep sheets, one per
  state — Session 24 complete (what the GM wants, beats, a drafted plan with two secrets
  on the shelf), 25 stale, 26 with what she wants and beats only, 23 and 21 played and
  kept as the record, and a blank one in The Tuesday Tide, with Session 27 left without
  one; fourteen items across Generated, Rules & bestiary and Wiki, For later (and one
  moved from it), and one removed; three pins made on sheets (sheets only, on the shelves
  a session later, and ended after carrying Sessions 21 to 23); eleven more runs for
  History (in a sheet, replaced, clearing in three days, failed, Names, two arc
  suggestions), none pending; the old keep-pinned runs written as the items P4(a)'s
  migration makes them; the arcs in the GM's order with one soft-deleted; and the empty
  scene made for Session 24. The README's coverage table moves Planning to Seeded, and
  says that the GM pages don't show to the owner's account, which plays.
- **[webapp] History's old keep-pin is gone** (lane 6, #732, D39, P12). Migration
  `d6f8b0c2e4a7` drops `generation_results.pinned`, and with it the daily sweep's
  exemption, `POST …/workbench/history/{id}/pin` and `…/unpin`, and the `pinned` field
  and filter on History's rows. P4's migration had already moved every pinned run that
  finished into a sheet; the ones it left pinned are runs that failed or never finished,
  and they are now ordinary runs that clear 30 days after they were made, like any other
  (one already older goes at the next sweep). Its downgrade puts the column back as
  `NOT NULL DEFAULT false`.
- **[webapp] Generation history keeps what a sheet keeps; the tools answer to a schema; Suggest
  the next beat; the plan is editable** (lane 6 PR 2, #732, D38, D39, P4, P5).
  Server only; the pages follow.
  - **A run is kept by being in a sheet.** History's rows say where each run lives and when
    it clears (`label`, `kept_by`, `clears_at`, `replaced`), take several tools at once and
    a session, and Delete is soft with `…/restore` (a run a sheet keeps is removed from the
    sheet instead). The daily sweep spares anything a sheet, For later or a plan keeps, and
    counts 30 days from a removal. The sheet reads its own History section.
  - **Migration `f6a8b0c2d4e5`** adds the soft delete and moves each pinned run into the
    prep sheet of the session it was made for, under Generated (For later with no
    session): kept, not carried forward, no pin (P4). A pinned run that never finished
    has nothing to keep, and clears like any other once the pin is dropped (P12, below).
    Nothing is deleted.
  - **Every Workbench tool sends its output JSON schema**, a decoding grammar on llama.cpp
    and Ollama.
  - **Suggest the next beat** (`next_beat`, P5) proposes one beat from what the GM wants,
    the beats, the last recap and the open arcs and quests.
  - **Names and Instant NPC draws leave runs** (`result_id`), even from the cache or the
    warm pool, so they can be inserted, pinned and found in History (#693).
  - **The plan is editable** through `PATCH /api/sessions/{id}/prep {plan, plan_drafted_at}`
    under the sheet's version; a draft that lands mid-edit is a 409, never overwritten.
- **[webapp] Planning, the campaign-wide page's server** (lane 6 PR 3, #732, PREP-4).
  Server only; the page follows.
  - `GET /api/campaigns/{id}/planning` reads the whole page at once, and writes nothing:
    the sessions ahead with what each sheet holds ("3 beats · the plan drafted · 5 cards on
    the shelf", counting pins that ride a shelf nobody has opened), everything pinned and
    whether it rides the shelves too (P3), the last few pins to end, the scene library
    (which sessions' cards are filed in each scene, how many, and the session it was made
    for), the arcs, the open quests and For later.
  - **Unpin from Planning** (`POST /api/campaigns/{id}/pins/{pin}/unpin`, P8) stops a
    pin at the last session played or being played, so the played sessions keep it and
    every upcoming sheet and shelf drops it, and names that session for the undo banner;
    `…/pin-again` is the Undo.
  - **Arcs**: Delete is now a soft delete, undone with
    `POST /api/campaigns/{id}/planning/arcs/{arc}/restore` rather than confirmed first,
    and `PUT /api/campaigns/{id}/planning/arcs/order` moves an arc either way. A deleted
    arc is in no list and not in the arc suggester's prompt.
  - A scene can be made **for a session** (`session_id` on `POST …/scenes`).
  - The campaign list gains `prep_session`, the Contents' "Prep · Session n", by the same
    rule that orders Sessions ahead; This week's prep line gains `beats`, `plan_drafted`
    and `has_sheet`, counted as Planning counts them.
  - Migration `a7b9c1d3e5f6` adds `campaign_arcs.deleted_at` and `scenes.session_id`.
    Its downgrade deletes an arc deleted since for good.
- **[webapp] What goes into a prep sheet, its pins, and its plan** (lane 6 PR 1b, #732,
  D38, D39). Server only; the page follows. No migration.
  - **Insert into sheet** (`POST /api/sessions/{id}/prep/items`) keeps a finished run, a
    wiki article, a content pack's record or a note in the sheet for good: a run under
    Generated, a record under Rules & bestiary, an article under its own **Wiki** section
    (P10). One item per source per sheet. **Remove** has an undo
    (`DELETE /api/prep-items/{id}`, `…/restore`); a pinned item leaves only this sheet.
  - **Keep for later** (`POST /api/campaigns/{id}/prep/later`, P11) keeps something for
    no session yet; `PATCH /api/prep-items/{id} {session_id}` moves it onto a sheet.
  - **Pin** (`POST /api/prep-items/{id}/pin`) makes one pin shared with the shelf (D39):
    it rides every later sheet, and the shelves only from where the item reached one
    (P3). **Add to shelf**, into a scene, from an item or a Carried forward block, starts
    the pin's shelves there; **Unpin** and **Pin again** work on the same pin, from the
    item or from a later sheet (`/api/sessions/{id}/prep/pins/{pin}/…`).
  - **The plan** (`POST /api/sessions/{id}/prep/plan`) queues `session_prep` steered by
    "What I want", and **the worker writes the plan into the sheet**, so closing the tab
    loses nothing; a redraft replaces the run the sheet names. `…/plan/use` is "Use this
    draft", and `…/plan/shelf` puts one scene, secret or NPC on the shelf (an NPC in the
    wiki as its wiki card, anything else as a note). The sheet now reads `plan_run`,
    `items`, and each plan part's `on_shelf`.
  - A change to what the GM wants or the beats **while the plan is drafting** now leaves
    it stale when it lands: the plan is dated by when the worker began.
- **[webapp] A prep sheet for each session** (lane 6, #732, D38–D40). Server only; the
  page follows. `GET` and `PATCH /api/sessions/{id}/prep`, for every GM of the campaign
  (P7), read and save "What I want from this session" and the beats under the sheet's own
  `version`: a save made on an older version is a `409` carrying the sheet as it now is,
  so autosave can offer "Keep mine" or "Use the other window's". The beats stay in
  `sessions.beat_notes`, and the old beat-notes endpoint and the sheet each move the
  other's token. The sheet also reads "Where we left it" (the cold open's recap) and what
  is **carried forward**: every pin, onto every later sheet. Migration `b8c0d2e4f6a7`
  adds `prep_sheets`, `prep_items` (written from lane 6 PR 1b) and
  `shelf_pins.shelf_start_session_id`.
- **[webapp] A pin rides the shelves only from its shelf start** (D39, P3). A pin made at
  the table starts there on both the sheets and the shelves, as before; the migration
  backfills every existing pin that way. A pin made on a prep sheet will reach no shelf
  until the GM puts it on one, and then only from that session on, so earlier shelves,
  played ones included, never gain a card. Its downgrade deletes sheet-only pins and
  starts a later-shelved pin at its shelf start, so no shelf changes.
- **[webapp] Instance backups snapshot uploaded media too, on by default (#795, IS-396, A6,
  lane 9 B2).** `include_media` on `GET/PUT /api/admin/backup/config` — additive, defaulting
  to **true**, unlike `include_audio`: uploaded media (a scene's image, a handout) is content
  someone put there deliberately, not an incidental recording, so losing it silently to an
  unbacked-up volume is a worse surprise than the disk a snapshot costs. The worker now mounts
  `media:/app/media:ro` in `docker-compose.yml` (and the dev/e2e overlays) to make the
  snapshot. Migration `b3d5f7a9c1e4` adds `backup_logs.media_archive_path`, recorded the same
  way as the audio archive's, and `POST /api/admin/backup/verify` reads it back the same way
  (never derived for an older row — there is no naming scheme predating the column). The legacy
  Admin backup form gets an "Include uploaded media" checkbox. **Self-hosters:** the next
  `docker compose up` remounts the `worker` service; nothing else to do.
- **[webapp] Tests on what is typed, not just what is saved (A10, D147, lane 9 B2).**
  `POST /api/admin/settings/llm/test`, `…/whisper/test` and
  `…/notifications/test-email` all take an optional body with the form's own values
  and probe those, unsaved — the same URL policy and SSRF guard the save endpoints
  enforce apply here too. The saved secret goes only to the saved address: with a
  different typed address, a blank key sends **no key at all** rather than
  reusing the stored one — the probe still runs, keyless, since that is what a
  self-hosted Ollama, llama.cpp or mail relay usually is — and the answer
  carries an extra `"detail": "No key was sent — type it to test this
  address."` on success and on failure alike, rather than refusing the test
  outright. The email test now runs **inline**, with a short timeout, and answers
  `{sent, error}` with the SMTP server's own reply — it no longer queues a Celery task
  whose outcome nobody ever saw again (#380's failure mode, on the one button that
  exists to catch it early). An absent body still tests the stored config, as before.
- **[webapp] The instance retention cap has a preview, before it is saved (IS-311,
  §3.2, lane 9 B2).** `GET /api/admin/settings/retention/preview` takes a proposed
  `max_audio_mode`/`max_audio_days`/`max_transcript_mode`/`max_transcript_months` and
  lists every live campaign the change would newly catch — name, owner, the owner's
  last sign-in, and how many sessions' audio or transcript would go — by diffing the
  sweep's own selection under today's cap against the proposed one. A campaign in the
  trash is never listed: nothing may touch its audio while it can still be restored
  whole (#405).
- **[webapp] The AI queue says when a provider last finished something, and a
  computed verdict (ADMIN-14, §3.2, lane 9 B2).** `GET /api/admin/ai/queue` rows gain
  `last_finished_at` and `verdict` (`free`/`busy`/`stuck`): stuck means something is in
  use or waiting and the last finish was more than 40 minutes ago, never a provider
  that has simply never finished anything yet — its first-ever request in flight must
  not read as an alarm for lack of history.
- **[webapp] Plan pricing has a setter (A7, D144, IS-398, lane 9 B2).**
  `GET/PUT /api/admin/settings/plan-pricing` over `PlanPricing`'s four fields — the
  slot price, the credit block's price and size, and credits per hour. The GET answers
  on every instance, with D49's provisional defaults for anything unset; the PUT is
  hosted only (`501`, the `NotHostedError` convention) and audited.
- **[webapp] The rightsholder-notice contact can be unpublished without losing it
  (§3.2, lane 9 B2).** `published: bool` (default true) on the contact JSON.
  `GET /api/content-packs/notice-contact` — the public read a licences page uses —
  answers as fully withdrawn while it is false; the address itself is kept, and the
  new admin-only `GET /api/admin/content-notices/contact` (alongside the existing
  `PUT`) always sees it, published or not.
- **[webapp] The server has an owner (D68, IS-397, lane 9 A).** Exactly one
  account (or none) may hold `is_server_owner` — narrower than being an
  administrator: the owner cannot be demoted, deleted, or delete their own
  account without first handing the server on. Migration `f1a3c5e7b9d2`
  backfills it from the earliest `admin.setup.finished` actor if still an
  administrator, otherwise the earliest-created administrator, otherwise
  nobody. Handing it on works like a campaign's own offer —
  `POST/DELETE /api/admin/server-owner/offers`, `…/{id}/accept|decline`, a
  bell notification, and the previous owner told of the outcome — and the CLI
  `set_owner` is the only way to move it without one, for an owner who has
  vanished (see `docs/OPERATIONS.md`). No UI yet — lane 9's pages PR draws it.
  - `GET|PUT /api/admin/settings/about` (ADMIN-15, IS-389): the front door's
    name, operator, contact (an email or a link, split on save), blurb,
    privacy words and numbers toggle, all previously stored but unwritable.
  - `PUT /api/admin/settings/member-search-scope` (D56, IS-382): who a GM's
    member search can find.
  - The campaign list (`GET /api/admin/campaigns`) gains
    `delivery_failing_since`, `owner_last_seen_at` and `uses_own_ai`, and
    `GET /api/admin/campaigns/{id}/members` supports the hand-on picker.
    Reassigning a campaign's owner without an offer now tells both the
    previous and new owner (`campaign_handed_on`).
  - The audit log gains name filters (`actor`, `campaign`, `category`) beside
    the id ones, and every entry's `actor_name`, `campaign_name` and
    `target_label` are resolved per page rather than left as bare ids.
  - `GET /api/admin/overview`: one cheap request for everything Admin's future
    index will show a status line for, including the bot's own status, cached
    60 seconds behind a 2-second timeout so the index never waits on a dead
    bot.
- **[docs] Owner decisions D131–D178 recorded.**
- **[docs] Owner decisions D218–D220 recorded**: lane 5 PR 4b's departures accepted, private canon (W13), and the built-in sheets a pack may update (S4 (c)).
- **[docs] Owner decisions D179–D217 recorded**, plus catalogue reclassifications from lanes 6, 8
  and 9/11's own PR 0 scoping (Foundry rows deferred to v5.x or phase 2, IS-090/091/228 and
  WK-149's world column deferred to #126, two new IS rows for "Suggest the next beat" and "Make
  this a wiki page").
- **[webapp] Test the bot: a full-pipeline check attached to no session** (D124, #824,
  lane 10). Server only; the page (Settings → Recording, retention & AI) follows.
  - `POST /api/campaigns/{id}/recording-tests {keep}` asks the bot to record 30 seconds
    (D150) in the campaign's voice channel; `GET …` (the kept runs and any running),
    `GET …/{tid}` (polled while it runs, with who the bot hears right now), `POST
    …/{tid}/stop` (stop early) and `DELETE …/{tid}`. GMs only; never Admin (D146).
    Refusals are in words: no Discord server, the bot not set up (naming the server's
    administrator), the bot too old, nobody in voice, or already recording in that
    server — a session or a test, and whose.
  - `process_recording_test` transcribes with the campaign's own models where it has
    them, drops Whisper's hallucinations, merges, and writes a short summary. **The audio
    is deleted as soon as it is transcribed**, whatever the GM chose; "keep" keeps the
    transcript, summary and who was heard. It **notifies nobody** — no bell, no Discord,
    no wiki suggestions, no highlights. Each stage's time is kept, and a failure says in
    plain words who can fix it: the GM for the campaign's own models, the server's
    administrator for the server's.
  - A sweep every five minutes marks a test the bot never handed over (or whose worker
    was lost) as failed, and deletes an unkept test's results after a day.
  - A test is never *this* session: the recording panel says "Dana is testing the bot
    for The Amberwake Accord", and the live bar never says recording. Migration
    `10c3d4e5f6a7`.
- **[bot] `/record/test`, and the handoff for a test** (D124, #824). The bot records a
  test exactly as it records a session — straight to disk, every track placed against
  one start time — but under `audio_temp/tests/{id}/`, where crash recovery never
  looks. It announces "Recording a test", saying nothing from a test reaches the table
  (and records anyway if the post fails, D171); stops after 30 seconds, on `/record
  stop`, or on the page's Stop early; hands the audio over through the new `POST
  /api/bot/recording-tests/{id}/audio`; and says "Test finished" where it announced.
  A test's audio that the backend never took is deleted, not kept. Additive: the bot
  contract stays at 2.
- **[webapp] Table rules & safety: lines, veils, and anonymous suggestions and
  concerns** (lane 7, #733, #121). Server only; the page and the flag's doors follow.
  - A campaign's **lines** and **veils**, read by everyone in it and written by its GMs,
    with Remove and its undo (`/api/campaigns/{id}/safety`, `…/safety/entries`).
  - **One anonymous queue.** Anyone in the campaign can suggest a line or a veil, say
    they're not sure, or flag a concern about a session
    (`POST …/safety/submissions`). The row has **no user column and no timestamp** —
    only the day it was sent — and the request is kept out of uvicorn's, slowapi's and
    the frontend nginx's logs. A GM adds it (in their own words) or dismisses it; it is
    deleted either way, and nothing else ever deletes it.
  - The GMs' bell gets `safety_waiting`, "Something is waiting in Table rules &
    safety", with nothing of what was sent and no actor. `GET …/safety/waiting` is the
    bare count for Table mode's GM screen.
  - The campaign export (schema **12**) carries the lines and veils as `table_rules`,
    and never the queue. Migration `7e5afe7a1b2c`.
  - **Operators:** a reverse proxy of your own logs the anonymous request unless you
    turn that off for its path. See `docs/OPERATIONS.md` → "Anonymous submissions and
    your logs".
- **[frontend] Table mode, and the GM's board in it** (lane 5, #731, TABLE-1).
  - **One address for the table (D111).** `/sessions/:id/table` is Table mode for
    everyone: a GM of the campaign gets the board, anyone else the players' face (redrawn
    below). The GM's **Players' view ↗** opens `?view=players` in a new
    tab, which shows the players' face even to a GM. `/sessions/:id/shelf` redirects there,
    keeping its query, and "Sweep the shelf" opens the sweep with `?sweep=1`. Every "Open
    the table" and "Back to the table" built in lanes 1–4 now lands a GM on the board
    rather than on the players' read-only list.
  - **Table mode replaces the Book.** No Contents, footer or live bar; its own bar says
    whether the bot is recording (in a word beside the dot), names the session, and has
    Find (Ctrl K), Players' view, Start or Stop recording, End of session…, the keys (?) and
    Leave. It keeps the skip link, and coming here from another page puts focus on the
    bar's heading (#780) — as does coming back out.
  - **The board, as drawn.** Previously on; the stage with ‹ › ×, Show the table and Next
    card and the card's notes; the shelf's head with Add a card and Copy from another
    session…; the scene bar (every scene of the campaign, an empty one dashed, Unfiled
    when needed); and cards that each carry their number, an always-visible row of
    controls (spotlight, show the table, Pin as a word, a menu), pronouns, a face shaped
    by what made it (an NPC's glance with its secret held for Show more, rumours with
    their truth in a word, a random table as rows, loot with quantity and value,
    read-aloud with its one-liner, a prep sheet, today's stat block on a wiki card) and a
    foot saying what it is, whether it is on the table, whether it was carried and where
    it came from.
  - **A card's menu** files it in a scene, makes a new one typed in place (a taken name
    files into the scene that has it), and **takes it off the shelf at once, with Undo**
    (D12, the server's restore).
  - **Add a card (D119):** Find something… (today's Find until its redraw) or Write a
    note, a card with a title and text, filed into the scene on show.
  - **Showing a card offers only the targets that work (D36):** the players' screens, and
    Discord when the campaign has a server and a channel.
  - **Without a mouse (D117, WCAG 2.5.7 and 2.1.4).** A card's menu has Move and Resize:
    the arrow keys nudge it 8 px (40 with Shift), Enter drops and saves, Escape puts it
    back, and each step is announced; with a pointer, Move and then a click on the board
    places it. The keys 1–9, `[`, `]`, the arrows and Escape work only while focus is on
    the board or the stage — never while typing — and Ctrl K works anywhere. The keys
    sheet says both.
  - **The board scales with the type (D118).** Card positions and sizes are stored in
    pixels as before and drawn in rems, so a board prepped at 1440 reads the same at 2560
    with nothing moved.
- **[frontend] Scenes, the canvas and the quick note in Table mode** (lane 5 PR 4b, #731,
  TABLE-1).
  - **Scenes in this campaign (IS-318, IS-319).** "Scenes…" at the end of the scene bar
    (there before the first scene exists) makes a scene empty in prep, renames one in
    place (saved on Enter or on leaving the field; a taken name says so in the server's
    words), puts them in the bar's order with ↑ and ↓, and deletes one **at once, with
    Undo** (D12): its cards keep their places and read as Unfiled — "Sallow Reach ferry is
    deleted. Its two cards are in Unfiled." — and the undo files them back. Each scene
    says how many of tonight's cards it holds, or "Empty". No Foundry pairing (D113).
  - **The board is a canvas (D37, IS-325 to IS-327).** It scrolls within itself, both
    ways; on a desktop the page no longer scrolls, so the bar, the stage and the aside stay
    put. Cards past either side are counted at that edge ("2 cards", read as "2 cards
    further right"), and pressing the count scrolls that way. Dragging a card to the edge
    scrolls on under it and grows the board to hold it, the new room marked while the card
    is in hand; Move from the keyboard (D117) scrolls after the card too. **Whole board**
    shows the board scaled to fit with what the screen showed outlined: a click goes
    there at 1:1, and Back to 1:1 (or Escape) returns to where you were. The board still
    scales with the type (D118).
  - **The quick note (IS-381, D54 as amended by D112).** Beside the table: a line kept with
    Enter goes to the end of the session's GMs' notes — "Kept in the GMs' notes for
    Session 14." — stamped by the server with the time into the recording while it
    records, and with nothing otherwise, which the box says before you type. The log is
    the end of that note, stamps in their own column, and refreshes with the shelf. Not
    on a phone (D122).
  - The notes history has a word for each version's source, `quick_note` included
    ("Quick notes at the table"), in `vocabulary.js`.
- **[frontend] Find, with a preview beside the table (D53, IS-380, lane 5, #731).** Ctrl K
  from anywhere in Table mode, and the bar's and the shelf head's Find, open one combobox
  over three sections: tonight's shelf, matched locally and at once; then the wiki and the
  rules, from `GET /campaigns/{id}/search-all?kinds=wiki,rule` once two letters are typed.
  Arrows move, Enter opens the highlighted row, Escape closes. A shelf hit goes straight to
  the stage; a wiki or a rules hit opens its whole face beside the table instead — the
  article, or the rules card — with **Spotlight**, **Show the table** and **Add to the
  shelf**. All three add-then-act: the first one used turns the source into a card, filed
  into the scene being shown (D130), and the panel says "On the shelf" from then on; a
  rule newly added says its players will see only what you write for it (IS-177). Replaces
  the `ShelfPalette` stub, and 4a's "Add a card → Find something…" opens it. The preview
  sits at the top of the aside, above what is shown and the quick note; a card added from
  it and a note written both file by one rule (`sceneToAddInto`). A rules card says its
  level with its kind wherever it has one — "Creature 2", as drawn, not "Creature" — on
  the board, the stage, Find, the preview, the sweep and the phone.
- **[webapp] The frozen `shelf_cards.scene` text column is dropped** (#689, #731,
  migration `e5f7a9b1c3d4`). Nothing has read it since scenes became rows; the page that
  wrote it is gone. A downgrade puts it back holding each card's live scene's name.
- **[frontend] Table mode's other faces, the sweep and the recording** (lane 5, #731,
  TABLE-2, TABLE-4, TABLE-5).
  - **The players' face, as drawn (TABLE-2, D121).** What the GM has shown, newest first,
    each with when; Previously on, which folds away and comes back (remembered on the
    device, apart from the GM's ×); whether the session is being recorded; and, when the
    connection drops, the list kept with how old it is. One column at every width.
    Nothing it did not draw: no notes, no look-up. It replaces the old players' page.
  - **The GM on a phone (D34, IS-322).** The stage with ‹ and ›, tonight's cards to tap
    onto it, Start or Stop, and End of session…. No board, Find, notes or scenes.
  - **Start and Stop in Table mode's bar (TB-008, IS-323, D35),** read from the
    recording's own stream, with the clock and "4 of 5 here" (D120, never "0 of 5" for
    want of data). Start is there only on a confirmed session or one being played (D10);
    it waits for the campaign's start window, saying "Recording opens at 6:30 PM" (D123),
    and while the bot is recording another session, saying which. Starting makes the
    session in progress, and the table reads it again (D116). The bar's "Recording…"
    link to the session page is gone.
  - **The sweep, redrawn (TB-057 to TB-063).** What to keep from tonight: Keep in the
    wiki ("Writing the draft…", then "Draft made — review it"), Next time ("Carried to
    Session 15"), or Let it go, with Undo. A refusal stays on its row with Open it and
    Next time; any other failure is said once at the top with Try again. On a phone the
    rows stack.
  - **The recording panel on the session page, redrawn (TABLE-4).** A dot and a word for
    the state — "Status unknown" until the recorder answers — the clock, who is speaking
    and for how long, who is in the channel and silent, a track falling behind, the other
    session the bot is busy with, named ("The bot is recording Session 9 for Tomás's
    campaign"), and "End the session when I stop", now on by default. Start waits for
    the start window as the bar's does; a refusal shows the server's sentence.
  - **How early recording can start (IS-440, D123)** is a field in Settings → Recording,
    retention & AI: minutes before a session's start, 30 by default, 0 to 1440.
  - This week no longer promises what is not true (D121): the table "is here while the
    session is being played", and a player is told to "open it to see what the GM
    shows". A session being played says when it actually began (D116).
- **[webapp] Promote's 422 says which entry is in the way** (`{detail, entry_id}`), and
  the sweep's row offers to open it. The shelf's notes harvested into the wiki name their
  session "Session 14" (D86).
- **[webapp] Table mode's quick note, on the server (IS-381, D112, lane 5, #731).**
  `POST /api/sessions/{id}/notes/quick {text}` adds one line to the end of a note: a GM's
  to the GMs' note (D54 as amended by D97 — a GM has no "just me" note, and the bot's
  `/note` already sends a GM there), a player's to their own. **The server stamps it**:
  while the bot is recording this session, the line starts `[1:12:40] `, the time into
  the recording read from the bot's status; otherwise it has no stamp. It returns the
  line, the seconds (or null), where it went and the whole note. A run of quick notes by
  one person within half an hour of each other is one version of the note (source
  `quick_note`) rather than one per line; any other save in between ends the run.
- **[webapp] "4 of 5 here" and "Already recording …" on the recording status (D120,
  SE-033, #731).** `GET /api/sessions/{id}/record/live` and the `/record/stream` SSE add
  `here: {players_present, players_total}` — the campaign's players in the voice channel,
  matched through verified Discord links, only while this session is being recorded and
  only when a player is linked — and, when the bot is recording a different session in
  the same Discord server, `other: {number, title, campaign_name, owner_name}`. That
  names another campaign's session to this GM, because the two share the server's one
  bot. No contract bump.
- **[bot] The recording status says which speakers are still in the voice channel**
  (D120, #731). Each entry in `speakers` — everyone heard this recording — now carries
  `in_channel`, read from the channel's members on every two-second rebuild, so "here"
  stops counting someone who spoke and went home. Left off while the voice client has no
  channel (mid-reconnect), which the backend reads as still here. Additive, in the Redis
  status payload rather than `/api/bot/*`.
- **[webapp] `sessions.started_at` (D116, #731, migration `d4e6f8a0b2c3`).** When a
  session began to be played, on `GET /api/sessions/{id}` and as the live bar's
  `started_at`. The migration gives sessions in progress their confirmed time and
  leaves everything else empty.
- **[webapp] Rules cards, written notes, and pronouns and stat blocks on the shelf's
  cards** (lane 5, #731). Server only; the Table mode pages that use them follow.
  - A **rule card** (`card_kind: "rule"`, IS-177) holds a content pack's record (a rule,
    condition, spell or creature) from Find's rules lookup:
    `POST /api/sessions/{id}/shelf {card_kind: "rule", reference_entry_id}`. It may be any
    record the GM can read in an active pack that is the instance's or this campaign's
    own, is one per session (adding it again returns the card), rides pins and copies,
    and shows the players only its name and what the GM writes. Its snapshot keeps the
    title, text, kind, level, traits, stat block, system and pack, and the pack and slug
    that find the record again after a re-import (which nulls the link).
  - A **note card** is written by the GM (D119, IS-439): `title` and `text` on add, and
    on `PATCH` for notes only. The text is the snapshot's `summary`, as a wiki card's is.
  - `POST /shelf` takes **`scene_id`**, filing the new card in the scene it was added
    from ("Add a card to it", Find's "Add to the shelf").
  - A **wiki card's snapshot** carries the entry's `pronouns` and its whole `stats`
    envelope (IS-235), live, so cards already on a shelf show them with no backfill.
  - `ShelfCard` gains `reference_entry_id`. Migration `c3d5e7f9a1b2` adds the kind,
    `reference_entry_id` on cards and pins (SET NULL, indexed for a pack's re-import) and
    one card per record per session; its downgrade turns rule cards into notes that keep
    their title and text.
- **[webapp] Scenes are things of the campaign now, not a tag on each card** (lane 5,
  #731, #689, D33). A new `scenes` table (migration `b2c4d6e8f0a1`) files a session's
  shelf cards: a scene is made once and files cards on every session, can exist empty
  ("made in prep"), is renamed in one place, and is deleted with an undo that files its
  cards back (a card in a deleted scene reads as Unfiled meanwhile). Names are unique in a
  campaign ignoring case and spacing. The GM's endpoints are
  `GET|POST /api/campaigns/{id}/scenes` (the list takes `?session_id=` for tonight's
  counts), `PATCH|DELETE /api/campaigns/{id}/scenes/{scene}` and
  `POST …/scenes/{scene}/restore`; a taken name is a 409 that carries the scene which has
  it. A card is filed with `PATCH /api/sessions/{id}/shelf/{card} {scene_id}` (explicit
  `null` unfiles), and `ShelfCard` gains `scene_id`. A pinned card carries its scene, so a
  carried card arrives filed, and the pin follows the GM's latest filing; a copied card
  keeps its scene. The old `{scene: "name"}` still works while the current shelf page
  uses it. No Foundry map pairing yet (D113: it waits for the v5.0.0 connection).
  **Upgrading:** each campaign's existing scene names become scenes, and names that
  differ only in case or spacing ("The docks", "the  Docks") are **merged into one**
  (D114) — lossless, since cards keep their session and position; rename one if you meant
  two. The old `shelf_cards.scene` text column stayed, frozen, until Table mode replaced
  the shelf page, and is now dropped (`e5f7a9b1c3d4`, above). A downgrade writes each
  card's filing back as a name.
- **[frontend] The wide-screen layout the owner chose (D110, supersedes D90).** On a
  big monitor the product scales up and gains columns rather than leaving 40% of the
  window blank. The root type is fluid — 16px up to a 1440px window, growing to 20px at
  2560, clamped — so every rem grows with it; the Book's document is a centred 96rem
  frame; the rail and This week's aside are in rems and grow too; card grids auto-fill,
  so a lone campaign card keeps a column's width; Home's Needs you goes two to a line
  at 1800px; prose is capped at 78ch and forms at 46rem. This week takes the whole width
  with its prose at 98ch, and Help, Privacy, Licences & notices and Accessibility read
  in a 98ch card. All of it lives in the design system's tokens (`src/ui/tokens.css`):
  the fluid type, the frame and column widths, the measures, and the side-column
  breakpoint, which is written once and read everywhere through switch tokens, so no
  page writes a media query for it. Phones are unchanged apart from the new strip and
  chapter list below.
- **[frontend] "On this page" beside the word-heavy pages** (D110). A new design-system
  component, `OnThisPage`, builds the list from the page's own `h2`s, keeps the ids a
  heading has (Help's sections now carry stable ones, `#invite-your-players`) and gives
  the rest one from their words, follows the page as it changes, and marks the section
  being read with `aria-current` as you scroll. It is a named `nav`, and it stands beside
  Help's guides, Privacy, Licences & notices and Accessibility from 1800px wide. The
  layout is `Columns`, a second new component: a page and a side column, stacked
  under the breakpoint and side by side at it.
- **[frontend] Help's guides along the top, and Storyline's chapters** (D110, asked for
  in the owner's review). Every Help page, the index included, has the guides as a strip
  over the card, with the one being read marked as the current page. Storyline lists its
  chapters — each anchored by its own number, `#chapter-3` — with "Jump to the timeline",
  as a strip over the story, and as a card beside it that stays in view at 1800px.
- **[repo] J4, a live session** (lane 5, #731, #726): start recording, run the table,
  reveal, take notes, stop — on all three projects, WCAG 2.2 AA scans clean. Dana opens
  the table from This week's "Open the table", and Start puts the session in progress
  (D116) with the bar saying "Recording", a running clock and "1 of 1 here" (D120). On
  the wide faces she picks a scene (and an empty one, D126), opens Scenes…, steps the
  stage (by number and arrow keys on the keyboard project), Finds "curfew" across the
  shelf, the wiki and the rules, opens the wiki entry in the preview (D53), adds it to
  the shelf and shows it to the players' screens and Discord — the bot asked to post
  only the player text; keeps a quick note stamped from the recording's clock (IS-381);
  and, keyboard-only, moves and resizes a card from its menu (D117, WCAG 2.5.7). On the
  phone face (D34) she stages a card from the list and shows it, and takes her note on
  the session page's Notes panel (D122). Joaquín, its player, sees the card on the players' face while
  it is "Being recorded". Dana stops, sweeps the shelf (letting a card go, and back), and
  leaves: the note is in the GMs' notes (D112) and the evening is marked played. It runs
  in a campaign of its own, **The Lanterns of Cortal**, which the e2e seed makes with a
  wiki entry, an imported rules pack and two scenes, because running an evening moves
  the calendar every other journey reads; each project makes its own evening, confirmed
  ten minutes ahead (D123's window). **The fake bot now records:** `/record/start` and
  `/record/stop` keep a recording per Discord server and publish its status on the real
  bot's Redis keys every two seconds (speakers with `in_channel`, so "here" counts), a
  second start is the real 409, and `POST /__e2e/reset` stops everything between
  projects. J4 found two faults in lane 5, both fixed: Find's preview of a wiki entry read
  the article view's wrapper and drew "Untitled", and a card whose body overflowed
  scrolled out of the keyboard's reach (a scrolling body is now a focusable region).
- **[repo] Lane 5's rows in the dev demo seed** (#731, #821): six scenes (one reused
  across two sessions, one made in prep and empty, one deleted with a card still filed
  in it) and two pins that carry their scene; on Session 24's shelf, three rules cards
  from the house rules pack (one with player text, two without), three notes written
  with a title and text (one text alone), a card taken off and restorable, and cards
  placed far to the right so the canvas's edge counts show; Session 23's GMs' note ends
  with the quick note's stamped lines (and one unstamped); Session 23's `started_at`, and
  The Tuesday Tide's Session 4 **in progress**; The Amberwake Accord's recording window
  at 45 minutes. The README's coverage table says so, and lists what lane 5 deferred by
  decision (the shared screen, another recording source, "Out of AI credits", the
  Foundry map mark).
- **[repo] J0w walks the wide-screen layout** on the public pages at 2560×1440 (the
  guide's sections beside it, the root at 20px, a section followed from the keyboard and
  marked current, nothing scrolling sideways, WCAG and landmark scans clean) and on a
  phone (the strip kept, the side column gone, the root at 16px). J6 follows Storyline's
  "Jump to the timeline" from the keyboard.

- **[repo] The dev demo campaign seed** (#821): `webapp/backend/demo/`, run on dev with
  `python -m demo.seed --member-user-id <uuid> [--reset] [--dry-run]` in a one-off backend
  container (never in an image). It writes **The Amberwake Accord**, the prototype's fiction,
  with the owner's dev account as one of eight players: twenty-one played hour-long
  sessions (transcripts, events, recaps, versions, corrections, notes, highlights, star and
  wish, one awaiting review), upcoming sessions in every state (a vote with a tie and
  clashes, pencilled, confirmed, at risk, cancelled), a weekly series, loot, gold, XP,
  quests and rumours, NPCs, milestones, arcs, the storyline, the shelf, the workbench,
  house rules, invites, ownership offers and the bell — and a small second campaign the
  owner's account owns and plays in (D93). Ids are deterministic and dates relative, so
  `--reset` rebuilds identically; every door out (SMTP, the bot, Celery, HTTP) is
  tripwired while it runs. `BIBLE.md` fixes the world, the cast and 106 wiki articles;
  `CONTENT.md` is the format writers fill in (ten articles and three session scripts are
  written). Sample content packs to import by hand sit in `demo/packs/`.
  `tests/test_demo_seed.py` keeps it building. The build plan's working agreements now say
  a lane that adds a feature extends the seed in the same series.
- **[repo] J5, after the session; and J6 reaches the Read tab** (lane 4, #730, #726).
  J5 is executable on all three projects. Priya is told the recap is ready, reads the
  summary on Read before it is approved, and answers **Accurate** to "Does this look
  right?"; `/review` sends her back to Read, and she has no tabs. Dana is told on Home
  ("A transcript to review · Session N") and lands on Review: **Still to do**'s five
  rows as the seed left them, the recording's state and the table's tally ("1 says it
  looks right", D96), the full transcript. She strikes one event and rewords another —
  "Two changes waiting to be applied", still there after a reload (D31) — finds the
  event that did not check out with its reason (IS-240) and the table note in its
  fold, rewrites the summary (the struck event's paragraph goes, the rewording
  arrives, Versions shows two), puts the first version back, and approves: one
  question naming the bin, the Discord post, the highlights and the wiki run (D95),
  the bot asked to post it (the first post, D96), and Needs you letting go. She
  withdraws the approval — Needs you has it again — and approves once more, which
  posts again. Priya then reads it approved: no question, the highlights published,
  "Approved by Dana on …". Last, the wiki run the approval started reaches "1
  suggested wiki update ready", and its row is followed to the suggestions page —
  lane 8's (#734), which still fails the contrast scan, so the journey stops at its
  door unscanned. Read, Review, the reword editor and the approve, rewrite and
  put-back questions are each scanned once their last request is in, and the
  keyboard project does the whole review without a pointer. **The seed now records
  one evening per project** (Sessions 4, 5 and 6), so nothing one project approves
  or rewrites can reach the next, and the campaign keeps its recordings for a month,
  so approving is what bins the audio. **The fake AI scripts the wiki run**, whose
  three calls ask for JSON by prompt and were answered in prose until now. **J6
  follows "Read the full recap"** through to Session 2's Read tab, reads it, and
  scans it; its "Said by" count asks the server which of J5's evenings are approved.
- **[frontend] The GM's Review is complete; the old session page is gone** (lane 4,
  #730, SESS-4). `/sessions/{id}/review` now draws its last three sections itself.
  **The events it was built from** says how many were checked against the transcript
  and how many did not check out, and lists each — time, who, what — with Strike,
  Reword (up to 500 characters) and ⋯ More (change what kind it is, make it a table
  note, emphasise or take an emphasis off). Every correction is saved the moment it is
  made and shared by the campaign's GMs (D31): a changed event says what will happen
  in words ("Struck", "Reworded", "Now a table note", "→ story: reveal", "→
  emphasised") with Undo, the banner at the top counts them, and nothing changes in
  the summary until it is rewritten. What an earlier rewrite changed stays visible —
  the original wording behind "Corrected by you", "was: a story event", the star on
  an emphasised event — and an event that did not check out is listed where it falls,
  with the reason. Each cites where it came from as a transcript time ("at 1:09:12",
  D104), which opens the transcript at that line. Rules calls, dice and snacks are
  folded as table notes, each with Make it story. **Who was there** shows what the
  recording worked out — who spoke, who was in the channel but silent, who was not
  heard, and any voice it matched to nobody — with Use these and Leave it, then There
  / Not there for each player and, for a player with more than one character, which
  one they played that night. **Highlights** can be added (a quote or a moment),
  edited and deleted before approval publishes them. While a rewrite runs, the
  buttons it holds say why once. What was erased from a session at a former member's
  request (#118) is said again, on Read and Review, as it was on the old page. The
  old session page (`SessionDetail`) and the components only it used are deleted,
  after an audit of everything it still offered; a proposed session nobody put to a
  vote (only an import makes one) is drawn as pencilled in.
- **[webapp] Who played whom, read back** (lane 4, #730, IS-236 to IS-238). `GET
  /api/sessions/{id}/character-overrides` (GM only) lists, per member with a
  character, the character the session is attributed to — its pin, or their active
  character — whether that is a pin, and every character they could be pinned to.
  The bell's "A recording could not be transcribed" now goes to
  `/sessions/{id}/review`, where Try again is.
- **[frontend] The GM's Review: still to do, the recording and the summary, with
  versions and saved corrections** (lane 4, #730, SESS-4). `/sessions/{id}/review`
  now draws its own top half under the head and the Read | Review tabs. **Still to
  do** is the post-session checklist (D28) in five rows — transcript & summary,
  suggested wiki updates (reading, matching, ready with how many and a way to review
  them, failed, stuck, or not looked for yet, each with what can be done), campaign
  storyline, next-session titles and the recap email ("Sent", and to how many) — each
  with a word and the reason under it when one failed or was skipped; no journal row
  (D47, D98). Then the cards the night left on the shelf, and the way to sweep it.
  **The recording** gives the state line, what the table said about the summary ("✓ 3
  say it looks right · ⚠ 1 flagged a problem", D96), who the recording heard (with a
  voice that came out thin said in words), and the full transcript, line by line with
  pronouns, which can be corrected until it is approved. **The summary** can be
  edited by hand, rewritten from the events (saying how long so far, stuck, failed
  with the model's error, or done), and every version of it is listed and any can be
  put back (D51). Approving is one button and one request (D95): under The recording
  while approving will bin the audio, under The summary otherwise, and its question
  names every consequence in the session's own numbers — how many days the bin keeps
  the audio, whether the summary is posted to Discord, how many highlights are
  published. Corrections saved on the server (D31) show as a banner at the top — how
  many, and when they were made — with Rewrite the summary and Discard. An unsaved
  edit asks before it is left behind (D22). The events it was built from, who was
  there and the highlights are still the old page's, drawn below in the tab's own
  sections until the next page PR. The Contents' headings on Review now stay on
  Review.
- **[webapp] What approving will do, for the GM's Review** (lane 4, #730, SESS-4,
  D95). `GET /api/sessions/{id}` adds, for the GM only, `audio_bin_days` (the trash
  grace, while approving would bin the audio), `posts_to_discord` (whether there is a
  channel to post the approved summary to) and `wiki_suggestion_count` (the
  suggested wiki updates from this session still waiting, counted as the bell counts
  them). The recap email's checklist entry records how many people it reached
  (`sent`). The bell's "A transcript to review" goes to `/sessions/{id}/review`.
- **[frontend] After the session, what everyone reads** (lane 4, #730, SESS-3). A
  played session now opens on the redesigned page's **Read** tab. It leads with when
  it was, how long it ran and how many were there ("four of five there", from
  attendance), then how the time was picked. **What happened** says whether the
  summary is ready in one line with nine states — ready, ready for the GM to look
  over (players can read it now; approving posts it to Discord and publishes the
  highlights), still working (with how long so far), waiting its turn, could not be
  transcribed, approved or failed with the recording in the bin, recording deleted
  (with its date and the campaign's window), and recorded before a timeline fix —
  then the summary, a quiet "Summarised with a limited setup" when it was, **Does
  this look right?** for players until the GM approves it (D96; players had no way
  to answer since #810), and every moment the recording heard, folded, with All /
  Reveals / Decisions and the GM's struck moments marked as theirs alone. Then what
  was **shown at the table** (at the time it was shown, in your own zone),
  **Highlights** (absent for a player with none approved), **Loot & XP** itemised
  and read-only, **Who was there** (attendance, not RSVPs), and the notes. The
  post-session checklist is gone from here (D28), and so is the calendar. A GM gets
  **Read | Review** tabs (D27), Review counting what is still to do; `/sessions/{id}/review`
  shows the GM the old review page under the new head until the next page PR, and
  sends anyone else to Read.
- **[webapp] What a played session's page reads, and the checklist is the GM's**
  (lane 4, #730, SESS-3, D28). `GET /api/sessions/{id}` adds `audio_deleted_at` (when
  the recording was deleted for good — a new `sessions` column, migration
  `a9b0c1d2e3f5`, stamped by both sweeps that delete audio; no backfill, since the
  date was never recorded), `audio_retention_days` (the campaign's effective audio
  window, only once the recording is gone and only when that window is why it went)
  and `summary_limits` (the titles of what the providers could not do when the latest
  summary was written, for every member; the detail stays the GM's). For anybody but
  a GM, each `post_session_tasks` entry's `error` and `lore_generation_error` are now
  null: a player reads whether each task ran, not why one failed (D28).
  `audio_processing_error` is unchanged. Home's "A transcript to review" goes to
  `/sessions/{id}/review`.
- **[repo] J2 walks the session page, and the seed records a session for J5** (lane 4,
  #730, #726). J2's lane 4 half is executable: Dana puts three times up, Priya is told
  (the bell and Needs you, and the bot is sent the vote), follows the bell to the
  session and votes — on the grid on a desktop, the list on a phone (D29), and with
  Space and Tab alone in the keyboard project — Dana confirms the time ahead, the bot is
  told over the durable stream (and no email goes, because the bot took it), and Priya
  is told again, answers **Yes**, and her Needs you row goes. Then a session pencilled
  in, where Priya's **maybe** carries over when Dana confirms (D50), and a campaign with
  no Discord, where the confirmation arrives by email and nothing reaches a bot. The
  vote page, the confirmed page and the roster are scanned once their last request is
  in. Two people take turns, so `openAs` gives each a signed-in browser of their own for
  the whole act. Asking a question is lane 7's and left as a TODO (#733). **The seed now
  makes Session 4, "The Customs House at Low Tide", with a real recording**: it links
  Priya's Discord through the bot's own link-token flow, writes two short WAVs at run
  time (a tone, never committed — the files live in the `audio_temp` volume and go with
  `down -v`) and hands them over as the bot does, `POST /api/bot/sessions/{id}/audio`;
  the worker transcribes, extracts, validates and composes against the fake AI, which
  now scripts a transcript per track, beats that verify, one that does not (IS-240) and
  one table note (SE-070), the highlights and a recap written from the events it is
  given. The seed asserts the audio ends `trashed` under the default "bin once
  transcribed", Priya is proposed as having spoken and Dana is the unmatched speaker
  (SE-142), and every post-session task has settled — so J5 only has to be written. J6
  counts the story's third chapter and the timeline's third evening.
- **[frontend] A confirmed session, one being played, and a cancelled one** (lane 4,
  #730, SESS-2, SESS-5). All three now open on the redesigned session page; only a
  played session still opens the old one. **Confirmed** leads with the day and the
  count ("Monday, in five days. Three in, one maybe."), says when it is at risk in the
  words each reader needs ("below the four you set" / "this campaign needs"), gives the
  one time in your own zone, an **Add to your calendar** menu whose event lasts as long
  as the session or its series is planned for, how the time was picked (folded, the
  winner marked), **Are you in?** with the roster and each character's own pronouns,
  **Previously on** (where last time ended, the quests still open, the cards carried),
  the GM's **Recording** at `#recording`, and the notes. A session just confirmed from
  pencilled in tells the GM the answers carried over (D50). **Manage** holds Edit, Mark
  as played and Take it out of the series, then Back to voting and Cancel, apart (D52);
  Move it re-asks everyone and shows what else in the series moves (D99). **Being
  played** puts the table first and asks nobody whether they are in. **Cancelled** says
  when it would have been, why and who called it off (D101), lets anyone move its table
  note into another session, and lets the GM put it back — and has nothing else (D9,
  D10). "Are you in?", "Previously on" and the calendar are shared with This week now.
  `GET /api/sessions/{id}/rsvps` rows add `pronouns`, `role`, `character_name` and
  `character_pronouns`; `GET /api/sessions/{id}` adds `at_risk_detail`; the cold open
  adds `closing_paragraphs` and `new_last_time`.
- **[frontend] The session page, still finding its time** (lane 4, #730, SESS-1). A
  session being voted on or pencilled in now opens on the redesigned page; every other
  status still opens the old one, unchanged, until the pages after this replace it. **A
  vote** is a grid on a desktop — times across, people down, your own row the only one
  you can change, every answer a word as well as a colour, every time tied for the lead
  starred, and who usually can't make a time written out — and a list on a phone (D29),
  one time a row with your answer beside it. Every time is in your own zone with its
  abbreviation, and says which day the table calls it only when that is another day
  (D17). The GM adds a time, removes one (saying how many answers go with it) and
  confirms the one ahead; starting the vote again and cancelling are in **Manage**,
  apart (D52). **Pencilled in** (D50) shows the one time and asks players softly
  whether they could make it; the GM is not asked, and gets Confirm it, Move it (with
  what else in the series would move, #804) and "Let the table vote instead" (D100).
  Both states carry the new **notes** panel — just you and the GM, GMs only, or the
  table (D97) — and the page tells the shell where it is: "The Amberwake Accord ›
  Sessions › Session 14" in the crumb, and its headings under Sessions in the Contents.
  `GET /api/sessions/{id}` adds `campaign_timezone` and `my_role`.
- **[webapp] What scheduling needs for the session page** (lane 4, #730). **Why it was
  cancelled** (D101): `POST /api/sessions/{id}/cancel` takes an optional `reason` (at
  most 500 characters) and records it with when and by whom; it goes into the
  cancellation email and, as an additive `reason`, the bot's cancel event (how Discord
  shows it is lane 10's). `DELETE /api/sessions/{id}` still cancels, without one, and the
  session page's cancel now asks "Why, for the people you are telling". Putting a
  session back on the calendar keeps why it was called off, and says when it was put
  back. **Pencilled in → a vote** (D100): `reopen-for-voting` now takes a pencilled-in
  session, clearing its soft answers, and restarts an open vote properly — its votes
  deleted, everyone asked again, the auto-close and the reminder rescheduled — and a vote
  offers two to five times, in the drawing's words. Adding a time to a vote keeps every
  answer already given. **What a move would do**:
  `GET /api/sessions/{id}/reschedule-preview?to=` lists the later series sessions that
  would move with it and where the walk would stop (#804), from the same function the
  move uses. **How long it ran** (Q-14): the recording's length from the bot's upload, as
  `recorded_seconds` on the session. Migration `d7e8f9a0b1c3`.
- **[webapp] Corrections that survive a reload, and every version of a summary** (lane 4,
  D31, IS-379/D51; server only — the Review tab that uses it comes next). A GM's pending
  strikes, rewrites, relabels and emphases are now saved on the server, one set per
  session shared by every GM of the campaign and each marked with who made it:
  `GET`/`DELETE /api/sessions/{id}/pending-corrections` and
  `PUT …/pending-corrections/{beat_id}`, where an empty list is Undo. Every save is checked
  against the rules a regenerate applies, and a set made against an older summary (a
  reprocess since) is flagged `stale` and can only be discarded. `recompose` takes
  `{"use_pending": true}`, and the job deletes the saved corrections only once the new
  summary is saved — a failed regenerate keeps them. Separately, every write of a
  session's summary — the first transcription, a reprocess, a regenerate, a hand edit
  that changes the words, a restore, an import — now records a version, and
  `GET /api/sessions/{id}/summary-versions` lists them newest first; any of them can be
  put back with `POST …/summary-versions/{version_id}/put-back`, which fires what a hand
  edit fires and refuses while a regenerate runs or when the page is out of date. The
  upgrade keeps what already existed: each summarised session's current summary and the
  text every earlier regenerate replaced become its first versions. `sessions.summary`
  is unchanged for players and the bot, and erasing a member leaves versions as it leaves
  summaries (D94).
- **[webapp] A session has a number: "Session 14"** (#760, D86). Every session gets one
  when it is created — per campaign, from 1 — and keeps it: it never changes, and it is
  never reused, so a cancelled session keeps its number and the campaign's sequence
  reads 12, 13, 15. The number is what the tight places now show — the breadcrumb and
  the tab, the Contents under Sessions, the live bar, the bell's rows ("Session 14 is on:
  Mon 22 Sep"), Home's Needs you and campaign cards, and This week's label — while the
  title stays the page heading and stays in the Sessions list, where each row now leads
  with **S14**. The upgrade numbers existing sessions in the order they were made, and
  says it is a reconstruction rather than a record: sessions an import restored at one
  instant are ordered by when they were played. An export carries the numbers and an
  import keeps them; an older export is numbered the way the upgrade would number it.
  Creating sessions at the same moment cannot give two of them one number, and a
  recurring series numbers its occurrences as it makes them without using one up on
  every hourly check. The bot API gains the number too, additively (no contract bump);
  Discord shows it from lane 10.
- **[frontend] A title per page, and the scroll position resets between them** (#796,
  WCAG 2.4.2 Page Titled). `document.title` now changes with the address: every
  signed-in page reads "This week · The Amberwake Accord · Quest Board", built from the
  Contents' own breadcrumb, set once in the frame on every navigation; the dozen pages
  outside it — the front door, sign in, help, privacy, licences & notices, accessibility,
  setting up a server, an invitation, not found — each set their own with a small
  `useDocumentTitle` hook. A title that depends on data still loading shows a sensible
  one meanwhile and never "undefined". Alongside it, a forward navigation now scrolls
  `.book__main` back to the top — or to the element a fragment names — instead of opening
  wherever the last page left the scrollbar; a browser back or forward restores the
  position it was left at. And a reader who both plays in and owns a campaign now reads
  **"You're a player, and you own this campaign."** in the Contents, rather than the
  plain player's line that did not say so (D93, #789).
- **[frontend] Skip to the page, and focus that follows you to the next page** (#780;
  SH-7, `IS-292`, `IS-296`, WCAG 2.4.1). Every signed-in page now starts with a **Skip to
  the page** link — out of sight until the first Tab reaches it, then drawn over the
  app bar — which puts the reader in the page past the bar and the Contents. And after a
  change of page inside the app, focus moves to the new page's heading, so a
  screen-reader user hears where they have arrived rather than nothing: to the section a
  link names if it names one, and to the top of the page while a heading is still
  loading. Not on the first load, not on a jump down the same page, not while a dialog is
  open, not out of a field the page has put you in, and never back to a late heading once
  you have moved on. The keyboard-only journeys now prove both.
- **[webapp] The owner sees Settings even when they only play** (D93, #644): an owner who
  holds the Player role gets Settings in the Contents with the two sections that are
  theirs — Ownership, and Archive, export & delete — and nothing that is the GM's; a GM
  who does not own the campaign no longer sees Ownership there. `GET /api/campaigns` rows
  carry `is_owner`, relative to the caller, as the detail response already did.
- **[webapp] Shortening a retention window says exactly what it would take**
  (#778, #729; `IS-313`, `CA-203`). The confirmation in front of deleting people's
  recorded voices no longer hedges. `GET /api/campaigns/{id}/retention-preview` takes
  the pair a GM has typed and not saved (`audio_mode`, `audio_days`, `transcript_mode`,
  `transcript_months`) and answers with the sessions that would actually lose audio and
  those that would actually lose a transcript — id, title and date — from **the nightly
  sweep's own selection**: `enforce_retention` and the preview now call one function,
  `retention.select_retention_catch`, and a test runs the preview, saves, runs the
  sweep at the same pinned instant and checks they took the same sessions. So "Three
  sessions have audio older than that — Kettlebridge, The assayer's ledger and The
  drowned road" is exact, a session whose audio is already in the bin or whose
  transcript is already gone is not counted, and "nothing goes" is exact too. An
  over-cap pair gets the same 400 and sentence as the PATCH, so Recording, retention &
  AI shows the refusal while the value is still being typed; an instance with no cap
  is unchanged. **Erasing a member's recordings is counted the same way:**
  `GET …/members/{user_id}/recordings` returns `{sessions, recordings, transcripts,
  quotes}` from the erase's own plan (`plan_member_erasure`, which the erase now
  applies rather than deciding as it goes), and the confirmation reads "It cannot be
  undone: it takes Ade's audio from 11 sessions, their lines from 9 transcripts and 2
  quotes attributed to them."
- **[frontend] Settings → Content packs, and Archive, export & delete** (#729, lane 3;
  CAMP-15, CAMP-17, `IS-012`, `IS-199`, D12, D36): the last two of Settings' sections
  that have a server, at `/campaigns/:id/settings/packs` and `…/settings/archive`.
  **Content packs** is built fresh in the design system and leaves
  `components/ContentPacks.jsx` to Admin (lane 9) untouched. Each pack says its state in
  words, what is in it, its licence as a sentence ("No licence given — nothing in this
  pack can be exported") and who loaded it; what a row offers follows its state — a pack
  still loading can only be stopped, one that would not load only removed, one with no
  licence has no Export. Removing asks, saying how many records go. Turning a pack off
  stays an administrator's, with a required reason, and is absent for everyone else. The
  load form keeps the affirmation's words the server's, re-arms on a reworded one, and
  offers **two** choices of who can look things up rather than three that named two
  (`CA-117`); a server failure never reaches the page as it came (`CA-003`). **Archive,
  export & delete** orders the three by what they take away and gives each to whoever the
  endpoint does: export to a GM, archive and delete to the owner (#644), so a GM who is
  not the owner is told whose the rest is and an owner who is not a GM still finds them.
  Delete is the typed tier — Delete stays off until the exact name is typed, and a copy
  can be taken inside the dialog — and the page says what the server does: it goes to the
  bin on Home for 30 days and can be put back, and after that it is gone. **Not built,
  for want of a server** (D36): the wiki's rules (`IS-053`, `IS-088`), giving a pack a
  licence (`IS-315`), cloning a campaign (`IS-224`–`IS-226`) and Foundry (CAMP-16).
- **[frontend] D22's "Leave without saving?"** (#729, lane 3; SH-7, `SH-036`, `IS-371`,
  `IS-296`): the in-app unsaved-changes prompt is a design-system dialog at last, drawn
  once for the whole app, instead of `window.confirm` with two generic buttons. It names
  what is not saved — "Your changes to General are not saved." — with Stay first and
  focused, and Leave without saving; focus goes back where it was when it closes. It now
  asks on a `?tab=` change too, and on a hash that is not a place on the page, but not on
  a jump down the same page (Profile's Contents). Every editor that had the guard keeps
  it, and each now names its edit; the browser's own "Leave site?" on a tab close is
  unchanged (`SH-035`).
- **[frontend] Settings → Discord, and Recording, retention & AI** (#729, lane 3;
  CAMP-12, CAMP-13, `IS-311`, `IS-312`, `IS-313`, `IS-314`, `IS-395`, `EX-038`, D12,
  D24, D25, D36, D67): the fourth and fifth of Settings' nine sections, at
  `/campaigns/:id/settings/discord` and `/campaigns/:id/settings/recording`.
  **Discord is drawn in its failure states, not only working.** A channel ID that is
  not one says which of the three ways it is wrong; a test that cannot run says why and
  stays in the tab order rather than going dead (D36); a test that fails carries the
  bot's own reason ("the bot cannot see that channel", "this webhook does not exist")
  rather than a sentence written in the front end, and a channel test re-reads the
  campaign so the failing-notifications banner elsewhere agrees with the answer beside
  the button (`EX-038`). The webhook is treated as the credential it is: it is never
  drawn, blank on save preserves what is stored, and removing one is its own gesture.
  **A campaign with neither a server nor a webhook now says so** — it has gone quiet,
  and there is no instance-wide fallback to cover for it (D67, `IS-395`).
  **Recording, retention & AI is where D24's cap meets a GM.** The retention form names
  the instance's default *and* its cap, in all three of `IS-312`'s states — using the
  instance's, the campaign's own, and at the cap, which says who can raise it. Keeping
  recordings or transcripts **for good** is offered only where the instance sets no cap,
  so nothing is offered that the server would refuse; an instance that has never set a
  cap behaves exactly as it did. An over-cap value is **refused by the server and the
  refusal is shown**, naming the cap, rather than silently clamped (D24). **Shortening a
  window now asks first** (`IS-313`, D12, #680): the question counts the sessions old
  enough to be caught and names them, leads with the transcripts whenever they are
  involved because they have no bin behind them, offers an export first, and uses the
  destructive button only then — and when nothing is old enough it asks nothing, saves,
  and says why nothing went. **Turning per-campaign AI providers off instance-wide no
  longer makes the panel vanish** (D25, `IS-314`): it says what is stored is kept, is not
  in use, and applies again the moment the switch goes back on — and says so once when it
  does. A provider test names each capability gap rather than counting them, and a side
  using the instance's models has no Test at all, because you cannot test somebody
  else's key.
- **[repo] J6, the journey a player takes to find out what happened** (#726, #729):
  the brief's sixth journey is executable now, and it is lane 3's acceptance gate.
  Priya signs in once and reads her way through a week she missed — the "Previously
  on" recap on This week, the Highlights grouped under the evenings they were said
  in, the story and the timeline, and the wiki — on a desktop, on an emulated
  Pixel 7 and with no pointer at all, with an axe scan on every page. It mutates nothing: what it reads is seeded as scenery, because the
  three projects share one database and run one after another. The seed gained a
  second played session (one group is always correctly grouped, so grouping and
  ordering are not testable against one), two recaps, four approved highlights, a
  milestone and a wiki entry carrying four timeline events — **two of which are
  seeded so that they can be absent**: a `gm` event and a `player_private` one, which
  the journey proves a player is handed neither on the page nor in the answer behind
  it. The shell's Contents gained a fixture of its own (`openContents`, `goVia`),
  since it is a rail on a desktop and a sheet behind a button on a phone and every
  lane from here on has to walk it.
- **[frontend] The session form, and the recurring series** (#729, lane 3; CAMP-3,
  CAMP-4, `CA-123`, `CA-131`, `CA-137`, `IS-368`, D20): the thing a GM does more than
  anything else, and the rule that saves them doing it. **New session is a page now**,
  at `/campaigns/:id/sessions/new`, not a panel that unfolded in the middle of the
  campaign page — which is what makes Cancel the way back, and why the sessions list no
  longer carries a "+ New session / Cancel" toggle. The same page edits one at
  `/sessions/:id/edit`. The three ways of deciding a time are named for what the GM is
  deciding — *let them vote*, *I know the time*, *pencil it in* — rather than for the
  words the wire uses, each vote row is a day and three small choices rather than a box
  to type a time into, and a row says who has said they cannot make it, as a nudge and
  not a block. **The recurring switch now lives inside the mode it applies to:** today's
  form keeps a hidden flag that changing the mode clears without saying so, so a GM could
  set up a series, change their mind about one thing, and lose the series; here leaving
  "I know the time" takes the whole block away in front of them and there is nothing left
  to clear behind their back (`CA-131`). A campaign with no timezone says so on the row
  and offers the fix, because without one the form cannot mean anything by "8 PM"; a time
  set before the picker offered quarter hours is **kept** and explained rather than
  silently rounded.
  A **recurring series is managed where its sessions are** (`IS-368`) — a card at the top
  of the Sessions list and one line under the title of any session it made — and nowhere
  else: it is not a thing anybody goes to look at, it is the reason the next two evenings
  are already on the board. It says what it does in one line, a row it made says which
  rule put it there, and a GM changing the rule is asked **which sessions that reaches**,
  with each choice naming them — the occurrences somebody moved by hand are exactly the
  ones the server will not touch, and nothing else on the page could say so. Stopping one
  asks first and says what happens to the evenings it already made; a stopped series stays
  listed, marked, until the last of them is past. A player sees the sessions and never the
  machine, and with no series at all the row hint goes too rather than leaving "every other
  Monday" on a list nothing recurs on (D20).
  **Two clock rules, and they are not the same rule.** A session's time is an instant and
  is printed in the reader's own zone with its abbreviation (D17). A recurrence rule is
  not an instant: it is a wall clock in a named zone — "8:00 PM, in the campaign's time,
  CDT, whatever the clocks do" — so it is written to and read from the server as a wall
  clock and never converted, because a series stored as an instant would drift an hour
  twice a year (`CA-137`).
  What the drawing shows and this does not: the edit form's **"In the story, from / to"**,
  which no column, field or catalogue row exists for, so the boxes would save nowhere; and
  **`{n}` in a series' title template**, because the template is copied to each session
  verbatim and a session has no number to substitute (#760 is lane 4's) — so the field
  says what it does instead of promising a placeholder that would come out as itself.
- **[frontend] Settings, and its first three sections** (#729, lane 3; CAMP-9, CAMP-10,
  CAMP-11, `IS-199`, `IS-310`, D5, D21, D22, D23, D26, D45, D57): a campaign's settings
  are a cupboard with one door and a page per section, at `/campaigns/:id/settings`.
  **The index says whose each section is** before you press rather than after, and a
  section this reader may not open is *absent* rather than greyed — so a GM who does not
  own the campaign has no Ownership row and a player has no door to Settings at all
  (D45 moved what a member reads of a campaign onto This week). **Each section keeps its
  own address**, which is what makes it linkable, makes Back work, and makes the
  unsaved-changes prompt fire at all — it only triggers on a change of path, so nine
  sections built as tabs of one page would lose an edit with the guard sitting right
  there. The Contents opens into the sections while you are in one, on the phone's sheet
  as well as the desktop rail, and a section carries its own "‹ Settings" bar on a screen
  too narrow to have a rail on it. **General** is the name, the game, what it is about,
  the table's timezone — which is the zone a session is *set* in, not the zone anything
  is shown in (D17) — up to four reminders, the fewest players worth playing with and
  when a time vote closes; plus the registry-match nudge that was missing, the
  blank-timezone warning that was missing, and the stat-conversion list D5 put on this
  page. **Invites & joining** manages the set of links — their expiry, their use limit,
  copying one, and the two tiers of taking one away: revoking a link somebody may be
  holding states the consequence and waits, removing a row that already does nothing
  asks nothing and says what it did (D12) — with the count of people waiting for
  approval beside the toggle that fills that queue, because the queue itself is on
  another page. **Ownership** says who owns the campaign and who runs the table in the
  same breath, because they are different things and the owner may be a plain player;
  a campaign with no GM is a legitimate state and nothing here guards against it (#644).
  Two things the drawing shows are **not** built, for want of a server that allows them:
  an invite link that **never** expires (`expires_in_days` is required and capped at 30
  days) and an **Undo** on removing a dead link (revoking has no inverse). Four sections
  — Wiki, Content packs, Foundry, and Archive, export & delete — are settled in the
  index's list but not yet built, and so are neither linked nor routed.
- **[webapp] Members & characters** (#729, lane 3; CAMP-8, D56, D57, D20, `IS-200`,
  `IS-230`, `IS-382`, `IS-383`): the campaign's people, as a page every member opens
  rather than a panel only the GM could reach (#656). `/campaigns/:id/members`, with an
  entry in the Contents. A row is a person — their name, their own pronouns, their role,
  the owner's mark — and their characters hang under it with *their* pronouns, because
  the two are different facts about different people and this is the page where
  confusing them costs the most (#653). Adding somebody by name says what it can find
  before anything is typed, because the instance decides whether that is anyone on the
  server or only people you have played with, and that changes what "no account found"
  means (D56); when nobody is found it offers the invite link instead, which is the one
  thing the search can never reach. **The owner can step down as GM and keep the
  campaign** — but only while somebody else is GM, and with no other GM the control is
  absent rather than greyed on their own row on every visit (D57). Nothing guards the
  *last* GM: a campaign with no GM is a legitimate state, so the last GM may leave and
  the owner may take the role away (#644). Erasing a member's recordings is D12's
  typed-name tier and says what it reaches before it asks. Roles, characters, the wiki
  link a GM sets on somebody else's character, imported members waiting for an account,
  and leaving are all here, each control inline on the row it affects, and one banner at
  the top says what did not happen when something fails. `GET /campaigns/{id}/members`
  now carries each member's **own** pronouns (`IS-230`), which nothing on the wire had —
  the page had only the character's to print, which is exactly the mistake it exists to
  prevent. What the drawing shows and this does not: **the Foundry panel** (`IS-272` to
  `IS-275` — an actor looked up by name, its AC/HP/Perception, "Synced 2 hours ago",
  Refresh), because nothing in the backend fetches a Foundry actor and D36 says a target
  is drawn only when it can work; a character's class and level, which is nowhere on the
  wire; and the counts inside the erase confirmation ("named in four approved
  summaries"), which are not either. The old campaign page (`/campaigns/:id`) is
  untouched, member list and all — it is the holding pen for the parts of itself this
  lane has not replaced yet, and it goes with the last of them.
- **[frontend] This week, and the sessions list** (#729, lane 3; CAMP-1, CAMP-2):
  the two pages a campaign is actually used through, rebuilt in the new shell.
  `/campaigns/:id` is **This week** now — the address does not change, only what
  is read there: when the session is, who is coming, and what still needs doing,
  in that order and in one request (`GET /api/campaigns/{id}/this-week`). The
  tally, the member count and your own answer are read off the roster rather
  than asked for again, so they cannot disagree with it; the time is printed
  once, **in the reader's own zone and always carrying its abbreviation**, with
  a line reconciling it to the table's — "the table calls this Monday's session"
  — only when the two fall on different days (D17). Not
  answering is drawn differently from saying no, and a roster row carries the
  *character's* pronouns for a player and the *person's* for whoever runs the
  table (`IS-231`). Once the session starts, the answer buttons, the roster, the
  prep row and the calendar all go. A campaign with nothing scheduled becomes
  the four-item getting-started checklist (`CA-010`–`CA-015`), an archived one
  keeps its page and says who can bring it back, and every member reads the
  campaign's name, system and description at the foot of the column (D45).
  The sessions list is a page of its own at `/campaigns/:id/sessions`, with the
  three tabs, a row per status, the GM's per-row actions and the merge-notes
  modal — and a **filter** rather than a second search box, because searching a
  campaign is the app bar's (D16). There is no session numbering: a row is its
  title (#760). What lane 3 has not reached yet — members and characters, the
  nine settings sections, the new-session form and the milestone timeline — is
  still one page, now at `/campaigns/:id/manage` and in the Contents as
  "Members & settings" until its own PRs split it up.
- **[frontend] The campaign's three reading surfaces** (#729, lane 3; CAMP-5, CAMP-6,
  CAMP-7, D14, D47): Highlights, Storyline and Analytics, rebuilt in the new frame.
  **Storyline is D47's reduction made real** — it was four things (a generated story,
  milestones on a rail, a journal of everyone's notes, and a Wiki tab), and it is two:
  the story, and the timeline. The journal has gone; each session keeps its own notes
  (D30). The wiki pieces stay with the wiki, so the page that used to be both is split
  in two: `WikiFront.jsx` keeps the wiki's landing at the unchanged `/campaigns/:id/wiki`
  until lane 8 rebuilds it, and Storyline has an address of its own
  (`/campaigns/:id/storyline`) and an entry in the Contents. The timeline is sessions,
  milestones and the wiki's own events on one line each, filterable in the browser over
  one read (`GET /campaigns/{id}/timeline`), with a milestone's Edit and Remove drawn
  only where the server's `editable` says they would work (D36) — so a generated NPC
  reappearance and every wiki line are read-only without the page deciding that for
  itself. Removing one is D12's lightest tier: it happens, and an Undo sits where it
  happened. The story keeps the distinction it is most likely to lose: a **missing**
  story is "No story yet" in one of three wordings, and any other failure is an error
  that says so with a way to try again. **Analytics** follows D14 — a player reads the
  campaign-wide numbers and their own line, and the whole table and the public share
  link are the GM's — and every rate prints the percentage *and* the fraction it came
  from, so the colour band is never the only thing saying it (IS-295). **Highlights**
  groups the lines under the session they were said in, with that session's own date
  rather than the day the quote was kept, and builds the speaker filter's choices from
  the unfiltered answer so they never shrink as it filters. No page invents a session
  number (#760): where the drawing reads "S13" or "after Session 13", the build reads
  the session's title. Two things the drawing shows are **not** built, for want of a
  server that reports them: Analytics' "3 h 38 m a session, on average" (there is no
  average session length in `GET /campaigns/{id}/analytics`), and the Highlights count
  on the Contents entry.
- **[frontend] Setting up a new server** (#728, lane 2; PUB-8, `IS-251`–`IS-258`, D70):
  a self-hoster who has just brought Quest Board up now has somewhere to be taken.
  `/setup` walks the seven screens the drawing draws — you, backups, the key, what
  is kept, the models, Discord, and Ready — **and every one of them can be skipped**,
  with every skip remembered and listed afterwards in Admin rather than nagged
  about. That is D70, and it is the whole shape of the surface: `finish` never
  refuses because something is outstanding, Ready is reachable from any step, and
  the reminder in Admin is a banner with a way back to the step, not a gate.
  Each step is its own address (`/setup?step=backups`), so the back button works,
  the strip is a row of links back to a step already walked, and Admin's list can
  point at the one thing it is about; the outcome of a step is recorded as the
  person leaves it, so a closed tab costs nothing. An administrator whose setup
  state is untouched *and* who has no campaign, none archived and nothing binned
  is offered the wizard once from Home — both halves, because the first on its own
  is true of every instance that predates the feature. Two things the drawing shows
  are deliberately not built: **the key step shows no key material** — it says
  where `SECRET_KEY` lives, says that a backup restored without it cannot read the
  bot token, the AI keys or the mail password, and confirms from `secrets-health`
  that what is stored can still be read, naming anything that cannot — and **the
  backup step reads the archive back rather than restoring it**, saying so in as
  many words and drawing the off-host "no local copy" answer honestly (#753)
  instead of hiding it.
- **[frontend] The invitation, the shared analytics page and Help** (#728, lane 2):
  the three public pages a stranger is most likely to meet, rebuilt in that frame.
  **The invitation** (`/join/<code>`) now says what the campaign plays, how many are
  in it and who invited you on one line, and — where the campaign records its
  sessions — says so **before** anyone joins rather than after (`IS-196`); the
  consent was always standing, what was missing was that a newcomer found out
  afterwards. A link that no longer works is a full-page stop in the world's voice
  (D65) — *This invitation has run its course* — with the one line that covers all
  five reasons and, new, the sentence saying why it says no more: otherwise anyone
  could try codes and learn which ones are real. **The shared analytics page**
  (`/analytics/share/<token>`) reads as sentences rather than a dashboard: four
  counts, how often they play, and who was there as a real table whose every rate
  carries its percentage *and* its fraction, so the colour band is never the only
  thing saying it, and the rate nobody has says "never asked" in words instead of a
  grey dash. Its wordmark points at `/`, which until this lane was not a route and
  bounced a stranger holding a share link to a sign-in page for an account they have
  not got; a failure to load is a banner with a way to try again rather than a line
  of red text in an empty page. **Help** lists both guides with their sections, read
  out of the guides' own markdown so an edited guide cannot leave a stale copy of
  itself on the page in front of it, and says in one line that the administrator's
  guide is not in the app but in the project's wiki (`IS-390`). A guide that does
  not exist is the index saying so, not an error.
- **[frontend] The full-page stops, and the four written pages** (#728, lane 2).
  **There is a 404 now** (`SH-009`): an address that does not exist says so,
  instead of the catch-all redirect to `/dashboard` that made a mistyped link and
  a session that had run out look identical — both bounced through Home to the
  sign-in page. A signed-in person who mistypes reads it too, rather than being
  silently sent to Home; a signed-out one is pointed at the front door rather
  than at a sign-in page for an account they have not got. **The two crash
  screens** say what happened in the world's voice, what is safe — *nothing you
  were doing is lost; it is still on the server* — and keep the stack behind a
  fold, where it belongs: one for a page that could not be shown (`SH-010`), one
  for a Quest Board that could not start (`SH-012`). **A deploy that lands while
  a tab is open says so** (`SH-013`) rather than blanking and coming back by
  itself. The waits stay plain (`SH-011`, `SH-030`) — D65 gives the world's voice
  to stops only — and the session check now says which wait it is.
  **Accessibility** (`/accessibility`, PUB-10, D4) states the target, WCAG 2.2
  AA, what is done, and the **known gaps**: the board at the table, the map and
  long transcripts, because a statement claiming nothing is wrong is worth
  nothing. **Privacy** (`/privacy`, PUB-12, D63) is the standard text every
  server starts from, the administrator's own words above it when they have
  written any, and — the point of it — **the retention lines read from this
  server's settings rather than typed** (`IS-387`), so the page cannot go on
  describing a policy the server stopped following. It states that recording is
  standing consent by joining a campaign, and adds no gate.
  **Licences & notices** (`/licences`, PUB-6, D64) lists **nothing** this server
  has loaded — what a table plays with could give its campaign away — and says
  the three things that are true of every server: Quest Board packages no game
  rules, groups add content they are licensed to use, and a rightsholder can ask
  for something of theirs to be removed, at the published address or, when
  nobody has published one, at whoever runs the server (`IS-388`). The footer
  finally has its six doors on every page, signed in and out.

- **[frontend] The public frame, the front door and sign in** (#728, lane 2): `/` is a
  page now. It was not a route at all — the catch-all sent whoever typed the bare
  address to `/dashboard`, which bounced them to a sign-in button for an account they
  have not got — and it is **the front door** (D62): what Quest Board is, how a night
  runs, what you get, a few live numbers from this server, and who runs it. The numbers
  are the server's and never a campaign's or a person's; About this server can turn them
  off, and off means the block is not drawn rather than three noughts, which is also what
  a server too new to have any says in words. A server that has not said how to reach
  whoever runs it says that instead of nothing. **Sign in** is a page behind it: the
  tagline has moved to the front door, and what the page adds is the reason you are
  here — *Your session ran out*, or *Your account is gone* after you delete it, where
  both used to land on the page a first-time visitor sees with nothing said.
  **Sign-in failed** opens in the world's voice — *The gate stayed shut* — then gives
  the provider's own words and one way back (D65). All three are built out of the
  design system, inside a new public frame (`src/shell/PublicPage.jsx`) that is the
  head, the page and the footer and nothing else: a signed-out visitor has no Contents,
  no bell, no search and no live bar. Its footer carries only the doors that exist —
  Accessibility, Privacy and Licences & notices arrive with their own pages later in
  this lane.
- **[webapp] A new server remembers how it was set up** (#728, lane 2, #439): nothing until
  now recorded that an instance had been set up at all — the first account quietly becomes an
  administrator at first sign-in and that is the whole of it. `GET /api/setup/state`,
  `POST /api/setup/steps/{step}` and `POST /api/setup/finish` keep the seven steps' record:
  what was done, and **what was skipped**, which is the point of it (D70 — an unfinished setup
  **reminds, and never blocks**, so the skipped steps wait as a list in Admin rather than as a
  banner that nags). Doing a step you had skipped clears it, because a list that cannot empty
  is a nag rather than a reminder, and finishing never refuses over a skipped step. The steps
  themselves write through the admin endpoints that already existed — retention, backups, the
  bot, the two model tests — rather than a second set with a second set of rules to keep in
  step. Admin only, and no migration: the state is a key in the existing settings store.

- **[webapp] A backup can be read back** (#728, lane 2, `IS-252`): `POST /api/admin/backup/verify`
  takes the newest backup — or one named by id — and runs `pg_restore --list` over the archive,
  answering with how many entries it found, how big it is and when it was taken. It catches the
  failures that actually happen: a truncated file, an archive this server's `pg_restore` cannot
  read (#429's problem from the other side), a destination that silently wrote nothing. **It
  reads the archive rather than restoring it** — a real restore needs a scratch database and
  belongs with the backup feature — so it says "read it back" and claims no more than it does.
  A backup already shipped off-host reports honestly that it has no local copy to read, which
  is #753.

- **[webapp] What the public pages read** (#728, lane 2): the front door, the privacy page
  and the licences page are about the **server**, and until now nothing said anything about
  a server without a session. Two public endpoints do. `GET /public/site` — who runs this
  instance, how to reach them, their own line about it, and the three numbers D62 settled
  (campaigns running, sessions played, running since), which About this server can turn off.
  `GET /public/policies` — the administrator's own words, the notices address, and **the
  retention settings read live rather than repeated**, so the privacy page cannot drift from
  the thing it describes on the day that thing changes. The numbers are aggregates, counted
  at most once a minute, and nothing public names a campaign or a person (D64). An
  invitation now also says which game a table plays and, where it records its sessions, says
  so **before** anyone joins rather than after (`IS-196`).

- **[frontend] Home, New campaign, Join and the put-away fold** (#727, lane 1):
  `/dashboard` is **Home** now — the first page of the redesign built out of the
  component library, and the end of `Dashboard.jsx` and `NeedsYou.jsx`. The address is
  unchanged, because paths are contracts; what a person reads is not. **Needs you** is
  still absent entirely when nothing is waiting, and now says so in words when it
  cannot be loaded instead of vanishing without one, while the campaigns below it carry
  on. Each campaign is a card that says what is happening **this week** — the next
  session with a countdown that ticks and is a link, "being played now" with a way to
  the table, or "voting on a time, 4 options" — what happened **last time**, and the
  first line of that session's recap. A fresh campaign says "Nothing scheduled yet" and
  offers the two things it actually needs next. **Join** is a small form in place on
  Home that takes a pasted link as readily as a code, and says which of joined, asked
  to join, or already a member happened, by name. Archived and binned campaigns fold at
  the foot — "1 archived · 1 in the bin", absent when there are none, open when they
  are all there is — with the bin counting down to the clear-out and naming the owner
  where Restore is not yours to press. **New campaign** is a page of its own at
  `/campaigns/new` that opens on a choice (D46): from nothing, from a template, a
  one-shot, or a file to import. And **one star, one wish** asks once, the day after a
  session, and is gone tomorrow either way.
- **[backend] `GET /api/me/home`** (#727, lane 1): everything Home draws about your
  campaigns, in one read — the active ones with this week and last time, the archived
  ones, and the bin. It replaces the campaign list plus a next-session request per
  campaign plus the trash: N+2 round trips that still could not answer "is it being
  played right now?" or "is there a vote open?", because next-session only ever spoke
  about confirmed sessions. Membership is the whole of the permission, the bin is
  listed to every member who was in it rather than only to its owner — a player whose
  campaign vanished is owed the name of who can bring it back — and `can_restore` and
  `can_unarchive` say where the buttons can actually work.
- **[frontend] You: Profile in sections, Notifications as a grid, Plan & billing on a
  hosted instance** (#727, lane 1): Profile was four panels in two columns under a
  "Back to Dashboard" header of its own — the only page in the app that drew a second
  app bar. It is one document of six sections now (IS-366, D21), listed in the
  Contents while you are on it with the one you are reading marked, and each section
  saves on its own so a failure in one leaves the other two with their typed text
  where it is (D22). Pronouns are there at last (IS-229, #653), with she/her, he/him
  and they/them as chips that fill the field rather than a list to be picked from.
  The delete-account dialog is D12's typed tier and counts the campaigns it would
  take you out of; an owner is sent to hand each one on rather than told no.
  **Notifications is a grid** (D48, HOME-6): a row per kind of news, a column per way
  of hearing about it, and a column **only where it can work** — no mail on this
  instance, no Email column; Discord not linked and verified, no Discord DM column
  and a line saying where that is fixed. In-app is always on, because the bell is the
  record. It is a section of Profile and a page of its own, and the two are one
  component. **Plan & billing** (HOME-7, D49) is drawn for the first time, and is
  reachable only where `/api/me/plan` says there is something to pay: on a
  self-hosted Quest Board — which is every instance today — the account menu's row,
  the Contents entry and the page itself are simply not there. Quest Board never sees
  a card: buying credits and a first slot are a real navigation to the payment
  provider's own page, and invoices and a failed payment are dealt with there.
- **[backend] The recaps category, calendar invites in the grid, and the entitlements
  read** (#727, #642 phase 1): the notification grid gains a `recaps` row — the
  post-session write-up, which had been living inside `sessions` because the older
  `recap_email_opt_in` column had nowhere else to go. Migration `b8c9d0e1f2a3` moves
  every carried-over row into it and **nobody's mail changes**: each such row *was*
  the recap opt-in under its old name, and it still means that. `summary_ready` moves
  with it, out of `wiki`. Calendar invites join the grid as its mail-only row
  (`calendar_invites` in the settings payload, `null` where the instance sends no
  mail), so Profile's two old toggles are both gone from it. **Discord DM is not
  offered at all yet**, and says so: nothing delivers one until lane 10 builds the
  bot's DM path, and a switch that does nothing is worse than no switch, because it
  reads as a setting somebody made (D36). One set in `notification_settings_service`
  reports the channel unavailable *and* makes the delivery task skip it, so no
  idempotency row is ever spent on a message nothing sends; taking the channel out
  of that set turns both back on together, and the bot-configured and link-verified
  checks waiting behind it are already tested. New: `GET /api/me/plan`
  (`{"hosted": false}` everywhere today) with
  `POST`/`DELETE /api/me/plan/slots` and `POST /api/me/plan/credits/checkout`, all
  three answering `501` on a self-hosted instance, behind one entitlements interface
  whose self-hosted provider says "unlimited, nothing to pay". Every price is read
  from one instance setting (D71) and typed nowhere.
- **[backend] Templates, the one-shot preset and the star-and-wish prompt** (#727, lane 1):
  New campaign now opens on a choice, and two of its answers reach the server.
  `POST /api/campaigns` takes a `template` — `weekly` (a reminder the day before and
  two hours before), `biweekly_vote` (each session starts as a vote, and the vote
  closes itself after a couple of days), or `{"from_campaign_id": …}`, "the setup of
  one of yours". That last one copies **settings only** — nineteen named columns,
  listed in `docs/API.md` and in `campaign_service.SETTINGS_COPIED_FROM_TEMPLATE` —
  and pointedly not the name, the story, the people, or anything that is a
  credential: not the webhook, not the Discord ids, not the share token, not the
  campaign's AI keys. It is refused for a campaign the caller neither runs nor owns.
  A template never creates the recurring series either, even the weekly one: a series
  needs a day and a time the form does not ask for, and inventing "Thursdays at 8"
  would be a guess a GM then has to undo. `one_shot` is the other preset — one
  session, trimmed reminders, no running journal — and it **creates the session there
  and then**, pencilled in: at the time given, or with no time at all and what the
  person typed kept verbatim ("When, roughly: Sat 4 Oct, afternoon"), because a
  free-text date is not a date and a guessed timestamp would put a reminder on the
  calendar for a moment nobody chose.
  Also **one star, one wish** (IS-213): `GET /api/me/star-wish` offers the day-after
  prompt for one recently completed session, `POST /api/sessions/{id}/feedback` and
  `…/feedback/dismiss` answer or decline it, and `GET /api/sessions/{id}/feedback`
  is the GM's read. It is asked **once** and never chased — 36 hours, one row per
  person per session, and a decline is *stored* precisely so the card does not come
  back. A GM is asked nothing about their own session, and the GM's read carries no
  name unless the person put one there.
- **[backend] Every setting `POST /api/campaigns` accepts is now applied** (#743):
  `CampaignCreate` declared `guild_id`, `notification_channel_id`,
  `vote_notification_mode`, `vote_auto_close_hours`, `recap_email_enabled`,
  `journal_entry_enabled`, `narrative_style` and `transcription_language`, validated
  each one on the way in — and then built the campaign from six fields and dropped
  the other eight without a word, so a GM who set the notification channel on the
  create form watched it vanish and had to set it again in Settings. They are
  honoured rather than removed: the validators were already there and are already the
  same code `PATCH` runs.
- **[backend] Notifications, campaign search and the live endpoint** (#727, #655, lane 1):
  Quest Board could already tell people things, but only through Discord — every bot
  message returns early without a guild, so a table that never connected one heard
  nothing at all. There is now a record of what happened, per person: a `notifications`
  store, `/api/me/notifications` with an unread count the shell can poll, mark-read and
  mark-all-read, and a settings grid of four categories against the channels this
  instance can actually use, with a per-campaign mute that keeps the history and stops
  the noise. Twelve kinds are defined and ten of them fire today — a session scheduled,
  confirmed or cancelled, a vote opened or its slate changed, a transcript to review, a
  recap ready, wiki suggestions waiting, somebody joining, and an ownership offer made
  or answered. **Nobody's current email changes**: the one per-user email opt-in Quest
  Board had is carried over as the `(sessions, email)` cell of the grid, the recap email
  reads that cell through one helper, and the migration writes an explicit row for
  everyone who had opted in. Email is off by default everywhere else, Discord DMs are
  listed but not delivered yet, and an email is only ever a short line and a link —
  never a summary, a transcript or a suggestion.
  The sentence a person reads is built **at read time with their own permissions**, so a
  notification about a campaign they have since left reads "No longer available" rather
  than leaking the title it had. Also: `GET /api/campaigns/{id}/search-all`, one search
  box over sessions, the people at the table and their characters, the wiki and the
  loaded rules, each queried through the same permissions its own page uses, with
  transcripts opt-in and GM-only; `GET /api/campaigns/{id}/live`, what is being played
  and whether the bot is recording — `recording`, `stale` when the bot stopped saying so
  mid-recording, or `none` — read from cache so it is cheap to poll; `users.pronouns` on
  `GET`/`PATCH /api/me` (#653); and `GET /api/meta` for the footer.
- **[frontend] The new shell around every page** (#727, lane 1): `src/shell/AppFrame.jsx`
  replaces `App.jsx`'s `AppLayout`, so every signed-in route — `/dashboard`, a campaign, a
  session, `/profile`, `/admin` — now renders inside the redesign's frame: the app bar with
  where you are, the campaign search box, the bell and the identity disc; the Contents as a
  rail and, on a phone, as the sheet that also carries the account menu; the live-session bar
  when a session is in progress; and the footer with the version. The Contents lists **only
  the pages that exist** (the build plan's rollout rule, §2) — Sessions, Highlights,
  Analytics, the wiki's front page, and Prep and Suggested wiki updates for a GM — with the
  rest named in comments against the lane that builds them. Route paths are unchanged, and
  **the old pages are unchanged inside it**: the design system's type rules stay scoped to
  `.qb`, which the frame puts on each chrome piece and never on the element a page renders in
  (`AppShell` dropped the class for the same reason). Everything the frame asks the server for
  is optional — the campaign list, the attention count, `/api/me/notifications`,
  `/api/campaigns/{id}/live`, `/api/campaigns/{id}/search-all` and `/api/meta`, the last four
  landing in their own PR — so a failure means that piece is not drawn rather than a banner on
  every screen. The theme is three choices now (`light`/`dark`/**`auto`**, which follows the
  OS live), and **the redesign's vocabulary lands** (brief §5): "Dashboard" is **Home**,
  "Session Shelf" is **The shelf**, "Beat Planner" is **Beats**, the `session_prep` tool is
  **The plan**, "Session Prep" as a place is **Prep**, "Campaign Journal" is **Session notes**,
  a "journal entry" is a **Recap**, "Campaign storyline" is **Storyline**, and "campaign lore"
  is the campaign wiki — with the rest of the redesign's names written down in
  `vocabulary.js` ready for the lanes that use them. `NavBar` is gone.
- **[frontend] The design system's shell** (#364, lane 0, third PR): `AppShell` and `Book` (the
  frame; the Book owns the `<main>`), `AppBar` (one markup — the kit's container query on the
  `.app` root makes it the phone bar, so there is no `phone` prop), `Contents` (the rail) and
  `ContentsSheet` (the phone's sheet, with the You group), `Footer`, `LiveBar` (SH-6's three
  states, each in its own words), `Banners` (SH-8: one at a time, worst first, the rest named
  behind a fold), `AccountMenu`, `Bell` (a `role="dialog"` panel: its head and foot have
  controls of their own), and `Search` (SH-9: results grouped by kind with the query marked,
  D16's transcript switch, CA-095's second letter, "All N in Sessions"). Thirty-five components
  and 160 states on `/design`, 1,127 tests; `/design` takes `?only=<component>` for a headless
  render of one at a time, and the render check caught a link drawn as a primary button losing
  its label to the page's link colour (fixed in `Button.css`). Nothing in the app uses the
  library yet.
- **[frontend] The design system's controls, content and overlays** (#364, lane 0, second
  PR): `Field`, `Select`, `Textarea`, `Toggle`, `Chip` and `ChipButton`, `Segmented`, `Tabs`,
  `InlineError`, `AudiencePicker` (#593's five audiences as one control), `DateTime` (the
  structured picker, a wall clock in the campaign's own time), `Card` and `Panel`, `List` and
  `ListRow`, `Label`, `Meter`, `Fold`, `PersonDisc` and `Person`, `Doc`, `Section`, `KV`,
  `StatRow`, `Table` (with a roll-table variant), `SaveState` (D40's four states), `Menu` with
  `MenuGroup` and `MenuItem` (keyboard-complete), and `useOnClickOutside`. Every one with its
  states on `/design` (26 components, 138 states) and a test (1,041 in all). The modal's typed
  name now uses `Field`.
- **[frontend] The design system's foundation** (#364, lane 0 of the v4.5.0 build):
  `src/ui/` with Lapis Table's tokens (light and dark, read by Tailwind through
  `@theme inline`), dark mode by `data-mode` on `<html>` (the old `dark` class kept in
  step until the last old page goes), self-hosted Figtree, Unbounded and Alegreya, the
  sixty-seven icons as one `Icon` component generated from the prototype's set, and the
  first components with every state and a test: `Button` (busy; a disabled control says
  why), `Banner`, `Stop` (D65), `Busy`, `Modal` (D12's tiers on `<dialog>`),
  `SectionBoundary`, `Target` (D36), `useAsync`, `useLeaveGuard` (D22). `/design`, in the
  dev build only, renders every component in every state in both themes and Table mode,
  and its test fails if any state throws. `eslint-plugin-jsx-a11y` runs at error on the
  library and at warn on the pages not yet rebuilt (WCAG 2.2 AA, #367). Nothing in the
  app uses the library yet.
- **[repo] The v4.5.0 build plan** (#366): `docs/design/v4.5.0-build-plan.md` — the rollout
  rule (page by page inside the new shell, no flags, main deployable after every PR, the dev
  server as the staging), lane 0's technical design (the kit's tokens through Tailwind's
  `@theme`, dark mode by `data-mode`, the component list and the rules as code, what happens
  to each of today's 20 pages and 39 components, a `/design` page instead of Storybook), the
  seven journeys as a Playwright suite run on desktop, phone and keyboard-only with an axe
  scan, WCAG 2.2 AA as the standard, and one issue per lane (#726 to #737). The brief's lanes
  table names the issues; #362 and #365 closed as done and superseded.
- **[repo] Every lane has a coverage script, and the brief carries lane 9** (#361, #659):
  `coverage/lane1b.py`, `lane2c.py` and `lane5.py` written and run for the three lanes that
  never had one — 26 placements found counted without a still (7, 3 and 16) and drawn, mostly
  empty, busy and failed states, plus the star-and-wish prompt on Home, calendar invites as a
  row of the grid, a plan with no slots, the milestone edit in full, sessions in the last 30
  days, an article picker inside a tool, and Planning for a campaign just started. The brief
  gains a seventh journey, the sheet's words, §7.11 with D74 to D85, and the sheet's
  components in §8; lane 9 leaves its open list.
- **[repo] Lane 9, stat blocks and character sheets, researched and drawn** (#659, D73):
  `docs/design/character-sheets-spec.md` pins the shape — a sheet is its own document computed
  from a definition that is data in a pack, two per system, with per-field visibility, the
  system's own creation steps, entries from the loaded content with provenance, declarative
  modifiers, prose left on the page, Foundry both ways, versioned definitions and the block as
  the card's face at the table — and `tools/feedback-site/static/prototype/lane9.html` draws it
  inside Quest Board. D74 to D85 proposed; `IS-404` to `IS-436` placed on WIKI-19 with seams on
  WIKI-3, WIKI-7, TABLE-1, PREP-2, WIKI-15, ADMIN-11 and CAMP-8; `coverage/lane9.py` added.
  Reviewed by the owner the same day: levelling up added to the sheet (`IS-437`), every
  derivation shown once with its components beneath, rolling during play left to Foundry
  (D85 amended); Q11 to Q14 yes, so D74 to D85 are decided.
- **[repo] The redesign brief** (#361, #659): `docs/design/v4.5.0-brief.md` — the lifecycle,
  the six journeys as the acceptance bar, the constraints, what must survive, the settled
  vocabulary, Book & Table in Lapis Table, every decision D1 to D73 by area, what the
  design system must provide (#364), and the build lanes in order with the server changes
  each needs (#366). Written for whoever builds it; the catalogue's decisions table stays
  the authority.
- **[repo] The owner's ten answers and his review of lanes 5 and 6 are recorded and
  drawn** (#659): D68 to D73 — a server owner; History for anyone who may edit; an
  unfinished setup reminds, never blocks; every price an instance setting in Admin →
  Plans & entitlements; two pages with one name go Wikipedia's way, with a
  disambiguation page; and stat blocks become a full, system-specific character sheet
  with a lane of their own (lane 9, research first). Licences & notices is reworded to be
  simple rather than defensive, the new-thread form says "Message", every proposal made
  while drawing is accepted, and the tracker on the prototype index shows nothing open.
- **[repo] The redesign mockups take the owner's first review of lanes 1c, 7 and 8**
  (#659). Six decisions are recorded, D62 to D67: signed out, `/` is a public
  **front door** about Quest Board with a few live numbers from the server; Help,
  Accessibility, a **privacy policy** and how to reach whoever runs the server are
  public, with the administrator's guide kept in the project's wiki and a new
  **About this server** section in Admin; Licences & notices names nothing a server
  has loaded; full-page **errors open in the world's voice** and then say the plain
  thing; a written rule for how Quest Board talks; and **instance-wide Discord never
  posts** — the fallback webhook and the test message go. Also: Users' padding,
  IS-081 answered (uploaded images are not in the scheduled backup, and Backup now
  says so), a proposed server owner for the owner to judge, and a **review tracker**
  on the prototype index with one clear question per open point.
- **[webapp] Every campaign now has an owner, and GMs can be appointed and can
  step down** (#644). "GM" used to mean both *runs the game* and *is
  responsible for the campaign*, which left nobody able to make someone a GM, a
  GM who quit the group stuck in it, and account deletion telling a sole GM to
  "transfer GM" with no way to. The **owner** is now a property of the campaign,
  marked **Owner** in the member list. They can be a GM or a player — the
  person who organises the group can own it — and owning shows them nothing a
  player cannot see: no prep notes, GM notes or GM transcript views. The owner
  sets roles with **Make GM** / **Remove GM**, themselves included, and hands
  the campaign on with **Transfer ownership…**: the other member sees the offer
  on the campaign page and has seven days to **Accept** or **Decline**, and
  nothing changes until they accept. The owner, like a GM, can manage invites
  and approve join requests. An instance administrator can reassign ownership
  to another member when an owner has disappeared (API only for now,
  `PUT /api/admin/campaigns/{id}/owner`).
- **[repo] Lane 4 of the redesign mockups: at the table** (#659).
  `/feedback/prototype/lane4` draws Table mode — the GM's shelf, the players'
  view, a shared screen for the whole table, recording, and the end-of-session
  sweep. **Scenes are drawn as real, reusable things for the first time** (D33,
  #689), able to exist empty and to pair with a Foundry map. The GM gets a real
  reduced surface on a phone rather than a back link and a title (D34),
  recording can be started from inside Table mode (D35), and a reveal only
  offers Discord when Discord is set up (D36).
- **[repo] Lane 3 of the redesign mockups: the session lifecycle** (#659).
  `/feedback/prototype/lane3` draws one page through five lives — proposed
  while people vote on a time, confirmed, cancelled, and afterwards the Read
  and Review tabs that carry the transcript, summary and event log — plus the
  notes panel. This lane was scoped into lane 2 and never drawn: Settings grew
  to 109 features, forced the 2/2b split, and the session pages were dropped.
  Six owner decisions as **D27–D32**: the GM's review becomes a tab rather
  than a layer, the post-session checklist becomes the GM's rather than every
  member's, the voting grid transposes on a phone, the three note panels become
  one with an audience switch, and pending event corrections get persisted
  (`IS-316`, `IS-317`). **D17 and D20 were also recorded against surfaces that
  carried no note of them**, so anyone drawing those screens would have missed
  two settled decisions.
- **[repo] Lane 2b of the redesign mockups: the rest of Settings** (#659).
  Reviewed and settled 17 September: the Contents opens into the nine sections
  (**D21**), “Ownership & GMs” becomes **Ownership** (**D26**), and a content
  pack that declared no licence can now be **given** one (`IS-315`) — the old
  dead end locked a group out of exporting the one pack they certainly own, the
  house rules they wrote themselves.
  `/feedback/prototype/lane2b` draws the seven settings sections lane 2 left —
  invites and joining, ownership, recording/retention/AI, the wiki's edit
  permissions, content packs, Foundry, and archive/export/clone/delete — plus
  how a person moves between all nine sections, and the parts of General lane 2
  drew short (the registry-match nudge, the blank-timezone warning, and the
  stat-conversion panel D5 put there). Five owner decisions recorded as D21–D25
  in the catalogue, with five new feature rows for the scope they created:
  retention becomes an instance **default** plus an **absolute cap** a campaign
  may move between, shortening a retention window asks before it destroys
  anything, and the per-campaign AI panel says it has been switched off instead
  of vanishing. `CAMP-11` is renamed *Ownership* — every GM control it was
  named for already lived on the member list.
- **[repo] A catalogue of every surface in Quest Board, for the redesign's
  mockup round** (#657). `docs/design/redesign-surfaces/CATALOGUE.md` lists
  every page and surface anyone can see — public pages, the shell, Home,
  campaign, session, table, prep, wiki, admin, and what appears outside the app
  in Discord, email and calendars — and places on one of them each of the 1,566
  things a person can see or do today or that an open issue plans. It is built
  from ten read-only sweeps of the code and the issues (kept in `ledgers/`), and
  its build fails if any feature is left without a surface. It records the
  thirteen design decisions the owner accepted before mockups begin.
- **[repo] Three look directions for the redesign, on the feedback site**
  (#661). `/feedback/prototype/look` shows Design A's screens in three looks —
  Notice Board, Game Night and Illuminated — each with its own palette in light
  and dark, type, shape and a rendering of one new set of 67 custom icons, and
  a live WCAG contrast table for the look on screen. It sits under a new
  `/prototype` area so the round-two mockups and their form keep collecting
  answers.
- **[webapp] What the campaign's reading surfaces need** (#729, lane 3; CAMP-1,
  CAMP-4, CAMP-6, CAMP-7). Four server reads the redesign's pages had no way to
  make. `GET /api/campaigns/{id}/timeline` merges sessions, milestones and the
  wiki's own timeline events into one list, newest first and filterable by kind
  (D47, `IS-094`/`IS-358`/`IS-359`) — the three have existed separately for a
  long time and had never been put on one line. A wiki event marked `gm` is
  never handed to a player, and an NPC's generated reappearance is carried
  without an id anyone could try to write to. `GET
  /api/campaigns/{id}/this-week` answers the campaign's front page in one
  request instead of five — when, who is coming, and what still needs doing
  (CAMP-1), with the GM's parts in a `gm` block that is absent for everybody
  else. `GET /api/series/{series_id}/sessions` says which sessions a recurring
  series actually made, and which of them were moved by hand (`IS-368`); the
  router had only ever returned the rule. And the campaign's own analytics page
  now counts over twelve months as well as thirty days (D89), which the shared
  page has said since #728. A milestone's mark is also now checked against the
  eight the timeline can draw, on write.
- **[webapp] An invite link can be set never to expire** (D92, #729): alongside
  1, 7 and 30 days — still the default — "Never" leaves the link live until it
  is revoked or runs out of uses. `InviteCreate.expires_in_days` takes `null`
  for it, and every existing check of `expires_at` already treated `None` as
  live forever.
- **[webapp] GMs can approve new members before they get in** (#643). Turn on
  **New members need my approval** beside a campaign's invite links, and
  someone who uses a link waits under **Waiting for approval** in the member
  list — with the link they came through — instead of joining straight away.
  **Approve** makes them a player; **Decline** turns them away. Until then they
  can see nothing of the campaign: they are kept apart from its members
  entirely rather than marked as pending among them. Their invite page and
  dashboard tell them the request has been sent. Off by default, so nothing
  changes for a campaign that does not ask for it.

- **The eval harness can now fail a summary for saying something that never
  happened** (#586). Its four existing measures all ask whether the summary
  got the real events right; none of them could mark it down for *adding* a
  false one, so a summary that placed the party in a town they had only
  discussed scored perfectly on every measure and was caught by a person
  reading it instead. Fixtures can now list claims a summary must not make,
  and the harness reports a `precision` score alongside coverage. Nothing
  about how sessions are summarised changes — this is the harness that checks
  the summariser, not the summariser.
- **[webapp] The bell reaches older notifications with "Show older".** The
  panel showed only the newest twenty; a button at the foot of the list now
  adds the next twenty, moves focus to the first of them, and goes away when
  nothing older is left (#1000).
- **[webapp] Setup's AI step asks for the model's context window.** It is
  the same field as Admin → AI models ("How much it can read at once"), saved
  through the same setting, so a server set up through the wizard no longer
  falls back to 32,768 tokens without anyone having been asked (#1001).
- **[webapp] In a campaign that levels by milestones, the GM can hand a level
  to the player (#1007).** Until now only the GM could level a character
  there. Beside Level up in the sheet's header a GM now has "Let Priya level
  up": it marks the character's next level as waiting, the player is told in
  the bell, and their sheet says "Level 4 is waiting" with Level up and Not
  yet, exactly as it does in an XP campaign when the XP is there. The GM's
  header then reads "Level 4 is waiting for Priya", with Take it back.
  Reaching the level clears the mark, whether the player does it or the GM
  levels the character as before. It is one level at a time, a lock on Level
  still stops the player, and the server refuses a player's level-up in a
  milestone campaign unless the mark is set. Marking a level makes no version
  of the sheet, is not part of a sheet's export, and nothing about it goes to
  email or Discord. An XP campaign is unchanged: its levels wait on the XP.
  The demo seed's Hollow & Ash now levels by milestones, with Tam Ridley's
  level 4 waiting. Migration `c1007a1b2c3d` adds three nullable columns to
  `character_sheets` and the `level_waiting` notification kind.
- **[webapp] A result in the prep sheet's Rules & bestiary and Wiki drawers
  can be read before it is inserted.** Its title opens the entry in the
  drawer, in the results' place — Table mode's own Find preview: a wiki page
  as the GM reads it, a creature as its block, a rule as its text — with
  Insert still there and "Back to results". Escape goes back too, and focus
  returns to the result it came from. It works the same in the phone's Tools
  sheet (IS-472).
- **[webapp] The campaign search has a page of results, and a rule you find opens
  where you are (#1033).** The results under the search box now show three of each
  kind — sessions, people, wiki, rules — then "All 14 in Wiki" and "See all 23
  results", which lead to a page listing every match, grouped the same way, with a
  row of links to narrow it to one kind. Pressing Enter in the box goes there too.
  Until now a kind stopped at ten with no way to the rest, and "Rules · 10" could be
  hiding more. The page has no search box of its own: the one in the bar is still
  the only one. A GM gets the same "Look inside transcripts" switch on the page, and
  a player still never sees a GM's material there. Choosing a rule used to do
  nothing; it now opens the rule in place — its text, or a creature's block — and
  closing it puts you back on the result you chose. The wiki's own search box works
  the same way. A kind with more than 200 matches lists the first 200 and says how
  many there are.
- **[webapp] An imported campaign's rules are linked to their content pack
  again (#1070, export schema 19).** A rule on the shelf, a pinned rule, a
  rule in a prep sheet and a wiki page made from a rule ("Based on …") each
  point at a record of a content pack. An export used to carry no part of
  that link, so after an import every one of them stood alone: it read from
  its own copy and could not open the record. The export now names each
  rule's pack and record (the pack's key, game system, version and source
  hash; the record's kind and slug; never a database id), and an import
  links the rule again where this server has that pack in use and a record
  of that name in it, whether the pack is the same version or another. A
  rule whose pack is not on this server, or whose record the pack here does
  not have, comes over as before, with its own copy and no link. A link is
  never made to a pack that is disabled, to one named by a rightsholder's
  notice that is received or being reviewed, or to a campaign's own pack; a
  reference that is not one is ignored rather than refusing the import. The
  import's result screen says how many rules were linked, how many were not
  and why, and how many found another version of their pack
  (`rule_links` in the answer). **Load a campaign's content packs on the new
  server before importing it**: loading one afterwards does not link the
  rules, and importing the file again does. A file made before schema 19
  imports exactly as it did; a Quest Board older than this one refuses a
  schema 19 file and says to update. A character sheet's own rows are
  unchanged. See `docs/API.md`, "Rules and their content packs", and
  `docs/OPERATIONS.md`, "Campaign exports and imports: size, time and disk".
- **[webapp] The Members page shows each member's email address to the campaign's GMs and its owner.** The address sits under the name as a link that starts an email. Players do not see addresses on that page, their own included (#1116).
- **[repo] The dev demo seed has lane 8's wiki and lane 10's bot tests.** Both
  parties and who has been in them, reputation, downtime, custody and an
  unidentified ring; the 27 quests as pages with givers, rewards and
  objectives; mid-text `:::gm`, `:::for` and `:::party` blocks and pages for
  every audience; six handouts with their files and reveals; private page
  pictures; three atlases with maps drawn and tiled at seed time, markers of
  every kind and the party's trail; players' suggestions (the Tuesday Tide is
  now "Players suggest, I decide"); the link index and Recent changes; and six
  finished bot tests with what they spent. Files go under
  `media/private/`, only after the commit. The map tiling task's cutting is
  now a pure `cut_tiles` the seed calls directly (#734, #736).
- **[webapp] An article's read view, History, More, Recent changes and Deleted
  articles (lane 8 PR P2, #734; WIKI-3, WIKI-5, WIKI-6, WIKI-17, WIKI-18).**
  - **An article** (`/wiki/:entryId`) renders the body through `WikiText`
    (PR P1) with the server's own `?as_user=` for a GM's "See it as…"; a page
    outside the reader's audience says only "This page isn't shared with you"
    (W3). Relationships, appearances, mentioned-in, references and a timeline
    follow, with a margin for the picture, facts, a stat block, and (an item
    page) who has had it.
  - **History** (`/wiki/:entryId/history`) restores through the server's own
    `POST …/versions/{id}/restore`, replacing the old article page's plain
    PATCH, which never called it.
  - **The ⋯ More menu**: adding to a session's shelf, the three LLM drafts,
    Convert the stats, merging a page into this one, and deleting with an
    undo — replacing the last `alert()`-shaped delete in the product.
  - **Recent changes** (`/wiki/recent`) and **Deleted articles**
    (`/wiki/deleted`, GM only) round out the wiki's four remaining P1/P2
    surfaces; the front page's "All recent changes" now leads to the former.
  - Lane 7's Read · Talk · History tab bar is kept; History is now a plain
    link to its own page rather than an inline panel.
  - The read half of `WikiArticle.jsx` is deleted; its edit half stays at
    `/wiki/:entryId/edit` until PR 3 rebuilds the editor.
  - Frontend only: no backend or bot change.
- **[webapp] A draft, Suggested wiki updates and Wiki health on the new wiki
  (lane 8 page P4, #734; WIKI-9, WIKI-10, WIKI-16).**
  - **A draft** shows the page beside the draft with each stage in plain
    words, typed stats, Send it back and Throw it away. A player's
    suggestion opens here too, compared line by line with the page **as she
    reads it**, never the GM's text.
  - **Suggested wiki updates** shows where each session's suggestions stand,
    then the pages and relationships waiting, one action at a time.
  - **Wiki health** lists wanted pages, unlinked mentions, orphans, possible
    duplicates and stale pages, each with its fix.
  - The Contents gains Wiki health for a GM, and Suggested wiki updates shows
    its count.
- **[webapp] The wiki's editor, a new page and Settings → Wiki, rebuilt on lane 8's
  text (WIKI-7, WIKI-8, CAMP-14, D72, #734).** Write on the left and the page on the
  right (Write | Preview on a phone), with a toolbar, `[[` autocomplete, and ◐, which
  opens the audience picker and writes a `:::gm`, `:::party` or `:::for` block for
  whoever was chosen. One Save sends the text, the fields, the facts and the timeline
  together; the text is kept on the device as it is typed, per person. A save that
  started from an older version says who saved since and offers merge by hand, use
  theirs or keep mine. One heading's section can be edited on its own. Pasting a
  picture uploads it to the page's private files; pasting from a document brings its
  headings, bold and lists across as Markdown. A GM sets who sees the whole page
  (D166). Relationships, "Who plays them", the picture, the stat block and links you
  could add moved in from the old edit page. **A player's save is only ever her own
  copy of the page, edited:** the blocks she can't see are never in the editor, and
  the server puts them back where they were. A new page starts from its kind's
  template; where players suggest, it goes to the GM's queue. A name two pages
  share opens a page listing both (D72), and "See it as…" can now pick a character.
  Settings → Wiki sets who may edit, what each kind of page starts with, and the
  reputation levels. `WikiArticle.jsx`, `WikiNewEntry.jsx` and `WikiSearch.jsx` are
  gone.
- **[webapp] History per reader, Recent changes, Wiki health, merging two pages,
  personal notes, and canon in a block** (lane 8 wave 2 PR 2b, #734; IS-051,
  IS-055 to IS-060, IS-105, IS-147, IS-148, D1, D69, D197, D219). Server only.
  - **History** (`GET /lore/{id}/versions`) opens to anyone who may edit the page,
    not only the GM and the primary owner, and drops a version that changed
    nothing this reader could see. Restoring an earlier version widens the same
    way: a character's own player may restore her own page, safely — her restore
    is merged against the live body, never overwriting a block she can't see.
  - **Recent changes** (`GET /wiki/recent`) is one feed — made, saved, deleted,
    put back, renamed, merged — filtered so nobody learns that something they
    cannot see has changed. Migration `8c3d4e5f6a7b` adds `wiki_events`.
  - **Wiki health** (`GET /wiki/health`, GM-only): wanted links, unlinked
    mentions, possible duplicates, orphans and stale pages.
  - **Merging two pages** (IS-060): "Merge or Keep both" starts the existing
    LLM-merge draft (`POST /lore/{id}/merge`); approving it now also moves the
    other page's aliases, links, relationships, references, appearances, owners,
    personal notes and Discussions threads onto the survivor, and trashes it.
  - **Personal notes** (IS-105, `lore_personal_notes`): a player's own notes on a
    page, read by the writer and every GM (D197), and never AI context.
  - **Canon answers wrap in a block** (IS-148, D219) instead of being refused: a
    party or private answer is written as `:::party` or `:::for`, naming a player
    as well as a character, pre-filled from the thread's or post's own audience.
    A new page made this way starts at that same audience, so its title doesn't
    leak to someone who can't read the one block on it. Every canon write adds a
    `decided in` footnote automatically, and a backfill adds one to every post
    already made canon.
  - **The NPC tracker folds into the wiki** (D1): the migration makes a People
    page for any tracked NPC with no page of that name, carrying its session
    appearances. The old tracker stays working for one more release.
  - **The 60 s wait before wiki proposals land is now usually instant**: each
    match pass fires consolidation itself once every category is in, rather than
    waiting for the 60 s backstop — which still runs, and now waits longer for a
    slow local model before giving up.
- **[webapp] The wiki's front page and a group, rebuilt (lane 8 PR P1, #734;
  WIKI-1, WIKI-2, D60).**
  - **The front page** (`/wiki`) leads with a search box scoped to the wiki and
    the rules, then "Recently revealed or updated" (the top of Recent changes,
    D60), "People you've met" (appearances the reader may see, most recent
    session first), and Browse by group. A GM's copy also carries "Waiting for
    you" (the top of Suggested wiki updates) and Wiki health's counts.
  - **A group** (`/wiki/g/:group`) lists a group's pages A to Z, narrowed by
    type with a chip when it holds more than one — People, Places, Groups and
    Things are now Contents entries; Events and Lore stay reachable only from
    Browse by group. `WikiFront.jsx` and its test are deleted.
  - **`WikiText`** (`src/wiki/`): the parser and renderer for the wiki's block
    syntax (`:::gm`, `:::for`, `:::party`, footnotes, `[[links]]`) that PR P2
    wires into the article page — built here, tested, and not yet on any page.
  - Frontend only: no backend or bot change.
- **[webapp] Handouts, private files, and rules' "Make it ours"** (lane 8 wave 2
  PR 5, #734, §3.8, §3.10; W7, W8). Server and the bot's own side; the pages
  follow.
  - A handout is a `document` wiki page with a file (`lore_attachments`): PDFs
    are validated by magic bytes with their page count read, images re-encoded
    through the existing picture pipeline. Migration `8a7b8c9d0e1f`, on top of
    lane 8's quest pages.
  - **Private files stay private (W7).** A file narrower than the table no
    longer lives at a guessable, cached-forever address: `GET
    /api/campaigns/{id}/files/{attachment_id}` decides on every request whether
    the caller may have it — the page's own audience, or a live reveal's — and
    answers with `X-Accel-Redirect` to a new `internal` nginx location that
    refuses a direct request.
  - **Reveals carry an audience, a page and an optional session (W8).**
    `shelf_reveals` gains `lore_entry_id`, `piece_label` (for a torn letter
    shown in pieces), and lane 7's audience columns; `session_id` is now
    nullable, so a handout can be shown between sessions. A handout's own
    audience is the union of its live reveals.
  - **`handout_shown`**, a bell kind (`[wiki]` category) and a new, additive bot
    event: the bot fetches the file with `GET /api/bot/files/{id}` and posts it
    to the campaign's Discord channel, or DMs it to each named person instead of
    posting to the channel. `BOT_CONTRACT_VERSION` stays 2.
  - **"Make it ours"** (`POST /api/reference/{id}/make-ours`): a rules-pack
    entry becomes a GM-only campaign page that keeps a link back
    (`source_reference_entry_id`), so the rules chapter needs no endpoint of its
    own.
- **[webapp] Handouts and Rules & bestiary, two new chapters of the wiki
  (lane 8 page P6, #734; WIKI-14, WIKI-15).**
  - **Handouts** (`/wiki/handouts`): a GM's handouts by session with who each
    went to, the ones not shown yet first as GM prep, and a reveal outside
    play as "Between sessions". **Show it** picks who (the audience picker,
    characters first), posts to Discord unless switched off (D61), says
    when, and names the piece of a letter shown in parts; **Take it back**
    uses the server's own revoke route. A player reads what was shown to
    her, by session, "Just you" on hers alone, and may add one (just her and
    the GMs) where the campaign lets her write pages.
  - **A handout's own page** shows its file: an image, a PDF previewed in the
    browser's viewer with "Download the PDF" beside it (download only on a
    phone), or plain text. Every file is read through the authorised files
    route, never a `/media/` address.
  - **Rules & bestiary** (`/wiki/rules`): search the campaign's loaded rules,
    each hit tagged as rules; a rule opens with its source, a creature as a
    stat block, and a GM can **Make it ours**. The licence line for each
    loaded pack sits at the foot; with no pack loaded the page says where a
    GM loads one.
  - **Server (#916):** a live reveal that covers a player opens that
    handout's page to her to read (rendered for her, so GM blocks never
    reach her), and nothing else — not the wiki's lists, search or any
    write; taking it back closes it again. `GET /api/campaigns/{cid}/handouts`
    lists the handouts shown to the reader, grouped by session. A player's
    own handout page is hers and the GMs'. A page made with "Make it ours"
    says which rules entry it came from.
  - Both chapters join the Contents' wiki group.
- **[webapp] The wiki's links, references and names, one Save, and who may edit**
  (lane 8 wave 1 PR 2a, #734, #779; IS-033, IS-036, IS-037, IS-042, IS-046, IS-048,
  IS-049, IS-053, IS-054, IS-085, IS-088, IS-399; D72). Server only; the pages follow.
  - **Links are records.** Every `[[link]]` and footnote in a page's text is written
    to `lore_links` / `lore_references` on each save (and backfilled by migration
    `8b2c3d4e5f6a`), each with the block it sits in, read per reader: "Mentioned in"
    never names a page, or a link inside a block, the reader can't see. An article
    now says what each name it links means to its reader (a page, the
    disambiguation page, plain words for a page they can't see, or wanted), and
    lists the footnotes they may open (`https`, a thread or post, a moment in a
    session, a rule), numbered for them. The server never fetches a URL.
  - **Names (D72).** A name another page has is a 409 that says what to call the
    two ("Kettlebridge (town)", "Kettlebridge (boat)"); the bare name then opens a
    disambiguation page (`GET /lore/by-name/{name}`), unless a GM points it at one
    page. A renamed page keeps its old name as another name, and can rewrite the
    links that use it; a renamed character keeps their `:::for` blocks.
  - **One Save.** A save sends the `version_id` it started from; if someone saved
    since, it is a 409 carrying the page as it now is, and nothing is saved. A
    phone can save one heading's section (`GET /lore/{id}/sections/{n}`).
  - **Who may edit** (Settings → Wiki): only the GMs, players their own pages (the
    default, and today's behaviour — now including pages they made, which they may
    start), players anything, or players suggest. A suggestion — a new page, an
    edit, a relationship — waits in the GMs' queue and is merged as its writer, so
    nothing they couldn't see is touched.
  - **Relationships** have an audience of their own and may start and end in a
    session. **Templates** per kind and the **reputation levels** (Pathfinder's
    seven to start) are the campaign's to change; exports carry all of it.
- **[webapp] The map, a new chapter of the wiki (lane 8 page P7, #734; WIKI-11).**
  - **The map** (`/wiki/map`) draws each map over its private tiles, with the
    atlas's levels as crumbs, filters by kind, the party's trail (a stop per
    place, its sessions and days on the road) and "The party is here". A
    marker opens its own map, travels a link, or opens its page; a GM reveals
    a GM-only marker to the players, with an undo.
  - A player adds her own markers, for herself and the GMs, the party, or the
    table (IS-076). A GM adds a map, as its own atlas or opened from a marker,
    and where the party ended a session.
  - Every marker is also listed under the map, and the map pans with the arrow
    keys and zooms with its buttons.
  - The wiki's front page says where the party is (IS-124), and an article
    says where its page is on the map (IS-102, IS-087).
- **[webapp] The party, what it carries, where it stands and what it did between
  sessions** (lane 8 wave 2 PR 3, #734; IS-107 to IS-122, IS-088, IS-116, IS-206,
  IS-218 to IS-221; D168, D198, D12). Server only; the party page follows.
  - **Parties.** Every campaign has a party, and may have more (`/parties`), with
    who has been in each over time: joined and left at a session, with why
    (left, retired, died, captured, swapped), and companions, hirelings, mounts
    and vehicles as pages. Swapping characters keeps the record in step. Migration
    `8d4e5f6a7b8c` makes each campaign's party and places every character at the
    first session they were played in.
  - **"The party" names one party** (D168). Threads, posts, pages, relationships,
    facts and blocks can be for a party by name (`:::party The Tuesday Watch`);
    everything already for "the party" is the first party, so with one party
    nothing changes, and a renamed party keeps its blocks.
  - **Items belong to characters** (D198): a line is held by a character, the
    party's pool, an NPC or a place, can link its own page, and records who has
    had it. An unidentified item is named as the party knows it everywhere a
    player reads it, until a GM identifies it. Existing lines, XP and gold went
    to the character each player was playing in that session.
  - **Removing a line, an award or a movement is undone** (D12), not confirmed.
  - **Where the party stands** with each organisation, changed at a session, on
    the campaign's levels; and **downtime**, logged by the player and approved by
    the GM, with Pathfinder's activities to pick from.
- **[webapp] The party and the quest log, as wiki pages (lane 8 PR P5, #734;
  WIKI-12, WIKI-13).**
  - **The party** (`/wiki/party`): each party's home base, fund, XP pool,
    members with pronouns and companions, and active quests; What we carry
    (notable items, then the ledger, filtered by holder; add, give, change);
    XP and gold side by side with each character's total; downtime with
    Pathfinder's activities to pick from and a GM's Approve; Who has been in
    it, current then former, with moving a character to another party and
    why; and Where we stand in the margin. Removing a line is undone, never
    confirmed (D12). A player adds to the ledger only where the campaign
    allows it and changes only her own lines (D6); an unplaced row counts in
    the main party (D236).
  - **Quests** (`/wiki/quests`): Rumours waiting for the GM first, then each
    status, with its colour, a failed quest struck through, when it started,
    and "The quest log did not load" rather than an empty list. A new quest is
    a new page, opened in its editor.
  - The Contents gains Quests and The party under The wiki; "Quests & loot"
    goes. **`/campaigns/:id/manage` now redirects to the party page**, and the
    old campaign page is deleted with `LootLedger`, `QuestLog` and the
    components only it used. An ownership offer is answered with Accept and
    Decline on This week's banner itself.
  - Frontend only: no backend or bot change.
- **[webapp] Quests are wiki pages now** (lane 8 wave 2 PR 4, #734, §3.7; D196).
  Server only; the quest page follows.
  - Every existing `plot_threads` row becomes a page of kind `quest`, keeping its
    title, status, sessions and reward note: the GM's private notes move into a
    `:::gm` block at the top of the body, and `player_visible` becomes the page's
    own audience — `table` when it was visible, `gm` when it wasn't. Migrations
    `8e5f6a7b8c9d` and `8f6a7b8c9d0e`.
  - **A rumour may be about no quest yet** (D196/W10). Confirming one offers
    "Make it a quest," which creates the page and posts it under whoever started
    the rumour.
  - The bot's `/quests`, the pre-session reminder's open threads, Prep's context,
    the shelf's open loops and the Quests drawer's quick add all read quest pages
    now; `GET/POST/PATCH/DELETE .../planning/threads` and `GET .../quests` are
    removed in favour of `GET/POST .../lore/quests`, filtered per reader like any
    other page. The bot's response shape is unchanged — no contract bump.
- **[webapp] "Test the bot", a GM's way to check the recording pipeline
  before the evening without a real session (lane 10, PR 7a, #736, D124).**
  Settings → Recording, retention & AI gains a launch (30 seconds, stoppable
  early, keep-or-delete after), the running stages, the result — per-stage
  timing, the transcript, the summary, and a plain sentence naming who can
  fix a failure — and the kept test runs, with a confirmed delete (D12). The
  session page offers a link to it while Start is refused for being early
  (D149, D222).
- **[webapp] Two public pages for an email's links, the notification grid's
  Discord DM column, and the installed app's update and offline notices
  (lane 10 PR 7b, #736).** `/email/stop` and `/email/answer` work signed out
  (D154, D155): stopping a kind of email needs one click and never reveals
  more than the token names, and answering "Are you in?" records the RSVP
  through the same writer the session page uses. The grid's DM column shows
  "Discord can't reach you" when the bot's last message failed, without
  hiding the switch (HOME-6), and the star-and-wish ask is its own indented
  line under Sessions (D232). The installed app now offers a quiet "Quest
  Board has been updated" notice instead of reloading silently (D13), says
  so while offline, and no longer locks to portrait orientation.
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
- **[repo] Journeys J2 and J4b cover lane 10 (#736).** J2 asserts what reaches
  the bot — a vote's number and closing time, the confirmation's number, a ❔ from
  Discord showing on the session page, the cancel reason, and a Discord DM with the
  bell's line — and what reaches Mailpit: the confirmation to the player's own
  address, the time in her zone, the unsubscribe headers, answering from the email,
  and Stop → Undo → Stop. The new J4b tests the bot from Settings → Recording and
  checks nothing else happened, and that a recording whose announcement lands
  nowhere still records and says so (D171). The fake bot hands a test's
  generated near-silent WAVs over as the real bot does. J2's bell check no longer
  depends on how many rows earlier runs added (#887).
- **[repo] The dev demo seed has character sheets and stat blocks (lane 11,
  wave A).** Every sheet is made through the sheet services the routes call,
  from the mini character packs loaded as campaign packs. The Amberwake Accord
  (and its GM copy): Ossian Vale exactly as drawn, Wren's Spells page and focus
  pool, Bastian, Sister Quill, the owner's Hollis (Level & XP locked by the
  GM, "just you and the GM" campaign notes, and a row from the disabled Salt
  Crown pack that keeps its name and numbers), retired Aldous and Hesper's old
  sheet; conditions and hurt HP on two; every old stat block converted, Odile
  Marsh filled out to the drawing, one block partly shown to the party, one
  wholly the GMs', one projected from Hesper's sheet; a rules creature on
  Session 24's shelf with its own hit points; histories of 3 to 6 versions.
  And a new thin 5e campaign, **Hollow & Ash**, where the owner plays Tam
  Ridley (Fighter 3, HP 31 from rolls of 8 and 7) with four more characters
  and two blocks.
- **[webapp] Sheets reach Admin, the rules, Prep and Members & characters (#737).**
  Admin → Content packs lists every sheet definition on the instance — built
  in, from a pack, or made from a pack's older stat blocks — with its version,
  whether it is active or deprecated, how many sheets are on it and how its
  fixtures did; a pack's row names its own definitions and which sheets are
  still on an older version. Loading a pack that carries definitions shows the
  validator's report for each: activated or not, every error (with a "did you
  mean" where there is one), every warning, and which fixtures failed and why.
  One error stops that definition only; the pack's content still goes in, and
  a campaign's own pack says its definitions are not used. An open rules
  result has **Add to a sheet ▾**, listing the characters and blocks the reader
  may edit that take it — a player's own character, a GM's every sheet — and
  puts the entry on with where it came from; a reader with nothing to edit
  gets no menu. Instant NPC can **Save as a page, with a block**: a new NPC
  page with a block drafted for the campaign's game, waiting in Suggested wiki
  updates to be checked (no button where the game has no block to draft).
  Members & characters has **Open the sheet** on a character whose page has
  one, and the members list names each character's `sheet_id`.
- **[webapp] Level up on the sheet, with XP from the campaign's ledger (#737).**
  A character's XP is now every XP award to them, or to their party, since
  their sheet was made. When it reaches the next level the sheet's header says
  "Level 7 is waiting", with Level up and Not yet; a GM can level any character
  at any time. Settings → General chooses whether the campaign levels by XP or
  by milestone; a milestone campaign shows no XP and its GM says when. Level up
  walks the level in the system's own order: hit points (Pathfinder's worked
  out from the level; 5e's rolled on the class die or taken as the fixed value,
  the die kept with the sheet and the roll standing), the class's own features,
  each feat from the loaded content (one that can't be taken yet is shown,
  disabled, with why), a skill increase as far as the level allows, attribute
  boosts, and 5e's improvement (+2 to one score or +1 to two, none past 20) or a
  feat. What changes lists every number that moves, before and after, and why.
  Reach level n keeps the sheet as it was as a version first, so it can be put
  back, and adds "Ossian Vale reached level 7" to the campaign's milestones, on
  the last session played.
- **[repo] J7, the character journey, and the rest of the demo's sheets
  (lane 11, wave B).** `make journeys` now walks a character from the first
  step to level 2, on desktop, a phone and the keyboard alone, with an
  accessibility scan at every page: Priya starts a Pathfinder character from
  Members & characters (ancestry, background and class from the loaded
  content, attributes by boosts, nothing rolled), leaves it and carries on,
  and finishes it; Dana shows Odile Marsh's block to the table by field, and
  Priya is handed the shown lines and no others at the table, on the page and
  in the answer behind it; Dana awards XP, the sheet says "Level 2 is
  waiting", and Priya levels up through What changes to Reach level 2, which
  keeps a version first and adds the milestone. The journeys' seed gains a
  campaign for it, with the sample character pack imported through the GM's
  own import. The dev demo seed gains: "Level 7 is waiting" on Ossian Vale's
  sheet, reached through the XP ledger; Tam Ridley's third level taken on the
  sheet, with its hit-point die kept and "Tam Ridley reached level 3" in the
  campaign's history; and two characters begun and left, waiting on Members as
  "Carry on with …" — one with its 4d6 kept, the lowest die of each struck.
- **[webapp] D&D 5e character sheets and stat blocks, built in (SRD 5.2.1).**
  The character sheet works out ability modifiers, saving throws, the
  proficiency bonus by level, all eighteen skills with proficiency or
  expertise and Passive Perception, Armor Class from the armor and shield
  worn (medium armor capping Dex at 2), hit points from each level's rolled
  or fixed hit die plus Constitution, Hit Point Dice, death saves, weapon
  attacks and damage, and spellcasting (save DC, spell attack, slots for full
  and half casters, Pact Magic). Exhaustion and the conditions that stop a
  creature moving change the numbers they affect. Creation (standard array,
  27-point buy, 4d6 drop the lowest), levels 1–20 with the Ability Score
  Improvement or a feat at 4, 8, 12, 16 and 19, short and long rests, and
  the stat block in the SRD's order are all defined. Old 5e stat blocks map
  onto the new block. Includes material from the SRD 5.2.1 under CC BY 4.0,
  credited on the sheet. Nothing on screen yet (#737).
- **[webapp] The block on its page, Show the table by field, Make a block, and the block at the table (#737).**
  An NPC's or a creature's page with a sheet draws its block in the game's own
  order under the page's lead. The GM sees every line and which the party can
  read — a GM-only line has the GM's rule down its side, with a legend — and
  has Show the table…, Edit the block, Put on the shelf and Export… beside it.
  Show the table is a checklist by the game's groups (name, level and traits;
  perception and senses; languages; skills; AC, saves and HP; strikes by name
  only, or with their attack and damage; abilities…); GM notes are never
  offered. What is ticked becomes the party's for good, on the page, in search
  and on the table, and unticking a group or Take it back hides it again.
  While a session is being played it is also shown at the table at once — the
  party's lines on the players' screens and, if asked, in the campaign's
  Discord channel — and Take it back takes that showing down, as a handout's
  is, telling the other GMs. That showing opens nothing else: a GM-only NPC's
  page stays the GMs'. A GM can make a block from a character's sheet (Make a
  block…): a new NPC page, the GMs' alone, with a copy of the character as it
  is now that later changes to the sheet do not touch. At the table, Find says
  which pages have a block, and a wiki card or the preview draws the block with
  its hit points (−5 / −1 / +) and conditions changed from the card with no
  version made; a monster from the rules keeps its own hit points and
  conditions on its card for the session. Showing a card with a block to the
  table now asks what to show, by field.
- **[webapp] Rules content now carries the numbers a sheet reads.** Every
  reference entry has structured `fields` per kind — an item's Bulk or weight,
  a weapon's damage and traits, armour's AC and Dex cap, a class's hit die, a
  condition's modifiers — filled when a Foundry PF2e or Open5e pack is
  imported, or written directly in a Quest Board pack (checked per kind; ones
  that don't fit are kept as data with a warning). PF2e ancestries and
  heritages, and 5e species, import as their own kinds. The starter-pack
  scripts now build the Player Core's classes, ancestries, heritages,
  backgrounds, feats and equipment (ORC, setting prose stripped) and the
  SRD 5.2.1 only for 5e; publishing them is a release step
  (docs/OPERATIONS.md, "Building the starter packs"). A small mechanics-only
  character pack per system backs the tests, the journeys and the demo
  (#737).
- **[webapp] The engine that will work out character sheets and stat blocks.**
  A sheet's definition (its fields, the sums behind them, the bonuses and
  penalties that apply) is now checked and evaluated on the server: every
  number comes with the named terms it was added up from, bonuses of the same
  kind stack the way the game says, conditions and equipped items apply
  themselves, and a definition that refers to a field that does not exist is
  refused with a "did you mean" suggestion. Ships with a generic sheet for any
  game without its own, and a shared set of test cases the browser will be
  held to as well. Nothing on screen yet (#737).
- **[webapp] The sheet at the table: hit points, conditions, spells, rests, and adding from the loaded content (#737).**
  A character's player and the GM change the hot half straight from the sheet,
  on a phone too, with no version made: hit points with −5 / −1 / + and their
  temporary points, hero points, dying and wounded as tracks to press, and
  conditions as chips with − and + (Frightened 1), an "until" note (Off-guard
  until the start of your turn) and Add a condition; every figure a condition
  changes shows the penalty in its terms. A caster's spells have Cast, which
  spends the rank's slot (a focus point for a focus spell) and marks a prepared
  spell expended, and the expended mark takes it back; Refocus sits by the focus
  points. Rest… in the header lists the game's own rests and says what each
  gives back before it is taken: Pathfinder's daily preparations (hit points by
  Constitution and level, every spell slot and focus point, fatigued, drained
  and doomed eased) and Refocus, which is off for a character with no focus
  points and says why; 5e's short rest spends the Hit Point Dice the table
  rolled (the page rolls nothing; Constitution is added for each die), and the
  long rest gives back every hit point and every Hit Point Die (SRD 5.2.1) and
  takes off a level of Exhaustion. Hero points come back to 1 when a session
  starts being played, once per session. While a sheet is open it picks up what
  the other side changed within a few seconds. Editing a sheet now offers Add
  from the loaded content — search, the entry's card (damage, traits, category,
  bulk, price, and where it is from with its licence), then how many and where —
  and each row's own quantity, where it is, invested or equipped, prepared, and
  Remove; a row whose pack has gone keeps its name and says where it came from.
- **[webapp] The sheet engine runs in the browser too.** The same sums the
  server works out for a character sheet or stat block can now be worked out
  in the page while someone types, so numbers will update as you edit; the
  server's answer still replaces them on every save. The browser's copy is
  held to the very same shared test cases as the server's, down to how it
  rounds, orders text and prints large numbers. It can also show dice the
  server rolled (which dice were kept and which dropped); the browser never
  rolls. Nothing on screen yet (#737).
- **[webapp] Sheets can name their numbers the way the page shows them.**
  A line in the working-out under a number can now take its name from the
  sheet ("Dex 4" rather than "Attribute", "Prof 8" with "trained" beside
  it), a bonus or penalty can name itself ("Frightened 1"), and a sheet can
  pick one name out of a list ("Chain mail 16", "d10 → 8, 7"). A sheet
  definition that misspells a function now gets a "did you mean". Also, a
  malformed item row or an impossible rank no longer stops the whole sheet
  from being worked out (#737).
- **[webapp] A content pack can carry sheet definitions (pack format v2).** A `.qbpack` may list `sheets/*.json` (and `sheets/fixtures/*.json`) under `sheet_definitions` in its manifest. An administrator's pack has each definition checked (unknown names come back with a did-you-mean, fixtures are run) and activated only if it passes; a broken one is refused while the pack's content still imports, and a GM's campaign pack keeps its content but has its definitions ignored, with a note. The import response carries the per-definition report, `GET /api/admin/sheet-definitions` lists every definition, disabling or removing a pack deprecates its definitions (sheets on them stay readable), export writes them back, and a pack's `system.json` may now update a game system that same pack introduced.
- **[webapp] Pathfinder 2e character sheets and creature blocks, built in.**
  The Remaster character sheet is defined in full: attributes with boosts,
  Armor Class with the armor's Dex cap, saves, Perception and class DC by
  proficiency rank, Hit Points from ancestry, class and Constitution, dying,
  wounded and Hero Points, all sixteen skills and Lore with the armor check
  penalty, Strikes worked out from the weapons carried (attack, the second and
  third attack, damage), feats by level, Bulk and encumbrance, invested items,
  a spells page for casters with slots by rank and Focus Points, and each
  condition's real effect (frightened, sickened, clumsy, enfeebled, drained,
  stupefied, fatigued, off-guard, prone, unconscious, encumbered). The
  creature block follows Monster Core's order, takes over today's stat blocks
  field for field, and can be made from a character. Both carry the ORC
  License notice and no setting names. Nothing on screen yet (#737).
- **[webapp] Character sheets and stat blocks are kept on the server.** A
  player character's page, an NPC's or a creature's can now carry a sheet,
  made with the game's own definition (or a generic one for any game without,
  and for a campaign with no system). Every value is checked against the
  definition as it is saved; each field can be shown to the table, the party,
  just its player and the GMs, or chosen people, and a character's player
  always reads the whole of their own sheet. A GM can lock part of a
  character's sheet. Autosaves that cross another window's edit are refused
  with the sheet as it now stands, edits keep a history (one entry per person
  per ten minutes of editing) that can be put back, and hit points and
  conditions change at the table without filling that history. Rows added
  from loaded rules keep their numbers if the pack is later taken down. The
  page's stat block is written from the sheet, and every reader gets only the
  lines they may see. A sheet exports as Quest Board JSON. Nothing on screen
  yet (#737).
- **[webapp] Edit a character's or a creature's sheet, and it saves itself (#737).**
  Edit turns a sheet's source fields into inputs of the right kind (numbers,
  text, choices that also take a name of your own, ranks as pips you press,
  rows you add and remove on the generic sheet) while what is worked out stays
  text and moves as you type. The header says where the sheet stands (Saving…,
  Saved at, Not saved with Try again) and there is no Save button; what you
  typed is kept on this device until it lands. If somebody else saved first, the
  sheet says so and shows both versions of each field before you keep yours or
  take theirs. The GM can lock a field or a group, and a locked one reads as
  such to the player; each group that has its own audience can be set to who
  sees it. Every save is a version, and any of them can be put back from
  Versions. A person's or a creature's page with no sheet has Make a sheet, for
  the GM and for a character's own player. Also: a page with no sheet no longer
  ends its crumb on a Sheet that is not there, printing leaves the header
  controls off the paper, a private group's pill names the player by their first
  name, and a derivation whose constant is labelled with its own figure prints
  it once.
- **[webapp] A character's or a creature's sheet, to read: Open the sheet from its page (#737).**
  The sheet is a document of its own with its pages (Statistics, Abilities &
  inventory, Notes & actions, and Spells for a caster) in the Contents and, on a
  phone, in the Contents sheet. Every figure is shown once with what it is made
  of beneath it, on tap on a phone; ranks, hit points, dying, wounded and hero
  points, strikes worked out from the inventory, feats by level, the inventory
  with its bulk and where each thing is, spells by rank with how many slots are
  left, and the character's own actions with their cost and full text are all
  drawn from the system's definition, so Pathfinder 2e, D&D 5e and the generic
  sheet are one page. An item whose pack has gone says so and keeps its last
  numbers. What the page itself says (appearance, backstory) is shown with Edit
  on the page; a group a player keeps for themselves and the GM wears the GM
  colour. A reader who may not change the sheet is told so quietly. Export
  gives Quest Board JSON, and Print the sheet prints every page. A page that is
  not a person or a creature says it has no sheet. Read only: editing comes
  next.
- **[webapp] The design system gains the character sheet's pieces: Derivation, RankPips, Track, Resource, Dice, StepStrip, WhatChanges and Picker, each with its states on `/design` (#737, #364).**
- **[webapp] Start a character, in the game system's own steps (#737).**
  Members & characters has a Start a character for you, and for the GM beside
  each player. A Pathfinder 2e character walks Concept, Ancestry, Background,
  Class, Attributes, Skills, Equipment and Details; a D&D 5e one walks Class,
  Origin, Ability scores, Alignment and Details. Pathfinder attributes are
  boosts by source, with the cap and how many free boosts are left. 5e ability
  scores come from the standard array (drag a number to an ability, or tap both
  to place or swap them), from point buy with its 27 points and the cost of each
  score, or from rolling 4d6 and dropping the lowest, with every die shown, the
  dropped one struck through, and no second roll where the method allows none.
  The dice are rolled by the server and kept with the sheet. Next says why it
  is held back, each step saves itself, and Finish makes the character's page at
  once, with its prose sections named and empty, and the sheet is the player's.
  A character left half-made is kept for 30 days as "Carry on with …" on Members
  & characters (and on its page), and Open the sheet appears beside a character
  that has one.
- **[docs] Lane 10's drawings, for review** (#736, #824): the prototype's lane 8 page draws Test the
  bot (D124, D149, D150), the two pages an email opens (D154, D155), Discord DMs on the notification
  grid (D151, D161), the voice channel and "Where" (D159), and a recording announcement nobody could
  post (D171), and brings its older stills into line with D96, D97, D123 and D151–D163. The owner's
  answers to its questions are recorded as D221–D232, and Settings → Discord is redrawn with pickers
  for the server, channel and voice channel (D226). Catalogue rows IS-443 to IS-458;
  `coverage/lane8.py` and the CAMP-12, CAMP-13, SESS-2, TABLE-4 and HOME-6 scripts classify them.
- **[bot] The bot says it can run Test the bot** (D124, #824, #864). `GET /identity`'s
  `features` lists `record_test` beside `dm`, so Quest Board can tell a bot too old for
  Test the bot before a GM presses the button (additive; bot contract unchanged).
- **[webapp] Admin's recordings table says when each recording goes.** "Kept 90
  days, as the campaign asks: until 23 November", or whose setting it is when
  that is the instance's or its cap. The date is the one the nightly clean-up
  acts on, taken from the same function; `GET /api/admin/recordings` gains
  `audio_expires_at`, `audio_retention_mode`, `audio_retention_days`,
  `audio_retention_source` and `content_approved` (#872).
- **[webapp][bot] Taking a handout back deletes its Discord post or DMs** (D157,
  D238, #896). The handout path never recorded where it landed, so its own
  Undo neither told anyone nor deleted anything — this closes both gaps.
  - A handout reveal now records where it went: the campaign's channel post
    reuses lane 10's `shelf_reveals.discord_message_id`/`discord_channel_id`
    (`POST /api/bot/reveals/{id}/message`), and a `chosen` audience's DMs each
    get a row in a new `shelf_reveal_messages` table via a new, additive
    `POST /api/bot/reveals/{id}/dm-message`. Migration `8c9d0e1f2a3b`, on top
    of lane 8's map. The reveal is now committed before the bot is asked to
    post it, so the bot's report of where it posted can never beat the row.
  - A handout's Undo and a shelf card's take-back are now one code path
    (`shelf_service.take_back`): stamp it, tell the campaign's other GMs
    (D238), commit, then publish `reveal_taken_back` carrying every recorded
    post or DM as `extra.messages`, so the bot deletes each — best-effort,
    silent on a message already gone. Lane 10's single-post fields stay in the
    event for an older bot. `BOT_CONTRACT_VERSION` stays 2.
  - Handout embeds are ported to `faces.handout`, the bot's one post shape
    (EXT-2), with a golden row in `test_faces.py` and a dev-preview specimen.
- **[webapp] A quest can be changed (D242, #925).** A quest's page shows its status, main or side, who gave it, the reward, the sessions it started and ended in, and its objectives; a GM edits all of these, with an objective kept for the GMs never shown to players. Changing the status puts a line on the quest's timeline. A GM confirms a rumour as a quest, or marks it not canon, from the quest log.
- **[repo] A shared Claude Code setup for tiered delegation (#935).** Specialist
  agents in `.claude/agents/`: `qb-implementer` and `qb-frontend` (Sonnet,
  medium effort), `qb-preflight` and `qb-render-check` (Sonnet, low), and
  `qb-test-runner` and `qb-ci-triage` (Haiku, low). Skills: `/qb-test`,
  `/qb-ci-log`, `/qb-render`, `/qb-preflight` and `/qb-deploy-dev`. Workflows:
  `/qb-verify`, `/qb-build-slice` and `/qb-review`. The local CI recipes now
  build test images from the Dockerfile's `backend-dev` and `bot-dev` targets,
  so they can no longer go stale.
- **[repo] The dev demo seed writes a GM copy of The Amberwake Accord.** A fifth
  campaign, "The Amberwake Accord (GM copy)", mirrors the original row for row
  under its own ids, with the seats swapped: the owner's account owns and runs
  it and is credited with everything Dana did as GM, and Dana plays the
  owner's character. Every GM-only surface can now be reviewed on Amberwake's
  data. Its GM's bell also has a session short of players and a recording
  about to be deleted. The same builder writes both (`engine.Variant`), and
  `--reset` rebuilds the copy with the rest (#951).
- **[webapp] A campaign's export carries its handout files and its map, and
  an import brings them back (export schema 18; #991 part 2).** An export
  used to carry a page's picture and no other file: a handout came back
  without its PDF, and no part of the map travelled at all. Now each page's
  attachments travel with the page (a binned page's only in the bin), and the
  map travels whole: atlases, maps, markers, the links between them and each
  party's trail, with each map's original image. Tiles are not carried; they
  are cut again on the server that imports the file. On import every file is
  checked as its upload was and stored privately under a new name, every
  reference points at the new campaign's own rows, and audiences only narrow:
  the table's and the party's are kept, anything else comes back as the GMs',
  and a marker narrowed to the GMs is no longer "revealed". **An export is
  made to fit the server's import limit** (Admin → Import a campaign): a file
  that would take it past the limit is left out and listed, with its page or
  its map, in the archive's `README.md`, and an import that would unpack to
  more than the limit leaves the file out the same way. The import's result
  screen lists every file that did not come and why (`files_left_out` in the
  response). A file larger than the server takes for one file of its kind is
  left out and listed in the same way, by the export and by the import: a
  stored file can be over the cap its own upload passed. An import brings a
  picture for at most 200 maps and at most 5,000 attachments, and a page's
  picture or an image attachment of more than 4000×3000 pixels is left out
  without being decoded (in a file of any version). A file that is not what
  it says it is, or an archive entry named as two files, still refuses the
  whole import. **A refused or failed import now removes the files it had
  written**; a page's picture used to be left behind in the media store.
  A map's picture is checked by the worker after the import commits, because
  decoding a large map does not fit in the backend's 512 MB (a 70 MB PNG
  peaked at 403 MB); until it has, the map shows no picture. A map picture of
  more than 8192×6144 pixels (an 8K export, about 50 million) is not brought
  over, and the result screen says so. The worker now handles one map's
  picture at a time, an upload's tiles included. Every older file imports as
  it did, and a file that says it is older than 18 has its map and its
  attachments left unread. No migration,
  and no change to the bot. **Self-hosters:** an import now needs room on
  the media volume for the archive's files, and the worker must be running
  for an imported map to get its picture: see `docs/OPERATIONS.md`,
  "Campaign exports and imports: size, time and disk".
- [webapp] A Test-the-bot run's AI usage now counts in the campaign's usage and credits like any other run, marked as a test (D227). `session_usage.session_id` is nullable; a test row carries `recording_test_id` and `purpose="test"` instead, and Admin → AI usage & speed shows it as "Test the bot".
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

**Security**

- **[webapp] The backup off-site remote's credentials are write-only (#795).**
  `GET /api/admin/backup/config` used to return the configured rclone remote
  verbatim, so an inline connection string
  (`:s3,access_key_id=…,secret_access_key=…:bucket`) reached the admin's
  browser on every page load. It now comes back with its parameter block
  redacted, the same pattern the per-campaign AI keys already use, plus a
  `credentials_set` flag. Saving the form again without touching the field
  keeps the stored value — including its credentials — rather than
  overwriting it with the redacted placeholder; `remote: ""` still clears it.
  The audit log for this endpoint no longer carries the remote's value at all,
  redacted or not — only whether it changed or was cleared.
- **[webapp] rclone output is scrubbed by value, not just by shape (#795).**
  The existing redaction only caught rclone echoing the configured remote back
  verbatim. rclone can print a credential quoted on its own, with parameters
  re-ordered or re-quoted — none of which matched the old shape check. Each
  parameter's value is now pulled out and scrubbed independently, on top of
  the shape match, before it can reach a log row, an error message, or the
  logger.
- **[webapp] A small picture that declares a huge size can no longer end the
  backend (#1074).** Checking an uploaded picture means decoding it, and
  decoding takes memory by the picture's pixels, not by the size of its file.
  Nothing bounded the pixels: a 450 KB PNG of 12000×12000 in one flat colour,
  well inside the 8 MB cap, took the backend past its 512 MB, so anyone
  signed in who could add a picture to a page could stop the server for
  everyone. Every picture's pixels are now read from its header and one over
  the bound is refused, with a sentence that says its size and the largest
  taken, before anything is decoded: a page's picture, an image attachment
  and a picture fetched from a web address at **4080×3072 (about 12.5
  million pixels, over all its frames)**, which takes a phone's 12 MP
  photograph, and a map at 8192×6144. The same bound now applies to an
  import, which was at 4000×3000 and refused an iPhone's 4032×3024. The
  check also takes about half the memory it did (a 4032×3024 JPEG took 95 MB
  to check and now takes 53 MB), and the backend checks one picture at a
  time. **What changes for a picture that is within the bound:** a WebP is
  stored as a JPEG, or as a PNG if it has transparency or was stored without
  loss, because encoding a WebP took up to nine times the memory of the
  picture itself; and two kinds count for more than their pixels, because
  they cost more to check: a WebP four times (the largest taken is 3.13
  million pixels, 2040×1536), a CMYK JPEG twice, and a progressive JPEG twice
  (so a page picture may be 6.27 million pixels as a progressive JPEG against
  12.53 million as a baseline; a map, decoded in the roomier worker, is not
  weighted). An animated GIF is
  counted by what it costs to write again, six times one frame and a quarter
  of all its frames, so that an ordinary one of many small frames is taken
  (480×270 may have 362 frames) and one of a few very large frames is not;
  it may have 1,000 frames, and is refused if it would be stored at more
  than twice the size cap. A GIF whose later frames reach past its own screen
  (which made the image library allocate at the larger size), and a JPEG with
  more than 32 scans (slow however few its pixels), are refused before any
  decode. An upload over the size cap is now refused before it is read into
  memory, and the picture decode runs off the event loop so one upload's wait
  never freezes the process for every other request. **Every scrap of
  metadata is stripped on re-encode, on every path** — EXIF including a phone
  photo's GPS, XMP, ICC profiles, JPEG and GIF comments, PNG text — so a
  player's photograph does not carry its location into the campaign.
  **A map's picture is checked by the worker after the upload has
  answered**, as an imported map's already was: a legitimate 70 MB map took
  more memory to check than the backend has. The map's page waits and shows
  the picture when it has passed, or says why it could not be used; a map
  that already had a picture keeps it until the new one has passed. API:
  `POST /api/campaigns/{id}/maps/{map_id}/image` now answers with the map
  "cutting" and without its new picture; see `docs/API.md`, "Picture uploads:
  what is taken". No migration, and no change to the bot. **Self-hosters:**
  the worker must be running for an uploaded map to get its picture.
- **[webapp] A picture's metadata can no longer exhaust the server's memory when it is opened (#1087).** Opening a picture made the image library parse its metadata in full, and how much work that was is the file's to choose, not the picture's: a 70 kB JPEG whose EXIF directory pointed every entry at the same six megabytes took the open alone to +171 MB, and an APP2 MPF directory to +1.6 GB — before the pixel-count check that guards decoding, and outside the one-picture lock, for anyone who could upload a picture. Every scrap of metadata (EXIF, MPF, ICC, Photoshop, XMP and comment segments in a JPEG; text, ICC and EXIF chunks in a PNG; EXIF, XMP and ICC chunks in a WebP; comment, plain-text and application extensions in a GIF) is now removed from the bytes before the library is handed them, so there is nothing to parse whatever the file claims. Two fixed, bounded JPEG segments are kept because the decoder needs them, not for their metadata: the JFIF `APP0`, and an Adobe `APP14`, whose transform byte tells YCCK from CMYK and RGB from YCbCr — dropping it would store a Photoshop CMYK photo with the wrong colours. A file built from a vast number of empty segments is refused in a sentence rather than walked to the end; a picture's own image data (a PNG's or WebP's data chunks, which an honest large picture has thousands of) is not counted towards that limit. Honest files — a phone photo with a thumbnail and a maker note, an HDR/MPO, an edited photo with a large XMP block and an ICC profile — are taken as before, and the EXIF orientation (#1079) is still applied, read from the metadata as it is dropped.
- **[webapp] Three ways round the picture checks are closed (#1096).** All
  three were open to anyone who could upload a picture, and all came from a
  walk over a JPEG's markers that stopped where the image library reads on.
  **The metadata strip of #1087 could be switched off with four bytes.** It
  stopped at an end-of-image marker before the picture data, or at a segment
  whose length said 0 or 1, and handed the file back as it came; the image
  library steps past both, so the EXIF and MPF data behind them reached it
  whole. With `FF D8 FF D9` in front, the 66 kB file from #1087 that makes
  opening a picture cost 1.6 GB did so again, before the pixel check and
  outside the one-picture lock. The strip now ends at the picture data or
  refuses the file: it steps through the header exactly as the image library
  does and refuses anything no decodable JPEG has there. **A progressive
  JPEG could pass as a baseline one.** The check that counts a progressive
  JPEG twice and caps its scans (#1078) stopped at an escaped `FF 00` between
  segments, and at an end-of-image marker before the picture data. Either in
  front of a 12.5 million pixel progressive JPEG had it counted as a baseline
  one with no scans, and decoding it took the backend +124 MB, twice what the
  bound allows. That walk now takes its steps from the same function as the
  strip and reads the stripped bytes the decoder is given. **The GIF strip
  stopped the same way** at a byte that is no block; an earlier check refused
  such a file first, and the strip now refuses it itself. A PNG cut short in
  a text, profile or EXIF chunk now has that chunk dropped rather than handed
  on.
- **[webapp] A progressive CMYK JPEG counts three times, not twice (#1096).**
  Held whole at the old bound (6.27 million pixels) it took +71 MB, more than
  any other picture taken. It is now stored whole up to 4.18 million pixels
  (+48 MB) and at half size up to 6.96 million. A few print-origin files that
  were stored whole are now stored at half size.
- **[webapp] An Instant NPC saved to the wiki no longer puts its secret where the table can read it.**
  Both "Save to the wiki" and "Save as a page, with a block" now write the
  secret into the page's GM-only block, and fill in pronouns, occupation,
  wants and voice where the page keeps them (#1121).
- **[webapp]** A member's email address is now sent only to the campaign's GMs and to that member; other players no longer receive it in the members list (#677).
- **[webapp] The add-member and attach-to-an-account search needs two letters
  before it finds anyone (#702).** One letter, or an empty query, used to list a
  slice of every account on the instance whichever scope was set; it now answers
  nothing, and the page does not ask until two letters are typed. `%` and `_`
  in a search are plain characters rather than wildcards.
- **[webapp] An unidentified item's true name no longer reaches players
  outside the wiki (#877).** A page with a name the party knows it by ("A
  tarnished silver ring") showed that name on every wiki read, but not
  everywhere a page is named. A player could read the real one in the
  page's History, in the bell line, email and Discord post for a handout
  shown to them, in a reveal's own title, in "another page is already
  called that" when they guessed it, in a campaign timeline row with no
  words of its own, in the quest log, the bot's `/quests`, the pre-session
  reminder's open threads and the session page's open loops, in "Add to a
  sheet", in the name a new character sheet starts with, in "… reached
  level 7" and in a rest's "… has no hit dice". The wiki's list was also
  sorted by the real name. Each now uses the name the reader knows; a GM
  still reads the real one in their own views, and words written once for
  everyone (a reveal, a Discord post, a milestone) carry the party's name.
  A new test lists every read of a title in the server and fails on one
  nobody has classified (`tests/wiki/test_title_readers.py`).
- pypdf, which reads the page count of uploaded handout PDFs, is on 6.19.0 rather than 5.1.0, clearing the parser advisories pip-audit reports against it (#930).
- **[bot] pyjwt 2.13.0 → 2.14.0**, clearing ten advisories (CVE-2026-101917, CVE-2026-102265 to 102274) against the version the bot pulled in through redis.
- **[frontend] Dev tooling: brace-expansion and fast-uri patch bumps**, clearing four advisories (GHSA-q2hr-2g5m-vwhr, GHSA-qhr7-859c-m2p7, GHSA-6j4f-fj2g-mc7p, GHSA-hrr3-gc8f-f4qj) in build-time dependencies; nothing shipped to the browser changes.
- **[webapp] A wiki page in the bin is no longer in a campaign's export, so
  an import can no longer bring it back live (#990).** The export wrote a
  binned page like any other, and the import has no way to put a page in the
  bin, so it came back as a live page with the audience it last had: a player
  of the new campaign could read what the GM had taken away. A soft-deleted
  row now stays behind, with everything in the file that hangs off it — the
  page's Markdown file and picture, its aliases, owners, name targets and
  relationships, any reveal of it, and the wiki cards, pins and prep items
  that carry a copy of it. A row that pointed at it keeps its own words and
  loses the link. The import also skips any row a file marks as deleted
  rather than importing it live. Nothing that is only *ended* is left out: a
  cancelled session, a hidden post, a reveal taken back and a card taken off
  a shelf travel as before. **An archive made before this release may still
  contain binned pages, which import live — export the campaign again
  instead of importing an old file.** See `docs/API.md`.
- **[webapp]** The draft tools (rephrase, expand backstory, promote, stat block, merge) and the relationship-proposal prompt now show the model an unidentified item by the name the table knows it by, so a model can no longer write its true name into text meant for the table. What a GM reviews and what an approval writes back are unchanged, and an approved proposal never renames the page to its player title. A proposal about an unidentified item now finds its page by the table's name instead of arriving as a new page (two items sharing a player title are not guessed between). (#993, follows #877)
- **[bot] pyjwt 2.14.0 → 2.15.0**, clearing CVE-2026-101918 against the version the bot pulls in through redis; and **[webapp] serialize-javascript 7.1.1 → 7.1.2** in the frontend's lockfile (GHSA-gfhx-hw2g-v5hg), a build-time dependency that is not shipped (#995).

**Changed**

- **[webapp] No instance-wide Discord fallback (D67, lane 9 B1).** A campaign
  with no webhook of its own and no bot guild gets no Discord post — the
  stored admin "global fallback webhook" and the `DEFAULT_DISCORD_WEBHOOK_URL`
  environment variable are both gone, along with `discord_webhook_url` on
  `GET/PUT /api/admin/settings/notifications` and the "Send test message"
  button on the Discord bot settings page. **Self-hosters:** if you relied on
  `DEFAULT_DISCORD_WEBHOOK_URL` (or the admin-configured fallback) to deliver
  for campaigns that never set their own webhook, those posts stop; set a
  webhook on each campaign that needs one. Migration `c4e6a8b0d2f1` deletes the
  stored fallback row on upgrade.
- **[bot][webapp] The bot can say whether it is actually signed in to Discord
  (IS-394).** Admin's old "Connected" check only proved the bot's
  unauthenticated `/health` answered — a bot still holding a rotated-out key
  showed "Connected" while every real call it made was refused. The bot's new
  internal `GET /identity` (`X-Bot-Key`, like `/notify`) reports
  `{discord: "ready", user, user_id, guild_count}`,
  `{discord: "disabled", reason: "no token" | "token refused"}`, or
  `{discord: "starting"}`; the backend's new
  `GET /api/admin/settings/bot/identity` calls through to it and tells a wrong
  key, an older bot with no `/identity` route, and unreachable apart. No UI
  yet — lane 9's Admin rebuild draws it. `/api/bot/*` is untouched;
  `BOT_CONTRACT_VERSION` stays 2.
- **[webapp] Admin's Discord token field is gone; the bot was never reading it
  (D139, A2, lane 9 B2).** The bot signs in with its own environment's
  `DISCORD_BOT_TOKEN` and never fetched anything from Quest Board — the token
  Admin stored only ever settled the setup "Discord" step and coloured an
  invite preview's "records sessions", both of which now read the bot's own
  identity check instead (`GET /api/admin/settings/bot/identity`, above):
  the setup step settles on `key_ok && discord === "ready"`, and an invite
  preview's "records sessions" is now "a bot URL is set and the campaign has
  a guild". `bot_token` is dropped from `PUT /api/admin/settings/bot`'s
  request and `bot_token_configured` from its response; the setup wizard's
  Discord step (`Setup.jsx`) and the legacy Admin page's own Discord section
  both drop the token input to match — an input that saved nothing contradicts
  D20/D36. Migration `b3d5f7a9c1e4` deletes the stored token row on upgrade —
  there was nothing to restore it into.
- **[webapp] Starting the recording starts the session, and only a confirmed or live
  session can be recorded (D10, D116, lane 5, #731).** `POST /api/sessions/{id}/record/start`
  is a 409 ("Recording is only for a session that is confirmed or being played.") for a
  proposed, completed or cancelled session, before the bot is asked — the old test
  recording on a proposed session is gone. A successful start makes a confirmed session
  **in progress**, stamped `started_at`, so a GM who starts at 7:50 for an 8:00 session has
  the live bar at once; the response adds `session: {status, started_at}`. A start the
  bot refuses changes nothing. The lifecycle poller stamps `started_at` with the confirmed
  time when it flips a session, and its eight-hour safety net now counts from
  `started_at`. Putting a session back to a vote clears it.
- **[webapp] A recording opens 30 minutes before the session, not any time (D123,
  #731).** Both ways to start one — the web page's Start and Discord's `/record start`
  (through `recording-started`) — refuse a confirmed session earlier than its campaign's
  new `recording_start_window_minutes` (default 30, 0–1440, GM-editable on
  `PATCH /api/campaigns/{id}` and returned on the campaign; migration `d4e6f8a0b2c3`).
  The 409 says when it opens in the campaign's zone — "Session 14 starts at 7:00 PM CDT.
  Recording opens at 6:30 PM CDT." — with `starts_at` and `opens_at` as ISO times beside
  it. A session being played can always record; a confirmed one with no time is refused
  with its own sentence. The setting copies with "from one of yours". No page yet.
- **[bot] Discord's `/record start` follows the same rules (D10, D116, #731).** Before it
  joins the voice channel, the bot calls the new, additive
  `POST /api/bot/sessions/{id}/recording-started {guild_id}`, which refuses a session that
  is not confirmed or being played (409, shown to the GM in the backend's words) and makes
  a confirmed one live. A session not bound to the server is refused as not found. A
  backend without the endpoint (FastAPI's bare 404 "Not Found") is logged once at info
  and the recording goes ahead as before; so does one that cannot be reached, because
  capture cannot be redone later. No contract bump.
- **[webapp] Every public page's wordmark is a way home** (R1-4, D109, #728).
  Accessibility, Privacy, Licences & notices, the invitation and the stops had no way
  back into Quest Board but the browser's own button. The wordmark is a link on all of
  them now, named "Quest Board, home": to Home for somebody signed in, to the front
  door for anybody else. This reverses lane 2's analytics-only link.
- **A one-shot's "when" is a date** (R1-7, D107, #727). New campaign asked "When,
  roughly" in free text. It is the date and time picker now, in the campaign's zone
  (a new one-shot takes the GM's own) and read back with its abbreviation. A day and
  a time pencil the session in at that time; a day alone pencils it in with no time
  and says the day, rather than guessing an hour. `one_shot.day` is new on
  `POST /api/campaigns`; `when_text` is still honoured.
- **Setup closes once the server is set up** (R1-8, D108, #728). `/setup` goes to
  Admin on a server that has finished it, and `POST /api/setup/steps/{step}` and
  `POST /api/setup/finish` answer 409. What was skipped is finished in Admin: each
  step links to the tab that does its job (Admin's tab is now `?tab=` in the
  address), and saving there — backups, retention, a transcriber, the bot's token —
  takes the step off the list. Confirming who you are and the key's checkbox are
  asked only by the wizard, so a skip of either is not listed in Admin.
- **[webapp] GMs can now read every session note, including notes that were private
  before (D97, D106).** A session's notes are now one model with three audiences (lane 4,
  D30). A player writes for **Just me and the GM** or **The table**; a GM writes for
  **GMs only** or **The table**. Anyone at the table can edit the table note, and every
  save of the table note and the GMs' note is kept, with who and when, and can be put
  back. New endpoints: `GET /api/sessions/{id}/notes`, `PUT …/notes/{audience}` (a save
  over someone else's newer note is a 409 that carries theirs), and
  `GET …/notes/{audience}/versions` with `POST …/versions/{version_id}/put-back`. The
  upgrade (migration `e9a0b1c2d3f4`) moves what exists: a player's private note becomes
  their "Just me and the GM" note; the old **Session notes** and every GM's public note
  (the automatic journal entries included) become the session's table note; every GM's
  private note becomes the GMs' note. Where several texts meet in one note, each is headed
  by a line naming who wrote it (`— Dana Whitlock`), so nothing is lost. The old session
  page, the Sessions list's "Move these notes", the bot's `/note` and `/recap` and the
  campaign export all work on the new notes; an export is now schema version 11, and an
  import still takes older exports. A downgrade keeps every word but not who wrote it:
  the table note goes back to the session's notes, and the GMs' note becomes the private
  note of the GM who started it.
- **[webapp] The automatic journal entry stops** (D98). It wrote a paragraph after each
  approved session under the GM's name, for a journal D47 already retired; entries
  already written are ordinary table notes now. The "Write a journal entry" switch is
  gone from Settings → Recording, and from the old campaign page.
- **[bot] `/note` says who can read it.** It said the note was private; since D97 a
  player's notes are "Just me and the GM", so the reply is now "Saved to your notes for
  *…*. Your GM can read them." and `/help` and the command's description say the same. A
  GM's `/note` lines go to the GMs' note. `/recap` calls the session's notes "Table notes"
  rather than "GM Notes", because anyone at the table can write them. Text only: the bot
  API is unchanged, so there is no contract bump.
- **[webapp] [bot] A session's summary goes to Discord when the GM approves it, not
  before** (D96, #730). **`BOT_CONTRACT_VERSION` is now 2 — upgrade the backend and the
  bot together**; a bot from before this refuses to start against this backend, and says
  so. Processing used to post a draft to the campaign's channel the moment it
  finished, with 👍 / ⚠️ / ❌ for the table to say whether it looked right; now the table
  reads the summary in Quest Board as soon as it is done, and nothing reaches the channel
  until a GM approves it — approving is the first and only post. A session processed
  before this still has its draft in the channel, and approving it deletes that draft
  first, as before. A failed transcription, or one that never got a turn on the
  transcriber, now tells the campaign's GMs in the bell ("A recording could not be
  transcribed") instead of telling the channel. The accuracy question moves into Quest
  Board: `PUT` / `DELETE /api/sessions/{id}/transcript-feedback` answers it, any member,
  until approval; the session carries each member's own answer (`my_feedback`), and the
  tally (`transcript_feedback_counts`) is now the GM's only. The page that asks "Does this
  look right?" is lane 4's Read tab, which is not built yet — until it lands nobody is
  asked. The same rule now holds for every other way summary text reached Discord: the
  final reminder's "Previously on" excerpt, the session-completed post, `/recap`,
  `/history`'s ✦ and `/ask` show a summary only once it is cleared for Discord: approved by
  a GM — the GM's sign-off, where the reminder used to take a binned recording as
  approval — or **already posted to the channel before this upgrade**. Those summaries are
  public already, so they keep showing in `/recap` and everywhere else exactly as before;
  only summaries that have never been posted wait for approval. `/recap` and the
  session-completed post say a summary is waiting for the GM rather than that nothing was
  recorded, and `/ask` says the same when every summary is still waiting; that wording is
  the bot change, and the reason for the contract bump. `/recap` no longer posts the
  accuracy tally. A summary that was neither approved nor posted — for example one
  written by hand and never approved — stays out of Discord until a GM approves it.
- **[webapp] Moving a session asks everyone again** (D99, #804). The yes, maybe and no
  answers were about the old time, so a move clears them — who attended is kept — sends
  the usual "session is on" notice, and **Are you in?** comes back to Needs you. Moving a
  pencilled-in session clears its soft answers the same way; a move to the time it
  already had changes nothing. In a recurring series, the sessions after a moved one
  move with it where they would collide, keeping the pattern: each lands on a regular day
  of the series at least half an interval after the one before, keeps its title and notes,
  and is re-asked and told. The walk stops, moving nothing further, at a session the GM
  already moved by hand, or one cancelled, played or out to a vote, and says so; moving a
  session earlier never moves the ones after it. The hourly series run no longer fills in
  the dates a move vacated: a series is extended only past its latest session. The move
  response carries a `ripple` saying what else moved and where the walk stopped.
- **[webapp] Erasing a member's recordings no longer offers to regenerate summaries** (D94,
  #797). It never could: the guard that protects a GM's edited summary (#397) refused
  every session an erase touches, so the option ran nothing and only looked live. Recaps
  and summaries are left exactly as written, and the erase dialog now says so plainly —
  the recordings and that member's lines in each transcript are removed, best-effort, and
  the story that was told stays whole.
- **[frontend] A fresh campaign's two buttons on Home go straight to the step** (B12):
  **Schedule the first session** opens the session form and **Invite players** Settings →
  Invites & joining, rather than both landing on the campaign's front page. Both are the
  GM's, so a player in a campaign nobody has scheduled yet gets **Open** instead.
- **[webapp] "Bin it once transcribed" now bins every recording already transcribed, at
  the next nightly sweep** (#778; the owner's decision, 2026-09-23). Choosing the mode
  says "don't keep audio". The processing step already binned each new recording the
  moment its transcript was written, but audio transcribed while the campaign was under
  another mode waited out the instance's default number of days first; it now goes to
  the bin on the next sweep, and the retention preview names it before the GM saves.
  "Already transcribed" is exactly what the processing step would have binned — a run
  that finished and is awaiting approval. **A failed or unfinished run is untouched**:
  it is kept so it can be reprocessed, and is swept after the same window as before.
  Audio already in the bin is not caught again, the bin's week and three days' warning
  still apply, and transcripts are unaffected.
- **[frontend] Finding someone on Members asks once the typing stops** (#778, #729):
  "Add someone" and "Attach to an account" sent one search per keystroke; they now wait
  for the app bar's 250 ms pause, abort the request a newer keystroke supersedes, and
  never show an older answer as the answer to what is typed now.
- **[repo] The synthetic-session harness runs on a pull request only when it touches the
  recording path.** It is CI's slowest job (12m 41s when measured), and while it holds a
  runner the journeys job — the one that gates a merge — waits for one: 4½ minutes on
  that run. A small
  `audio_paths` job reads the PR's diff: the harness runs when the change touches its
  own code or fixtures, the backend services it imports and their providers, the
  bot's audio utilities or recording cog, the Dockerfile or backend requirements.
  It always runs on a push to `main` and on a manual dispatch, so anything the list
  misses through a transitive import is caught on `main` rather than never — and the
  check fails open, running the harness if the diff cannot be read.
- **[webapp] The frontend is now built and tested on Node 24 instead of Node 22.**
  Node 24 is the current LTS line and Node 22 is in maintenance. As before, CI
  and both Dockerfile frontend stages move together, deliberately — testing on
  one major while building the image with another is how a runtime-only break
  ships green (#284). Node 24 also carries npm 11, the npm that wrote the
  lockfile, so regenerating it no longer drops its `libc` entries. Self-hosters
  who build their own images pick this up automatically.

- **[webapp] Only a campaign's owner can now archive, delete, un-archive or
  restore it, or change anyone's role** (#644). Any GM could archive or delete
  a campaign before, and only an instance administrator could un-archive one;
  now all four belong to the owner, and administrators keep un-archive and
  restore-from-trash for recovery. GMs keep everything else — sessions,
  recording, the wiki, invites, characters — and can remove players, but not
  another GM and not the owner. **When you upgrade, each existing campaign is
  owned by its earliest-joined GM**, which for nearly every campaign is its only
  GM; co-GMs of an imported campaign should check who that turned out to be. If
  your database somehow holds a campaign with no GM at all, the upgrade stops
  and names it, rather than guessing an owner: add a GM to it and upgrade again.

- **[webapp] A GM can now step down, even the last one** (#644). The last GM
  could neither leave nor be removed. Now they can leave, or the owner can take
  the role away, and the campaign simply has no GM until the owner appoints one
  — the owner sees "This campaign has no GM" at the top of the page, and
  anything that needs a GM is unavailable meanwhile. The owner is the one member
  who cannot leave or be removed; they transfer ownership first. Deleting your
  account is now refused while you **own** a campaign, trashed ones included,
  and no longer while you are merely its only GM; the profile page lists each
  owned campaign with a link to it.

- **[webapp] Invite links now expire, can run out, and can be revoked — and
  every existing invite link stops working 7 days after you upgrade** (#643).
  A campaign used to have one invite code that anyone could use any number of
  times, for ever; a link pasted into a group chat once stayed a way into that
  campaign's transcripts and summaries until somebody remembered to press
  Regenerate. **Invite players** is now a list of links. Each one lasts 1, 7 or
  30 days (a week unless you choose otherwise), can be limited to 1, 5 or 10
  uses or left unlimited, can carry a label like "for Sam", and shows how long
  it has left and how many uses are gone. **Revoke** stops a link at once;
  Regenerate is gone, because revoke-then-new says what it does. Your
  campaign's current link carries over as "Original invite link", with no use
  limit, and **stops working seven days after the upgrade** — make a new one
  before then if your group is still passing the old one around. A dead link,
  whatever killed it, says only that it is no longer valid and to ask the GM
  for a new one: it no longer tells whoever holds it which campaign it was for.
  Someone who pastes a link they have already used is told they are already
  in, and it does not use up a place.

- **The "session at risk" warning now listens to RSVPs** (#525). It judged a
  confirmed session only on who voted against that time slot — an answer given
  weeks earlier, while the date was still being chosen — and ignored the RSVPs
  people gave days before the evening itself. Now the most recent answer is the
  one that counts: a "no" removes that player, a "maybe" counts as half of one,
  and a "yes" replaces an older vote against the slot, so somebody who changed
  their mind is no longer counted absent forever. Recorded absences are
  unchanged and still count regardless of what anyone answered. The practical
  effect is that the warning fires on tables it used to miss, and stops nagging
  about ones where everybody has since said they are coming.

- **[webapp] A GM may now read their own campaign's AI settings while
  per-campaign AI is switched off instance-wide** (#777). Writes are still
  refused. `GET /api/campaigns/{id}/ai-settings` used to be gated by the same
  switch as the write endpoints, so a GM whose group had configured its own
  summariser or transcriber before an admin turned the feature off could no
  longer see what was stored — the Recording, retention & AI settings page
  now tells "never set up here" apart from "set up, then switched off" and
  names what is kept (the address and model of each side, never a key's
  value) instead of showing one panel worded to cover both (`IS-314`).
- **[webapp] A backup run now records where its audio archive went (#795,
  IS-396).** The dump's row already carried its own local path and, since
  #753, its shipped remote — the audio snapshot alongside it (`include_audio`)
  could only be found by deriving its name from the dump's timestamp.
  `backup_logs.audio_archive_path` (migration `a2c4e6f8b0d1`) records it the
  moment it is written, and `POST /api/admin/backup/verify` reads it back the
  same way it reads the dump, falling back to the derived name for a row from
  before this column existed.
- **[webapp] Four admin actions that changed the server now say so in the
  audit log (#795).** The audio trash retention and instance retention policy
  PUTs, restoring or retrying a session's audio from the admin console, the
  wiki suggestion pipeline and summarisation mode PUTs, "Back up now", and the
  test email were previously silent — the audit log's own description promises
  every change to the server "is recorded here and nowhere else", which these
  were the exceptions to.
- **[bot][webapp] A recording starts even when its announcement can't be
  posted (D171); the GM is told to announce it at the table.** #839 made a
  start refuse outright when neither the campaign's channel nor the voice
  channel's own chat would take the post; the owner has since decided
  otherwise (D171, option (c)) — the group's standing consent does not depend
  on the post landing, only on the table being told, and a GM standing right
  there can do that themselves. The announcement is still tried in the same
  order first. `/record/start`'s `announced_in` gains a third value, `None`,
  for "recorded, but nobody could be told"; the recording panel on the
  session and table pages shows a warning line while it records, and
  `/record start` gets the same warning as a private follow-up. Additive, so
  no contract bump.
- **[webapp] A wiki page in the bin now travels in a campaign's export, and
  an import puts it straight into the bin (#1009).** Since #990 a binned page
  was left out of the file, so moving a campaign ended the days a GM has to
  restore it (30 unless the instance says otherwise). It is now carried in
  `data.json` (a new `wiki_bin` section; export schema 16) with the time it
  was binned, and an import writes it already binned: for the GMs only until
  one restores it, never live for a moment, and with the days it had left
  rather than a fresh count. What stood
  beside it comes back as it stood (its aliases, owners, relationships, name
  targets, picture, shelf cards and prep items, the thread about it), so
  Restore brings back what it would have in the old campaign. What was shown
  at the table stays shown until a GM takes it back, as it does where it came
  from: a card shown from the page, and the page's own reveal when it was
  shown in a session, are still listed under that session for the people they
  were shown to, by the title they were shown with; a player's handouts list
  leaves the page out until it is restored. A binned page is in nothing a person reads:
  no file under `wiki/`, no count in `README.md`, its picture under
  `media/bin/lore/`. **A page already past the bin's days when the file is
  imported is deleted by the next daily purge**, as it would have been where
  it came from, so restore it as soon as you have imported. Every other bin still
  stays behind, and an archive from before this release imports as it did. A
  Quest Board older than this one refuses a schema 16 file by its version;
  this one now says "made by a newer Quest Board … update, then import it
  again" when it meets a file newer than it reads. A fact or a timeline row
  that names a page further down the file now keeps its link on import, where
  it used to lose it. See `docs/API.md`.
- **[webapp] Shortening how long a campaign keeps transcripts is an ordinary
  confirmation now (#1010).** It was the serious kind, with a red button, from
  when the older transcripts were destroyed that night. Since #680 they go to a
  bin and can be restored, so the question keeps its words and its offer to
  export the campaign first, and loses the red.
- **[webapp] The footer is at the bottom of the page, not a strip pinned under it.**
  The version and the project, Help, Accessibility, Privacy and Licences
  links used to sit under the page's scroll area at every width, taking two
  lines of a phone's screen for good and cutting off the end of long lists.
  They are now the last thing in the page itself, at the window's bottom on a
  short page and reached by scrolling on a long one, beside the Contents
  rather than under it (#1020).
- **[webapp] The party page shows XP and gold as their figures, with a small
  History beside each.** History opens every entry, newest first, in a dialog
  ("XP history" / "Gold history"), with the same Remove and Undo; the page no
  longer lists them all (#1020).
- **[webapp] The GM's table on a phone: Take it back, and a phone held sideways gets the phone view (#1020).** On the phone's stage, "Take it back" now sits beside "Show the table" while the card on stage is up on the table, with the same call as the desktop's "Shown to the table" list, a busy state, and Try again if it fails; a stat block shown by field has every showing taken down (D271). The phone view was chosen by width alone, so a phone at 844 x 390 got the desktop board in 390px of height: a window that is narrow, or short on a touch screen, now gets the phone view, and a short desktop window or a tablet on its side keeps the board. Turning the phone keeps the card on stage and any open "Show the table" or sweep (D272).
- **[webapp] The "Quest Board" wordmark in the app bar is now a link to Home.**
  Inside a campaign it was only a picture of the name; it now takes you back
  out to Home from every page of the signed-in app, and is named "Quest Board,
  home" for a screen reader (#1020).
- **[repo] The Claude Code setup is now a thin layer over a shared, user-level set (#1037).**
  Quest Board's test recipes, preflight checks, release rules, deploy facts and UI
  settings moved into a `## Project profile` section of `CLAUDE.md`. `/qb-test`,
  `/qb-ci-log`, `/qb-preflight`, `/qb-deploy-dev` and `/qb-render` keep their names
  but delegate to the global skills and agents, and `/qb-verify`, `/qb-review` and
  `/qb-build-slice` delegate to the global workflows. The `qb-test-runner`,
  `qb-ci-triage`, `qb-preflight` and `qb-render-check` agents are gone, replaced by
  the global `test-runner`, `ci-triage`, `preflight` and `render-check`. The pull
  request template now asks for a `changelog.d/` fragment instead of an edit to
  `CHANGELOG.md`.
- **[repo] Prereleases are cut for the dev server, and the Quest Board hosts
  run the published images.** A `vX.Y.Z-rcN` tag now publishes release notes
  rendered from the pending changelog fragments (`changelog.py render`, which
  consumes nothing), and its images are `:X.Y.Z-rcN` only. A committed
  `docker-compose.images.yml` pins the six app services to the release's images
  and removes their `build:`; its tags must equal `APP_VERSION`, which
  `check_version_sync.py` now enforces. A host that adopts it sets
  `COMPOSE_FILE=docker-compose.yml:docker-compose.images.yml` in its `.env` and
  updates by checking out a release tag. A self-hoster who builds from source
  sets nothing and is unaffected. `docs/OPERATIONS.md` covers cutting a
  prerelease, the image update, rollback and production updates (#1043).
- **[webapp] Importing a campaign answers at once and finishes in the
  background: the worker reads the file, not the backend (#1054, D281).**
  An import's `data.json` was parsed inside the backend, which has 512 MB and
  runs at 340 to 425 MB once warm, so the file was held to 8 MB and 400,000
  values and a hostile file inside those bounds still took a backend to
  505 MB. The backend now only receives the upload, checks that it is a zip
  an export could have made, and stores it where the worker can read it
  (`media/private/.imports/`, which nothing serves and the media backup
  leaves out). `POST /api/campaigns/import` answers `202` with a job, and the
  import form says the file is waiting or being read, asks every two seconds
  while its tab is shown, and ends on the same result or refusal it always
  did. Leaving the page does not stop the import, and coming back finds it:
  one still under way, or the answer of one that ended meanwhile, once
  (`GET /api/campaigns/import/jobs/latest`). A job is read by the person who
  started it and an administrator; to anyone else it is a `404`
  (`GET /api/campaigns/import/jobs/{id}`). Measured through nginx with a
  7.8 MB `data.json`: the backend's memory rose by 60 MB under the old route
  and stayed there, and does not move now.
  **The import is still one transaction**: the campaign and the job's "done"
  are committed together, so an import that did not finish has made no
  campaign, and what it had stored is removed. **A worker that dies reading a
  file does not read it again**: the job says the server stopped, the upload
  and the files go, and the person can retry; a job the worker never gets
  to, or that reads for more than 45 minutes, ends in words as well, and the
  hourly task removes any upload left behind. The worker reads one import at
  a time and never while it is checking a map's picture.
  **The limits now hold across the whole server and for a file that is
  waiting**: two imports under way at once, one for a person, counted from
  when the upload begins until the job ends. They were counted in each
  backend process, of uploads only, so a server with two processes took
  four, and one person could queue as many as they could send. The `429` and
  `503` say what they said.
  **`data.json` may now unpack to 24 MB and hold 1,200,000 values**, three
  times what it could, set against the worker's 1 GB by measurement (the
  dearest file found inside both costs about 310 MB to parse). A file inside
  both that is nothing but a hundred thousand tiny rows is now stopped when
  the process reading it has grown by 400 MB, with "This file holds more than
  this server can read in one import"; such a file was in bounds before (at
  the old caps, 80,000 two-field sessions took a 1 GB container to 946 MB)
  and would have ended the backend. A worker process whose memory has peaked
  past 300 MB is now replaced when its task ends, for every task
  (`worker_max_memory_per_child`): Python gives little of a large task's
  memory back, and the next one is counted on top of it.
  **An upload now has to keep up**: one that, two minutes in, has averaged
  under 64 KiB a second is ended with a `408`, because a client sending a
  byte now and then was never silent for the two minutes the stall bound
  needs and could hold one of the two places indefinitely (1 GB at 5 Mbit/s
  takes 27 minutes and passes). **An account cannot be deleted while an
  import it started is waiting or being read** (`409`).
  **The worker has to be running for an import to
  finish, and an upload waits on the media volume**, which needs room for two
  files of the import limit beside its media; `TRANSFER_SPOOL_DIR` now
  applies to exports only. See `docs/OPERATIONS.md`, "Campaign exports and
  imports: size, time and disk", and `docs/API.md`, "Importing".
- **[webapp] A wiki page in a campaign file's bin whose days were already up
  now gets seven days from the import, not the next day's purge.** Importing
  an old archive used to leave such a page for the daily sweep, so a GM had
  at most a day to restore it. It now stays in the bin for seven days from
  the import, and the bin's list shows that date. A page with any time left
  keeps its own day. (#1055)
- **[webapp] A JPEG too large for the server is made smaller on the way in,
  not refused (#1096).** A page's picture or an image attachment over the
  picture bound (4080×3072, about 12.5 million pixels) used to be refused,
  which is what a phone's 24 or 48 MP photograph is. A JPEG over the bound is
  now decoded at a half, a quarter or an eighth of its size, whichever is the
  largest that is within the bound, and stored at that: 5712×4284 comes out
  as 2856×2142, and 8064×6048 as 4032×3024. The decoder does it while it
  reads the file, so the picture is never held at full size and costs the
  backend what the smaller picture costs (measured: the worst file taken,
  a 48 MP JPEG of noise tagged to be turned, +62 MB against +66 MB for the
  worst picture already taken whole). It is turned upright after it is made
  smaller, its metadata is removed before it is opened, it is never made
  larger, and a picture within the bound is stored byte for byte as before.
  An import does the same: such a picture is restored made smaller and is no
  longer left out and listed. Each kind of JPEG has a ceiling, read from the
  header before anything is decoded: 108 million pixels for a baseline JPEG;
  8.95 million for a progressive one (6.96 million if it is also CMYK),
  because the decoder holds all of a progressive picture's coefficients
  whatever size it is asked for. Past the ceiling it is refused as before,
  in a sentence that says its size and the largest taken. A PNG or a WebP
  over the bound is still refused (the image library cannot decode one
  smaller), and the sentence now says a JPEG of the same picture may be
  larger. A map is not made smaller. The 8 MB cap on the file still comes
  first. No migration; `BOT_CONTRACT_VERSION` unchanged.
- **[webapp] An import counts what a file holds before it builds anything,
  and refuses a file with too much of any one kind, naming it (#1105,
  D289).** The limits on `data.json` (24 MB, 1,200,000 values) bound what
  reading it costs, not what the import then makes: 80,000 sessions of two
  fields each are 2 MB of file and took a worker past 900 MB, and all the
  import could say, once the memory was spent, was that the file "holds more
  than this server can read". Now every list an import makes rows from is
  counted first, and a file over a bound is refused before the campaign's own
  row exists: "This file has 80,000 sessions; the most taken in one import is
  5,000. Nothing was imported." The bounds are the owner's: 5,000 sessions,
  50,000 wiki pages, 500 members and 500,000 transcript lines, and of the
  same order for the smaller things (`app/services/import_bounds.py` has all
  of them, and `docs/OPERATIONS.md` lists them). The largest campaign in
  production has 21 sessions and 62 pages. The stop on the worker's memory
  stays as the backstop, and no longer fires for a file at the bounds:
  50,000 pages grow the worker's process by about 210 MB of the 400 MB it
  may, in half a minute.
  **A wiki of more than 32,767 pages could be neither imported nor saved
  to.** Reading a campaign's page names listed every page's id in one
  statement, and a statement takes 32,767 arguments, so an import of about
  44,000 pages ended in a 500. The names are now read by campaign.
  **A large import is much faster.** An import's pages had their links
  cleared one page at a time, each time looking through every row the import
  held: 10,000 pages took 103 seconds and 30,000 more than a quarter of an
  hour. 50,000 now take about 30 seconds. Sessions take their numbers in one
  statement, not one each (5,000 sessions: 12 seconds before, 4 now), and an
  import writes its rows a few thousand at a time, which is what brought
  50,000 pages inside the memory an import may use.
- **[webapp] Conditions are picked from the game's list, and hit points heal in bigger steps.** Add a condition shows the game's conditions to pick from, with a typed name for one that is not on the list. Hit points move by −5, −1, +1 and +5, and Full HP sets them to the maximum without a rest, on the sheet and on a table card (D292, #1121).
- **[webapp] Start a character and Level up list only what can be taken now.** Feats are narrowed by category, level and the ancestry or class they belong to, and heritages by ancestry. At Level up a feat of another class or ancestry, above the character's level, with an unmet prerequisite or already on the sheet is left out; a name can still be typed.
- **[webapp] The character sheet pages now match the rest of the app.** The
  header has a title row and a bar beneath it (save state left; Level up, Edit
  and Rest… right), with Open the page, Versions, the exports and Make a
  block… under More; Edit is no longer primary while Level up is. The sheet's
  pages are underlined tabs like an article's, group titles take the in-card
  heading size, and the "You can read what the party sees" banner is gone.
  Small controls grow to the touch size on a coarse pointer, grid widths scale
  with the screen, `.rem` small print renders the same on the wiki article, the
  table card and resources, and the sheet uses the kit's table, card, Dismiss
  button and container query. Issue #1121.
- **[webapp] On a character sheet, a GM can change who plays them and who sees the page.** "Played by" links to Members & characters, or reads "Choose who plays them"; editing the sheet adds "Who sees this page" (#1121).
- **[webapp] The text on Home, This week, a session's pages and the table is shorter.**
  Filler and sentences that repeated what the page already shows are gone;
  warnings still say what happens. The rest of the app follows in a later
  release (#1122). The changes are listed in
  `docs/design/wording/1122-busiest-pages.md`.
- **[webapp] Home's "One star, one wish" prompt hint now reads just "Optional."** It no longer names the GM or says the prompt is gone tomorrow; the thank-you after sending still says who sees it.
- **[webapp] The accessibility statement no longer lists the map's keyboard panning and zooming as a known gap.** The owner decided it no longer describes a gap worth listing (D287); the board, the map markers, status changes and long transcripts stay on the list. (#367)
- **[webapp] A campaign's owner can read its members' email addresses, as its GMs can.** The owner manages who is in the campaign, so an owner who plays rather than runs it is no longer held to their own address only (D285, amending D275). A player who is not the owner still sees only their own, an instance administrator gets nothing new from being one, and a former owner loses it when ownership moves. The Privacy page says so. (#677)
- **[webapp] Cutting a recording into speech spans no longer starts ffmpeg
  once per span (#684).** With silence trimming on — and always on a managed
  provider with a per-request size limit — every speaker's track is cut into
  its speech spans before transcription, and each span was its own ffmpeg
  process: around 1,300 of them for a three-hour, five-speaker session, most
  of whose time was process start-up. The spans of a track are now cut
  twenty-five to a process. The files are byte for byte what they were, so
  transcripts, timestamps and the counts on a summarisation run are unchanged;
  on the 30-minute test scene the cutting went from 208 processes and about 17
  seconds to 11 and about 2. If a batch fails, its spans are cut one at a time
  exactly as before and the worker log says so once
  (`… in one ffmpeg run failed … cutting them one at a time instead`). ffmpeg
  briefly uses a little more memory for a batch than for a single cut —
  roughly 65 to 80 MB against 56 MB; the batch size was chosen to keep that
  small in a worker limited to 1 GB. Nothing to configure.
- **[repo] The synthetic-session guard tests take about half as long (#684).**
  Besides the batched cuts above, the guards no longer re-run `silencedetect`
  over a track ffmpeg has already scanned unchanged (test-only; a rewritten or
  copied track is always scanned again), and a new guard compares the batched
  cuts of the scene's tracks with single cuts, byte for byte, in the CI job
  that is not allowed to skip.
- **[webapp] Anyone who may edit a wiki page directly can upload or remove its
  picture** (D234, #734). It follows the campaign's Who may edit: a player's own
  pages by default, any page they can see under "players anything", none under
  "suggest" (D233). Setting a picture from a web address stays the GMs', since it
  makes the server fetch something.
- **[webapp] Admin's Recording & retention, Backup, Import and Audit log are
  rebuilt on their own pages (lane 9 page 4b, #735).** Recording & retention
  gains the default/cap split (D24) with IS-311's confirm before a tighter
  cap catches a campaign's sessions, and says D179's retention promises
  correctly. Backup queues without asking first (D12), polls while a run is
  in progress, and no longer claims uploaded images are left out, since
  D143 already put them in. Import a campaign now shares its form with
  Home's New campaign → Import a file. The audit log filters by name
  rather than id, groups "What happened" into categories, and reads its
  detail as labelled lines with the record as stored one click further.
- **[webapp] Admin's AI models, AI usage & speed, Discord, Email and
  Instance health are rebuilt on their own pages (lane 9 page 4c, #735).**
  The old 49-field Bot Settings tab splits into AI models (the capability
  panel, the transcriber and summariser, the summary and wiki modes, and
  who is using their own) and Discord (the bot's address and its key,
  with IS-394's identity check replacing the token field per D139).
  AI usage & speed gets an address of its own for the hardware preflight
  and the usage report. Email's test now sends what is typed, saved or
  not, and answers with the SMTP server's own reply instead of queuing.
  Instance health has a screen for the first time: the AI queue's
  free/busy/stuck verdict, polled every 10 seconds, and which secrets
  this server can read. Also fixes a date column (Joined, Last here,
  Started, When) wrapping mid-date on Users, Campaigns and Audit at 390px.
- **[webapp] Admin's Content packs, Content notices and Plans & entitlements
  are rebuilt, and the legacy Admin page is gone (lane 9 page 4d, #735).**
  Content packs takes lane 3's kit pieces rather than the old Tailwind
  component, and adds starter packs and an instance pack's own default
  ("Every member", AD-120). Content notices gets a screen for the first
  time: where a rightsholder writes, filing and filtering notices, and
  acting on one (turning a pack off, or removing it or just the records
  named, all or nothing). Plans & entitlements shows the four prices
  Plan & billing already reads, hosted servers only. `pages/Admin.jsx`
  and its last two orphaned panels (`AdminAiUsage`, `AdminHardwareProfile`)
  are deleted. Also fixes two dialogs (making an administrator, handing
  the server or a campaign on) that drew no buttons at all, and a narrow
  screen squeezing a table's columns instead of letting it scroll.
- **[bot] Commands, and a private way to raise a concern (lane 10, EXT-1, #736).**
  `/recap` now also takes a session's number (`/recap 13`), resolved to the right
  campaign in a server that binds more than one (O9); `/next`, `/quests`, `/history`
  and `/ask` resolve the same way, and every one of them offers a `campaign:` picker
  when it needs to ask. `/history` and `/ask` now answer privately, `/history` lists
  numbers instead of session IDs, and `/ask` names the sessions its answer was drawn
  from — worked out by Quest Board, never the model (O16). `/next` shows RSVP counts.
  `/note` and `/help`'s words follow D97/D106. A new `/concern` opens a private
  Discord form, in a server or a DM, that reaches only the campaign's GMs through the
  same anonymous queue as the web's Table rules & safety flag (O13, D160) — nothing it
  carries is ever echoed into a channel, logged, or stored with a sender. All
  additive: `BOT_CONTRACT_VERSION` stays at 2.
- **[webapp] The server side of the above (#736).** `GET
  /api/bot/guilds/{id}/sessions/by-number/{n}` resolves a session by number within a
  guild's campaign; `channel_id`/`campaign_id` are new optional parameters on
  `/next-session`, `/quests`, `/sessions/list` and `/sessions/ask` for the same
  resolution, returning 409 with the campaign names when a server holds more than one
  and neither narrows it. `/sessions/ask`'s response gains `sources`. A new `POST
  /api/bot/safety/submissions` is `/concern`'s door into the existing, sender-less
  safety queue, kept out of the access log the same way the web route is. No
  migration.
- **[bot] Every Discord post has one shape (lane 10, EXT-2, #736).** A coloured edge
  for its kind (six tones that read on Discord's light and dark themes), a title in words
  with the kind first and the session by number ("On: Session 14", "Cancelled: Session
  14", "Recording saved · Session 14"), the facts as fields — When, **Where** (the
  campaign's voice channel, D159) and **Who's in** — one link back to Quest Board and
  none on a server with no public address, and Discord timestamps throughout. All built
  in one place, `questboard_bot/faces.py`. A time added to an open vote is now also
  posted on its own ("A time was added · Session 14"); a cancellation says who and why
  (D101); the approved summary is the only summary post and says who approved it (D96);
  no post promises a summary "when it is ready" any more, and a `session_summarised`
  event still queued from before D96 is dropped rather than posted. The "Recording
  stopped" line is gone: the table hears once, after the handoff. The bot's status reads
  "Recording · /help" while any recording runs (D158). `tests/test_faces.py` pins every
  face, and `python -m questboard_bot.preview --channel <id> --yes` posts every one,
  from invented examples, into a channel of the developer's own test server (D164, O17).
- **[webapp] Bot events carry what the posts need (lane 10, #736).** Every session event
  adds `number` and `voice_channel_id`; the poll adds `closes_at`, the reminder `rsvp`,
  the cancellation `cancelled_by`, the played post `duration_s`, the approval
  `approved_by`, and a slate change says whether a time was `added` and by whom. The
  bot's `/api/bot/sessions/{id}/timeslots` adds `number`. All additive; the bot contract
  stays at 2.
- **[bot] Reactions and taking things back (lane 10, EXT-3, #736).** Reacting to a
  confirmed session gains ❔ ("I might make it", D50) alongside ✅ and ❌, with mutual
  exclusion between the three enforced on the message (Manage Messages permitting); the
  confirmed post's footer says so. Voting on a proposed session now names the voter's
  whole slate in the acknowledgement ("A and C work for you"), not only the option that
  just changed. Taking a revealed card back down in Quest Board (O10) now deletes the
  bot's own Discord post too, and tells the campaign's other GMs (`reveal_taken_back`, a
  new bell kind). All additive: `BOT_CONTRACT_VERSION` stays at 2.
- **[webapp] The reveal message, and its removal (#736).** `POST
  /api/bot/reveals/{id}/message` records where a `shelf_reveal` embed landed
  (`shelf_reveals.discord_message_id`/`discord_channel_id`, migration
  `10b2c3d4e5f6`); `revoke_reveal` now publishes `reveal_taken_back` for the bot to
  delete it, and notifies the campaign's GMs other than the one who took it back.
  `BotAttendanceRequest.attended` is now optional alongside a new `rsvp` field
  (`yes`/`maybe`/`no`); the vote endpoint's reply carries the voter's `your_answers`.
- **[webapp] The D&D 5e sheet names what it adds up, as drawn.** Each number's
  working now reads "Chain mail 16 + Shield 2", "10 + 2 × (d10 → 8, 7) +
  Con 2 × 3", "Str 3 + Prof 2" and "2 + ⌊(3 − 1) / 4⌋" instead of generic
  labels, and penalties say their level ("Exhaustion 2") or their cause
  ("Chain mail, needs Str 13") (#737).
- **[webapp] Existing stat blocks become blocks on the new sheets, automatically.**
  On upgrade, every person's and creature's stat block turns into a creature
  sheet for its game — Pathfinder 2e, D&D 5e, a game added by a content pack,
  or the generic stat block when its game is gone — keeping who could see it:
  a block everyone could read stays readable by everyone at the table, and a
  GM-only or player-private one stays with the GMs. Nothing is lost: the old
  block is kept with the sheet, a value that doesn't fit the new sheet is kept
  aside rather than dropped, and the page's block is rebuilt the first time
  it's opened. The stat block editor on a page, the importer, "Stat block" and
  "Convert stats" all work on the sheet now; a drafted stat block fills the
  new block's fields and, once approved, lands on the page's sheet instead of
  in its text. Administrators can run `python -m app.sheets.rebuild_projections`
  (with `--dry-run` to see what it would do); the worker also does it once
  when it starts (#737).
- **[docs] The lane 9 drawing gains Actions and Rest… for the sheet build (#737).**
  Notes & actions lists a character's actions with their cost and full text, and
  the sheet header gains Rest… (D209); the drawing also drops its explanatory
  lines, the recap promise and the Foundry export (D208, D210, D200). The
  catalogue gains IS-459 to IS-462 and the survey is committed as
  `docs/design/lane11-build-contract.md`.
- **[webapp] The old stat block editor is gone; stat blocks are edited on the sheet.**
  On an NPC's or a creature's page, the editor now shows "Open the sheet" when
  the page has one and "Make a sheet" when it does not, in place of the form of
  fields. Saving a page with a `stats` value is refused with "Stats are edited
  on the sheet." Pages still show their stat block, and importing a campaign
  still brings stat blocks in (#737).
- **[webapp] Pathfinder 2e sheets read the way the game prints them.** The
  sums under a number now name the attribute they use ("Dex 4", "Wis 4") for
  class DC, spell DC and attack, and Strikes; Hit Points read "Ancestry 8 +
  6 levels 60 (Class 8 + Con 2 each)"; and a condition that has a value says
  it ("Frightened 1", "Stupefied 2", "Drained 1"). The numbers themselves are
  unchanged (#737).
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
- **[webapp] The email answer page now says when a session has started or been cancelled, and links to it; the Notifications page says which of Discord's two refusals stopped your DMs.**
  Answering a started or cancelled session from an email is refused (`409`) instead of reading as an expired link.
- **[webapp] Awarding XP is the GMs' alone (D241).** The campaign's "players can add loot" setting still lets players add items and gold, but no longer XP; removing or restoring an award is the GMs' too.
- **[repo] The backend test suite is much faster.** The local-Whisper `/health` probe is stubbed by default (tests that exercise it opt in with `@pytest.mark.real_asr_probe`), removing the ~8 s DNS-plus-timeout wait from about thirty recording-pipeline tests; a test network guard now fails any test that resolves an unmocked hostname (opt out with `@pytest.mark.allow_network`); and the synthetic-session harness (`@pytest.mark.synthetic`) is deselected from the backend CI job's `pytest -m "not synthetic"` since its own job already runs it. Full run: ~1,061 s before, ~536 s after (about 9 min).
- **[repo] CI's two slowest jobs now run in parallel pieces (#939).**
  - **Vitest was running on one worker.** CI jobs get 2 CPUs, and vitest's default is CPUs − 1, so the whole suite took 1,603 s. The frontend job is now two shards, each with `--maxWorkers=2`. Lint, the build and the audit run once, in shard 1.
  - **The journeys were running one project after another.** They're now a matrix of three jobs (desktop, phone, keyboard), each with its own stack. The one-worker constraint (per-IP login rate limit, one shared seeded database) is per stack, so no spec changes.
  - **Three prep-sheet test waits no longer fail under load.** Their explicit `timeout: 4000` was shorter than the suite-wide 5 s `asyncUtilTimeout`. The two that wait on the 1 s autosave now wait 8 s.
- **[webapp] Session emails no longer repeat "Quest Board" as a heading** under the brand line; they open with the news itself, as drawn (EX-040).
- **[webapp] The design system reference page, `/design`, now ships in production
  builds, for server administrators only.** Anyone else, signed in or not, gets
  the same "not found" page as any unknown address. Development builds still
  open it to everyone.
- **[webapp] Cards on the GM's table board are packed, and a new one lands beside
  the last card on screen.** A card nobody has moved used to take a slot by its
  place in the whole shelf, so a shelf whose cards had mostly been placed by hand
  drew a new one far down the board with empty slots above it. Unplaced cards now
  fill the first free spots around the ones the GM placed (which never move), and
  a note or a card added from Find goes next to the last card in view — to its
  right, else under it — never on top of another card.
- **[webapp] A campaign's export and import are handled on disk, an import
  is read within fixed bounds, and the largest import is a setting, 1 GB
  unless changed (#991 part 2, #1054).** An import used to hold the whole
  upload in memory, up to 100 MB, and read `data.json` out of it with no cap
  on what it unpacked to, so a small file could exhaust the backend's memory.
  That read is now bounded, and a file written to be expensive that is inside
  the bounds no longer exhausts a backend at its default 512 MB (the dearest
  found took about 117 MB while it was parsed). The bounds on `data.json` are
  low for that reason; parsing it in the worker, which would let them rise,
  remains (#1054).
  The upload is now received into a temporary file as it arrives and read
  from there one entry at a time: an entry's declared size is checked before
  it is read and its real size counted as it is, `data.json` may unpack to at
  most 8 MB and hold at most 400,000 values, and an archive with an encrypted
  entry, two entries of one name, more than 20,000 entries, or an entry
  compressed with anything but store or deflate (a bzip2 or LZMA bomb
  decompresses a whole block before the size is checked) is refused. Each
  refusal is a `422` that says what was wrong. Imports are also bounded while
  in flight: two at a time per worker process, one per user, and an upload
  that stalls for two minutes is dropped — so a slow or many-at-once upload
  cannot fill the server's disk or memory. An export is built in a
  temporary file and downloaded by the browser from a link, with its length,
  where the page used to hold the whole zip in memory first. **The largest
  file an import takes is now set on Admin → Import a campaign**: 1 GB by
  default, between 100 MB and 4 GB; a file over it is refused with a `413`
  that says so, before it has all arrived. Nothing about what an export
  holds has changed (export schema 17), and every older file imports as it
  did. **If you run a reverse proxy in front of Quest Board, raise its upload
  limit for `POST /api/campaigns/import`**: the bundled nginx sets none on
  that route, but yours has its own. Exports and imports now need disk
  rather than memory; `TRANSFER_SPOOL_DIR` says where. See
  `docs/OPERATIONS.md`, "Campaign imports and your proxy's upload limit" and
  "Campaign exports and imports: size, time and disk".
- **[webapp] A campaign's export now carries each quest's details and each
  character sheet and stat block, and an import brings them back (#991,
  part 1; export schema 17).** A quest used to come back as a plain page: no
  status, giver, reward or objectives, and so not in the quest log. A
  character or a stat block came back as the block its page printed, with no
  sheet behind it. Both now travel on the page's own entry in `data.json`
  (`quest` and `sheet`), so they go where the page goes, into the bin with a
  binned page. **A quest** keeps its status, giver, reward, sessions, story
  arc and objectives; a hidden objective stays hidden. **A sheet** keeps its
  values, its rows, the damage taken and conditions, its locks, its kept
  rolls and the day it was made, and a character's player owns it again once
  the GM gives their placeholder to their account. Nothing is shown wider
  than it was: an objective or a field for the table or the main party comes
  back as it was, and one for named people or one person comes back for the
  GMs only until a GM shows it again.
  **A sheet's version history does not travel:** the sheet arrives with one
  version, "Imported with the campaign", and "Put back" has nothing older to
  offer. **A character still being started does not travel:** its player
  starts it again in the new campaign.
  **A sheet is only ever put under the definition it was made under.** The
  built-in ones are on every server; for a content pack's, the import looks
  for the identical definition and installs nothing, so a sheet whose rules
  are not on the new server is left out and its page arrives with its
  printed block as before. The import says so: under "Imported …" it lists
  each such page with the rules it needs (`sheets_left_out` in the
  response), and once an administrator has loaded those rules as a content
  pack, importing the file again brings the sheets. Rows from a pack the new
  server lacks read from their kept copy, marked as removed.
  **XP is what it was.** The campaign's parties and who was in them now
  travel, and an XP award keeps whose it was and the day it was given, where
  an import used to make every award the one party's: with sheets arriving,
  that would have counted every award on every sheet and lit "Level n is
  waiting" for characters who had earned none of it. An award to a party is
  that party's; an award to one character counts for nobody until that
  character's placeholder is claimed, and is the character's again then; an
  award to somebody or some party the file does not hold stays in the ledger
  and counts toward no sheet. A claimed character is in the party it was in,
  and one who had left or retired is not put back in the main party. The new
  campaign is linked to the same game system and levels the same way.
  A quest's file under `wiki/` gains a `## Quest` section and a page with a
  sheet a `## Stat block` section. A Quest Board older than this one refuses
  a schema 17 file by its version. An archive from before this release
  imports as it did, with two differences, both refusals or narrowings: a
  printed block's line for named people now comes back for the GMs only, and
  a page whose `stats` is not a stat block (a file edited by hand) is refused
  with a message naming the page, where it used to import and then fail each
  time the page was opened. Maps and handout files are still to come. See
  `docs/API.md`.
- **[repo] Changelog entries are now fragments in `changelog.d/`, gathered
  into `CHANGELOG.md` at release.** Every PR used to add its bullet
  directly at the top of `[Unreleased]`'s section lists, which clashed
  between PRs merged close together. Now each PR adds a small file under
  `changelog.d/` instead; `make changelog` (`scripts/changelog.py assemble`)
  gathers them at release time, and `make changelog-check` (also run by CI)
  validates them. See `changelog.d/README.md`.

**Fixed**
- **[bot,webapp] `/record start`'s refusals could leak publicly, and a refused
  start could leave the session live (#843).** `record_start` deferred
  publicly, so the first followup after it — including SESSION_NOT_FOUND, the
  backend's 409s, a failed voice join, and D171's private "couldn't announce"
  warning — inherited that visibility regardless of its own `ephemeral` flag.
  The defer is now ephemeral, and the announcement itself is posted through
  the channel rather than the interaction followup, so it stays public.
  Separately, the bot used to flip a session to `in_progress` (D116) in the
  same backend call that checked D10/D123, before joining voice, so a voice
  join that then failed left the session live with nothing being recorded.
  `POST /api/bot/sessions/{id}/recording-started` gains an additive
  `?dry_run=true` (no contract bump): the bot now checks with a dry run
  before joining voice, and only flips the session after it has actually
  joined and started capture.
- **[webapp] A rule's Find result says its level too** (lane 5, #731). `kindOf()` already
  put a creature's or spell's level on the shelf card's own badge ("Creature 2",
  a567348a), but Find and the app-bar search read a rules hit's line from a
  separate, server-composed field that carried the kind alone. `search.py`'s
  rules line now shows "creature 2 · …", the same shape, so a hit reads the same
  word as the card it opens into.
- **[webapp] A route's write is committed before it answers** (#851). The request's
  database session committed when FastAPI closed its dependencies, and FastAPI closes a
  yield-dependency at its default scope *after* the response has been sent. So a route
  that left its commit to the session answered 200 before its write was durable: the
  client's next request could miss it (lane 6's vote grid, pressed twice 100 ms apart,
  found no vote the second time), and a commit that failed was logged after the client
  had been told it succeeded. Every `Depends(get_db)` is now `scope="function"`, which
  commits when the route returns and before a byte is sent, so a failed commit is a 500
  and rolled back; a test fails the build on one that is not. Casting a vote also no
  longer fails when its Discord "Vote Update" can't be queued — the broker fails fast on
  the promise that a request-path enqueue is non-fatal, and this one wasn't — and the
  vote is committed before that notification is queued, since the bot reads the tally
  back when it gets one.
- **[webapp] A slow or unreachable Redis no longer freezes a backend worker** (#841).
  Queuing background work (`.delay()`) is blocking network I/O, and 47 call sites
  in 12 modules made it on the event loop — among them every in-app notification,
  so confirming a session did it once per member. While it waited,
  nothing else in that worker ran. Measured: a stopped Redis held the loop 19 s per
  call, and a paused one indefinitely, because the result backend had no socket
  timeout. Publishes now run on one dedicated thread per process (`app/enqueue.py`),
  with the same ordering and error handling as before, and the result backend is
  bounded like the broker already was (2 s timeouts, two retries), so a paused Redis
  costs a request about 8 s and a stopped one well under a second. A test fails the
  build if a publish is written on an async path again.
- **[bot][webapp] A recording is never started without being announced** (#839). The
  announcement is the one thing the group's standing consent asks for, and a recording
  started from the web page could run without one: a campaign with no Discord channel
  sent the bot channel `"0"`, which it could not find and so recorded silently, and an
  announcement that failed to post (no Send Messages, a deleted channel) came *after*
  capture had started, so the bot kept recording while the page said it had failed. The
  bot now announces first and records only once somebody has been told — in the
  campaign's channel (or, for `/record start`, the channel the command was run in), else
  in the voice channel's own chat, where the people being recorded are. If it can post in
  neither it leaves the voice channel, captures nothing, and says why: on the web page as
  a 409 in the recording panel, and to the GM privately in Discord. The backend no longer
  sends a channel the campaign doesn't have; `/record/start`'s answer gains
  `announced_in` (`"channel"` or `"voice_chat"`). Additive, so no contract bump: a bot
  from before this still reads a start with a channel as before, and refuses one without
  (which the page words plainly), and this bot treats an older backend's `"0"` as no
  channel. The "Recording uploaded" post and `/record stop`'s reply no longer promise
  the summary in the channel: under D96 the GMs find it in Quest Board, and Discord
  hears only once one of them approves it.
- **[webapp] A pending wiki proposal is no longer readable before a GM has seen it**
  (#836). `GET /api/campaigns/{id}/lore/{entry_id}` and its `/versions` history only
  excluded trashed entries, not unaccepted bot proposals, so any campaign member who
  knew or guessed a proposal's id could read its full body — and confirm it
  exists — before a GM ever reviewed it. Both endpoints, and the approved-relationships
  list filtered by an entry id, now treat a pending proposal as not found for anyone
  but a GM, with the same 404 body as a missing id.
- **[webapp] The last administrator can no longer be demoted or deleted** (#835).
  `PATCH /admin/users/{id}/admin` refused a revoke, and both account-deletion paths
  (self-service and admin-initiated) refused a delete, if it would leave the site
  with zero administrators — whether the target was the caller or someone else. Both
  now return 409 with a plain explanation instead of leaving a server nobody can
  administer.
- **[webapp] Two quick votes on the same slot no longer race into a 500** (#844).
  `PUT …/timeslots/{id}/vote` read the existing vote and then inserted or updated,
  so two requests for the same slot and user could both see no row and both try to
  insert, and the loser hit `uq_votes_slot_user` as a real `IntegrityError`.
  `vote_service.upsert_vote` now does one `INSERT … ON CONFLICT DO UPDATE` on that
  constraint, so the second writer updates the row the first just created instead
  of colliding with it.
- **[webapp] A carried card taken off the shelf stays off it** (lane 5, #731). Taking a
  pinned card off a later session's shelf deleted it, and the next read of the shelf —
  the page polls every 20 seconds — found the pin with no card and made the card again;
  the sweep's "Let it go" did the same. Taking a card off is now a soft delete
  (`shelf_cards.removed_at`, migration `c3d5e7f9a1b2`) that the pin respects, and
  `POST /api/sessions/{id}/shelf/{card}/restore` is its undo (D12): the card comes back
  with its place, notes, scene, player text, pin and reveal. The pin still carries the
  card to later sessions. A reveal of a card taken off keeps naming it. Adding a wiki
  entry or rule already taken off tonight's shelf brings the same card back. A card taken
  off leaves tonight's scene counts, This week's prep count and the cold open's carried
  count, and a copy from another session neither copies one nor puts one back.
- **[frontend] No white band beside a signed-in page** (D110). The frame's wrapper for
  the pages not yet rebuilt painted `bg-white`, which showed to the right of every
  rebuilt document narrower than the window — most of a 2560px screen. It is paper
  around a rebuilt page now (the old pages keep their white), and the public pages'
  paper reaches the window's edges.
- **[frontend] Settings → Recording, retention & AI fits a phone** (D110 render sweep).
  Its retention choices pushed every switch off the screen: a form's column is now never
  wider than the form (`minmax(0, 1fr)`), and the retention strip's labels wrap.
- **[frontend] A toggle row is no wider than a form's column** (D110): on a big screen
  Invites' approval switch sat a monitor's width from its words.
- **[webapp] The count beside "Needs you" drops when you answer something** (R1-1,
  #727). The frame read what needs you once per app load, so a vote, an "Are you
  in?" or an approval left the Contents count where it was however many pages you
  walked through, and only a reload brought it down. It is read again on every
  navigation and after any write that can answer an item — every session write but
  the notes' autosave, a session made, a wiki suggestion taken or dismissed, a join
  request settled, and anything that changes the campaign list — through the same
  announcement the campaign list already listens to.
- **[webapp] The calendar feed has a name** (R1-2, #727). Neither ICS document said
  what it was called, so Google Calendar, subscribing by URL, named the calendar
  after the URL. The feed now carries `NAME` and `X-WR-CALNAME` "Quest Board" with a
  description; a session's download is named "<campaign> · Quest Board". Both are
  escaped as RFC 5545 text and folded at 75 octets.
- **[webapp] Settings → Recording, retention & AI no longer crashes on load** (R1-5,
  #729). The page mapped over the whole transcription-languages answer, which is an
  object with the list inside it, and threw "map is not a function" the moment it
  arrived — on every campaign. The test stub had been a bare array. It reads the list
  from `languages` and takes only an array; and "After a session" is its own
  component now, so a throw inside it fails that section alone rather than going
  past its boundary to the whole route.
- **[webapp] The Read tab no longer lists everyone under "Nobody has said who was
  there yet."** (R1-6, #730). With no attendance taken the sentence was drawn with the
  whole membership under it, unmarked, which read as the list of who was there. It is
  the sentence alone until somebody is marked.
- **[webapp] No issue number in the Accessibility page's words** (R1-3, #728).
  "(#367)" sat beside WCAG 2.2 AA in the lead. A test now draws every public page and
  fails on an issue number or a decision id in what a reader sees.
- **[webapp] Home tells the GM about a summary to review when the audio was binned on
  transcription** (#730, found by J5). "Needs you" listed "A transcript to review" only
  while a recording's audio was `ready`. "Bin once transcribed" — the instance default
  — moves it to the bin the moment the transcript is saved, so on an install left at
  its default the GM was never shown the row, while the bell said "A transcript to
  review" and the Review tab said "Waiting for you"; a withdrawn approval dropped off
  Home the same way. The row is now a summary nobody has approved whose audio is
  `ready`, or in the bin and not yet swept (D96: approval is of the content, not the
  file). Restored audio of an already-approved summary no longer shows as waiting.
- **[webapp] A campaign without Discord is told its session is confirmed by email,
  every time** (#129, #730). The email backend read the SMTP settings through the
  pooled database engine on a throwaway event loop, so the first read in a worker
  process left a connection bound to a loop it then closed, and every later one in
  that process failed "attached to a different loop" — logged as a warning and
  treated as "no mail server", so the confirmation — and the reminders, calendar
  invites and notification emails that share the read — was silently not sent.
  Whether a group heard depended on which worker process took the task. It reads
  through `task_session()` now, as the task code around it already did. Found by
  J2's no-Discord journey, and pinned by a unit test.
- **[webapp] Tests that waited for the first thing and asserted a later one**:
  an audit of the frontend suite for the race behind this week's flaky runs —
  a wait that ends on something drawn at first paint, then a read of something
  a request or a timer later. Twenty tests in five files were in that shape:
  the frame's footer read its version (from `/api/meta`) straight after the
  footer appeared; Profile's and Notifications' tests read sections and the
  grid straight after the page's first paint, while each was still behind its
  Busy line, so both `open()` helpers now wait until nothing on the page is
  loading; New campaign's tests paid the page's cold lazy import inside their
  first wait, and now warm it in a `beforeAll`, as Home's do; and the
  Generator panel asserted an exact elapsed second against a clock that also
  moves with real time. Separately, `test_backup_tasks.py` and
  `test_audio_tasks.py` failed when run on their own — they write through the
  app's own session and never asked for the fixture that builds the schema —
  and now depend on it, as `test_backup_offsite.py` already did.
- **[webapp] A played session's row shows its recap, instead of always saying
  "No recap yet"** (D91, #729): the sessions list computed its first-sentence
  cut from `session.summary`, a field the list endpoint has never sent, so
  every played row fell back to the empty state regardless of whether the
  session had a summary. `GET /api/campaigns/{id}/sessions` now returns
  `recap_line` — the same cut Home's card already shows, via the one function
  both read — and the list's filter matches it alongside the title.
- **[frontend] The story's chapters no longer print a literal `---` between
  them** (#773): a markdown thematic break an LLM sometimes drops between
  sections was rendered as its own paragraph of dashes, on both the storyline
  page and the wiki front page. A paragraph that is only rule characters is
  dropped now, on both.
- **[webapp] Content-pack import errors no longer show raw exception text**
  (#781): a failed URL fetch built its 400 response from `str(exc)` —
  `httpx`'s own wording, unreviewed for what it might say to an importer — and
  five places across the orcbrew, Foundry and 5etools adapters did the same
  from inside their own `AdapterError` message (a corrupt zip, an unreadable
  file, EDN that will not parse). All six now say what went wrong with the
  file in plain words instead, and log the real exception for debugging. A
  reader-facing `AdapterError` message that was already written for the
  importer — "Record 1 has no name.", "A .qbpack must contain records.jsonl…"
  — is unchanged; those already said the right thing.
- **[webapp] Archive, export & delete names the bin's actual grace period,
  not a fixed thirty days** (#729): the page's "30 days" was a front-end
  constant nothing kept in sync with `settings_service.get_trash_retention_days`,
  which an administrator can change (floored at 7). `GET /api/campaigns/{id}`
  now carries `trash_retention_days`, and the page reads it.
- **[frontend] More dark-only colours: alert banners, bare status words, and
  VotingGrid's grey** (#794, WCAG 1.4.3). Follows #793's sweep. About twenty full-width
  error/success/warning banners in Admin, the campaign page and the wiki front had no
  light-mode pair (`bg-red-900/40 … text-red-300` and similar), so light mode showed
  pale text on a translucent dark wash; they now carry a light pair (e.g. `bg-red-50
  border-red-200 text-red-800`) with the dark look kept behind `dark:`. Bare status
  words with no light pair (`text-green-400`, `text-red-400`) in the Quest Log, Prep's
  arc and thread status labels, the Loot Ledger's gold amounts, the wiki's entry-type
  colours, and VotingGrid's winning-slot score now have one too. VotingGrid's base grey
  for an unvoted cell, `text-gray-500 dark:text-gray-600`, measured 2.66:1 in dark mode;
  it's now `dark:text-gray-400` (7.73:1), the same pair #793 established elsewhere.
  The Loot Ledger's and the wiki front's error lines and delete buttons, bare
  `text-red-400` at about 3:1 on white, are `text-red-700 dark:text-red-400`. The wiki
  front's amber text and its white-on-amber count badges have moved from amber-600 to
  amber-700. Every pair was checked by computing WCAG contrast from Tailwind v4's `oklch` palette
  in both modes, against the surface it actually sits on; translucent banners were
  composited over the page first. Colour meaning is unchanged throughout.
- **[webapp] Erasing one member no longer keeps everybody else's recordings longer**
  (#791, R1). Both retention windows counted from when a session's transcript was last
  *touched*, and a member erase rewrites that on every session it scrubs — so erasing
  Ade from a 25-day-old session under a 30-day policy kept everyone else's audio and
  words from it for another 30 days. A reprocess restarted the clock the same way.
  Retention now counts from **when the session's audio was first processed**, a new
  write-once stamp (`sessions.audio_processed_at`) that neither an erase nor a reprocess
  moves; the nightly sweep and the retention preview move together. A session whose
  audio is being processed is never caught either, whatever its dates, so the sweep can
  no longer bin a recording out from under its own reprocess. The migration copies each
  row's existing anchor into the new stamp, so — apart from a session mid-processing,
  which now waits for its run to land — nothing is kept or deleted differently on the day
  of the upgrade; a session already erased or reprocessed before it keeps the later date
  it had. A failed run still counts from its last update, as before.
- **[frontend] Two more contrast sweeps: the faint-line grey, and a set of
  status chips with no light-mode colour at all** (#772, #775): sixteen sites
  across the shelf, planning and session pages used `text-gray-400
  dark:text-gray-600` for a hint, a count or a "carried" note — 2.6:1 in light,
  2.7:1 in dark, against a 4.5:1 requirement for normal text — and are
  `text-gray-500 dark:text-gray-400` now, the pair #770 established for
  `WikiFront.jsx`. Separately, about twenty status chips (RSVP, the
  post-session checklist, content packs, votes, recordings, wiki suggestions,
  Admin's "Configured" and "Admin" pills) were built dark-only —
  `bg-{color}-900/50 text-{color}-300` with no `dark:` in front of either
  class — so a light-mode reader saw a near-black chip at as little as 1.2:1.
  Each now has an opaque light pair (`bg-{color}-100 text-{color}-800`) behind
  a `dark:` prefix on the classes that were already there, keeping the colour's
  meaning (amber = maybe/running, green = yes/done, red = no/failed) and every
  ratio checked against Tailwind's own oklch palette, composited over its
  paper where the dark background is translucent: every pair is at least
  5.5:1 in both modes. Also fixed on `SessionDetail.jsx` and the children it
  renders (`ColdOpenPanel`, `SessionHighlights`, `TitleSuggestions`,
  `VotingGrid`): a winning time slot's "Confirmed" label and its `green-900/20`
  panel (1.2:1), the confirmed-time line and its "your time" secondary line,
  and every plain `text-indigo-400` link and heading, which was 3.0:1 on white
  and, on the one still using `indigo-500`, 4.4:1 in dark as well.
- **[frontend] An a11y-baseline entry can now target a campaign page** (#771):
  `A11Y_BASELINE` looked itself up by exact pathname, which cannot match a
  campaign address carrying that run's UUID. A key may be a `:param` pattern
  now, react-router's own spelling (`/campaigns/:id/planning`) — looked up
  exact-first, then the first matching pattern, with `"*"` layered on in
  addition as before. And an entry with no issue reference in its `owner` text
  now throws at import time rather than sitting as debt nobody is named
  against. The baseline itself stays empty; this sweep left it with nothing to
  list.
- **[frontend] The Contents keeps up with what you do in the same tab** (B11). It read
  the campaign list once per visit, so a campaign made, joined, left or renamed was
  missing from the rail — or wrong in it — until a reload. It now reads the list again
  on every change of page (answered from the client's short cache, which every write
  empties) and after any write that can change it, so a rename in Settings or stepping
  down on Members shows in the rail without going anywhere.
- **[frontend] A dirty Profile no longer asks "Leave without saving?" of the bell's own
  link** (D22): `/profile#notifications` is the Notifications section under another name,
  and the leave prompt now knows it, as the Contents already did — a jump down the page
  you are on is not leaving it.
- **[webapp] A campaign kept above a later retention cap can save its settings again**
  (#778, D24). A campaign whose stored retention override outlives a cap set after it was
  written keeps that preference on purpose, but the Recording, retention & AI page sent
  every retention field on every save and `PATCH /api/campaigns/{id}` checked every field
  present — so not a single toggle on that page could be saved. The server now checks
  only a retention field whose value actually changes, and the page sends only the ones
  the GM changed. An over-cap value still cannot be newly set (same 400, same sentence),
  and the stored one is still clamped on read, so the nightly sweep obeys the cap either
  way.
- **[webapp] A backup shipped off-host can be read back** (#753): a backup that was
  copied to an rclone remote recorded the (redacted) remote in place of the dump's local
  path, so its file could not be found again — and the setup wizard's and Admin's
  read-back reported "No local copy" for exactly the servers that had set up an
  off-host copy. The two are now recorded side by side: `destination` is only ever the
  dump's path on this server, and the new `remote_destination` says where it was
  shipped. Admin → Backup shows both. A run that fails after the dump is written (the
  audio snapshot, or shipping) now still records where the dump is. **Includes a
  migration** (`d0e1f2a3b4c5`, head after upgrade): shipped backups recorded before it
  have their remote moved into the new column and no local path, which was never
  stored; the read-back says so rather than guessing. Downgrading drops the column,
  keeping a newer row's local path.
- **[webapp] Scheduled backups no longer delete themselves when manual dumps pile up**
  (#753): retention counted `make backup-now`'s `questboard_manual_*.dump` files as
  the newest backups, so each one pushed a scheduled dump out — and with as many manual
  dumps as the retention count (five, by default), every run deleted the dump it had
  just written and still recorded a success. Retention now prunes only the files the
  schedule writes, and never the operator's manual dumps.
- **[webapp] An rclone remote's parameters are always redacted** (#753): a *named*
  remote with connection-string parameters (`s3-backups,secret_access_key=…:bucket`),
  and an inline one with a quoted value containing a colon, were stored and shown in
  the backup history, the audit log and error messages with their credentials intact.
- **[frontend] Settings → Discord no longer wipes what you typed when you test the
  channel** (#729): a test re-read the campaign by going back through the page's
  loading state, which took the form down and drew a fresh one from what was stored —
  so a test of values not yet saved erased them, and its verdict never appeared. The
  same thing made "Saved" vanish the moment it showed, on Discord and on Recording,
  retention & AI. A section that changed the campaign now re-reads it quietly, keeping
  the form on screen.
- **[webapp] The sessions list says how many times a vote is choosing between**
  (#729): it said "0 times" under every open vote, because the list's rows never
  carried the count. `GET /api/campaigns/{id}/sessions` now returns
  `time_slot_count`, counted for votes in one query; "1 time" is no longer "1 times".
- **[frontend] Players can reach the quest log, the loot ledger and an ownership offer
  again** (#729): since lane 3 moved the old campaign page to `/campaigns/:id/manage`,
  its only door had become a row inside Settings, which is the GM's — so a player
  could reach none of the three. The Contents now has **Quests & loot** for every
  member. And because ownership can be offered to any member while the bell's "has
  offered you this campaign" links to This week, This week now shows an offer
  addressed to the reader, with **Answer** leading to where it can be accepted or
  declined. This week's getting-started checklist also goes straight to the Settings
  section each item is about, rather than to a panel on the old page.
- **[frontend] A navigation caught by the leave guard just after a save goes ahead**
  (#729): if an edit was saved between the click and the guard's answer, the guard
  cancelled the navigation instead of letting it through, as its own comment said it
  would — so the click was silently lost. It proceeds now. And `useLeaveGuard` no longer
  puts two identical `beforeunload` listeners on the window.
- **[frontend] A server failure's own words no longer reach lane 3's pages** (#729; SH-7,
  `CA-003`, `IS-370`): Members, the session form, and Settings → Discord and Recording
  showed a failed request's message verbatim, so a 500 read "Not saved — Internal server
  error" and a dropped connection "Failed to fetch". They now show the server's sentence
  only when it is one written for a person — a 4xx such as "A campaign cannot keep
  recordings longer than this instance allows…" — and their own plain words otherwise
  (`utils/plainError.js`).
- **[frontend] The wiki front page's "Last updated" line is readable** (#726):
  it was #99a1af on white at 12px — 2.6:1, where WCAG 2.2 AA asks for 4.5:1 —
  and about the same in dark. Found by J6's accessibility scan, which is the
  first thing ever to put a generated story in front of that line. The rest of
  the page is lane 8's to rebuild; this was one class on one paragraph and a
  page every member of a campaign reads.
- **[frontend] A session's time is the reader's own again** (#729, lane 3; D17,
  which supersedes `IS-003`). Lane 1 printed it in the *campaign's* zone, and
  #762 then moved Home's "Needs you" rows onto the campaign's zone so the two
  would agree — the disagreement was real, but it was settled in the direction
  D17 rules out. D17 is **one time, always the reader's own, always carrying
  its abbreviation**: two times make the reader work out which one is theirs,
  and the abbreviation is what tells a traveller their device has moved. The
  campaign's zone is still carried on every payload with a session time on it,
  and is still needed — to be reconciled *to*, not displayed. Home's campaign
  cards, Home's Needs you rows, This week and the sessions list all print the
  reader's clock now, and This week draws D17's reconciling line — "the table
  calls this Monday's session — you are 6 hours ahead" — when, and only when,
  the reader's *day* is not the table's.
- **[frontend] Section eyebrows are sentence case, as the look decided** (#728):
  every small heading in the app — *On this server*, *An invitation*, *Campaign
  analytics*, the Contents rail's groups, every field name in a definition list —
  read as tracked capitals, AN INVITATION where the drawings read An invitation.
  The prototype's look retires the kit's capitals in as many words, and it is on in
  every page of it, so sentence case is what every mockup reviewed and signed off
  actually shows; the design system's port took the kit's rule and the look's
  tokens but not the look's own three properties. It also reads better: the colour
  that comes with sentence case is the higher-contrast of the two, 8.1:1 in light
  and 9.8:1 in dark against the page, where the retired one was 5.5:1 and 6.7:1.

- **[frontend] The design system's base no longer depends on the bundler for its
  place in the cascade** (#728). Half of what a component's stylesheet claims, it
  claims at the *same specificity* as `src/ui/base.css`: the base scopes the type to
  `.qb`, and the shell puts `.qb` on each chrome piece, so `.qb { background:
  var(--paper) }` and `.appbar { background: var(--chrome-bg) }` are both `(0,1,0)`
  **on the same element** — as are `.qb a` and each of `a.btn--primary`, `.foot a`,
  `.appbar a`, `.toc--sub a`. Every one of those ties is meant to go to the component,
  and did, only because base.css was emitted first; `main.jsx` orders its imports for
  exactly that reason and says so. What that cannot survive is chunking. Adding a
  second eager consumer of the library tipped the bundler into emitting its CSS as a
  chunk of its own, a shared chunk's stylesheet is linked *before* the entry's, and
  base.css landed last: the app bar and the Contents rail lost `--chrome-bg` while
  their contents kept the near-white `--chrome-ink` that is right on navy, giving 82
  contrast violations across the frame, and a primary link-button's label went the
  same way. The base is in a cascade layer now (`@layer qb-base`), and an un-layered
  rule beats a layered one whatever order they load in — so "a component wins over the
  base" is a fact about the stylesheet rather than about the bundler's output. Caught
  by the journeys' axe gate.
- **[frontend] A full-page stop spoke in the wrong face** (#728): the line the app
  says in the world's voice — *The gate stayed shut* — is the one heading in the
  product that steps out of the display face on purpose, so that it is softer than
  the furniture around it. The design system's port flattened it back to the display
  face; it is the drawing's again. Lane 2 is the first lane to put a stop on a page
  anybody reaches.

- **[webapp] Signing in comes back to where you were** (#728, lane 2): `?next=` only ever
  honoured two shapes — the Discord linking round trip, and an invite link — so a session
  that ran out mid-page sent you to Home afterwards, whatever you had been reading. It
  accepts any same-origin path now, and refuses everything else by rule rather than by
  allowlist: a protocol-relative `//` or `/\`, a backslash anywhere, any control character,
  a scheme or an authority, and a `..` segment. That last one cannot actually leave the
  origin — but what makes that true is dot-segment removal performed by the *browser*, not
  by us, and a path that says `/join/…` and lands on `/admin` is lying about where it goes.

- **[webapp] The two Discord link pages are in the redesign's clothes** (#728, lane 2,
  `EX-047`/`EX-048`): the expired-link and already-linked-elsewhere pages that a bot DM
  opens are drawn with the design system's tokens, in light and dark, and say the plain
  thing. They stay a second, standalone implementation on purpose — the backend renders
  them, outside the app, and sharing a component with the app would mean shipping the app
  to draw two sentences.

- **[frontend] The bell listed nothing while counting everything** (#727, found by the
  journeys). The badge is the server's own unread count, and the panel drops a
  notification whose kind it does not know — so a shell that handed
  `/api/me/notifications`' twelve kinds straight to a component that knows eight drew
  "3 unread" over "Nothing needs you". The frame maps them now, and two kinds the kit's
  mock-up had no row for — somebody joined, an ownership offer — have icons.
- **[frontend] The bell's "Notification settings" link was invisible** (#727, found by
  the journeys). `.appbar a` colours the bar's links for the dark chrome, and a popover
  hanging off the bar is a descendant of it: the link came out at **1.07:1** on the
  panel's paper. The same fault as #745's `.menu__name`, in the places a colour is set
  rather than inherited; search's "All N in …" had it too.
- **[frontend] The account menu's identity block and theme strip are valid menu children, and
  its name is readable** (#745).
- **[repo] The synthetic session harness's guard tests run 40% faster** (#684).
  They were spending almost half their time asleep: one test makes every
  span of one track return 500, and the production span-retry backoff then
  waited 1s and 2s between attempts on each of that track's 38 spans — 114
  seconds of `asyncio.sleep` in a test measured at 127. The backoff is now
  zero for that file only. The retry *count* is untouched, so the guard
  still asserts what it always did. The file drops from 271s to 152s.
- **[repo] The feedback site's tests now run in CI** (#675). The site is where
  the whole redesign is reviewed — one page per lane, eight lanes planned, each
  needing a route — and nothing ran its 80 tests. #673 shipped a lane page with
  no route as a result: the test that would have caught it existed and was never
  executed. There is now a "Feedback site tests" job, its dependencies are
  pinned in `requirements.txt` (which the image installs too, so CI, the
  container and a local run are one environment), and two new tests derive what
  must answer from the folder rather than a hand-kept list — every
  `static/prototype/*.html` at its route, and every shared asset reachable. A
  page added without its route now fails in CI instead of 404ing in front of a
  reviewer.

- **[webapp] A campaign's spoken language setting sticks** (#419). The campaign
  page always read it back as "Detect automatically", whatever had been saved,
  so saving the edit form for any other reason quietly put it back to detect —
  and a group that had set its language got the auto-detection it had opted
  out of. The setting was stored correctly; it was simply never sent back to
  the page.

- **[webapp] Signing up works again on an instance with `INVITE_CODE` set**
  (#643). When the login page lost its invite-code box, the check behind it
  stayed, so every new player was refused — after signing in with their
  identity provider, with a message telling them to enter a code there was no
  longer anywhere to type, and with the invite link they had followed thrown
  away. Following a working campaign invite link now gets a new player through
  the gate: they are signed up and put straight into the campaign (or into its
  approval queue) in one step, and if the link has died in the meantime no
  account is created at all. The instance code itself still works as before.
  A code containing non-ASCII characters no longer surfaces as "a database
  error occurred".

- **[webapp] The "Processing…" clock no longer restarts when a session is
  edited** (#534). The elapsed timer on a session page counted from the
  session's last change, because nothing recorded when processing began — so a
  GM renaming the session twenty minutes into transcription saw the clock drop
  back to zero, and a long run could look like a fresh one. It now counts from
  the moment the recording was handed over (or retried), which the session
  records. Sessions already mid-processing when you upgrade keep the time they
  were showing.

- **Moving a campaign to another Quest Board keeps how its names are heard**
  (#580). A character can list the ways the transcriber mishears their name —
  "Vic" for Viquilonto — and it is what stops a whole evening's transcript
  spelling them wrong. Exporting a campaign and importing it elsewhere dropped
  that list silently: the export never carried it, and an imported member is
  held as a placeholder until you assign it to a real account, with nowhere to
  keep one. Exports now carry the list, the placeholder holds it, and assigning
  the placeholder puts it back on the character. Older exports still import
  exactly as before — they simply have no list to carry.
- **Fewer phantom lines in a transcript, and your names spelled the way you
  wrote them** (#574, #576). Quest Board tells the transcriber your campaign's
  names before it listens, which makes it far better at getting them right — but
  on quiet stretches the transcriber sometimes hands one straight back as if
  somebody had said it. It was already dropping lines that were nothing but a
  whole name; now it also catches the far commoner case of a *piece* of one
  ("Fulfillment" on its own, from *Office of Prophetic Fulfillment*), and a
  character's name repeated with nothing else around it. A name said once on
  its own is still kept — that is somebody calling out. Separately, names with
  a bracket or an abbreviation in them were being sent to the transcriber with
  the end chopped off, so "Viquilonto (Viq)" went as "Viquilonto (Viq" and
  "Whispering Lantern Supply Co." lost its full stop; they now go whole.

- **[webapp] Approving a wiki suggestion you had already deleted now says so**
  (#630). It previously reported success and then did nothing you could see:
  the suggestion left the review queue but stayed in the trash, so it never
  appeared in the wiki and was eventually cleared out with the rest of the
  trash. It took a stale browser tab or a repeated request to hit — the review
  page itself never offers a deleted suggestion — but there was no way to tell
  it had happened. Approving a deleted suggestion is now refused, and the
  suggestion stays in the trash as a suggestion, so restoring it puts it back
  in the queue where you can approve it properly.

- **[webapp] The count of suggested wiki updates matches the page it links to**
  (#524). The number shown beside "suggested wiki updates" counted suggestions
  a GM had already deleted, so it could promise more than the review page
  listed — and it disagreed with the dashboard's "Needs you" figure, which has
  always counted correctly. Because that number is also what the review page
  pages on, a large enough gap offered a page of suggestions that came back
  empty. Deleted suggestions are now excluded from both.

- **[bot] A recording that fails while being packaged up no longer loses the
  audio it had not got to yet** (#520). When a session stops, each speaker's
  track is packaged one at a time and the original released as it goes. If
  something went wrong partway — the disk filling up is the realistic case —
  the cleanup step then deleted the originals of every speaker not yet
  reached, which was the only copy of them. Those tracks are now kept, and the
  half-finished session is marked so that the next time the bot starts it
  finishes the job rather than sending the incomplete version: the remaining
  speakers are packaged up, the names of the ones already done are carried
  over, and the whole session goes to Quest Board together with the length the
  interrupted run had measured.

- **[bot] The Recording panel no longer claims every session is falling behind**
  (#565). The live panel showed each speaker's captured time at one sixth of
  its true value, which tripped the amber "Recording timeline is falling
  behind" warning on every recording longer than about two minutes and told
  GMs to stop and report a recording that was, in fact, perfectly healthy. The
  panel was still converting bytes to seconds at the old 48 kHz stereo rate;
  recordings have been converted to 16 kHz mono as they are captured since
  v4.1.0. The figures are now derived from the rate the recorder itself
  writes, so they cannot drift apart again — and the warning is once more
  worth reading, because it now only fires when a track really has fallen
  behind the session clock.

- **[webapp] Each audio retention choice now means what it says** (#834). The
  default mode bins a recording once the GM approves the session's summary —
  the setup wizard's "Bin it once approved" and the public Privacy page have
  always said so — not the instant transcription finishes, before anyone has
  read it: a recording is now `ready` and reprocessable for as long as it
  takes a GM to get to it, whatever the default is. "Keep for N days" and
  "Keep it" no longer get overridden by approval either — approving used to
  bin the audio under every mode, so "Keep it" meant "until approved" and
  "Keep for 30 days" meant "30 days or approval, whichever came first". A
  failed run is unaffected either way: it keeps its usual debug window so it
  can still be reprocessed. **Self-hosters:** audio is now kept longer by
  default than before this fix, not less — a recording that used to be binned
  the moment it was transcribed now waits for the GM. The stored setting is
  renamed `trash_after_processing` → `trash_after_approval`; both the new and
  the old spelling (and the pre-#427 `delete_after_processing`) are read, so
  nothing needs to be re-saved.
- **[webapp] Level up no longer offers another class's feat as if it could be taken.** At a class feat step a Fighter was listed a rogue's feat, because feats carry their class as a trait rather than a prerequisite. It is shown disabled with the reason ("A rogue feat."), the way a feat with an unmet prerequisite is, and applying the level with it is refused. A feat can still be typed by name (D261, #1008).
- **[webapp] A temporary hit point figure typed straight after a sheet opens is no longer put back to the old number.** The box reset itself to the server's figure on mount, which could run after an early edit (#1017).
- **[webapp] An article's text no longer sits against the rule under its
  tabs.** The Read tab now leaves the same gap below the rule as the other
  pages, for a player's view and a GM's, at every width (#1020).
- **[webapp] On `/design`, pressing anything no longer blanks the open panels.**
  The bell, menus, account menu and search drawn open closed on a press
  anywhere else on the page, or on Escape, and nothing brought them back; the
  ones drawn open now stay open (#1020).
- **[webapp] A page shown to you as a handout no longer logs a 404 for its map
  markers.** "On the map" asked about a page the reader may open through a
  reveal, and the route only knew the page's own audience; it now answers with
  the markers she can see, usually none (#1020).
- **[webapp] Opening a notification from the bell now marks it read.** Following a
  row's link (a click, Enter, or a new tab) did not clear it in a browser,
  because the frame closed the panel before the row heard the click; the row
  now marks itself first. The tick beside a row still marks it without opening
  it (#1020).
- **[webapp] The page a player meets on a GM's prep address reads as
  English.** It said prep "is where each session is got ready"; it now says
  "Prep is for the GMs of this campaign: it is where a GM gets each session
  ready." Planning's own version of the line is reworded the same way
  (#1020).
- **[webapp] A scene can be deleted from the prep sheet, and a card's "File it
  in" menu there can be read and used.** The sheet's Shelf section could make
  and rename a scene but not delete one; each scene now has **Delete** beside
  Rename, the same delete Table mode's Scenes panel has: at once, with an Undo,
  the scene's cards staying on the shelf under "No scene yet" until the undo
  files them back. The menu on a shelf card was drawn inside its list and cut
  off at the list's edge, so only its heading and "No scene" could be seen; it
  now hangs clear of the list, and it offers every scene with the card's own
  marked, where it used to leave that one out (#1020).
- **[webapp] A search puts the thing you named first.** Searching the wiki for
  "Odile" listed Bastian Crowe, whose page mentions her, above Odile Marsh:
  a wiki search had no ranking at all and answered in the wiki's browsing
  order (kind, then title), where a character comes before an NPC. Every
  search now follows one rule, written once on the server
  (`app/services/search_rank.py`): the name that is the query, then a name
  that starts with it, then a name with a word that starts with it, then the
  same for its aliases, then everything that only mentions it — each of those
  in the order the search had before. Case, accents and extra spaces don't
  count. It applies to the app bar's search, the wiki's own, Table mode's
  Find, the prep sheet's Rules & bestiary and Wiki drawers and its article
  pickers, and the rules search, and it is applied before any limit, so the
  exact match is never the row a cap drops. A player's results are ranked by
  the names a player knows: an unidentified item by what the party calls it,
  and a page they can't see is not there to be ranked. A rules record is also
  now found by the start of any word in its name ("stalk" finds Reed Stalker).
- **[webapp] The wiki front page's results open under its search box.** They
  hung from the far right of the page's main column, away from what was
  typed: the box is the app bar's search component, whose results hang from
  the right edge of a box that, on this page, was as wide as the column. The
  box is now up to 32rem wide and the results start at its left edge at the
  same width, on a phone too.
- **[webapp] The last results in a prep-sheet drawer are no longer cut off by
  the footer.** The tool margin beside the sheet was sized from the window
  (`100dvh - 6rem`), but it sticks inside the page's scroller, which is the
  window less the app bar, any banner and the footer — so its last 36px or
  more sat behind the footer, where neither its own scroll nor the page's
  could reach. It is now sized from the scroller itself, measured, so it holds
  whatever the bar and the footer do.
- **[webapp] A result found by its own name no longer says the name twice.**
  "Odile Marsh" sat over "npc · Odile Marsh". The line under it now says how
  the page starts — in the text that reader may read — or, for a session, how
  its summary starts; with nothing to say it is just the kind or the date.
- **[webapp] Table mode's Find no longer scrolls sideways.** A row was as wide
  as its whole snippet (778px in a 590px list), so the list scrolled across
  and the snippet was cut at the list's edge. Rows now fit the list, the title
  keeps its room and the snippet ends in an ellipsis.
- **[webapp] In the prep sheet's lookup drawers, "In the sheet" stays on one
  line on a phone, and a preview that opens is brought into view** so its
  Insert is not below the fold of the Tools sheet.
- **[webapp] A GM can find the sweep, and the table, from a session that has
  been played.** "Sweep the shelf" was only at the foot of the Review tab's
  checklist, and nothing on a played session's page led back to its table. A
  GM now has both under the tabs on Read as well as on Review: **Sweep the
  shelf** while any card from the session is still on its shelf, and **Open
  the table** always — the evening's board, its scenes and what was shown are
  still there. In Table mode the sweep's button is called **Sweep the shelf…**
  too, in the bar and at the foot of the phone view, where it used to say
  "End of session…". Closing a sweep opened from the session page takes
  `?sweep=1` off the address, so reloading or going Back does not open it
  again (#1020).
- **[webapp] Showing something to the table from a GM's phone no longer turns
  large.** A card put on stage on a phone was set in the desktop stage's
  display type — everything a size up, its first line at heading size — when
  only the title had been brought down for a phone; the phone's stage is now at
  the phone's size, as drawn. "Show the table" opened a dialog whose field was
  13px, which makes iOS Safari zoom the whole page in as the field takes focus;
  on a phone the field is 16px. A long session or card name wraps instead of
  pushing the page sideways, the bar's clock is the phone's size, and every
  button on the phone view and in its dialogs is at least 44px, including
  Leave, the stage's ×, ‹ and ›, and the sweep's rows (#1020).
- **[webapp] A thread marks the posts that were unread when you opened it.**
  Each carries a dot and the word "New" (not colour alone), with a "New since
  you were last here" line above the first; they stay marked for the visit
  and are read on the next. The thread's read answer gains `is_new` on each
  post and `read_through` on the thread, both additive (#1020).
- **[webapp] The wiki's front page lists Quests under Browse by group.**
  Every entry type had a row there but a quest's, which was only reachable
  from the Contents' quest log; the row opens it and counts the quest pages
  the reader can see (#1020).
- **[webapp] The Contents' wiki chapters now include Events and Lore.**
  They were reachable only from the front page's Browse by group, so the
  sidebar and the phone's Contents looked as if categories were missing; both
  now list all six groups in Browse by group's order (#1020).
- **[webapp] Back and forward return to where you were on pages that load their content after the page opens.** A session's Review tab and Admin → Audit log came back short, or at the top, because the position was set before the page was tall enough; it is now kept trying until the page can reach it, and stops the moment you scroll yourself (#1023).
- **[webapp] The notifications panel no longer scrolls inside itself.** Its hidden "unread" labels were not contained by the list, which made the panel taller than its box; the heading could end up half cut off at the top (#1023).
- **[webapp] The wiki editor's Save row stays at the bottom of the window all the way down the page.** It used to leave the screen once the reader scrolled past it to the stat block, picture and relationships; it is now the last thing in the editor and settles at the end of the page, above the footer (#1023).
- **[webapp] The page no longer lets the whole window scroll under the app frame, and the bell and Contents buttons are 44 pixels wide on a phone.** A visually hidden label far down a long page could make the window itself scrollable; the page's own scroller now contains it. The footer's links no longer leave a dangling "·" at the end of a wrapped line (#1023).
- **[webapp] A menu no longer hangs off the side of a phone screen.** A menu
  hangs from one edge of the button that opens it, which is right only while
  that button sits near that edge of the page. A wiki article's "See it as…"
  wraps to the left on a phone, and its menu ran 30px off the screen with its
  names cut short. Every menu now checks where it has opened and moves back
  inside the page, and is never wider than the screen (#1029).
- **[webapp] Choosing a feat or a class from the loaded content no longer
  loses the list while it searches.** Level up's feat picker and Start a
  character's "Choose from the loaded content" emptied their list for the
  length of every search, said "Nothing matches" until the answer came, and
  took a row out from under whoever had just reached it with the keyboard. The
  results on screen now stay until the new ones arrive (#1030).
- **[webapp] Coming back to a discussion just as it finishes loading now
  refreshes it.** A thread, a list of threads and a Talk tab's count read
  again when the window regains focus. A focus arriving in the instant the
  page finished loading was dropped, because the page had not yet been told it
  was loaded; the next one worked. It also made one test fail now and then on a
  busy build machine (#1036).
- **[webapp] A flaky Preview test waits for the scroll it asserts (#1039).**
  The test for bringing the preview panel into view a second time checked the
  call on the line after the entry's text appeared, which on a busy CI runner
  is before the effect that makes the call has run. Test only.
- **[repo]** `make migrate-safe` now fetches the new release's image (pull on an image host, build on a source build) and runs the preflight, backup and migration from it, instead of from the old running container; the docs no longer tell image hosts to avoid it (#1045).
- **[webapp] Uploads over 1 MB work in a deployed build (#1057).**
  nginx had no upload limit set, so its default of 1 MB refused every map image, handout file, larger picture and campaign import before Quest Board saw it, with a bare "413" page. The proxy now lets through anything up to just above the largest upload Quest Board accepts, and Quest Board's own limits and messages apply. A self-hoster behind another reverse proxy should check its limit too.
- [repo] Fixed uploads failing on an install whose `media` volume was created before #914: the one-shot `migrate` service now mounts it and hands it to the app user when it is not already owned by it (one cheap check, no walk of the tree on later starts), so an upgrade repairs it by itself (#1064).
- **[webapp] Files left behind by a campaign that no longer exists are now removed.** A backend killed in the middle of a campaign import (a restart, a deploy, the out-of-memory killer) left that campaign's pictures, maps and attachments on disk forever, and permanently deleting a campaign from the trash never removed its files either. A daily task now removes any campaign folder that has no campaign and has not been touched for 24 hours; a campaign in the trash keeps its files so it can be restored, and a permanent delete now removes them once it has committed. (#1075)
- **[webapp] A batch of imported maps no longer holds up everything else the
  worker does (#1077).** An import queued a task for each map. The worker has
  two slots and takes maps one at a time, so one slot worked on a map while
  the other held the next map's task, waiting: a recording handed off during
  an import was not transcribed, and no reminder went out, until the last map
  was done. An import now queues one task that takes its maps in turn, and no
  map task waits in a slot for another map: it steps aside and comes back.
  Each map still shows its picture as soon as it is done. A map uploaded
  during an import gets its turn between two of the import's maps.
- **[webapp] A photo that relies on its EXIF orientation is stored upright (#1079).** A phone stores a portrait photo as landscape pixels plus a tag that says which way to turn them, and the picture check stripped the tag without making the turn, so such a photo came out on its side as a page's picture, an image attachment or a map. The turn is now made before the metadata is stripped, for all eight orientations, in a JPEG, a PNG and a WebP, on upload and on import, and a map's width and height are the upright ones. It costs no more memory than any other picture, so the pixel bounds are unchanged and a 12 MP phone photo is taken as before. Pictures already stored are not changed, because their orientation was stripped with the rest of their EXIF: re-upload one that is on its side to fix it.
- **[webapp] An imported character sheet's rows find their content pack
  again, and a sheet no longer stores ids taken from an import file (#1095,
  export schema 20).** A row of a sheet or a stat block that came from a pack
  (a feat, a dagger), a condition, and the choices creation and a level-up
  kept each held the pack's id and the record's. The export wrote those ids
  and the import stored them as given, so on another server every such row
  read as removed, and the ids in the database were whatever the file said.
  (A reader only followed one to a pack in use that was the instance's or
  the campaign's own, so this never reached another campaign's content.) The
  export now names each record the way the shelf's rules are named (the
  pack's key, game system, version and source hash; the record's kind and
  slug) and writes no id. An import links each one where this server has the
  pack in use and the record in it, under the same rule and in the same pass
  as the shelf's rules, and otherwise leaves the row with its own copy: the
  sheet works out either way, and with the same pack every number is the one
  it was. The import's result screen counts sheet rows with the other rules.
  **A file made before schema 20 has its sheets' ids dropped on import**, so
  its rows come in unlinked, including on the server it was exported from,
  where they used to be found by id: export the campaign again after
  updating to keep them linked. A Quest Board older than this one refuses a
  schema 20 file and says to update. See `docs/API.md`, "A sheet's rows and
  their content packs".
- **[webapp] A "this session may not have enough players" warning is no longer lost because another session was already warned about.** Every five minutes the worker checks each upcoming session, and it stopped with an error at the first one whose GMs had already been warned, so the sessions after it in the list were never checked: on a server with more than one at-risk session, some GMs were not told. Since 3.6.0. The session reminders had the same fault since 1.1.0, with a smaller cost: for the five minutes after a reminder went out, a reminder falling due for another session could be held up, and went out late. Both checks now pass over what has already been sent and carry on, and one session's failed delivery no longer ends the check for the rest. The worker's log showed it as `MissingGreenlet` in `poll_session_at_risk` or `poll_session_reminders` (#1115).
- **[webapp] A 5e sheet no longer prints each number twice in "how it's worked out": armor class reads "Chain mail 16 + Shield 2", and the same goes for saves, skills, initiative, attacks, spell attack and DC, hit points and carrying capacity. (#1121)**
- **[webapp] An ancestry feat chosen while starting a character now shows on the step.** It was added without being shown, so each retry added another; the step now lists what was chosen, with Remove, and closes Add once the choice is met. The feat takes its slot and level.
- **[webapp] A sheet read by someone who is not sent all of it no longer shows
  empty cards or made-up values.** The sheet now says which fields were withheld
  from the reader; those are not drawn (no label, no default such as a full Hero
  Points), a card or tab with nothing left is not offered, and a sheet with
  nothing shared says so in one line. A Lore skill granted by a background is no
  longer called "Sailing Lore Lore". The condition picker's rows are compact, and
  its Cancel and Add buttons stay in view on a phone. Issue #1121.
- **[webapp] Creating a wiki page no longer asks "Leave without saving?".** The
  editor's own move to the new page was blocked by its leave guard (#1121).
- **[webapp] Wiki links in recaps, notes and facts are real links inside the app and plain words outside it (#1135, D296).** A recap such as "under [[The sea wall|the sea wall]]" no longer shows the brackets: on This week, the session page and Read tab, the table's cold open and recap, Prep's "where we left it", the storyline, players' notes, table cards and an article's Facts it links to the page when you may read it, and reads as the plain words when you may not or the page does not exist (the two look the same). One-line excerpts inside a link or row (Home's "Last time", the Sessions list, timeline lines, search results) show the words. The Discord post, `/recap` and `/history`, the recap email, calendar descriptions and the final reminder's "Previously on" carry the words too. The editor still shows the markup.
- **[webapp] Accessibility gaps closed (#367).** A transcript turning ready or failed is now announced, not only "working". Public pages move focus to their heading on a change of page, as the rest of the app does. The phone Contents sheet keeps Tab inside it and is announced as a dialog. A dialog whose opener has gone returns focus to the page's heading rather than the top of the document, and opens on its first enabled control. The account menu has an Accessibility entry, and the statement lists two more known gaps: small map markers, and status changes not always announced by every screen reader. The public pages Help, Privacy, Accessibility, Licences, auth-error and the not-found page are now scanned by axe in the journeys.
- **[webapp] The admin tables for provider health, notices, backups and a person's campaigns can be scrolled from the keyboard (#367).** Each scrolling table is a named region you can Tab to, as Admin → Usage, Users and Audit already were, so it can be read on a narrow screen without a mouse.
- **[webapp] Links inside a sentence are underlined where axe found them told apart by colour alone, and Admin → Usage's tables scroll from the keyboard (#367).**
  The links are on About this server, Settings → Ownership and the wiki's Rules page (WCAG 1.4.1). The three tables on Admin → Usage can now be reached and scrolled from the keyboard on a narrow screen. The journeys' axe scan now also covers every campaign, wiki, session, profile and admin page no journey reached.
- **[webapp] Links in running text are underlined everywhere, and map markers and stand-alone text buttons are easier to press.** One rule in the design system underlines a link inside a paragraph, a hint, a banner or rendered markdown (wiki articles, summaries, Help) in the ink variant of the accent; menus, lists, navigation, cards, the app bar, the footer and buttons are left alone. A map marker keeps its drawn size but its pressable area is 24 by 24 pixels (44 by 44 on touch) around the same point, and where two markers are closer together than that a press goes to the nearer one; a text button that stands alone ("Show more", "Mark all read") is at least that tall; one inside a sentence stays on its line. A marker that has keyboard focus now opens with Enter or Space, which it did not before, and keeps the focus once it is open. The accessibility statement no longer says map markers are small; it says what is left, that two markers drawn very close together overlap where they can be pressed, and how to reach each (D277, D278, #367).
- **[webapp] A card's notes for tonight are no longer lost when the card
  closes mid-sentence.** The notes save a second and a half after you stop
  typing. Closing the opened card, or the stage moving to another card, inside
  that moment threw away what had just been typed. A save still waiting is now
  sent as the field goes (#536).
- **[webapp] A character can no longer be given a name that another character
  is "heard as".** Listing "Wyatt" as a misspelling of Idani and then naming a
  second character Wyatt was accepted, and from then on that misspelling
  silently stopped being corrected in transcripts, with nothing to say why.
  Creating or renaming a character, finishing a sheet, or assigning an imported
  member to a name like that is now refused, saying whose misspelling it is. A
  campaign already in that state is unaffected: no transcript was ever
  rewritten wrongly, and its characters can still be edited (#634).
- **[webapp] Shortening how long transcripts are kept no longer destroys them
  on the next nightly run (#680).** A transcript past its campaign's window
  now goes to a bin first, as a recording does, and is deleted for good only
  once the bin's grace has passed — the same number of days the bin keeps
  audio, never fewer than seven. While it is in the bin nobody can read or
  search it, it is in no export and is sent to no model; the session's summary
  and highlights are untouched. The campaign's GMs are told three days before
  it is deleted (one notification when a session's recording and transcript
  are due together; nothing new is posted to Discord), and a GM can restore it
  from the session's Review tab. Lengthening the window again lets every
  transcript it no longer reaches back out of the bin on the next run, so a
  window shortened by mistake is undone by putting it back. Erasing a member
  still reaches a transcript in the bin. Settings → Recording, retention & AI
  now says where the transcripts go and for how long, instead of "There is no
  bin behind it". **Upgrading runs one migration**
  (`sessions.transcript_trashed_at`, `sessions.transcript_deletion_warned_at`);
  a transcript the old sweep already deleted is not brought back by it. See
  `docs/OPERATIONS.md` → "How retention removes recordings and transcripts".
- **[webapp] A player's Handouts page no longer breaks** when a handout was shown to her with no file of its own; it is listed as a page.
- **[webapp] The party page's character links are underlined**, not told apart from the text around them by colour alone (WCAG 1.4.1).
- **[webapp] Maps are cut into tiles.** The worker mounted the media volume
  read-only, so every map's tiling failed on every install. It is writable
  now; a customised `docker-compose.override.yml` that redefines the worker's
  volumes must drop `:ro` from `media:/app/media`. A failed map now says why in
  words rather than showing the server's error and file paths.
- **[webapp] A party's trail stays in its own campaign.** Its routes did not
  check the party's campaign, so a member of one campaign could read another
  campaign's trail by its id, and a GM could add stops to it. A stop on a map a
  player can't see no longer tells her where it is.
- **[webapp] Creating an atlas, a map or a marker no longer fails** with a
  server error.
- **[webapp] The first person to sign in to a new server is its owner** as well as its administrator, so Admin's "Run by" line and hand-the-server-on work from the first day. The J1 journey now walks Admin's leftovers, Backup and the not-an-administrator stop in all three projects.
- [webapp] Fixed the Notifications grid's narrow-screen note always saying "always comes to the bell" even for the star-and-wish row, which shows on Home instead — it now names any such exception.
- **[webapp] A mail app's own Unsubscribe button now stops the emails it is on.**
  The `List-Unsubscribe` header named the "Stop these emails" page, which answers
  the one-click POST (RFC 8058) with a 405, so pressing Unsubscribe in Gmail or
  Apple Mail stopped nothing. It now names `POST /api/email/stop/one-click`; opening
  that address instead shows the page, which asks first.
- **[webapp] A sheet no longer says "Someone else changed this sheet" about
  your own save (#737).** Leaving a sheet, or a character being started, in
  the moment its changes were being saved kept a copy of them on the device;
  coming back, that copy was sent again and refused as a change made
  elsewhere. What the server already holds is now let go of, and only what is
  really still unsaved is put back.
- **[webapp] A character who has left the party stops collecting its XP
  (#737).** A retired character's sheet went on counting every award to the
  party, and said a level was waiting. Their own awards are still theirs.
- **[webapp] Each "Choose from the loaded content" on Start a character says
  what it chooses (#737).** The Ancestry step had three buttons with one
  name; a screen reader now hears which is the ancestry's, the heritage's
  and the ancestry feat's.
- **[webapp] A failed recording's retention clock no longer restarts when its
  session is written to (#798).** A session whose processing only ever failed
  counted its audio retention from `updated_at`, which moves on any write to
  the row, so erasing a member from it (the erasure note) or editing its title
  kept the audio for another full window. It now counts from the new
  write-once `sessions.audio_received_at`, stamped when the bot's audio is
  first accepted. Migration `a798c0d1e2f3` adds the column and backfills
  existing failed runs from `updated_at`, so nothing is caught earlier or
  later on upgrade day. The campaign export and import carry the new field.
- **[webapp] A campaign's export now carries its prep sheets, story arcs and
  the shelf, and an import puts them back (#830).** A GM who exported a
  campaign to move it, or to keep a copy, lost their prep and their table
  setup. The file (schema 15) now holds each session's sheet, beats, plan and
  items (For later included), the arcs, and the shelf's scenes, pins, cards and
  reveals, each section marked as the GMs'. A pin rides the later sheets and
  shelves as it did, and a card taken off a shelf stays off it. A reveal comes
  back no wider than it was shown (one for named people becomes the GMs'), and
  one taken back comes back taken back. Discord message ids and Workbench runs
  do not travel: a generated or a rules card reads from what it kept. Older
  files import as before. See `docs/API.md`.
- **[webapp] A paused or unreachable Redis no longer hangs the request that
  touches it, and `notify()` stops trying recipients once the broker is down.**
  Every async and sync Redis client the app builds now has a 2 s connect timeout and a 10 s
  reply timeout (the Celery side already had its own), built in one place,
  `app/redis_pool.py`; the one client that waits on pub/sub (the live
  recording-status stream) keeps no read timeout. A dead broker used to cost one
  publish timeout per recipient; the first connection failure now skips the
  rest of that batch (the in-app notifications are still written). (#841)
- **[webapp] Notification emails are sent again** (#865, #736). The delivery task
  read its SMTP settings on a second event loop inside its own, which cannot start,
  so every per-person notification email since #655 was logged as "Failed to load
  SMTP config" and dropped — including, once lane 10 moved them onto that path, a
  group without Discord's time votes and confirmations (D153). The task now reads
  the settings in its own session and sends off the loop.
- **[webapp] A phone's Contents no longer names Admin twice.** With Home's
  new "This instance" group on screen (lane 9 page 4a), the account rows
  below it dropped their own Admin link rather than repeat the door under
  the same name.
- **[repo] Two backend tests stop leaking rows into later test files** (#869).
  `test_recap_email` deletes the SMTP config row rather than nulling it, so it no
  longer breaks `test_admin`'s test-email tests when it runs first, and
  `test_backup_offsite` cleans up the BackupLog rows its task tests commit.
- **[webapp] The Review checklist's "Recap email" row is truthful before approval** (#871,
  D162). Since the recap now fires on approval rather than at processing time, the row had
  no record to read yet and showed a bare "No record". It now reads a server-computed
  forecast — "To four people, once you approve" when the campaign has recaps on and someone
  would get one, or "Skipped" with why (recaps off, or nobody on the attendance list has
  opted in) — the same check the send itself makes, made read-only.
- **[webapp] Admin → Campaigns lists the campaigns in the bin, dimmed, with the day
  each goes for good, as the drawing does.** The page never asked the server for
  them. `GET /api/admin/campaigns` gains `purge_at`. Its Hand it on… dialog also
  hands on to the member it shows selected, where it sent an empty choice unless
  the list was touched first. A server with no campaigns says so (#872).
- **[webapp] Admin → Campaigns' "Keeps its own" column says what a campaign keeps**
  ("Audio 90 days", "Transcripts for good") instead of always "Its own settings",
  and a failed recording's error no longer ends in ".”." (#872).
- **[webapp] Admin's Audit, Users and Campaigns tables scroll sideways on a phone
  instead of wrapping every cell over several lines.** Each table has a width of
  its own, dates and short cells stay on one line, and the scrolling box is
  named and reachable by keyboard (#872).
- The GM who confirms a session, books one directly or moves it is no longer sent a bell row and an email about it; the rest of the table still is (#887).
- **[webapp] A page's picture is as private as the page (#894).** Pictures were stored publicly, so a GM-only page's picture could be opened by anyone with its address. They are stored privately now and served only to people who can read the page. A picture uploaded before this moves to the private store the first time it is shown, and its old address no longer works. The backend's own media mount (used where nginx isn't in front of it) no longer serves private files either.
- [webapp] A player's wiki save can no longer rename an item that isn't
  identified yet (#912, IS-122). A player only ever reads the party's name
  for such an item, never its real title, so `PATCH .../lore/{id}` now keeps
  the real title silently if she sends back what she was shown, and refuses
  the save with a 403 if she sends anything else — a GM's rename still works.
- [repo] Fixed every upload failing on a fresh install: the backend image now creates `/app/media` owned by its own user, so a new `media` volume is writable (#914).
- Choosing people to show something to, then clicking the next control in the dialog (such as "Send it to them on Discord"), now does both; the first click is no longer lost (#918).
- A session page no longer flips back to what it said before a GM's action (Withdraw, say) when a background refresh that left earlier lands late (#932).
- A slow answer can no longer overwrite a newer one anywhere the app re-reads while it waits: the Review tab, the vote results fold, and the Try again buttons (#941).
- **[webapp] A raw `DELETE FROM campaigns` no longer fails when a quest
  objective was done in one of the campaign's sessions (#943).** The objective
  was reached by a cascade through its quest and a SET NULL through the
  session in one statement; its quest foreign key is now deferred to commit.
  The demo seed's delete-order workaround for it is gone.
- **[webapp] The demo seed's played sessions load again (#978).** The seed wrote each played session's characters into `canonical_names`, which holds the name generator's picks, so every one of them failed with "This session could not be loaded"; a test now builds every seeded session's page as its GM and as a player.
- **[webapp] One star, one wish asks about every campaign that played, at
  once.** A player in two campaigns that both played last night was asked
  about one, and the other appeared only after answering and reloading,
  which read as the same question twice. Home now shows one card per
  campaign, each naming its campaign when there is more than one, and
  `GET /api/me/star-wish` returns `prompts` (with `prompt` kept as the
  first of them) (#980).
- **[webapp] Campaign Settings → Recording's "Test the bot" box has room inside
  its border.** Its text and buttons ran right up against the edge; the box now
  has the same inner padding as the AI panel above it.
- **[webapp] `members.md` in a campaign's export no longer prints a
  character's pronouns as if they were the player's (#991).** The line read
  "**Marcus** (Player) — *Wren Halloway* (ey/em)", and for a member with no
  character name the pronouns stood beside the player's name alone. The
  character is on a line of its own now, "Character: *Wren Halloway* (the
  character's pronouns: ey/em)". A player's own pronouns were never in the
  archive and still are not.
- **[webapp]** The models that write about people are now told their pronouns, so a saved recap no longer has to guess. The session summary, its event log and key moments, the wiki suggestions, `/ask`, the wiki's draft tools and one-line page summaries, and the GM's prep tools each get the pronouns of the people they can name, and only of those who have set some: players' (from their account), their characters', and those on wiki pages the table can read. A player's and their character's are sent as two separately labelled lists and never stand in for each other, and the model is told to use a name or singular they for anyone not listed rather than guess. Nothing is copied: they are read each time a prompt is built, so clearing them, leaving a campaign or deleting an account takes them out of every later prompt. Pronouns are personal data and now go to the configured model along with the names and transcript that already did; `/privacy` and `docs/OPERATIONS.md` ("What the LLM is sent") say so. (#999, finishes #653)
- **[webapp] A damaged image is refused with a message instead of "Internal server error".**
  Uploading a picture whose file was cut short or whose image data was broken, as a map, a page's picture or an attached file, passed the checks on its header and then failed while Quest Board re-saved it, so the upload answered with a 500 and no reason. It now answers "This image is damaged or incomplete, so it could not be read." and stores nothing. Sound images are unaffected.
- **[repo] The demo seed's dollar-cost usage row is now inside Admin's 30-day window.** It sat on the Salt Crown's last session, months old, so AI usage & speed never showed a cost; it now sits on The Tuesday Tide's latest played session.
- **[webapp] A click on the design reference page no longer scrolls it down.** Each search preview there brought itself into view after every click. A search now does that only for the person typing in it (#1108).
- **[webapp] A tap on a phone no longer goes missing while the page is still
  scrolling.** The page's scroller had `scroll-behavior: smooth`, which
  animated every scroll — the browser's own scroll to whatever took focus, a
  restored position, the scroll to a button about to be pressed — and a tap's
  click, which a phone sends a moment after the finger lifts, landed on
  whatever had slid under it by then. It was J5's intermittent phone-only
  failure (Strike, Reword and "Accurate" not taking). Scrolls are now
  immediate; a jump you ask for (a Contents entry, an event's "at 1:09:12")
  still glides, unless your system asks for reduced motion.
- **[repo] A CI run of the journeys removes the images it built.** Each run names its compose project after the run, so its images were never reused, and nothing removed them: about ten a project, three projects a run, the Playwright one near 4 GB. They filled the runners' disks, and jobs failed with "no space left on device". The journeys script now takes `QB_E2E_RM_IMAGES=1`, which CI sets, and removes them when the stack comes down; a local run keeps its images, since its project name is fixed and the next run reuses them.
- **[webapp] A dialog on an iPhone is the height of what is in it (#1110).**
  "Show … to the table", and every other dialog, came up filling the screen
  on an iPhone whose browser engine is Safari 18's or older (Safari itself,
  and Orion, Chrome and Firefox there, which are built on it): a gap under
  every line, and Cancel and Show it twice their height. The dialog's rows
  now keep their own height. Other browsers already drew it correctly and
  are unchanged.
- A scheduling test no longer fails on Tuesdays: it put a session past the 14-day RSVP horizon on that one weekday.
- **[webapp] The web fonts are back.** No production build had shipped a
  font file since the design system moved to self-hosted fontsource faces, so
  every page rendered in the browser's fallback sans-serif: Tailwind's PostCSS
  pass lost the path Vite needed to find the font files, and Vite only warns
  about that. The faces are now imported from JavaScript, and Vite emits them
  with hashed names (none inlined, which the CSP would refuse). `npm run build`
  now fails if any `url()` in the built CSS points at a file that is not there,
  and nginx answers a missing `/assets/` file with a 404 instead of the app's
  `index.html` (#891).
- The wiki no longer names the demo campaign to everyone: its front page, a group and Recent changes said "the Amber Coast" and "Dana" in every campaign. They say "the GMs" now (D174).
- A wiki change reads "Dana started it", not "Dana new page it", on the front page and in Recent changes.

## [4.4.1] — 2026-09-12

**Fixed**

- **[webapp] A session's quote board is no longer built from only part of the
  session** (#613, #614). A long session is read by the AI in windows, and how
  much text fits in one window was estimated with a character count tuned for
  ordinary prose. A transcript is not ordinary prose — every line carries a
  timestamp, a speaker's name, and often half a sentence — so the estimate ran
  around 60% under, and a window could be refused by the AI server as too big
  to read. A refused window was then dropped with nothing in the log but the
  word `RuntimeError`. For the quote board that was worse than it sounds: a
  partial set of quotes replaced the previous complete one, so a board could
  end up holding only the last twenty minutes of an evening, with the good
  version already deleted. Now a refusal teaches Quest Board how far its
  estimate was off *for that server*, the window is split smaller and asked
  again once, and a quote board is replaced only when every window came back.
  The same recovery covers the two other places a long session is read in
  windows: the events behind a summary, and the scan that suggests wiki
  updates. Nothing needs configuring — the correction is measured from the
  refusal itself, is not written into your settings, and sessions that already
  summarised correctly send exactly the same windows they did before.

## [4.4.0] — 2026-09-11

**Added**

- **[webapp] Wiki suggestions wait until you approve the summary, and your
  corrections clear them** (#610). Suggested wiki updates used to be made once,
  automatically, the moment a session finished transcribing — before anyone had
  read a word of it. They are built from the summary and the transcript and
  never from the events, so nothing you struck, corrected or relabelled could
  reach them: a GM who misspoke "You're in Ironroot Hold" could correct the
  event and watch the wiki go on proposing Ironroot Hold as a place the party
  had arrived at. Now nothing is suggested until you press **Approve summary**,
  which is the moment you have decided the session's record is right; and any
  regenerate, restore or hand-edit throws away the suggestions you have not
  acted on yet, putting the button back to **Suggest wiki updates**. Wiki
  entries you already approved are never touched by that. If you want
  suggestions before approving, the button works exactly as it always did.

- **[webapp] Tell the summary what is story, and what it must not leave out**
  (#607). Two more corrections in "Everything that happened", beside Strike and
  Correct. **Mark as table note** moves an event the model mistook for story —
  a rules explanation filed as a reveal — into the folded table notes, where it
  is never narrated; a table note that was really part of the story gets **Mark
  as story**, with the kind you pick (other, unless you choose). **Emphasise**
  marks an event the summary must include: it is written in *on top of* the
  events the summary is sampled from on a long session, never in place of one,
  and the writing step is told it may not be left out. As before, everything is
  held on the page — several corrections on one event if they go together, each
  undoable — until **Regenerate summary**. Afterwards the new summary's events
  show a star on what you emphasised and "was: reveal" on what you relabelled,
  and **Un-emphasise** takes a star off. Players see the result — a relabelled
  table note folded like any other, an ordinary row for one brought into the
  story — and never the markers.

- **[webapp] When the summary is wrong because the table said something wrong,
  you can fix the event and get a new summary** (#424). Some mistakes are true
  to the transcript, so nothing can catch them: the GM says "You're in Ironroot
  Hold", meaning "you were", the event checks out because it was said, and every
  summary since puts the party in Ironroot Hold. Under the summary, in
  "Everything that happened", a GM can now **Strike** an event or **Correct** its
  wording, see the pending changes marked, undo any of them, and then
  **Regenerate summary**. Only the writing step runs again — no transcription,
  no re-reading of the session — so it takes about as long as the summary's
  last step did. The events the model found are kept exactly as it found them;
  the corrected set is recorded alongside them, with the original wording, so a
  corrected event shows "Corrected by GM" and what it used to say, and a struck
  one stays visible to you, struck through. Players see the corrected text and
  never see a struck event. Regenerating replaces the current summary, hand edits
  included, so the old one is kept and **Restore the summary from before** puts
  it back. An approved summary can be regenerated just as it can be edited, but
  the copy already posted to Discord is not changed — withdraw approval and
  approve again to repost. If the regenerate fails, the summary is left as it
  was, the reason is shown, and your corrections stay on screen to try again.

- **[webapp] A short summary you will actually read, and underneath it,
  everything that happened** (#568). Long sessions were being summarised badly in
  two different directions, and both were the same argument: the summariser is
  asked for three to six paragraphs *and* told to represent every verified event,
  and on a real 59-event session the local model resolved that by quietly leaving
  twelve of them out, while the hosted models resolved it by writing ten thousand
  characters nobody skims. So the summary is now written from up to thirty-six
  events (three to seven paragraphs' worth; see #600), sampled across the whole
  evening rather than off the top of it, in the order they happened (see #589) —
  and every verified event, however many
  there are, is listed in full under it: "Everything that happened (59 events)",
  collapsed until you want it, then one timestamped line each saying when, who,
  and what. That list is built from the checked events themselves rather than
  written by a model, so nothing in it is a guess and nothing can be dropped from
  it, and it is there for your players too, exactly like the summary it sits
  under. Events the validator could not confirm are still yours alone, with the
  reason, where they always were. A session under thirty-six events reads exactly
  as it did before this release.

- **[webapp] You can tell Quest Board what the transcriber calls your
  characters, and it will stop calling them that** (#579). Every character now
  has an "Also heard as" list — the names the transcript gets wrong for them —
  and after transcription each whole-word match is snapped back to the real
  name, possessives included ("Vic's" becomes "Viq's") and without touching a
  word that merely starts the same way ("Victor" is left alone). This is not
  another attempt to persuade the decoder: the campaign's names already go to
  Whisper as an initial prompt and, since #577, optionally as hotwords, and on
  the session that prompted this "Viq" still came back as Vic, Vick or Nick in
  all 22 mentions, because a speech model will not overturn a common English
  word the audio genuinely matches. So the correction is stated by you and
  applied deterministically, to every speaker's track — players say each other's
  characters' names constantly, and a line that says "Vic" cannot support a
  summary beat about Viq. The listed misspellings also go to the transcriber
  alongside the real names, which sounds backwards and is the point: a
  consistently wrong spelling is one that can be corrected, and three different
  wrong ones are not. Quest Board refuses an entry that is another character's
  name, and each run records what it corrected as `name_snaps` on the
  summarisation run, so a name that never needed fixing is an entry you can
  delete (migration `6b7c8d9e0f1a`).

- **[webapp] The campaign's names can be sent to the transcriber as `hotwords`
  instead of an initial prompt** (#577). The bundled WhisperX server takes the
  same list of proper nouns two ways — Whisper's `initial_prompt`, a sentence
  the decoder is told it has just transcribed, and faster-whisper's `hotwords`,
  the dedicated bias for exactly this job — and they share one slot in the
  prompt, so exactly one is ever sent. Which works better is a question about
  your audio, your model and your campaign's names, so it is now a switch:
  `QB_ASR_VOCABULARY_STYLE=hotwords` (or `none`, the free control arm, which
  does not even query the wiki). **Unset is `initial_prompt` and sends
  byte-identical requests to every release before this one**, so nothing moves
  until you move it. Asking for hotwords from a server that does not declare
  them falls back to the prompt and warns on every capability probe rather than
  running your comparison on the arm you were trying to leave. Each run records
  the style it used in the new nullable `summarisation_runs.vocabulary_style`
  (migration `4f5a6b7c8d9e`), exposed as `vocabulary_style` on the
  summarisation-run responses, so the comparison can be read back from the
  database instead of from a memory of when the setting changed.

- **[webapp] When a rightsholder writes in, there is now somewhere to put it
  and something to do about it** (#555). An administrator can record a notice —
  who wrote in, how to reach them, what they claim, what they say it is about,
  when it arrived, and your own notes — and then act on it across everything on
  the instance in one place: disable or remove a pack loaded for the whole
  instance, a pack in *any* campaign including one you did not import, or
  individual records inside either. Disabling is immediate and reversible and
  takes the content out of every search on the next query; removal is final.
  Whatever you do, the person who imported the content is told on the pack
  itself, in a message naming the notice and quoting the affirmation *they*
  agreed to at import — the version on their own pack row, not today's wording
  — and every action is written to the audit log with the notice id, so the log
  can still answer "why did this go?" after the pack itself no longer exists. A
  batch of actions is all-or-nothing. There is also one operator-set contact
  address for notices, readable by any signed-in user so a licences page can
  print it. **Quest Board decides none of this.** Nothing is taken down
  automatically, no notice moves its own status, no counter-notice reinstates
  anything, and there is no repeat-infringer logic — whether a claim is valid
  and what you are obliged to do about it are yours, and the software only
  records and applies what you chose. New migration `2d3e4f5a6b7c` adds
  `content_notices`; no existing table changes. What an operator actually does
  with all this is written up in `docs/OPERATIONS.md` → "Handling a
  rightsholder notice", and the endpoints are in `docs/API.md`.

- **[webapp] Import a Foundry VTT compendium export** (#553). Upload the folder,
  a zip of it, or the single JSON array people share — Quest Board reads the
  documents either way. Pathfinder 2e and D&D 5e are mapped in full, so their
  creatures arrive as stat blocks rather than as prose, and a system Quest Board
  has no map for still imports as searchable text with its `system` block kept
  intact for export. HTML descriptions become Markdown, and an actor's own items
  become the strikes and abilities in its entry. Foundry keeps a document's
  publication and licence in four different places depending on whether it is an
  item or an actor and whether the export predates the Pathfinder remaster; all
  four are read, because a creature that imports with no licence is the one
  failure a content pack cannot afford.

- **[webapp] Import the D&D 5e homebrew you already have, from 5etools or
  Dungeon Master's Vault** (#553). Two more readers for the content-pack
  importer, so people with homebrew in the two places most of it lives do not
  have to convert it by hand. A **5etools homebrew `.json`** brings in its
  monsters as full stat blocks — armour class, hit points, speed, challenge
  rating, ability scores, size and type — along with its spells, items,
  conditions, feats, traps, variant rules, classes and backgrounds; 5etools'
  inline markup is rendered to readable text rather than left as `{@hit 7}`, so
  what you search is what you would read. A **`.orcbrew`** export from Dungeon
  Master's Vault or OrcPub2 brings in its monsters, spells, magic items, feats
  and character options, computes a monster's hit points from its hit dice when
  the file does not state them, and takes the pack's name from the homebrew pack
  the entries belong to, since the format has no header to read it from.
  Neither format records a licence unless the file itself declares one —
  Quest Board does not guess on your behalf. Content in either file that
  Quest Board does not recognise is imported as searchable text with the
  original kept for export, and it tells you what it did rather than dropping
  it quietly; anything it genuinely could not read is reported as a warning on
  the import, alongside the ones the importer itself raises. Adds one backend
  dependency, `edn-format`, for reading `.orcbrew`.

- **[webapp] Import Open5e data, and build the two starter packs we are allowed
  to publish** (#553). The last of the five readers takes an Open5e v2 export in
  whichever shape you saved it — a single API page, a plain array of records, or
  a folder or zip with one file per resource — and brings in its creatures as
  full stat blocks alongside its spells, conditions, rules, items, feats and
  character options. An Open5e record carries no licence of its own: the licence
  belongs to the *document* it came from, so the reader looks each one up. The
  two SRDs and the Black Flag reference document are CC-BY-4.0, the Kobold Press
  books and the other known third-party documents are OGL 1.0a, and a document
  Quest Board does not recognise gets no licence at all rather than a guess — it
  still imports, and the exporter withholds it. Alongside the reader, two build
  scripts under `scripts/content/` produce the starter packs an administrator
  can fetch on request: `build_5e_starter.py` takes an Open5e export and keeps
  only the `srd-2014` and `srd-2024` documents, and `build_pf2e_starter.py`
  takes a Foundry Pathfinder 2e checkout and keeps only the records the ORC
  License covers, dropping creature flavour text because that is where the
  Reserved Material the licence excludes lives. Each writes a `.qbpack` carrying
  the notice its licence requires — the SRD's Creative Commons attribution to
  Wizards of the Coast, or the ORC Notice with Paizo Inc. named as the licensor
  of the products the pack drew on — and a `SOURCES.md` beside it listing the
  documents, the counts, and everything withheld with the reason.
  **Operators:** these packs are published as release assets and fetched on
  request, never bundled in the image, so an operator who wants neither ships
  neither. Each build is pinned to an upstream commit and is byte-identical when
  re-run from the same source, so a content update arrives as a diff someone can
  read rather than as an opaque new blob.

- **[webapp] Load the rules and bestiary content you already have, and look it
  up without leaving Quest Board** (#553). Quest Board still ships no game
  content of its own — bundling a monster manual would make every operator a
  distributor of it. Instead there is now an importer: an administrator loads a
  pack for the whole instance, a GM loads one for a single campaign, and either
  affirms at the point of import that they are entitled to. Quest Board records
  who affirmed what and when, shows the licence notice the pack carries,
  searches it locally, and exports back only the records whose licence actually
  permits it — the rest are listed in the export with the reason they were
  withheld. This first slice reads Quest Board's own format in three shapes: a
  `.qbpack` archive, a plain JSON array of records, and a CSV you can write in a
  spreadsheet (`kind,name,level,traits,summary,body`). A campaign's own version
  of a creature ranks above the instance-wide one of the same name and both are
  shown, each saying which pack it came from; a GM's records stay GM-only until
  they say otherwise. **Operators:** an administrator can disable any pack on
  the instance — a campaign's included — which removes it from every search
  immediately while keeping the rows, and can remove it outright; both actions,
  and every import and export, are written to the audit log. Descriptions
  imported as HTML are sanitised before they are stored, so nothing executable
  survives an import. New migration `1c2d3e4f5a6b` adds `content_packs` and
  `reference_entries`; the backend gains two dependencies, `nh3` and
  `markdownify`. Full format reference in `docs/CONTENT-PACKS.md`. The screen
  that drives it is the next entry; the player-facing search lands with the
  v4.4.0 interface work, and the API is documented in `docs/API.md`.

- **[webapp] A screen for loading content packs, and for the promise you make
  when you do** (#553). Administrators get a **Content packs** tab in Admin for
  the packs the whole instance can search; a GM gets a **Content packs** panel
  on their campaign page for that campaign's own. Both take a file or a URL,
  let you name the game system and the format (or leave it to detect), and say
  who imported each pack, when, what is in it, and under what licence — with
  the licence's own notice one click away, because that text is attribution the
  licence requires be carried. The affirmation you agree to is fetched from the
  server and shown word for word rather than copied into the app, the box is
  unticked again after every import because affirming is per pack and not per
  visit, and if the wording changes while the page is open the server sends the
  new text back and the box asks again. A pack too large to import in one
  request reports its progress with a clock on it and updates itself when it
  finishes; warnings from an import are shown rather than counted. Export is a
  download link, and removing a pack asks first and names how many records go
  with it. **Operators:** disabling and re-enabling a pack stay administrator
  actions on both scopes — a GM can see that one of their packs was disabled
  and why, and can remove it, but putting it back is the host's call, since
  disabling is how a rightsholder's notice gets answered.

**Fixed**

- **[webapp] Suggested wiki updates no longer arrive in duplicate** (#609).
  Every suggestion for a session was written twice — twelve suggestions meaning
  twenty-four rows to read and dismiss — whenever the matching step took longer
  than a minute, which with a self-hosted model is every time. The step that
  writes the suggestions waits for the earlier phases by asking to be retried,
  and that request was being caught and turned into a second retry with the
  same delay, so two identical copies of the job woke together and each wrote a
  full set. The retry is now passed through untouched, and the write takes a
  lock and recognises when its twin has already finished, so a repeated
  delivery does nothing at all. Existing duplicates are not cleaned up
  automatically: press **Look for wiki updates again** on an affected session
  and its suggestions are replaced with one clean set.

- **[webapp] A long session's summary no longer spends its spare room on the
  start of the evening, and talk that is not about the game stays out of it**
  (#603). Since #589 the summary takes one event from every stretch of the
  session that has any, and because some stretches are quiet there are usually
  a few places left over. Those went to whatever was left in the order it
  happened, so always to the start of the evening and never to a busy ending.
  They are now shared out in proportion to how much each stretch still has to
  offer: a stretch where a lot happened gets more of them, wherever it falls,
  and a quiet one keeps its one. A busy stretch's events are chosen from across
  it rather than from its first few seconds, and the summary is now always
  written from the session's last event as well as its first, so its closing
  paragraph is about how the evening actually ended. On the real 54-event
  session behind this fix, that moves three of the thirty-six places into the
  second half of the evening and brings back both of the late events the old
  choice left out. It is a better sample, not a guarantee about any single
  event, and every event is still listed in full under the summary. Separately, the summariser was
  told to leave out talk that is not about the game and recorded it anyway, as
  if it were story — a conversation about another video game arrived as an
  event, and a player's pun reached the prose. It now labels that talk as table
  admin, the same as the rules calls in #596, so it is kept in the event list,
  folded away, and never written into the summary.

- **[webapp] A summary no longer ends on a "What's next?" with nothing after
  it** (#595). Every summary prompt asked the model to "end with a short
  'What's next?' hook", and Gemma 4 26B took the quoted phrase as the thing to
  write: both reruns of one session finished on a bare `What's next?` line and
  stopped, which reads as a summary cut off mid-thought. The prompts now ask for
  what that last paragraph should *say* — one or two sentences on what the party
  is left facing or has decided to do — and if a model still ends on the
  heading alone, the heading is removed before the summary is saved (and before
  any "part of the session could not be summarised" note is placed, so the note
  never lands in the wrong spot because of a heading that was about to go). A
  hook with something after it, or "what's next" anywhere in the prose, is left
  exactly as written. Each run records whether this happened as `hook_dropped`,
  so whether the new wording holds for a given model is visible across runs.

- **[webapp] The same event, word for word, no longer appears twice in a
  session's events** (#588, in part). On one real session "Clio discovers the
  water is much deeper…" was listed twice at 00:04:56, and two more events were
  doubled the same way, because deduplication only merged copies that cited the
  same transcript line for the same person, and these copies had drifted apart
  on one or the other. Two events with the same start time and the same words —
  ignoring capitals, spacing and punctuation at either end — are now one; the
  first is kept, unless only the later copy passed the transcript check. Nothing
  cleverer than that: two differently worded descriptions of one moment, or one
  moment split into two events, are still left alone, because telling those
  apart needs judgement and #588 stays open for it. Each run now records how
  many duplicates deduplication removed as `beats_collapsed` (migration
  `8d9e0f1a2b3c`, which also adds `hook_dropped`).

- **[webapp] The GM running the table is no longer written up as the story**
  (#596). Replaying a real session, several of the "events" the summariser
  confirmed were the GM running the game: fixing a character's position on the
  map, moving another to the upper layer, explaining what a thresher is (twice),
  asking everyone for their backstories, three on which skill reading a journal
  needed, and three on adding a skill to a character sheet. Each one passed the
  checks, because the GM really did say it, so they filled up the event list,
  took places among the thirty events the summary is written from, and one
  reached the prose as "the group received an explanation regarding what a
  thresher is". Telling the model to leave such lines out had not worked on
  that model, so now it labels them instead, as *table admin*, and the label
  does the rest: table admin is never written into the summary and never counts
  against it, and in "Everything that happened" it sits behind one quiet line —
  "9 table notes" — that opens them in place, each marked as such. A line
  the model labels as table admin by mistake is therefore still on the page,
  one click away, not lost. The same goes for the GM answering a question about
  something earlier (#584), which is now labelled rather than dropped. Each run
  also logs how many events *look* like table admin but were not labelled that
  way, which is how we will know whether a given model is using the label.

- **[webapp] A long session's summary no longer skips the start of the session**
  (#589). The cap added in #568 keeps the summary to thirty events and picked
  which thirty by kind, preferring reveals, decisions, fights and travel over
  "social" and "other". On the first real session it ran on, that cut the
  session's own opening: the party's long rest, waking up somewhere they had not
  fallen asleep, and working out that the caverns had shifted were all labelled
  "other" by the extractor, so each of them lost its place to a reveal from
  forty minutes later, and the summary began instead with one character walking
  down a ramp. Fifty of that session's eighty-one confirmed events — 62% of
  it — sat in the losing tier, because six labels borrowed from combat and
  intrigue do not describe a session spent exploring. So the thirty are now
  chosen by *when* they happened: the session is cut into thirty equal stretches
  of time, every stretch that contains anything contributes an event, and the
  labels only decide which event comes out of a stretch. A summary chosen this
  way can still give a moment less weight than you would have; it can no longer
  leave out the part of the evening that set everything else up. Sessions with
  fewer than thirty events read exactly as they did before, and every confirmed
  event is still listed in full underneath the summary either way.

- **[webapp] The summariser no longer takes the GM answering a question as
  something that just happened** (#584). On one session the party was thrown
  clean across the map by shifting caverns, and every summariser tried on
  it — a 9B model, a 26B one, a frontier hosted one — put them back in the
  place they had been thrown out of. All three were repeating the same
  extracted event, and that event had passed every check: the GM really had
  said "you're in <place>", a few turns into the players asking where they had
  been *before* the caves. The words were spoken and the speaker spoke them,
  which is all the validator can decide from the text; the tense was answering
  a question about the past, which it cannot. So the extractor is now told
  that a GM line answering a player's question — about earlier events, the
  rules, the map or a name — is context rather than something happening now,
  and may only be recorded as an event when the lines around it show the
  fiction changing. Nothing is rejected on a guess about tense: a beat whose
  only evidence is a short GM reply just after a player's question is counted
  in the logs so we can tell whether the rule is working, and still goes into
  your summary, because a heuristic sure enough to delete a real event from a
  session is not one anybody has measured yet. That counting was itself blind to
  start with, and found nothing on the very session it was written for: it was
  reading the shortened transcript the summariser is prompted from, in which a
  run of lines from one speaker is merged into a single line — so a GM answering
  in three short bursts looked like one long line of narration, and "short reply
  just after a question" could never match it. It now reads the lines as they
  were actually spoken, and the counts mean what they say.

- **[webapp] The provider concurrency cap now actually applies to the work that
  happens after a session** (#573). The cap from #356 exists so that a burst of
  finished sessions costs latency rather than failures, and the post-session
  fan-out — storyline, title suggestions, lore proposals, highlights — was
  running entirely outside it. Every LLM call those tasks made logged "Could not
  reach Redis to take a llm slot … (RuntimeError: Event loop is closed); running
  without a concurrency cap for this call", and then did exactly that. Redis was
  fine; the connection to it was not. A Celery worker runs each task in its own
  `asyncio.run(...)`, an async Redis connection belongs to the event loop it was
  opened on, and the pool holding it was shared for the life of the process — so
  from the second task onwards the worker was asking a closed loop for a slot.
  Because the cap fails open by design, nothing looked broken: a self-hosted
  llama.cpp simply took more concurrent requests than it declares and slowed all
  of them down together, which is the failure #356 was written to prevent.
  Connection pools are now kept per event loop, and a closed loop's pool is
  dropped — the same answer `app.database.task_session` already gives for the
  database. The one other async pool shared across the process, behind the bot
  event stream, is fixed with it: its two beat tasks would have failed more
  quietly still, since the unread-trim check reads any error as "no stream yet"
  and reports no data loss.

- **[webapp] Session summaries are told the truth about the order events
  happened in** (#566). Quest Board extracts the events of a session more than
  once — a second pass reliably finds things the first missed — and then hands
  the merged list to the model that writes your summary, with the instruction
  that it is "already in chronological order". It was not: each pass was sorted
  on its own and the passes were then stacked one after the other, so the list
  read as the whole session followed by the bits found on the second look. Every
  summary was affected, because every run takes at least two passes. The list is
  now put in time order at the door the compose step cannot go round, so the
  order the model is told it has is the order it gets — and the summary follows
  the session rather than the order the events happened to be noticed in.

- **[webapp] The quote board reads the whole session again, instead of
  whatever fitted** (#575). Picking the memorable lines out of a session was the
  one step that still sent the entire transcript in a single prompt, however
  long the session was. On a real one that came to about 31,000 tokens against a
  22,900-token budget, and the log said as much before sending it anyway — so a
  local server that quietly drops the front of an over-long prompt answered from
  the tail of the session, without its instructions, and the quotes came back
  thin with nothing to explain why. The transcript is now split into windows
  that fit, exactly as the summariser's own reading of it already was, and each
  window is asked separately. The number of quotes you asked for is still the
  number you get: they are taken a few from each part of the session rather than
  all from the first, so a four-hour game no longer produces a quote board made
  entirely of its first twenty minutes, and "key moments" are capped for the
  session instead of per call. One window failing no longer loses the rest of
  the board. Nothing changes for a session that already fitted in one prompt.

- **[webapp] A part of the session the summariser could not read is retried,
  and then said out loud** (#572). Quest Board reads a session for events in
  consecutive windows, and a window whose call to the model failed was skipped:
  the summary simply did not cover that stretch, and the only trace was a line
  in the worker log that ended with the provider's error message — which for a
  local llama.cpp router is the empty string, so it read `Beat extraction failed
  for window 4/5 (pass 1):` and stopped there. On the session that prompted
  this, window 4 of 5 was the payoff, it failed on every pass, and the summary
  covered none of it with nothing anywhere to say so. Three changes, all in the
  direction of saying what happened: the log now names the exception's type and
  its repr, and describes "the model returned nothing" in different words from
  "the call failed"; a window that fails is asked once more before it is given
  up on, since these failures come and go per window; and if it still returns
  nothing on every pass, the summary itself ends with a plain sentence naming
  the missing range — "Part of the session (from 00:41 to 00:52) could not be
  summarised because the summariser returned nothing for it; the transcript is
  complete" — placed before the "What's next?" hook. A quiet window that the
  model read and found nothing in is not a failure and says nothing. Which
  windows were lost is also recorded on the summarisation run as `windows_failed`
  (migration `7c8d9e0f1a2b`), so the run history can be asked how often this
  happens on a given endpoint.

- **[webapp] The check that watches for invented people stopped reporting
  "Fortunately" as one** (#567). After writing a summary Quest Board reads it
  back and looks for anyone the verified events, the speakers and the characters
  cannot account for — a cheap guard against a model adding a person nobody
  played. It decided what a name was by capitalisation, so every sentence that
  opened with an ordinary word was a person: real runs reported "Early",
  "Fortunately", "Undeterred", "Continuing", "Ahead", "Getting", "Whatever",
  "Among" and "Rounding". English capitalises the first word of every sentence
  whether or not it is a name, so that position is now treated as saying
  nothing: an opening word counts only if it is a name Quest Board already
  knows, or if the summary uses the same word capitalised mid-sentence, where
  grammar does not explain it. A genuinely invented name still gets reported the
  moment the prose mentions it anywhere but a sentence's first word — which
  composed prose does, because it introduces a person and then talks about them.
  This has always been a log line and never changed or withheld a summary; what
  changes is that the log line means something again.

- **[webapp] Transcripts no longer contain the things Whisper says about
  silence** (#569). Speech recognition writes text for near-silent audio, and it
  writes the same things every time: television caption credits ("Sous-titrage
  ST' 501", "Closed Captioning by …", "Red Bee Media"), a bare "Thank you.", a
  lone full stop, one word looped a dozen times, a fragment in a language nobody
  at the table speaks, and — because Quest Board tells the model your campaign's
  proper nouns before it listens (#355) — one of those nouns handed straight back
  to us. One real six-speaker session carried 143 of these among 1,778 lines.
  They cost tokens in the summariser's context, they were cited as evidence for
  events that never happened, and a model that reads "Thank you." seventy-eight
  times writes about how polite everybody was. A filter now drops them before
  the transcript is assembled, matching whole lines only — "Thank you." goes,
  "Thank you, Kira, that was genuinely heroic" stays — and never a name a person
  might have said on its own, so "Wilhelmina?" survives while "Office of
  Prophetic Fulfillment" does not. What it removed is counted per rule on the
  session's summarisation run, so a GM can see that lines were taken out and how
  many; the lines themselves are never logged. Migration `3e4f5a6b7c8d` adds one
  nullable column to `summarisation_runs`.

- **[webapp] Pages served beside the app on the same hostname no longer get
  bounced to the dashboard** (#535). The installed app's service worker answered
  every navigation on its hostname with the app shell, so a page the reverse
  proxy serves under a path of its own, such as the design-review feedback site
  at `/feedback/`, loaded as Quest Board and was sent to the dashboard by the
  router, in any browser that had visited the app before. The worker now leaves
  `/feedback/` alone, uncached, as it already did for the API and the sign-in
  flow. Browsers that hold the old worker pick up the new one on their next
  visit and are right after one reload.

- **[webapp] Editing a summary and then clicking away no longer loses what you
  wrote** (#464). Correcting a session's summary or transcript and then heading
  off somewhere else — the nav bar, a campaign link, the browser's Back button —
  discarded every word of the correction without a murmur. Closing the tab or
  reloading had asked first since #410, but a click inside Quest Board never
  leaves the page as far as the browser is concerned, so nothing was there to
  ask. Leaving a half-written edit now stops and asks whether to discard it, and
  staying put leaves the text exactly where it was. Nothing changes if you have
  saved, or if you opened the editor and typed nothing.

- **[webapp] "Saved" now stays on screen under a reviewed stat block** (#182).
  Correcting a proposed stat value on a wiki draft autosaves it, and the little
  status line beside the stat block was supposed to say so. It did — for a
  single frame, because the same code that noticed the form was no longer
  unsaved immediately reset the line back to blank. In practice the autosave
  looked like it had done nothing, which is the one thing a silent background
  save must never look like. The line now reads "Saved" until the next edit.

**Internal** (no operator-visible change)

- **[repo] The v4.4.0 design record and a self-hosted feedback site** (#361,
  #362, #535). `docs/design/v4.4.0-concepts/` holds the brief's sources, the
  surface inventory, the wireframe kit and the sixteen concept fragments that
  build the checkpoint A review pages. `tools/feedback-site/` is a small,
  separate container (FastAPI, a JSON-file store) that serves the players' and
  GMs' review pages with a form and an admin readout, so beta testers without
  accounts can answer. It shares nothing with Quest Board and is not deployed
  with it.

- **[webapp] Backend support for an admin view of every campaign on the
  instance** (#437). `GET /api/admin/campaigns` returns each campaign's
  ownership, member/session counts, Discord routing flags and retention
  overrides regardless of the caller's memberships — metadata only, no campaign
  content. The Admin screen that uses it lands later in the milestone.

- **[webapp] Adopted the React Compiler lint rules from
  `eslint-plugin-react-hooks` v7** (#182). The frontend enabled two of the
  plugin's rules by hand and deliberately skipped its `recommended` preset,
  which in v7 also brings the compiler's own checks — purity, refs,
  immutability, set-state-in-effect and a dozen more. The preset is now on in
  full, and the forty violations it found across twenty-two files are fixed
  rather than suppressed: mostly loading and "stale" flags that an effect
  raised on its way past, rewritten as values derived during render from what
  the data in hand was fetched for. There are no `eslint-disable` comments for
  any of it. Running the compiler itself over the build remains a separate
  decision that this change does not make.

## [4.3.0] — 2026-09-06

_Product Surface: Navigation, Attention & Feedback. The features Quest Board already had are now findable, acknowledged and self-diagnosing: a navigation bar on every page, one name for each thing, a "Needs you" list on the dashboard, RSVP on the web, a session page that shows every post-session task, a Prep workspace with a front door and a sheet that looks forward, a wiki you can search and review from one place, a Discord bot that answers back and explains itself, and an invite link you can paste. Structural fixes, not a redesign; that is v4.4.0._

**Three migrations**, applied in this order by the migrate container: `f0ab1c2d3e4f` (a delivery-status column on campaigns, #369), `fa0b1c2d3e4f` (an RSVP status on session attendance, #370), `0b1c2d3e4f5a` (post-session task status on sessions, #380). All are additive; nothing is backfilled. Head after upgrade: `0b1c2d3e4f5a`.

**Bot API contract v1, unchanged.** Everything new on `/api/bot/*` is additive: `POST /bot/campaigns/{id}/delivery-status`, `GET /bot/guilds/{id}/campaigns`, `GET /bot/guilds/{id}/sessions/recordable`, a `state` field on `link-status`, a `reason` field on `/ask`, and a link field in every notification payload. An older bot works against this backend; an older backend leaves a newer bot's new features quietly off. Deploy both images together as usual. `BOT_EXPECTED_APP_VERSION` is bumped so the bot's startup log matches.

**One new public route on the backend**: `GET /api/invites/{code}` resolves an invite code to a campaign preview so `/join/<code>` links work before sign-in. The code is the secret; the route is rate-limited and a wrong code is an ordinary 404. Nothing else on `/api` is unauthenticated.

**Two HTML pages served by the backend** (the account-linking outcomes) carry a slightly relaxed Content-Security-Policy that allows inline styles for `text/html` responses only; JSON responses keep the strict policy.

**No new settings.** Nothing to add to `.env`. Operator notes carried from the patch releases: the Message Content toggle in the Discord Developer Portal can be turned off; if a campaign's notification channel is misconfigured the campaign page now says so, and the per-field "Test" buttons on the Edit form prove a fix. The old `/sessions/<id>/recording` address redirects to the session page, which is now the one live-session screen.

**Added**

- **[webapp] You can now RSVP to a session in Quest Board** (#370). Saying whether
  you were coming used to mean reacting ✅ or ❌ to a message in Discord — so if
  your group does not live in Discord, or you never linked your account, you
  could not answer at all, and nobody could see who had. A confirmed or
  tentative session now has an "Are you in?" control at the top of its page with
  Yes, Maybe and No, and the whole party can see the roster of who has answered
  and who is still to. It is the same answer either way: a reaction in Discord
  shows up in the roster, and an answer given here shows up for everyone. Your
  GM's after-the-fact attendance list is untouched — saying you are coming is not
  the same as having been there.

- **[webapp] A "Needs you" list on the dashboard** (#368). The dashboard showed
  your campaigns and nothing else, so the only way to find out that a vote was
  waiting on you, or that a session next week still needed your RSVP, or that a
  transcript had been sitting ready for you to approve, was to open each
  campaign and look. Anything actually waiting on you now appears at the top of
  the dashboard — open votes, missing RSVPs, sessions in progress, and for GMs
  transcripts to review and suggested wiki updates — and every line takes you
  straight there. When nothing is pending the section is simply not there. The
  "Next session in 3d 4h" line on each campaign is now a link to that session.

- **[webapp] A "Post-session processing" checklist on every session** (#380).
  Finishing a recording sets six things going: the transcript and summary, the
  suggested wiki updates, the campaign storyline, the session's journal entry,
  the next session's title ideas, and the recap email to the party. Only the
  first two ever said anything, so if the storyline never rebuilt or the recap
  email was refused by the mail server, nothing anywhere told you — it looked
  exactly like a job that had not got round to it yet. All six now appear as a
  checklist on the session page, and "failed" reads differently from "hasn't
  run" and from "deliberately skipped" (journal entries turned off, campaign
  archived, storyline written by hand). The recap email says whether it is
  queued, sent, or failed. **Includes a migration** (`0b1c2d3e4f5a`), which
  adds one column and backfills nothing — sessions processed before this
  release read as "no record", because that is the truth about them.

- **[webapp] A navigation bar that is the same on every page** (#378). Until now
  the only thing every screen shared was a corner strip with your name, Profile
  and Sign out; getting from a session to the wiki meant walking back up the
  breadcrumbs one page at a time. There is now a single bar across the top of
  the whole app: the Quest Board wordmark always goes home, a switcher jumps
  straight to any of your other campaigns, and while you are inside a campaign —
  including on a session, its recording page or its shelf — the bar carries that
  campaign's Sessions, Prep, Wiki and Highlights. The two wiki links on the
  campaign page also stop opening a second browser tab, so the back button
  works through the wiki again.

- **[bot] `/help`, a welcome when the bot joins a server, and a presence that
  points at both** (#373). The bot arrived in a server and said nothing, ever:
  there was no command list, no message on join, and nothing under its name in
  the member list, so the only way to find out that `/next` existed was to be
  told by somebody who already knew. `/help` now lists every command with one
  line each; joining a server posts the three setup steps — link a campaign to
  this server (quoting the server's own ID, ready to paste), everyone runs
  `/link`, then try `/help` — and the member list reads "Watching Quest Board ·
  /help". The welcome also warns that Discord takes **up to an hour** to roll
  out a new bot's slash commands, because the first impression of a working
  install was otherwise a server where `/help` did not exist.

- **[webapp] The wiki has a search box** (#396). Until now the only way to
  reach an article was to know which of thirteen categories it had been filed
  under and scroll the list — fine for a campaign with twenty articles, useless
  for one that has been recorded for a year. There is now a search box on the
  wiki's front page and in the article page's category rail. It searches every
  article in the campaign rather than just the ones already on screen, and it
  looks at each article's text and its alternative names as well as its title,
  so "the innkeeper with the limp" finds the innkeeper even when nobody at the
  table remembers his name.

- **[webapp] An invite link you can actually send someone** (#387). Inviting a
  player used to mean finding a 12-pixel "▼ Show invite code" disclosure under
  the Archive and Delete buttons, copying eleven characters out of it, and
  hoping the recipient worked out that they had to create an account, find the
  Join button on their own dashboard, and paste it in. There is now an **Invite
  players** control in the member list, which gives you a link — paste it into
  your group chat and whoever opens it sees which campaign they have been
  invited to and who invited them, signs in if they need to, comes straight back
  to the invite, and joins. It works for somebody who has never heard of Quest
  Board. The code is still there underneath for when a link will not survive the
  trip, and the "+ Add" member search now says so too, instead of ending at "No
  users found." — which it always did for the one person you were most likely to
  be looking for.

- **[webapp] A first-run checklist on a new campaign** (#387). A campaign you
  had just created looked exactly like one you had finished setting up: an Edit
  form, a member list of one, and an empty session list. Four things actually
  need doing — set the timezone, invite the players, connect Discord, schedule
  the first session — and each was discoverable on its own but not as a set.
  They now appear as a short card at the top of the campaign page, each with a
  button that takes you to the control that does it rather than near it. Items
  tick themselves off from the campaign's own state, so a GM who did all four
  last year never sees it, and Dismiss makes it go away for good on that
  campaign.

- **[webapp] Guides for GMs and players, one click from where you are** (#390).
  Everything written down about Quest Board was for whoever installs it. A GM
  running their first campaign, or a player handed an invite link, had the
  interface and nothing else. There are now two guides — "Running your first
  campaign" and "Joining a campaign" — that live in the app, linked from the
  bottom of your dashboard, from the invite page and from the sign-in page. They
  are readable without an account, on purpose: the reader who needs "Joining a
  campaign" most has not signed up yet. The sign-in page also stops describing
  the product as scheduling, which it has not only been for a long time, and its
  button says "Sign in" rather than "Sign in with SSO".

- **[webapp] Players get the "Previously on" recap too** (#388). A short recap of
  last session, and the quests still open, has been waiting at the top of the
  GM's shelf since v4.1 — where nobody but the GM could ever see it. The same
  strip now sits at the top of a session's page and of "At the table", for
  everyone in the campaign, while the session is upcoming or in progress. It is
  the same recap from the same place, narrowed rather than rewritten: players
  see the open quests your GM has marked visible to the party, and not the ones
  they haven't. You can fold it away, and it stays folded for that session on
  that device, but it comes back with one click — it is not a dismissal you can
  make by accident and never undo.

- **[webapp] Three things you could do, but had no way to undo or reach**
  (#389). Showing a card to the table was one-way: once revealed it stayed on
  the players' table view for the rest of the session, however plainly you had
  meant to reveal a different card. The shelf now lists what is currently up,
  with an "Un-reveal" on each — and the players' view drops it on its next
  refresh, exactly as it picks up a reveal. XP was the same shape of problem
  from the other side: the ledger showed totals only, so a mistyped award could
  be made and never unmade. Every award is now listed, party and per-member,
  each with a delete that names the award it is about to remove. And "Add to
  Calendar" offered Google and nothing else, which is a dead end if you keep
  your calendar in Apple Calendar, Outlook or Thunderbird; there is now a
  "Download .ics" beside it, offered wherever the Google link is.

**Changed**

- **[webapp] One screen for a live session** (#386). Running a session meant
  keeping two pages open that described the same recording and disagreed about
  it. The session page had a "Recording & Transcript" section; a separate
  Recording page had the live picture — the clock, who the bot could hear, who
  was in the voice channel and silent, and Start and Stop — plus a second copy
  of the summary you could not edit and a second attendance list whose toggle
  said "✓ Here" where the session page said "Present". Worse, the link to that
  page only appeared once a session had a confirmed time, so the one moment you
  most want to check the bot can hear the table — before committing to a date —
  was the one moment the controls were out of reach. All of it is now on the
  session page: a **Recording** panel with the live clock, per-speaker capture,
  who is present but not captured yet, Start and Stop, and the "connection
  lost, showing the last reading from … ago" honesty added in #377. It is there
  from the moment a session is proposed, and the shelf — the screen a GM
  actually has open during play — now has a Recording link straight to it. The
  summary is editable in one place and read-only in none, attendance says
  "Present" or "Absent" wherever you meet it, and the roster is available from
  the moment a session is under way rather than only after it is over. The old
  `/sessions/…/recording` address still works: it takes you to the panel, so
  bookmarks and older Discord links are unaffected.

- **[webapp] One name per thing, across the whole app** (#379). The same concept
  answered to a different name on almost every screen, which made two screens
  about the same thing look like two different features. The GM prep workspace
  was "GM Workbench" in its own heading, "Session Prep" in the palette and
  "Session Prep Sheet" in the panel; it is **Prep** everywhere now, and its
  output is "prep notes". The wiki landing page said "Wiki" in the breadcrumb
  and "Campaign Story" in its heading; it says **Wiki**. Plot threads were
  "Thread Tracker", "loose ends" and "open loops"; they are **Quests**, and the
  shelf's cold open lists "Open quests". The Quote Board is **Highlights**. A
  suggested wiki entry was "AI Proposals", "Entry Proposals", "Bot Proposals" or
  "lore proposals" depending where you stood — and "Bot" was wrong besides,
  since the backend worker writes them, not the Discord bot; they are
  **suggested wiki updates**. The generation history rail and its filter now
  name each tool ("Session Prep", "NPC Voice Cues") instead of printing the
  backend's `session_prep` and `npc_voice` at you. The link from a session to
  its recording page says "Recording", not "Dashboard". Nothing moved: every URL
  is unchanged, so bookmarks and Discord links still work. A character's
  timeline also stops rendering twice on a wiki article — the full section
  stays, the cramped duplicate in the infobox is gone.

- **[webapp] "Approve" on a suggested wiki update stops meaning two different
  things** (#385). One button either wrote the article straight into the wiki
  or carried you off to a merge-review page you had not asked for, depending on
  whether the suggestion changed an article you already had — a difference
  signalled only by a small "Update" chip. A suggestion that creates a new
  article now says **Approve**; one that changes an existing article says
  **Review merge…**, so the destination is on the button. The words either side
  of that click have been made true as well: the queue promised the suggestion
  would be "appended" and the review page then offered to "replace the
  article"; every draft that was not a merge or a stat conversion called itself
  an "LLM rephrase", generated backstories included; and the approve button
  read "Approve and replace article" even for the two kinds of draft that
  replace nothing at all. Each kind is now named for what it is and its button
  for what it does — "Generated backstory for…" approves as **Add to article**,
  a stat block approves as **Approve stat block** and says the article's text is
  left alone. Alongside that: all four actions in the queue now show they are
  working, so a second click cannot approve or discard the same thing twice;
  when one fails it says so on the suggestion that failed, instead of in a
  browser alert box — the last one in the product; and approving an article
  confirms it and offers a link to the article you just made, rather than
  making the row vanish and leaving you to guess.

**Fixed**

- **[webapp] Pages that are not for you now say so, instead of vanishing or
  bouncing you** (#382). A player who followed a Prep link a GM had shared was
  redirected to the campaign page with no message, which reads as a broken link
  rather than as "Prep is the GM's workspace" — it now says which it is, and
  offers the way back. Four wiki pages ended a player's navigation with the
  words "GM access only." on an otherwise empty screen, with nowhere to go but
  the back button; each now explains the restriction and links back to the
  article, the wiki, the campaign and the dashboard. Opening an article's
  `/edit` URL without permission silently showed the ordinary read view, as
  though the link were broken; it says you can read but not edit this one. The
  "Add to shelf" control disappeared entirely when a campaign had no upcoming
  session, so the answer to "why can't I put this on a shelf?" was a blank
  space; it now says there is no upcoming session and points at where to
  schedule one. A highlight's "Draft" badge said only that it was not visible
  to players, never what would make it visible; it now names the thing that
  publishes it — approving the session summary, which is on the same page. And
  the archived-campaign banner named no way back: archiving is something a GM
  can do, un-archiving is not, so the banner now says an instance administrator
  restores it, and that scheduled sessions stay on the calendar but stop
  sending reminders.

- **[webapp] Prep's session pickers open on your next session, not the one
  furthest away** (#302). Every session dropdown in Prep — Session Prep, Beat
  Planner, the Name Generator's session context, Series Titles, "Add to shelf"
  — was seeded from whichever session the API happened to list first, which is
  the most recently *created* one. For a weekly game that is the last occurrence
  on the calendar, so a GM who opened Prep to plan Tuesday was silently pointed
  at a session three months out, and notes saved there landed on the wrong
  night. Those lists are now ordered by when the session actually is, soonest
  first (undated ones last), and default to the session in progress if there is
  one, otherwise the next one up.

- **[webapp] Prep notes can no longer be wiped by a button you did not mean to
  press** (#303). "Save Notes" in the Beat Planner is now inert until you have
  actually changed something, so an editor you opened and did not type in
  cannot write an empty note over what was stored — and if the notes fail to
  load at all, the box and the Save button are both disabled and say why,
  rather than presenting a blank page you could save. "Append to prep notes" on
  a generated prep sheet re-reads the stored notes at the moment you click it,
  so notes you edited in another tab since the sheet appeared are kept, and the
  button is not offered at all when those notes cannot be read. Notes written
  by the prep sheet also show up in the Beat Planner without a reload, and if
  you had unsaved typing when that happened, your typing wins and you are told.

- **[webapp] Prep no longer throws away what it just generated** (#304). Switching
  tools in Prep wiped the sheet you were reading, and "Re-open" in Generation
  History only moved you to the right tool and then showed you an empty panel —
  even though every run had been saved on the server the whole time. Re-open now
  brings the run back: its output, and the inputs it was made with. Opening a
  tool also brings back its last run when that run is still about what you are
  looking at — the same session, say — and deliberately shows nothing when it is
  not, rather than handing you a prep sheet for a session that already happened.

- **[webapp] The generated prep sheet stops handing you back last session**
  (#305). The only forward-looking thing the prep prompt had to work with was
  your notes for the upcoming session — which were almost always empty, because
  nothing in Prep ever loaded them (#302, #303). Left with a pile of recent
  summaries and asked for a prep sheet, the model wrote a recap. Three changes:
  the notes box for the selected session is now in the Session Prep panel
  itself, so writing down where you want the evening to go is part of asking
  for a sheet; a "What I want from this session" box steers one sheet without
  being saved anywhere ("they finally meet the Duchess", "keep it in the
  sewers", "no combat"); and the prompt now says what the recent summaries are
  *for* — build on them, do not repeat them — with every scene and secret
  required to move past where they left off, and only "loose ends" allowed to
  look backwards.

- **[webapp] Prep has a front door, opens on the right tool, and its output
  goes somewhere you can find** (#374). You could only reach Prep from the
  campaign page or the nav bar, and it opened on the Beat Planner with a
  campaign-wide picker that had already chosen a session — usually not yours.
  Every upcoming session row on the campaign page, and every session page you
  run, now has a **Prep this session** button that takes you straight to the
  prep sheet for *that* session. Prep opens on Session Prep. Untitled sessions
  read as their date in every picker instead of four identical rows saying
  "Untitled session". The three unlabelled buttons under a generated sheet
  ("Append to prep notes", "Replace prep notes", and a second shelf picker) are
  now one **Save to this session** and one **Add to shelf**, each of which names
  the session it wrote to and links there. Generation History refreshes when a
  run finishes, instead of insisting there were no generations while one sat on
  the screen beside it. And the tool palette is six entries — Session Prep,
  Story Arcs, Quests, NPCs, Names, At the Table — instead of thirteen siblings:
  nothing was removed, the smaller tools now sit inside the job they serve.

- **[webapp] "Processing…" now tells you how long it has been, and how long it
  usually takes** (#381). A spinner with no clock is indistinguishable from a
  hang after about ninety seconds — which is roughly when a GM decides the thing
  is broken and hits Retry, adding a second job to the queue that was the delay.
  The session page, the recording page and every Prep tool now count the time
  elapsed and say what normal looks like beside it ("usually 2–5 minutes for a
  3-hour session, longer when other recordings are queued"). A Prep run that
  overruns also points at "Generation History" by its actual name, instead of
  telling you to check "the history rail", which is not a thing on the page.

- **[bot/webapp] Discord account linking no longer dead-ends** (#392). Two of
  the ways linking can fail answered the browser with raw JSON — literally
  `{"detail":"Link token is invalid or expired"}` on a blank page — and one of
  them was a trap. If the Discord account was already connected to a different
  Quest Board account, the bot's poller could not tell that from "hasn't
  clicked the link yet", so ten minutes later it DMed the player that their
  link had **expired**; they ran `/link` again, got the same silence, and went
  round a loop that `/link` could never resolve, because the fix was
  `/unlink` on the other account and nothing had ever said so. Both failures
  now render a real page that names the next step, the bot reports the actual
  outcome (and reports it as soon as it happens, rather than at the end of the
  window), and the conflict message names `/unlink`. Two smaller silences went
  with it: a "you need to link" DM to somebody with DMs closed used to vanish
  entirely — it now falls back to a short self-deleting note in the channel —
  and the vote reminder that lists players who are not linked now tells them
  to run `/link`. The profile page names the command too, instead of alluding
  to "the bot's account-linking flow".

- **[bot/webapp] `/record start` knows which session you mean, and a restart no
  longer swallows a recording in silence** (#393). The command asked for a
  session ID that nothing in Discord could give you — `/next` shows one session
  and omits its id, `/history` lists only finished ones — so the answer was to
  go and copy a UUID out of a browser. It now offers this server's upcoming and
  in-progress sessions as you type, and a session that does not exist is
  refused when you start rather than discovered at the end of the evening, which
  is when the mistake used to surface. Every recording started from Discord also
  announced itself as "Recording started — Unknown Session", and said it again
  at upload, because the slash command fetched the session's details and then
  dropped the title; it now uses the real one. `/record stop` no longer leaves
  "Quest Board is thinking…" on screen for ever — it answers the person who ran
  it, as well as posting to the channel. And a bot restart mid-session used to
  leave the channel showing "🔴 Recording started" with no ending, `/record
  stop` insisting no recording was active, and a GM with no way to know the
  audio had in fact been kept: the active recording is now remembered outside
  the process, so when the bot comes back it says what happened to the audio —
  recovered and being transcribed, kept and awaiting a retry, or never captured
  — and `/record stop` answers honestly instead of denying the session
  happened. Failure messages have been rewritten for the people reading them:
  no raw exception text in a public channel, and "a GM can retry from the
  session page" with a link, rather than advice to use a console that a hosted
  customer does not have.
- **[bot/webapp] Discord now tells you what actually went wrong** (#373). Every
  Quest Board API call the bot made ended the same way when it failed — "Could
  not reach Quest Board right now. Please try again shortly." — including when
  the backend had answered with something you could act on. "LLM endpoint not
  configured. Set it in Admin → Bot Settings." was being thrown away and
  replaced with a message that said the service was down, which it was not.
  The bot now shows the backend's own sentence when the backend is answering
  rather than failing (a 4xx, or a 503 naming a dependency that is not set up),
  and keeps the generic line for a genuine outage or an unhandled error, where
  it is the only true thing to say. Related: `/next`, `/quests` and `/history`
  used to answer "nothing scheduled" for a server nobody had finished setting
  up — they now say when **no campaign is linked to this Discord server**, name
  the field to fill in, and quote the server's ID; `/record start`'s "you are
  not the GM" refusal now mentions that Quest Board only recognises a GM whose
  account is linked, and points at `/link`; and `/ask` on a campaign with
  nothing recorded finally gives the "record a session first" advice it always
  had written down, which a placeholder answer from the backend had made
  unreachable.

- **[bot/webapp] A wrong Discord channel ID no longer swallows every
  notification in silence** (#369). The bot notification channel is a snowflake
  a GM types into a plain text box. Get it wrong — a typo, a channel that was
  later deleted, one the bot cannot see or cannot post in — and every
  notification that campaign would ever send vanished, permanently, with no
  error anywhere: the bot logged a warning nobody reads, and the durable event
  queue acked the event exactly as if it had been delivered. The campaign simply
  went quiet, and the only visible clue was the absence of messages nobody was
  looking for. The bot now records *why* it could not deliver, against the
  campaign, and the campaign page carries a warning at the top of the page —
  outside the collapsed Edit form, where the broken field lives — naming the
  actual problem ("Discord has no channel with that ID", "the bot isn't allowed
  to see that channel", "give it Send Messages permission") and offering a
  button that opens the field. The warning clears itself the moment a
  notification lands. The event is still acked, because a message the bot cannot
  post must not wedge the queue for every other campaign — but if the failure
  cannot even be recorded, that now goes to the log as an error rather than
  disappearing too. The "Send test message" button is fixed in the same breath:
  it was admin-only on a page any GM can open (so most GMs got a permission
  error), it reported success on having *queued* the attempt rather than on
  anything arriving, and it tested the bot channel and the webhook as one thing.
  There are now two buttons, one per field, each waiting for the real answer,
  and the channel ID field itself rejects anything that is not 17–20 digits
  before you can save it. **Adds a migration** (`f0ab1c2d3e4f`).

- **[bot/webapp] Voting in Discord now answers back, and a GM can change one
  time without cancelling the vote** (#371). Reacting to a poll or an RSVP
  message did nothing visible: no confirmation, no error, and a vote that failed
  to reach Quest Board looked exactly like one that landed. Every reaction now
  gets a short reply in the channel that mentions you and deletes itself — "your
  **yes** for **Option A** is recorded", or the reason it was not — including,
  at last, the rule nobody could have guessed: **removing** a reaction records a
  **no** for that time, not a blank. The poll message says so itself now, and
  says to use Quest Board for "maybe", which reactions cannot express. Four
  further asymmetries go with it. A vote cast in Discord now fires the same
  "🗳️ Vote Update" post that a vote cast in the web app always did, so the
  channel's own tally stops going stale. A reaction on a poll for an
  already-confirmed session is refused instead of quietly recorded, the reaction
  is taken back off, and the player is told when the session was confirmed for —
  and the poll message is relabelled "Voting closed" the moment a time is
  confirmed, so it stops inviting reactions in the first place. A GM can add or
  remove a *single* time option on an open vote from the session page, keeping
  every vote already cast; the only previous route was "Reopen for voting",
  which replaced the slate and discarded them. And when the bot has to fall back
  to keeping its poll bookkeeping in memory — no Redis, or Redis unreachable —
  it now says so loudly at the moment it starts, and logs every reaction it
  drops, because the symptom otherwise is a channel full of polls that look
  perfectly alive and record nothing.

- **[webapp] The wiki updates the app suggests are findable again** (#375). On
  the wiki's own front page the only way into the suggestions queue was a link
  in the left-hand rail, and that rail is hidden on anything narrower than a
  tablet — so from a phone there was no route to it at all. It now sits beside
  **New article** in the main column, with the number of pending suggestions on
  it, at every screen size. The campaign page carried a second, cut-down copy
  of the queue: it left out suggested *relationships* entirely, truncated every
  suggested article to three lines, and disappeared when the queue was empty —
  which is exactly the moment a GM hunting for it needed to be told there was
  nothing waiting. That copy is gone, replaced by one row that is always there
  and always says which of "3 suggested wiki updates", "no pending suggestions"
  or "couldn't load them" is true, with **Review** going to the one page that
  shows the whole queue. Both pages now tell a failed read apart from an empty
  one, instead of showing you an empty queue when the request simply failed.

- **[webapp] A wiki draft can no longer claim to be generating for ever, and a
  failure in one panel stops taking the whole page with it** (#395). While the
  LLM writes a draft, the review page asks the server for it every couple of
  seconds — and that check only understood one kind of failure. A server error,
  a dropped connection or a worker that died mid-run left "Generating draft…"
  on screen indefinitely, with nothing to suggest anything had gone wrong. The
  page now says when a check fails, stops pretending it is still watching after
  three minutes, and offers **Check again** beside the existing reset. Three
  other failures used to replace an entire page with a single red line: a wiki
  article's edit history failing to load, a **Restore** of an old version
  failing, and the wiki's **Load more** failing each wiped out the article — or
  the whole campaign story — you were reading. Each now reports itself beside
  the control that failed and leaves the page alone. And **Full regenerate**,
  which throws the campaign story away and rewrites it from every session, now
  asks first, like every other destructive action in the wiki.

- **[webapp] The wiki's category list stops running out after 200 articles**
  (#396). The article page's category rail asked for the entire wiki in one
  request, and the server sends at most 200 entries — so on a campaign with
  more than that the rail simply ended, with nothing to say anything was
  missing, and every article past the cut-off was unreachable by browsing. It
  now pages the way the wiki's front page already did, with the same **Load
  more (200 of 250)** button, so both lists reach the end of the wiki.

- **[webapp] Things that failed now say they failed** (#377). A dozen places in
  the web app treated a failed request as if nothing had happened, so there was
  no way to tell a working screen from a broken one. The worst of them was the
  recording page: if the connection dropped mid-session, the page redrew itself
  as **"No active recording"**, idle, with a Start Recording button — while the
  bot was still recording in Discord — because "the server says nothing is
  recording" and "we could not reach the server" were the same value in the
  code. It now keeps the last thing the server actually said, says **"Connection
  lost, retrying…"** over it with how long ago that was true, and clears the
  warning the moment it hears back; where it has never heard anything, it says
  **Unknown** rather than guessing at the answer that invites a second
  recording of the same evening. The players' table view says the same thing
  when its own polling stops working, instead of quietly showing a frozen list.
  Elsewhere: a vote the server refused, and a session-shelf card whose new
  position never saved, both now say so and offer to try again — the shelf was
  the sneakiest, because the board looked right until the next reload put every
  card back. A session's attendance and its loot & XP stop reporting a failed
  read as an evening where nobody came and nothing was won. The last session's
  recap, the title suggestions on a new session, and Prep's name pre-generation
  each say when they could not load rather than simply not appearing. And in the
  wiki, **"Check for link suggestions"** answers "No link suggestions found"
  instead of doing nothing visible, and a stat block whose game-system schema
  could not be read says why its labels have turned into raw field names.

## [4.2.3] — 2026-09-06

_The first slice of v4.3.0, shipped early because three of these are things the Discord bot was telling your players that were not true. A failed summary is no longer announced as ready, every notification now links back to the session it is about, the bot no longer asks Discord for a permission it never used, and a campaign you archive stops scheduling sessions and pinging people about them. Plus three small web fixes: players can name their own character, wiki articles are readable on a phone, and an unreachable duplicate page is gone._

**No migration.** The database schema is unchanged since v4.2.0 (`e9fa0b1c2d3e` remains the head).

**Bot API contract v1, unchanged.** The notification payload gained an optional link field; an older bot ignores it and a newer bot renders without it. `BOT_EXPECTED_APP_VERSION` is bumped so the bot's startup log matches.

**One Discord setting you can now turn off.** The bot no longer needs the "Message Content Intent" toggle in the Discord Developer Portal. Leaving it on is harmless; turning it off is one fewer privileged permission.

**No new settings.** Nothing to add to `.env`.

**Changed**

**Fixed**

- **[webapp] The wiki article page no longer squeezes the article text into a
  sliver on a phone** (#376). The infobox now stacks below the article instead
  of sitting beside it below the `lg` breakpoint, so the article body gets the
  full screen width on narrow screens.

- **[webapp] Archiving a campaign now makes it go quiet** (#479). Archiving was
  a display state and nothing more: it changed which list a campaign appeared
  in, and every scheduled task went on treating it as fully live. The root was
  not the reminders — it was session creation. The hourly materialiser selected
  active recurring series with no campaign check at all, so an archived campaign
  with a weekly game kept minting confirmed sessions 28 days ahead, every hour,
  and the reminder poller then correctly reminded a group that had stopped
  playing about every one of them. A campaign a GM had explicitly retired could
  therefore be the noisiest thing on a Discord server. Materialisation now skips
  archived campaigns (and trashed ones, which had the same hole), and the five
  notifications that fire with nobody in the loop — the session reminder, the
  at-risk warning, the three-day vote nudge, the recap email and the
  end-of-session attendance post — are suppressed for a campaign that is
  archived, each logging the campaign id once so an operator can see why nothing
  was sent. Nothing else changes: an archived campaign still transcribes and
  summarises its recordings, still writes journal entries, still warns before
  retention deletes its audio, and still answers a vote or a "reveal to Discord"
  that somebody actually asked for — the line is *unprompted*, not
  *Discord-facing*, because swallowing a button press would be a worse bug than
  the one being fixed. Future sessions that a series already materialised are
  **kept, and archiving is never refused because of them**: deleting them would
  destroy rows a group may have notes and attendance on, and refusing would make
  archiving fail on exactly the campaigns it exists for. They simply stop
  speaking, and the archive response now returns how many just went quiet.
  Un-archiving resumes everything, materialisation included.

- **[bot] A failed transcription no longer announces itself as "Session Summary
  Ready"** (#372). When summarisation failed, the backend sent the same
  `session_summarised` event with an error instead of a summary, and the bot
  posted the success embed anyway: a green "Session Summary Ready" headline over
  the body "No summary was generated.", followed by 👍/⚠️/❌ reactions inviting
  the table to rate a summary that did not exist. The failure now gets its own
  red notice that names the session, says the recording was kept so it can be
  run again, and points a GM at the retry on the session page — with no feedback
  reactions, because there is nothing to rate. The underlying error goes to the
  bot's log rather than the channel.
- **[bot/webapp] Every Discord notification now links back to Quest Board**
  (#391). Twelve of the thirteen notification embeds named a session and then
  left you to go and find it; only the vote reminder carried a link, and the
  summary embed's footer said "Full transcript available to GMs on Quest Board"
  without being clickable, because Discord embed footers cannot hold links. The
  backend now attaches the session's URL to every notification it sends, and
  each embed renders it as an "Open in Quest Board" field — the summary's
  signpost among them, moved out of the footer so it can actually be followed.
  Nothing changes for an instance with no `APP_URL` set: the field is omitted
  rather than filled with a link that goes nowhere.
- **[bot] The bot no longer asks Discord for the privileged Message Content
  intent** (#394). It never read message text — every command is a slash
  command — but requesting the intent meant a self-hoster who did not tick
  "Message Content Intent" in the Discord Developer Portal got a bot that
  refused to connect and, under Compose's restart policy, restarted for ever.
  The intent is gone, so that toggle is no longer needed; **Server Members
  Intent is still required** and is what per-speaker recording attribution
  depends on. If a privileged intent ever is missing, the bot now says which
  one and where to enable it, once, and keeps serving `/health` instead of
  crash-looping. `.env.example` and the Discord setup docs have been corrected —
  they told you to enable Message Content and called Server Members optional,
  which was backwards.

**Internal** (no operator-visible change)

- Deleted the orphaned `CampaignNotes` page and its unused `/campaigns/:id/notes`
  route (#384). It was linked from nowhere and duplicated the campaign journal
  already shown on the campaign page itself; the "back to dashboard" pattern it
  was cited as an example of still exists in `CampaignHighlights.jsx`.
- Added regression tests locking in that a player already sees an actionable
  "+ Add character" button on their own row when they have no character yet
  (#383). Investigation found the underlying behaviour was already fixed as a
  side effect of the multi-character work in #330; no production code changed.

## [4.2.2] — 2026-09-05

_v4.2.1's headline fix did not hold on the bundled stack, so this patch follows within the hour. The hardware preflight now measures a reasoning model's throughput from the tokens it actually produced, whether or not it finished its answer, and reports a profile band on the default self-hosted configuration._

**No migration.** The database schema is unchanged since v4.2.0 (`e9fa0b1c2d3e` remains the head).

**Bot API contract v1, unchanged.** `BOT_EXPECTED_APP_VERSION` is bumped so the bot's startup log matches.

**No new settings.** If you deployed v4.2.1 and the preflight panel still said "Not measured" for the LLM, upgrade and re-run the preflight; that is the whole of the change. If you skipped v4.2.1, its notes still apply.

**Fixed**

- **[webapp] The hardware preflight now measures a reasoning model whether or
  not it finishes its answer** (#507). v4.2.1 gave a thinking model a bigger
  output budget on the theory that it would finish inside one. On the bundled
  llama.cpp stack serving qwen3.5 — the default self-hosted configuration — it
  did not: the model thought for the whole budget, 2048 tokens in 61 seconds,
  and the panel reported "Not measured" again. Raising the cap further is the
  wrong lever, because a budget large enough for a workstation GPU to finish
  inside is a timeout on a CPU box. So the probe stopped asking the model to
  finish. 2048 tokens in 61 seconds *is* 33.6 tokens per second, which is the
  only number the preflight exists to obtain, and it is now read off the
  generation that ran out of room instead of being thrown away with it. A
  deployment running a local reasoning model gets a generation rate, a profile
  band and an expected session time, with the panel saying that the rate came
  from a generation that never reached a visible answer. An endpoint that
  reports no tokens at all is still reported as broken.

## [4.2.1] — 2026-09-05

_A patch on v4.2.0 from the first live validation of the release: the hardware preflight now measures reasoning models instead of reporting "Not measured", usage rows name the ASR model that actually served the run, and the synthetic-session harness scores its in-character assembly against the right denominator._

**No migration.** The database schema is unchanged from v4.2.0 (`e9fa0b1c2d3e` remains the head).

**Bot API contract v1, unchanged.** A v4.2.0 bot works with a v4.2.1 backend and vice versa; `BOT_EXPECTED_APP_VERSION` is bumped so the bot's startup log matches.

**No new settings.** Nothing to add to `.env`. If your preflight panel showed "Not measured" for the LLM on a self-hosted reasoning model, re-run the preflight after upgrading; nothing else is required.

**Fixed**

- **[webapp] The hardware preflight now measures deployments running a
  reasoning model, instead of reporting "Not measured"** (#507). Admin → AI →
  "Run preflight" asked for at most 128 tokens of prose, which is not a *short*
  answer for a thinking model — it is no answer at all, because the hidden
  reasoning spends the whole budget before the first visible word. On the
  bundled llama.cpp stack serving qwen3.5, which is the default self-hosted
  configuration, the probe failed every time: no generation rate, no expected
  session time, and a "Not measured" label beside an endpoint that summarises
  whole sessions perfectly well. A provider that declares reasoning is now
  probed with a budget it can answer in, and one that turns out to need it
  anyway — an OpenAI o-series model, or Ollama serving qwen3 — is retried once
  with the larger budget, with the panel saying why that measurement took
  longer. The reported rate still counts the reasoning tokens, because a real
  summarisation run pays for them too.

- **[webapp] Admin → AI Usage now says which model transcribed a session**
  (#508). If you run the bundled transcription server, the model column was
  empty on every run: the server picks its model at startup and takes no model
  parameter, so there was nothing configured to record — while the
  summarisation half happily named its model. That left the one question worth
  asking of a self-hosted box unanswerable, because the model *does* change
  under you when somebody redeploys it with a smaller one, and nothing in the
  history said when. Quest Board already asks the server what it is running
  (that is how it knows whether your server can do word timings); it now
  records the answer alongside the run and shows it beside the transcription
  time. A model you have set by hand still wins, an endpoint that never
  answered is recorded as unknown rather than blank, and a run on your own
  hardware is still costed in compute seconds rather than dollars. Older rows
  keep their empty column — the model a session used last month is not
  recoverable now.

- **[webapp] "No vocabulary hints" is now reported as a medium-impact gap, not
  a low one** (#506). The capability panel ranked it below "the provider was
  guessed from the URL", which told operators the wrong thing to fix first: the
  measurement in v4.2.0 put the campaign vocabulary at roughly ten to
  twenty-five points of proper-noun recall on identical audio, at no cost to
  the rest of the words — the largest single effect anything in that release
  measured. The wording now says what you actually lose, which is your own
  characters' and places' names coming back mis-heard and spelled differently
  every time. Nothing about the pipeline changed; if you run the bundled
  transcription server, the fix is still to update it.

**Internal** (no operator-visible change)

- The synthetic-session harness scored marker detection for its `ic_only`
  assembly over the whole script's 54 marker occurrences, four of which are
  only ever spoken in out-of-character lines that assembly does not render —
  so that leg understated itself by counting markers no transcriber could have
  returned (#506). Each assembly is now scored against its own script, and the
  excluded occurrences are reported next to the count. `full` is unchanged.
  Committed calibration figures are annotated rather than restated: re-deriving
  them needs a rerun on the GPU box.
- The same harness seeded its Discord links unverified, and attendance
  resolution deliberately ignores unclaimed links, so a live run reported all
  five known players as unmatched strangers and never reached the
  uncaptured-member check the fixture exists to exercise (#506). The links are
  seeded verified now, `seed_db --verify` checks that they are, and the
  expected attendance outcome of a live run is written down.

## [4.2.0] — 2026-09-05

_AI Provider Abstraction & BYO-AI. No commitment to any single transcription or
language-model provider: a normalised contract with swappable adapters, a
campaign can bring its own providers, self-hosting is a first-class, measured
target on both GPU and CPU, and the pipeline tells you what your configuration
cannot do instead of quietly working around it._

⚠️ **Five migrations** — `a5b6c7d8e9fa` (provenance on summary runs),
`b6c7d8e9fa0b` (per-session usage and cost), `c7d8e9fa0b1c` (per-word timings
on transcript segments), `d8e9fa0b1c2d` (per-campaign AI settings) and
`e9fa0b1c2d3e` (resolved provider identity on usage rows). All are additive —
new tables or nullable columns, nothing rewritten, nothing backfilled — and
each was verified to apply, roll back and re-apply cleanly. For a minor
upgrade this size take a snapshot first: `make migrate-safe` does the
preflight, backup and migrate in one step.

**The bot contract is unchanged (still v1)** and nothing under `/api/bot/*`
changed shape, so the backend and bot images can be upgraded independently in
either order.

⚠️ **If you run the bundled transcription server, update it.** The word
timings and the campaign-vocabulary hint in this release need its API v2;
against an older server Quest Board keeps working exactly as before and the
new "What your AI configuration can and cannot do" panel tells you to update.
The server lives outside this repository; see OPERATIONS → "Upgrading the
bundled transcription server".

**Six new optional `.env` settings**, all with safe defaults:
`QB_LLM_CONCURRENCY_LIMIT`, `QB_ASR_CONCURRENCY_LIMIT`, `QB_AI_PROFILE`,
`QB_LLM_TIMEOUT_SECONDS`, `QB_LLM_PROSE_TIMEOUT_SECONDS`,
`QB_ASR_TIMEOUT_SECONDS`. Leave them unset unless OPERATIONS tells you
otherwise; a CPU-only deployment should pin `QB_AI_PROFILE=cpu`.

**The repository now carries ~9 MB of invented audio** — a committed
synthetic 30-minute session that exercises transcription end to end in CI.
No real voices, no real content; see `CLAUDE.md` for the carve-out.

**Added**

- **[webapp] Each group can now bring its own AI provider, and pay its own
  bill** (#128). **One additive migration** (`d8e9fa0b1c2d`) adds a new
  `campaign_ai_settings` table; nothing existing is touched, nothing is
  backfilled, and every campaign keeps using the instance's providers until
  someone changes that. Transcription and summarisation have always been one
  endpoint each for the whole instance, which is right when you host one group
  and awkward the moment you host several — "whose OpenAI bill is this" is a
  question those groups need to be able to answer separately. Admins get one new
  switch in Admin → Bot Settings, off by default: **"Let campaigns bring their
  own AI providers"**. With it on, each campaign's settings page grows a panel
  where its GM can point transcription and summarisation at their own endpoints
  and keys. The two sides are independent, so "our own key for summaries, your
  Whisper box for transcription" works; leaving either blank keeps using yours.
  Keys are encrypted at rest with the same key as your own instance secrets and
  are never shown again, to anyone. Every URL goes through the same checks an
  admin's does, so a GM cannot aim the instance at an address on your private
  network. Turning the switch back off makes every override on the instance
  inert immediately **without deleting any of them** — switch it on again and
  each group has exactly what it had. Two things worth knowing before you enable
  it: a group pointing at a hosted service is uploading their session audio to
  that service under their contract rather than yours, and a campaign whose own
  endpoint is misconfigured fails visibly rather than quietly borrowing yours.
  See "Per-campaign AI providers (bring your own)" in `docs/OPERATIONS.md`.

- **[webapp] Quote timestamps now point at the word, not at the sentence — if
  your transcription server is current** (#352). **One additive migration**
  (`c7d8e9fa0b1c`) adds a nullable `words` column to `transcript_segments`;
  nothing existing is touched and nothing is backfilled. The bundled
  transcription server used to return one time per sentence, so a quote
  captioned "[01:12:40]" was really "somewhere in the twenty seconds that
  started at 01:12:40" — which is fine for a one-line reply and useless for a
  line thirty seconds into somebody's monologue. The current server aligns
  every word, and Quest Board now reads those timings and anchors each quote to
  the word it actually begins on. Alignment is not perfect and is not pretended
  to be: a word the server could not place is positioned between its neighbours
  and *marked* as an estimate, and a quote anchored to an estimated word keeps
  the old sentence-level timestamp rather than a prettier invented one.
  Because two versions of that server exist and you update it on your own
  schedule, Quest Board now asks it what it can do — one cached `GET /health`
  — instead of assuming. On an older server everything behaves exactly as it
  did before, with one deliberate change: it is now reported as taking no
  vocabulary hints, because it accepts the campaign-names field and silently
  ignores it, and Admin → Bot Settings tells you that updating the server is
  the fix. Word timings and vocabulary bias apply to **new** sessions only —
  nothing is reprocessed, and older transcripts keep their sentence-level
  times. See OPERATIONS.md → "Upgrading the bundled transcription server".

- **[webapp] A busy evening now makes you wait instead of making you retry**
  (#356). Groups play on the same two evenings, so a week of recordings lands
  within a few hours of each other — against one transcriber that does one
  session at a time and one AI endpoint that does two requests at a time.
  Quest Board now knows those limits and queues behind them instead of pushing
  past them, so a Saturday backlog costs you some patience rather than a
  failed session with a rate-limit error in it. If a service turns a request
  away anyway — a shared GPU box, or a hosted provider's own limit — that
  session goes back in the queue and waits as long as the service asked,
  instead of failing with something you could not have fixed. While a session is waiting its
  page says so — "Queued behind 3 other sessions — about 20 minutes" — rather
  than showing the same silent "Processing…" a genuinely stuck session shows,
  which is what has been sending GMs to the Retry button and putting a second
  copy of the same recording into the same queue. `/ask` and the Test LLM
  button never wait: if the queue is full they say so immediately, and say
  that your endpoint is not the problem. Admins get the whole picture at
  `GET /api/admin/ai/queue`. The defaults suit the deployments this ships
  with; if you run llama.cpp with `--parallel 4`, or several transcription
  replicas behind one URL, two new optional settings say so —
  `QB_LLM_CONCURRENCY_LIMIT` and `QB_ASR_CONCURRENCY_LIMIT` in `.env`. No
  migration, and nothing to change if you leave them alone.

- **[webapp] Transcription is now tested end to end against a session that
  never happened** (#433). Recording, transcribing and attributing a session is
  the part of Quest Board with the most ways to go quietly wrong, and until now
  it was only ever tested against mocks — nothing checked that a real speech
  server, given six speakers talking over each other for half an hour, gave
  every line back to the right person. There is now a complete invented session
  in the repository: six speaker tracks of computer-generated speech, thirty
  minutes, every word written for the test, and every check that guards your
  recordings watched actually firing against it. No real voices and no real
  session content are involved, and none ever will be. This costs the
  repository about 9 MB of audio; the reasoning for allowing that at all, and
  the rules it lives under, are in `CLAUDE.md`.

- **[webapp] Transcription is now told your campaign's names before it
  listens** (#355). Your party's character names, your wiki's people, places,
  factions and artifacts, your NPC cards and any alternate names you have
  recorded are handed to the speech model as a hint at the start of every
  recording it transcribes. Invented names are the one thing a general-purpose
  speech model has never heard, and they are also the words that matter most in
  a session — and once a name is wrong in the transcript, nothing further down
  can fix it, because the summary, the highlights and the wiki suggestions all
  read the transcript rather than the audio. You should see fewer sessions
  where a character's name is spelled three different ways, or split into two
  ordinary words. Nothing to configure, and nothing changes for a campaign with
  an empty wiki. The list is rebuilt from your wiki each time a recording is
  processed, so a name you add tonight is in effect for tonight's session, and
  a name you retire stops being suggested. Entries in the wiki trash and
  suggestions the bot has made but you have not accepted are deliberately left
  out.

- **[webapp] Admin → Bot Settings now tells you what your AI providers cannot
  do, instead of quietly working around it** (#358). **One additive migration**
  (`a5b6c7d8e9fa`) adds a nullable column to `summarisation_runs`; nothing is
  backfilled and nothing existing changes. A new panel, "What your AI
  configuration can and cannot do", names the resolved provider on each side and
  lists every gap in plain language with the consequence you would otherwise
  just experience: an endpoint that cannot enforce a JSON schema (the big one —
  events can be dropped or mis-attributed from a summary with nothing failing),
  a context window too small to hold a session in one prompt and how many passes
  it will take instead, a provider that does not report prompt tokens so an
  over-long transcript cannot be detected, an endpoint that silently discards
  the *start* of an over-long prompt, a provider guessed from its URL rather
  than configured, and transcription without word-level timestamps so quote
  timings are estimated. The "Test connection" buttons report the same thing
  alongside reachability, because an endpoint can answer in 300 ms and still be
  unable to do any of this. Quest Board has known all of it since v4.1.1 and
  told nobody, which meant a limitation of the endpoint you picked read as a
  limitation of Quest Board. Summaries also now record the gaps that applied
  when they were written — shown on the session as "Summarised under a limited
  configuration" — and a run on a provider that cannot enforce a schema is
  marked degraded up front rather than only when its output came back visibly
  broken.

- **[webapp] You can now have OpenAI or Groq transcribe your sessions instead
  of the Whisper server you run yourself** (#128, #350). **No migration**, and
  nothing changes unless you choose it — the bundled server stays the default
  and stays a fully tested path. `Admin → Bot Settings` gains a transcription
  provider select and a model field alongside the endpoint URL; point it at
  `https://api.groq.com/openai/v1` or `https://api.openai.com/v1` and leave the
  model blank for that host's default, or name any other server that speaks
  the same API. **Read this part before you switch: with a managed provider,
  every per-speaker track of every recording is uploaded to a third party.** If
  you self-host Quest Board precisely so your table's recordings stay on your
  own machine, this setting undoes that and no amount of accuracy is worth it.
  If that is not why you self-host, what you get is worth having: word-level
  timings that are *measured* rather than estimated across each sentence, so
  jumping to a quote lands on the word rather than near it; no GPU to own or
  keep running; and a three-hour session transcribed in minutes on Groq's turbo
  model. The "What your AI configuration can and cannot do" panel makes the
  difference concrete — the bundled server lists two gaps there and this lists
  none. Both services cap one request at 25 MB, which is under fourteen minutes
  of audio, so tracks are cut into speech spans and stitched back onto the
  session timeline automatically — including when you have silence trimming
  switched off, because otherwise every track would be refused unsent. A chunk
  that is refused anyway is counted, and a track that loses more than a quarter
  of itself fails the run rather than handing you a transcript quietly missing
  a third of the evening. See OPERATIONS.md → "Choosing a transcription
  provider".

- **[webapp] Quest Board now checks its own AI providers once a month, so a
  dead endpoint is found before a session needs it** (#359). Every AI call in
  the product happens because a GM asked for something, which means a Whisper
  server that stopped answering in April is discovered by a failed
  transcription in July — with the recording already made. A new monthly
  background task transcribes one second of silence through whichever ASR you
  have configured and asks your LLM to reply with "OK", then records
  `{ran_at, asr_ok, llm_ok, asr_provider, llm_provider, error}` under the
  `provider_canary` key in `app_settings`, logging a warning when either side
  fails. It costs a second of audio and a handful of tokens a month; it grades
  nothing, retries nothing, and treats "not configured" as a blank rather than
  a fault. There is no admin panel for it yet — read it with the `psql`
  one-liner in OPERATIONS.md → Alerting. Alongside it, every AI provider
  adapter now has to pass a shared conformance suite in CI, which is what keeps
  "swap your AI provider without a rewrite" true as the code moves, and keeps
  the self-hosted fallback a tested path rather than a hopeful one.

- **[webapp] Quest Board now records what each session costs to process, in
  dollars or in GPU minutes depending on what you run** (#357). **One additive
  migration** (`b6c7d8e9fa0b`) adds a new `session_usage` table; nothing
  existing is touched and nothing is backfilled, because there is nothing to
  backfill from — none of this was ever recorded. A new panel in Admin → Bot
  Settings shows the last 30 days by campaign, by month, and run by run: how
  many hours of per-speaker audio went in, how much of it the silence pre-pass
  removed before transcription, how long each phase took, how many tokens the
  model read and wrote, and what it is estimated to have cost. Every processing
  run gets a row, including the ones that failed — transcription is the
  expensive half and it finishes long before most failures do, so a run that
  transcribed three hours and then fell over has already been paid for, and a
  retry is a second row rather than a replacement for the first. **Dollar
  figures are estimates from published list rates on a stated date**, marked as
  such on every number: no provider tells us what it actually charged, and a
  model our rate table has never heard of gets no figure rather than a
  plausible-looking guess. If you self-host your transcription or your LLM there
  is no bill to estimate, so those runs show the **compute time** they occupied
  instead — which is the number to size a GPU against, and the honest answer
  where "$0.00" would imply the run was free. Nothing to configure; it starts
  recording on the next session you process.

- **[webapp] Admin → Bot Settings can now measure your hardware, and the docs
  say what to expect from three named profiles** (#353, #354). **No migration.**
  A new panel, "Hardware profile", has a **Run preflight** button: it makes one
  health round trip to your transcription endpoint and one short generation
  against your LLM, times them, and reports what it found — a detected profile,
  tokens per second, transcription speed relative to real time, the gaps in your
  configuration, and roughly **how long a 3.5-hour, five-player session will
  take on your hardware**. Until now the only way to learn that was to record
  one and wait. The result is stored with the date it was taken, so the panel
  says "as measured on …" rather than pretending to be live, and the
  transcription speed is read from sessions you have actually processed rather
  than from a synthetic clip — a deployment that has processed nothing sees
  "not yet measured" instead of an invented number. `POST` and `GET
  /api/admin/ai/preflight` are the same thing as JSON. docs/OPERATIONS.md →
  "Hardware profiles" now carries a table of three profiles — CPU-only, modest
  GPU, workstation-class GPU — with the model, the hardware, the expected
  processing time and the **measured accuracy scores** for each, including the
  command that produced every number, plus
  `docs/examples/docker-compose.cpu-llm.yml`: a complete, runnable CPU-only LLM
  service to drop into the stack if you have no GPU.

**Changed**

- **[webapp] Running without a GPU is now a supported configuration rather than
  a slower version of one** (#353). **No migration.** Every timeout in the AI
  pipeline used to be a fixed number chosen against a GPU — five minutes for a
  structured call, ten for a transcription track, thirty seconds for the "Test
  connection" button. On CPU-only hardware those are not slow budgets, they are
  impossible ones, so a self-hoster without a GPU saw *failures* rather than
  patience, with a recording already made and nothing naming the cause. A new
  `QB_AI_PROFILE` setting (`auto`, `gpu` or `cpu`) scales all of them together,
  and `QB_LLM_TIMEOUT_SECONDS`, `QB_LLM_PROSE_TIMEOUT_SECONDS` and
  `QB_ASR_TIMEOUT_SECONDS` set any of the three directly if you have measured
  your own endpoint — a value you write down is used exactly as written. The
  Celery time limits are derived from those timeouts rather than configured
  beside them, so the limit can never be shorter than the provider calls it is
  supposed to contain. **Nothing changes for an existing deployment**: the
  default is `auto`, which is the GPU timings unless the new preflight has
  measured your box as CPU-class, and on the GPU profile the task limits are the
  same 6 hours they have always been. Two smaller consequences worth knowing:
  the monthly provider health check and the admin "Test connection" button now
  scale too, because a thirty-second cap on a CPU endpoint could only ever
  report a working provider as broken.

**Fixed**

- **[webapp] A paid transcription service was being reported as free compute**
  (#502). **One additive migration** (`e9fa0b1c2d3e`) adds three nullable
  columns to `session_usage`; nothing existing is touched and nothing is
  backfilled. Admin → AI Usage recorded the provider you *configured* rather
  than the one that ran — and "Detect from the URL" is the default, which
  stores nothing at all. So if you had pasted an OpenAI or Groq endpoint and
  left that select alone, every one of those runs was filed as self-hosted:
  the page showed GPU seconds and no dollars for sessions you were being
  invoiced for, which is the exact opposite of what it is for. Runs now record
  the transcription service, model and endpoint they actually used, so a
  managed one is counted as managed from here on. Older rows are left as they
  are — the endpoint a session used six weeks ago is not recoverable now, and
  guessing it would be inventing history rather than repairing it. Alongside
  that: managed transcription can be priced at all for the first time (OpenAI
  and Groq list rates, per model — the Groq figure is a floor, because their
  ten-second minimum per request is not visible from what is recorded), the
  rate table has learned the Claude 5 models the documentation recommends
  instead of showing no cost for them, and `make conformance-live` can now be
  pointed at a managed transcription service rather than only at the bundled
  one.

## [4.1.2] — 2026-09-05

_The AI provider you chose in v4.1.1 is now honoured everywhere, including the
session summary itself. Upgrade straight past v4.1.1 if you have not already._

**No migrations.** Nothing to rehearse, nothing to back out.

**The bot contract is unchanged (still v1)**, and nothing under `/api/bot/*`
changed at all, so backend and bot images can be upgraded independently in
either order.

Under the hood every generation path now carries the configured LLM as one
object instead of five loose parameters (#484). That is invisible to operators
and changes no behaviour; it is what made the fix below a one-place change.

**Fixed**

- **[webapp] The AI provider you chose is now used for session summaries and
  for the Test button, not just for everything else** (#488). The provider
  select added in v4.1.1 was honoured when generating structured content and
  answering `/ask`, but two paths went on detecting the provider from the
  endpoint URL and ignoring your choice: writing the session summary itself,
  and Admin → Bot Settings' "Test LLM" button. This only affects you if you set
  the provider to something the URL does not already give away — typically a
  gateway or reverse proxy on your own domain — in which case summaries were
  being sent to the wrong service with credentials in the wrong header, usually
  failing outright, and the Test button reported on a connection nothing else
  in the product would have made. Nothing changes if you left the provider on
  "Detect from the URL".

## [4.1.1] — 2026-09-04

_A patch on the way to v4.2.0: the AI provider is named rather than guessed
from its URL, and a `/ask` answer that ran out of room now says so._

**No migrations.** Nothing to rehearse, nothing to back out.

**The bot contract is unchanged (still v1).** The one `/api/bot/*` change is
an optional field added to the `/ask` response, which the bot tolerates when
absent, so backend and bot images can be upgraded independently in either
order.

**One new optional setting** — the AI provider select in Admin → Bot Settings.
Nothing changes on upgrade unless you set it; see the entry below for who
should.

**Added**

- **[webapp] Admin → Bot Settings can now name the AI provider explicitly**
  instead of letting it be detected from the endpoint URL (#351). Detection
  matches on the URL — `anthropic.com`, `openai.com`, `:11434` — and falls back
  to llama.cpp for everything else, so **if you run a gateway or reverse proxy
  on your own domain, your endpoint has been treated as llama.cpp regardless of
  what is behind it.** The provider decides the JSON-schema format, how
  truncation is detected, and the default context window, so a wrong guess
  degrades summaries quietly rather than failing. Leave it on "Detect from the
  URL" if that guess is already right for you — nothing changes on upgrade.

**Fixed**

- **`/ask` no longer presents a cut-off answer as a complete one** (#426). The
  question-answering path never checked whether the model ran out of room, and
  a truncated answer is prose that simply stops — there was nothing to notice.
  It is now marked in the Discord embed. Two related fixes on the same path:
  the output limit was 1024 tokens on Anthropic and OpenAI (small for an answer
  drawn from ten sessions plus the wiki) and unset on llama.cpp, and is now
  4096 everywhere; and **on Ollama the *question* was being silently cut** to
  that provider's 2–4k default, so the model answered from a fraction of the
  context it was supposed to have. If your `/ask` answers have felt oddly
  narrow on a self-hosted Ollama, that is why.
- **[webapp] A silently truncated prompt is now reported on every LLM provider,
  not just Ollama** (#351). The check that warns when a provider consumed far
  fewer prompt tokens than were sent existed, but was wired to a single code
  path. llama.cpp, Anthropic and OpenAI deployments got no warning at all, so a
  transcript that overflowed the context window could be summarised from its
  tail with nothing in the logs to say so. If you self-host llama.cpp and see
  this warning appear after upgrading, your configured context window is too
  large — see the note under "Context window (tokens)" in Bot Settings.
  The check stays quiet on Anthropic and OpenAI, where prefix caching makes a
  low count ambiguous rather than alarming.

## [4.1.0] — 2026-09-01

_Data Durability & Recovery. Nothing you have made can be destroyed by a single
click, a crashed worker, or a background job you never saw run._

⚠️ **Two migrations** — `e3f4a5b6c7d9` (wiki entry soft delete) and
`f4a5b6c7d8ea` (campaign soft delete). Both add nullable columns and partial
indexes only; no data is rewritten, and both were verified to apply, roll back
and re-apply cleanly. For a major upgrade take a snapshot first — `make
migrate-safe` does the preflight, backup and migrate in one step.

**The bot contract is unchanged (still v1)**, so you can upgrade the backend and
bot images independently if you need to. Everything added to `/api/bot/*` this
release is optional on both sides.

⚠️ **Deleted things now occupy disk for 30 days.** Campaigns and wiki entries go
to a trash rather than being removed immediately, and are purged by a daily job
once the grace period elapses. The window is enforced with a 7-day floor in
code — configuring a shorter one is clamped up, deliberately, because these are
artefacts nobody can reconstruct.

**New optional setting:** `RESTART_POLICY` in `.env`. Leave it unset unless
something else on your host owns boot ordering; see `.env.example`.

**Added**

- **[webapp] The container restart policy can now be set per host.** A new
  optional `RESTART_POLICY` in `.env`. Left unset it behaves exactly as before
  — the stack comes back on its own after a reboot — so no existing install
  needs to change anything.

  Set it to `on-failure` only if something else on your host is responsible for
  starting stacks in order, such as a boot sequencer pacing many Compose stacks
  across shared disks. It still restarts containers that crash; it only stops
  Docker bringing the stack up by itself when the daemon starts.

- **[webapp] Deleting a campaign can now be undone, and is much harder to do by
  accident.** Deleting a campaign removed everything in it — every session,
  transcript, summary, wiki entry, note and ledger entry — immediately and
  permanently, and the only thing standing in the way was a browser dialog
  that any GM on the campaign could dismiss on reflex. There was no undo, no
  pause, and nothing suggesting you take a copy first.

  Deleting now asks you to type the campaign's name, offers to export the
  campaign before you go ahead, and puts it in a trash for 30 days rather than
  destroying it. **Deleted campaigns** appear at the bottom of your dashboard
  with a countdown, and restoring one brings back everything exactly as it was.
  Nothing is deleted for real until the 30 days are up.

  Archiving is unchanged and still means what it always did — a campaign moved
  out of the active list that you can still read, browse and export.

- **[webapp] Deleting a wiki entry can now be undone.** Deleting an entry used
  to remove it permanently and immediately — along with its entire edit
  history, which went in the same instant. A GM who deleted what looked like a
  duplicate, and realised afterwards it was the real entry with months of lore
  in it, had nothing at all to go back to.

  Deleted entries now sit in a trash for 30 days, where a GM can put them back
  with everything intact. **Admin → your campaign's wiki trash** lists what is
  in there and when each one stops being recoverable.

- **[webapp] A wiki entry can be rolled back to an earlier version.** The edit
  history has always been visible and never usable: recovering an older draft
  meant copying it out of the history view and pasting it back in by hand, and
  the sidebar and timeline fields could not realistically be restored at all.
  There is now a restore button on each version.

  Restoring saves the current state first, so if you restore the wrong version
  you can simply restore your way back.

**Changed**

- **[bot] Recordings now take a sixth of the disk space they used to.** The bot
  was storing audio in Discord's format and converting it after the session
  ended. It now converts as it records, so a six-hour session occupies about
  0.7 GB per speaker instead of 4.2 GB, and there is no conversion step to wait
  through when you stop recording.

  Audio quality is unchanged — the conversion filters the audio properly on the
  way down, the same as the old post-processing step did. Recordings made by an
  older version are still readable, and are converted the way they always were.

**Added**

- **[webapp] Backups can now leave the machine they are protecting.** Until now
  the scheduled backup wrote a database dump to a folder on the same host and
  disk as the database itself. Losing that host — a failed disk, a
  deprovisioned server, ransomware — took the database, the recordings, and
  every backup of the database at the same moment.

  Set an off-host destination in **Admin → Backups** and each backup is copied
  there as well. It uses rclone, so the same setting works for S3, Backblaze,
  a NAS over SFTP, and most other storage; your storage credentials live in
  rclone's own configuration and are never stored by Quest Board.

  A backup that cannot be copied off-host is now reported as **failed**, even
  though the dump itself worked. A backup sitting on the disk it was supposed
  to protect is not a backup, and calling it a success is how an instance finds
  out it has none at the worst possible moment. The local copy is still kept.

- **[webapp] Recordings can be included in backups.** A database dump cannot
  contain audio files. Switch on **Include audio recordings** and each backup
  gains a compressed archive of them.

  It is off by default because recordings are far larger than a dump — check
  your disk space before enabling it. But if you keep recordings at all, you
  probably want it: a session whose transcription failed has no transcript, so
  its audio is the only record that the session happened.

**Fixed**

- **[webapp] Granting admin by email no longer crashes when you have two
  accounts.** Accounts are identified by which login provider you came from,
  not by your email address, so the same person can hold more than one — most
  commonly after copying a production database onto a test machine, where your
  test login is a separate account that was never made an admin.

  `make set-admin EMAIL=…` used to fail with a raw database error in exactly
  that situation. It now lists the matching accounts, shows which one already
  has admin, and tells you how to pick the right one. Nothing is changed until
  you do. The operations guide has a section on this, since it looks like lost
  access when it is not.

- **[docs] The operations guide told you to leave recordings out of your
  backups.** It described the audio volume as scratch space that "does not need
  to survive a restore". That stopped being true some time ago — recordings
  stay until a GM approves them, a campaign can be set to keep them forever,
  and a failed transcription leaves the audio as the only copy of anything.
  Anyone who followed that advice would have lost every recording on the
  instance during a restore. The guide now describes what the volume actually
  holds, and how to back it up and restore it.

**Changed**

- **[webapp] Build tooling: `@vitejs/plugin-react` 6.0.5 → 6.1.1.** Purely a
  build-time dependency; nothing about the app itself changes.

  The update had been stuck since it was first offered, because 6.1.1 declares
  an optional peer whose own optional peer wants Babel 8 while the project is
  on Babel 7 — enough for npm to refuse the update even though none of those
  packages are actually installed. A single `overrides` entry stops npm chasing
  that chain, which unblocks it without dragging in 61 unrelated dependency
  bumps as the alternative would have.

**Fixed**

- **[bot] A recording interrupted by a crash now finishes itself on the next
  start.** If the bot went down mid-session, the audio it had already captured
  was left as raw working files, and there was no way to get it to Quest Board
  short of someone converting it by hand — the earlier fix stopped that audio
  being deleted, but stopped there. A recording that was interrupted an hour
  into a four-hour session sat on disk indefinitely.

  On its next start the bot now converts what it captured and hands it over for
  transcription, and the session appears as normal. Nothing is reconstructed:
  the tracks were already recorded against a single session clock, so the
  timings and who-said-what are the real ones. Speakers are named the way they
  are on any other recording — server nickname first, so a player whose
  nickname is their character's name still shows up as that character.

  It errs towards leaving the audio alone. If it cannot reach Quest Board, or
  the session's group has no Discord server attached, it changes nothing and
  tries again next start. If the session already has a transcript it keeps the
  take but will not overwrite what is there.

**Added**

- **Recordings left behind by a deleted campaign are now reclaimed.** Deleting
  a campaign removed its sessions but left every recording on disk, and nothing
  ever cleaned them up — one sweep only looks at sessions that still exist, and
  the other treats a handed-off recording as permanently off-limits. On a busy
  instance that is storage that only ever grows.

  A daily job now removes recording folders that no session refers to, after
  giving each a week's grace, and records what it removed in the audit log.

  It is deliberately cautious about it: it only ever touches folders it
  recognises as its own, it leaves anything recent alone, and if the session
  list comes back empty it refuses to do anything at all — an instance with
  recordings on disk and no sessions has a database problem, and treating that
  as "everything is an orphan" would delete every recording on the volume.

**Added**

- **The bot event queue's size is configurable, and reports whether it is big
  enough.** Notifications for the bot wait in a queue capped at 10,000 — enough
  for one group, but every group on an instance shares it. A bot down long
  enough for its unread notifications to age out loses them; the queue is what
  makes delivery reliable, so there is no catching up afterwards.

  `BOT_EVENTS_MAXLEN` now sets that cap, and a new
  `bot_events_trimmed_unread_total` metric reports whether notifications are
  actually being lost — so the number can be sized from evidence instead of
  guessed at. It reads nothing rather than zero when there is not yet enough
  data to tell, since "nothing to measure" should not look like "nothing
  wrong".

**Fixed**

- **Unsaved writing is much harder to lose.** Three surfaces could discard
  work with no warning:

  - **The Session Shelf's tonight-notes** — the field you type into during
    play — only saved when it lost focus. Closing the tab with the cursor
    still in it lost everything since the last time you clicked away. It now
    saves as you type, a moment after you stop.
  - **The Beat Planner** discarded your draft when you switched sessions in
    its own dropdown. It now asks first.
  - **Session summary and transcript editors**, the Beat Planner and the Shelf
    all now warn before a tab close or reload with unsaved text.

  Note that the browser shows its own generic "Leave site?" wording for that
  warning — it does not let an app supply the message. Warning on *in-app*
  navigation needs a change to how the app routes pages and is tracked
  separately.

**Fixed**

- **[bot] A vote that doesn't reach Quest Board now tells you.** Reacting to a
  poll in Discord leaves your emoji on the message whether or not the vote was
  actually recorded — so a brief backend outage during a voting window meant
  several people believed they had voted when they hadn't. Voting would then
  close on the tally that happened to arrive, confirm a time, and nobody would
  ever learn a vote had gone missing.

  A reaction that fails to register now gets you a DM saying so and what to do,
  while there is still time to fix it. If your DMs are closed, the bot marks the
  message with ❗ instead. Successful reactions stay silent.

  The same applies to RSVPs and summary feedback, and to reactions on a poll
  Quest Board has stopped tracking (an old poll, or a bot restart) — previously
  indistinguishable from reacting to any other message, and equally silent.

**Fixed**

- **A departing member's shared notes are kept when someone else has already
  left.** Deleting an account anonymises what you wrote onto a shared "Deleted
  user" record. If a second person later deleted their account and had written
  on the same session, their note collided with the first one and was thrown
  away instead — so the campaign quietly lost one person's writing, in a way
  indistinguishable from it never having been written.

  Both accounts' notes are now kept together on that session.

  Votes and attendance still cannot be merged — one vote per person is the
  point of the rule, and there is only ever one "Deleted user" — so a second
  departure genuinely does reduce those tallies by one. That was already true;
  what is new is that it is now counted and recorded in the audit log rather
  than happening silently.

**Fixed**

- **The campaign journal works for campaigns with more than one GM.** It
  errored outright for every member of a co-GM campaign — the page looked as
  though everyone's notes had vanished, when in fact it was crashing while
  loading them. Co-GMs are supported everywhere else in the app; this one query
  assumed there was exactly one.

  Both GMs' public notes now appear, each labelled with who wrote it, so two
  people's notes under one "GM Notes" heading no longer read as one person
  contradicting themselves.

**Fixed**

- **A queue hiccup no longer leaves lore generation stuck at "queued…".** The
  session was marked queued before the job was actually handed to the queue, so
  a momentary blip left it claiming work that nobody would ever pick up — and
  because it looked busy, re-running it was refused. The failure is now
  reported straight away, as a failure, with the re-run available immediately
  rather than after a wait.

**Added**

- **You are told before a recording is deleted for good.** Audio reaches
  deletion through the trash, and until now nothing announced that the clock
  was running — the countdown existed only in the admin console, so noticing
  required knowing to go and look there.

  Quest Board now posts to your campaign's Discord channel a few days out,
  saying which recording, exactly when, and how to keep it. Once per trip
  through the trash, not daily: a message that arrives every morning is one you
  stop reading. The same countdown appears on the session page itself.

  It says explicitly when a session's transcription **failed**, because that is
  the case where the recording is the only copy of anything — no transcript was
  ever produced — and losing it loses the session rather than just its media.

**Fixed**

- **"Append to beat notes" no longer wipes them.** The Workbench's session-prep
  tool composed its append against a field the campaign session list has never
  returned, so the existing notes always read as empty — the generated sheet
  replaced whatever the GM had written, and the tool reported *"Appended to
  beat notes."* A GM with an evening of hand-written prep lost it, and was told
  the opposite. There is no undo for beat notes.

  The same root cause left the **beat-notes editor opening blank** no matter
  what was stored, so typing there and saving replaced the stored notes too.

  Beat notes now have a read path and both places use it. If the current notes
  cannot be loaded, appending fails and says so rather than composing against
  nothing — a button labelled Append must never be able to replace. The notes
  stay GM-only: the read is gated the same way the transcript is, so a player
  cannot see the GM's plan for the evening.

- **Nothing the app generates will overwrite what you wrote.** Two paths did,
  both silently, and neither keeps history — so the work was not merely
  replaced, it was gone.

  **The campaign storyline** was rebuilt from raw session summaries every time
  *any* session in the campaign was transcribed, re-transcribed, or had its
  summary touched. An hour spent turning AI summaries into a readable chronicle
  survived until the next recording. A hand-edited storyline is now left alone;
  the "Regenerate" button still rebuilds it, because that is you asking.

  **Picking a canonical name** — settling what to call a tavern — re-summarised
  the whole session and replaced the summary with it. A GM who had corrected
  the AI's mistakes by hand got those mistakes back, from an action that only
  claimed to name something. Naming no longer touches the summary at all; the
  name still applies to everything generated afterwards, which is what it was
  for.

  The two compounded: one canonical-name pick could destroy a corrected summary
  *and* the campaign chronicle, because the first rewrite triggered the second.

**Fixed**

- **Two people editing the same thing no longer silently erase each other.**
  Notes, summaries and planning notes were saved last-write-wins with no check
  of any kind, so whoever clicked Save second won and the other edit was gone —
  no error, no warning, nothing in a log.

  The case that actually bit: you open a session on a laptop, type notes from
  your phone over Discord all evening (which correctly appends them), then click
  Save on the laptop out of habit at the end of the night. The laptop still held
  the note as it looked before the session, and saving replaced the whole
  evening with it.

  Saves now carry the version they were based on. If the thing changed
  underneath you, the save is refused and you are told to reload rather than
  finding out later that something is missing. Nothing is auto-merged and
  nothing you typed is thrown away — you choose what to keep.

  Appending instead of replacing was the other option and is worse for a text
  editor: fixing a typo would duplicate the whole note rather than correct it.
  Refusing the write loses nothing either way.

**Added**

- **Four actions that could only be taken once can now be taken back.**
  Marking a session complete, cancelling one, approving a summary and having a
  wiki draft stall were all one-way doors: no endpoint could reverse them, so a
  mis-click or a lost worker left editing the database by hand as the only
  repair.

  - **Undo complete** and **Reinstate** return a session to where it was. A
    cancelled session goes back to confirmed if it still holds a time and to
    proposed if it does not. Both are recorded in the audit log, because they
    rewrite something players and Discord have already seen.
  - **Withdraw approval** lets a GM correct a summary and publish the
    correction. Approving is what posts the summary to Discord, and it could
    only happen once — so an error spotted after approval was permanent in the
    channel no matter how many times the text was fixed in the app. Quotes are
    unpublished from players while the approval is withdrawn, mirroring what
    approving did.
  - **A wiki draft stuck generating can be released without discarding it.**
    Discarding was the only exit and it deleted the draft outright, taking
    every inline edit and every round of iteration with it. Releasing marks the
    draft failed and changes nothing else, which is enough — iterating,
    approving and discarding are all reachable from there. Guarded so a draft
    that may still be running is left alone.

  What none of these do is pretend the side effects never happened. A Discord
  message already delivered is not recalled, shelf notes already merged into a
  wiki entry's GM notes stay merged, and withdrawing an approval does not pull
  the audio back out of the trash — that grace window is deliberately bounded
  (see the retention change in v4.0.1) and an approve/withdraw cycle must not
  be able to extend it.

**Fixed**

- **[webapp] A stalled lore run no longer hides its own retry button.** The
  re-run action was hidden for every in-progress state, so a run whose worker
  died left the session showing "Extracting lore candidates…" with nothing to
  click. Once a run has gone half an hour without any sign of progress, the
  action comes back, labelled so it is clear the run is being replaced rather
  than queued alongside. A run that is merely slow keeps reporting progress at
  each stage and is left alone.

  Closing the same hole from the other side: the endpoint behind that button
  refused a second run only while the first was **queued**, not while it was
  extracting or matching. Triggering it during either of those stages started a
  **second extraction over the same transcript** — duplicate proposals, and
  double the tokens. Nothing hit it in practice only because the button was
  hidden, which is exactly the rule being relaxed here, so both halves ship
  together.

- **[webapp] A restart during processing no longer strands a session forever.**
  Celery acknowledged a job the moment it was *received*, so a worker that died
  mid-run took the job with it — nothing was redelivered and nothing was logged.
  The session had already been flipped to "Processing…" on intake, and both
  retry buttons refuse to act on a session in that state, so the only way out
  was an UPDATE against the database by hand. An ordinary
  `docker compose up -d --build` during a three-hour transcription was enough to
  cause it.

  Work is now acknowledged on completion, so the queue redelivers whatever a
  dying worker was holding. Two safeguards ship with it, because redelivery
  alone would turn a job that kills its worker into a job that kills every
  worker in turn: a six-hour limit (above the six-hour recording maximum, so a
  legitimate full-length transcription is never cut off) converts that into an
  ordinary failure, and each worker now reserves one long job at a time rather
  than a batch.

  An **hourly watchdog** is the backstop for anything redelivery cannot reach.
  A job with no progress for eight hours is marked failed with a plain
  explanation, which puts the retry button back within reach; audio, lore
  extraction, entry drafts and Workbench generations are all covered. Nothing is
  deleted, the audio path is left intact, and a job still legitimately running is
  left alone. Transient network failures during transcription now retry twice on
  their own before any of this applies.

- **[bot] The bot no longer deletes recordings it told you were saved.** Its
  startup cleanup removed any session directory that was unmarked and more than
  an hour old, and the "this is safe" marker was only written *after* a
  successful upload. So a failed upload, a crash around the moment of upload, a
  crash mid-recording, or the backend declining to overwrite an existing
  transcript all left a real recording looking like abandoned scratch — and the
  next restart destroyed it. In two of those cases the bot had just told the GM
  in the channel that the recording was safe.

  Deletion now requires proof there is nothing to lose: anything holding a
  non-empty track is kept, marked or not, and reported in the log instead. A
  recording whose upload failed is also **retried automatically on the next
  start**, replaying the original request rather than a reconstruction, so it
  usually repairs itself without anyone noticing.

  Raw capture files from a crash mid-session are likewise kept rather than
  deleted. They still need finalising by hand — the log names the path — but
  they are no longer thrown away.

**Changed**

- **Scheduled database backups are now on by default, and land somewhere you
  can see.** They shipped disabled, which meant an instance only had backups if
  its operator went looking for the setting — production ran for months with no
  scheduled dump ever taken. They now run nightly out of the box, writing to
  **`./backups` beside your `docker-compose.yml`** instead of a Docker named
  volume buried under `/var/lib/docker`. That is the difference between a file
  your own backup tooling already sweeps up and one it never sees. An install
  that has deliberately turned backups off keeps that choice.

  **Upgrading:** your existing dumps are still in the `quest-board_backups`
  volume. Nothing moves or deletes them — `docs/OPERATIONS.md` has a one-liner
  to copy them across when you are ready.

  **Still not covered:** the media and audio volumes, and any off-host copy. A
  backup on the same disk survives a bad migration, not a dead machine. Point
  your own tooling at `./backups` in the meantime.

## [4.0.1] — 2026-08-29

_Raw audio is never destroyed without a recovery window, and the secrets at
rest are both readable and actually encrypted._

**No migrations.** Nothing to rehearse, nothing to back out.

⚠️ **Rebuild, do not pull.** The backend image changes (it now pins its
PostgreSQL client to the database's major version), so deploy with
`docker compose up -d --build`. A pull-and-restart will not apply it.

⚠️ **Audio now occupies disk for longer.** Every retention mode reaches
deletion through the trash, so audio survives its retention window **plus** the
trash grace (minimum 7 days) rather than being removed the moment the window
expires. Under the previous default it was deleted during processing and
occupied nothing at all.

**If the startup log names a setting as having been stored in plaintext,
rotate that credential.** Re-encrypting protects it going forward; it does not
un-expose a value that was already readable in every backup taken until then.

**Security**

- **Sensitive settings stored in plaintext are now encrypted on startup.**
  Encryption only ever happened on write, and rows written before it was
  introduced were passed through on read forever — so a credential that had
  never been rotated since could still be sitting in clear text in the database
  and in every backup, with nothing reporting it. Any such row is re-encrypted
  at startup and logged by name. **If a row is reported, rotate that credential**
  — it was readable in every backup taken until now.

**Fixed**

- **Database backups are restorable again.** The backup ran `pg_dump` from the
  backend image while a restore runs `pg_restore` against the database image,
  and the two were on different major versions — so every dump was rejected by
  the server's own tooling with `unsupported version (1.16) in file header`,
  while the job reported success and recorded it as one. The backend image now
  pins its client to the database's major version, a test asserts the two stay
  in step, and the backup **refuses to run** rather than writing a dump it knows
  cannot be restored. **Existing dumps written before this are not restorable
  without a matching newer client** — replace them by taking a fresh backup
  after upgrading.
  crashes on first use.** Sensitive settings are encrypted with a key derived
  from `SECRET_KEY`, which lives in `.env` and is not part of a database dump —
  so restoring elsewhere left them unreadable, and reading one raised a raw
  cryptography error out of the settings layer instead of taking the
  "not configured" path every caller already handles. Unreadable settings now
  degrade to unconfigured, are reported once and clearly, and are listed at
  startup so the problem is found during the restore rather than days later
  when a session fails to summarise. `docs/OPERATIONS.md` now states that
  `SECRET_KEY` must be backed up alongside the database.
- **Admin can distinguish "never configured" from "configured but
  unreadable".** They render identically in every settings form, which is how a
  restore produced a system that looked complete and was not.

- **Raw audio is no longer deleted the moment a transcript exists.** The
  recommended retention mode destroyed the per-speaker WAVs inline during
  processing, on the reasoning that there was nothing left to reprocess. That is
  wrong in the case that matters, because the pipeline itself changes: v4.0.0
  rewrote transcription, extraction, validation and composition, and no real
  recording survived to validate any of it against. The mode is now
  `trash_after_processing` — the audio moves to the trash, stays recoverable
  there, and is deleted only once the grace has elapsed. The old
  `delete_after_processing` name is still accepted from existing configuration
  and normalised on read, so no action is needed on upgrade.
- **The trash grace is a floor, not a default.** A configured value below seven
  days is clamped up, so a misconfiguration cannot reintroduce same-day loss.
- **An expiring retention window no longer deletes directly.** Under
  `retain_days` the sweeper now moves expired audio to the trash rather than
  removing it, so every mode reaches deletion through the same recoverable
  window. **Audio therefore lives for the configured window plus the trash
  grace** — budget disk accordingly.
- **A trashed recording is no longer deleted early by the retention window.**
  The grace-period sweep and the policy sweep raced, and the shorter one won: a
  recording trashed today, whose window had already passed, was removed on the
  next scheduled run without its grace ever being observed.
- **A silent speaker is no longer reported as having spoken.** The fix that was
  supposed to report a backend-dropped silent track as present-but-uncaptured
  was overridden, because the same person was still counted among the captured
  speakers and that assignment won. It only affected recordings the current bot
  did not produce — which is precisely the case the guard existed for.

## [4.0.0] — 2026-08-28

_The summary is no longer something the model asserts. It is composed from events
that have each been checked against the transcript in code — so chronology is a
`sorted()` and attribution is a lookup, not a model behaviour._

**Six migrations** (`a2b3c4d5e6f8`, `b3c4d5e6f7a9`, `c4d5e6f7a8b0`,
`d5e6f7a8b0c1`, `e6f7a8b0c1d2`, `f7a8b0c1d2e3`), applied in order by the
`migrate` service. All additive. Only one backfills: `c4d5e6f7a8b0` copies each
member's existing character into the new `campaign_characters` table and leaves
the old columns in place, so a downgrade is two `DROP TABLE`s and no data is at
risk. **Take a snapshot before upgrading anyway** — six at once is more than
usual, and the automatic pre-migration backup only helps if you know it is there.

Rehearsed against a copy of production data before release: all six apply
cleanly, row counts unchanged, backfill exact.

**`BOT_CONTRACT_VERSION` stays 1**, so you can upgrade one image at a time.
`BOT_EXPECTED_APP_VERSION` moves to 4.0.0, which only logs a warning on
mismatch. Upgrading both together is still recommended.

**If you run with VAD disabled, transcription request volume changes.** That
path used to send every speaker's track in one `/transcribe/session` request;
it now sends one request per speaker to `/transcribe`, the same endpoint the
VAD path already uses. Attribution can no longer depend on a label the server
echoes back — see below. VAD is on by default, so most installs are unaffected.

**Nothing is backfilled into the new structure.** Transcript segment rows,
beats and summarisation runs exist only for sessions recorded after upgrading.
Old sessions keep working; they simply have no provenance to show, and a
plausible reconstruction would look authoritative without being so.

**Added**

- **Structured, verified session summaries.** Extraction emits timestamped
  events with cited transcript lines, constrained by a decoding grammar where
  the provider supports one. A pure-code validator then checks every citation
  resolves, every claimed actor actually spoke a cited line (or was named by the
  GM in one), and every event's time range agrees with its own evidence. Only
  events that pass reach the prose. The check costs nothing and behaves
  identically on a 9B local model and a frontier hosted one, which is what keeps
  the accuracy floor independent of model size.
- **The events behind a summary are kept and readable.** `GET
  /api/sessions/{id}/summarisation-runs` (GM only) returns each run with its
  beats, their cited lines resolved to text, which failed validation and why,
  what the validator repaired, and timestamp anchors back into the transcript. A
  reprocess appends a run rather than replacing one, so two summaries of the same
  audio can be compared.
- **Transcript segment rows.** One row per utterance, with the track owner on it.
  Member erasure, lore chunking and per-speaker QA read these instead of
  re-parsing the rendered text, so the display format stops being a data
  contract. `GET /api/sessions/{id}/transcript-qa/speakers` reports per-speaker
  segment counts and spoken duration.
- **A player can run several characters** (`campaign_characters`), with a
  per-session override so correcting a mid-campaign swap does not relabel old
  recordings when they are reprocessed.
- **A per-campaign spoken language.** Unset means detect, which stays the
  default — a default of English would silently mistranscribe every non-English
  table until someone found the setting.
- **A declared context window per provider**, set in Admin → Bot Settings, used
  to size every prompt in the pipeline.
- **A golden-transcript eval harness** (`python -m evals`) scoring coverage,
  attribution, chronology and validation rate, with `--repeat` because one run
  of a sampled pipeline is not a measurement.
- **Admin → summarisation mode**, a one-release escape hatch back to the
  pre-4.0.0 prose path if the verified one misbehaves on your data. It defaults
  to the verified path and logs a warning on every session summarised without
  checks.

**Fixed**

- **A session that ran long on the clock but short on talking was thrown away.**
  Every track is padded with silence to the full length of the recording, and
  nothing stops a recording when the voice channel empties — so a table that
  played for two hours and forgot to stop for another fifty produced a complete,
  correctly attributed transcript that the coverage check then rejected for
  covering "only" 58% of the recording. It was measuring speech against wall
  clock, which is not a coverage measure of anything. Worse, it ran after
  transcription, so the work was already done, and it failed identically on
  every retry while blaming the capture clock. Coverage is now measured against
  how far into the session the tracks actually carry audible speech.
- **A second recording destroyed the first one's work.** A GM who stopped at the
  break and started again overwrote the transcript, any edits made to it, every
  curated highlight, and the source audio — so no reprocess could recover it.
  Intake now refuses with a clear message, curated highlights survive a
  reprocess, and a second take is stored beside the first instead of over it.
- **A quiet player could be deleted from a full-length session.** The silence
  guard sampled 32 seconds of a 77-minute track, so it only reliably detected a
  speaker whose audio contained one unbroken stretch longer than ~145 seconds. A
  player who says a few words every several minutes fell between the probes and
  their entire track was dropped before transcription, with the pipeline
  reporting success. Detection is now an exhaustive scan, and a speaker dropped
  by the backend is reported to the GM as present-but-uncaptured rather than
  vanishing into a log.
- **The transcription server's echoed speaker label could silently relabel a
  whole track.** Attribution is now taken from the file that was sent and never
  from the response, on every path.
- **Ollama installs summarised a fraction of each session.** `num_ctx` was only
  set when a caller happened to pass a window, and almost none did, so requests
  fell back to Ollama's 2-4k default and were silently truncated. Every request
  now declares one.
- **A summary cut short by the model's output limit looked complete.** It is
  still returned — half a summary a GM can read and correct beats none — but the
  truncation is now recorded and surfaced.
- **Constrained JSON output was doing nothing on llama.cpp.** The documented
  request shape is silently ignored by real servers; the working form is now sent
  alongside it, and a response that needed repair is recorded as degraded.
- **Structured extraction sampled at random**, so summary coverage varied up to
  eightfold run to run on the same recording. It is greedy-decoded now.
- **Compose silently discarded about a quarter of the verified events** it was
  given. Missing events are detected and re-requested by name.
- **Quotes on the quote board carried a speaker and timestamp the model
  asserted**; both now come from the utterance the words were found in.
- **Four prompts grew without limit** — `/ask` in particular assembled every
  approved lore entry at full length, forever.
- **Erasing a member matched their name in the transcript text.** It now works
  from the track owner recorded per utterance.
- **A bare Discord ID could appear as a speaker name** and be read as a person.

**Changed**

- Speaker resolution happens entirely in code before the model sees anything.
  The prompt no longer asks it to rename players to characters or to guess which
  GM lines were an NPC.
- Long transcripts are summarised in ordered windows sized from the declared
  context window, rather than sent whole and hoped for.
- Same-speaker runs are merged before prompting, cutting prompt size
  substantially without losing attribution.
- Overlapping speech renders as a time range, but only on the lines that
  actually overlap.
- "No LLM configured" now behaves the same way everywhere instead of eight
  different ways.

## [3.11.5] — 2026-08-25

_Per-speaker recordings never shared a session clock, so every multi-speaker
transcript ever produced was scrambled._

**Upgrade the backend and the bot together.** `BOT_CONTRACT_VERSION` stays 1, so
nothing refuses to start — but the two halves of this fix depend on each other.
A new backend with an old bot will now **reject** recordings outright, because
the old bot still produces tracks that cannot yield a correct transcript. A new
bot with an old backend is worse and quieter: tracks correctly span the whole
session, but the old backend has silence trimming off, so it sends roughly nine
times more audio to Whisper and invites hallucinated speech in the silence.

**One migration** (`f1a2b3c4d5e7`). It adds `sessions.pre_timeline_fix` and sets
it on every session that already has a transcript — those were recorded under
the bug and cannot be repaired, so they are marked rather than fixed.

**Silence trimming is now on by default**, at a `-45 dB` noise floor rather than
`-30 dB`. An explicit setting in Admin → Bot Settings still wins. If your group
has a very quiet speaker, check one recording after upgrading: trimming is
invisible by nature, and cut audio is simply never transcribed.

**Fixed**

- **[bot] Per-speaker audio tracks were never on a shared timeline.** The sink
  appended decoded PCM as packets arrived, and Discord clients stop transmitting
  entirely during silence — so every pause was deleted from every track. A track
  ended up as long as its speaker's total talk time rather than the session, and
  because Whisper timestamps are relative to the file it is given, each speaker
  carried a private, compressed clock. Merging them interleaved speakers by
  talk-time rank instead of wall time, which is why summaries came out with
  events in the wrong order and actions credited to the wrong player. The
  transcripts read coherently, which is why it went unnoticed.

  Confirmed against a real session: a three-hour recording whose transcript
  ended at 00:54:47, with per-speaker spans summing to roughly the session
  length. **Every multi-speaker recording produced before this release is
  affected**; those sessions are now marked in the UI. Packets are now placed
  against one session wall clock and gaps filled with silence, so placement
  error is bounded per talk spurt and cannot accumulate. Mutes, leaves, rejoins,
  reconnects and packet loss all become silence rather than deleted time.
  (#320, #321, #322)

- **[bot] Audio was garbled for a few frames after a player rejoined voice.**
  Opus is stateful and a rejoin gets a new SSRC; the decoder is now reset.
  (#322)

- **[webapp] Real dialogue and speaker names were written to the logs.** The
  transcription response was logged at INFO including its first segments, in
  direct violation of the invariant stated in that module. Only metadata is
  logged now. Operators may want to scrub retained logs. (#325)

- **[webapp] Seven fields the session API declares were never actually sent.**
  Among them `lore_generation_status`, which the session page gates its entire
  lore-generation block on — so the progress display, the failure message with
  its re-run button, and the only link the product offers to the wiki proposals
  queue could never appear. GM content-approval state and per-member erasure
  notices were invisible for the same reason. A test now asserts the response
  builder cannot silently drop a field again. (#417)

- **[webapp] Erasure notices no longer carry the erased member's user id.** The
  notice text is deliberately anonymous and is shown to every member; the
  payload beside it was not. (#417)

- **[webapp] "Review proposals" opened the wiki home instead of the proposals
  queue.** (#375, partial)

**Changed**

- **[webapp] Transcription now refuses a recording whose tracks do not span the
  session**, rather than producing a confidently wrong transcript from it. The
  wall-clock duration was already being passed to the pipeline and compared
  against nothing. Checked before any audio is sent for transcription, so a bad
  recording costs no GPU time, and again before the merge. (#324)

- **[webapp] Silence trimming enabled by default at a −45 dB floor** — see the
  note above. Discord per-user tracks are digitally silent when nobody is
  speaking, so the previous −30 dB floor had no quiet-room noise to clear and
  could cut genuinely quiet speech. (#323)

- **[bot] Raw capture files are headerless `.s16le` rather than WAV.** Tracks now
  run the full length of the session, which would overflow WAV's 4 GB size field
  at the six-hour recording cap — and only at `close()`, after capturing the
  whole session. (#321)

- **[bot] Recording diagnostics now compare captured audio against elapsed
  time.** The bot logs a per-speaker captured/expected ratio at stop, and the
  recording dashboard warns during play if a track falls behind. The dashboard
  had been displaying both numbers side by side since the feature shipped
  without anything comparing them. (#327)

- **[webapp] Sessions recorded before this release are marked in the UI** with
  an explanation that their event order and speaker attribution may be wrong.
  Shown to players as well as GMs. The content is not hidden — the events did
  happen — and it cannot be reprocessed, because the source audio is gone.
  (#328)

## [3.11.4] — 2026-08-07

_Silent failures made visible, and a frontend toolchain that had been building
on an end-of-life runtime._

No migrations; `BOT_CONTRACT_VERSION` stays 1, so the backend and bot images can
be upgraded independently. Self-hosters who build their own images will pick up
Node 22 for the frontend stages automatically — nothing to change by hand.

**Changed**

- **[webapp] Migrated the router from `react-router-dom` 7 to `react-router` 8.**
  In v8 the `react-router-dom` package was folded into `react-router` itself and
  is no longer published, so staying on 7.x meant staying on a line that will
  receive no further fixes. This also clears the last allowlisted advisory
  (`GHSA-qwww-vcr4-c8h2`): the allowlist is now empty, so the audit gate is a
  real check rather than a formality. No behaviour change — every routing API in
  use is exported unchanged from the new package. (#284)

- **[webapp] The frontend is now built and tested on Node 22 instead of Node 20.**
  Node 20 reached end-of-life on 2026-04-30 and no longer receives security
  patches, so the production frontend image was being built on an unsupported
  runtime. CI and both Dockerfile frontend stages move together, deliberately —
  testing on one major while building the image with another is how a
  runtime-only break ships green. This also unblocks #284, since react-router v8
  requires Node ≥ 22.22.0. (#284)

**Fixed**

- **[webapp] Approving a wiki proposal with no working LLM quietly produced a
  worse entry.** When an LLM was unavailable, approving a proposal that updates
  an existing entry pasted both versions together instead of merging them, and
  said nothing — the result was indistinguishable from a successful merge. It
  still falls back to appending, since that beats refusing the approval, but it
  now records that it did. This also covers a *misconfigured* endpoint rather
  than merely an unconfigured one: a malformed URL was silently treated as "no
  LLM configured", sending GMs to a settings page that already had a value in
  it. That case is now logged too. (#287)

- **[ops] Docker builds no longer ship the whole working tree as build context.**
  The repository had no `.dockerignore`, so every build of every target sent
  ~226 MB of `node_modules` plus the full `.git` history to the daemon. On a
  Windows host it also failed outright, because npm's symlinks under
  `node_modules/.bin` do not survive the bind mount — making it impossible to
  build the production image locally to verify a change. CI never saw it, since
  a fresh checkout has no `node_modules`.

- **[webapp] A response the model cut short was silently turned into a partial
  result.** When an LLM stopped because it hit its output budget, the transport
  returned the half-finished body as though it were complete. The tolerant JSON
  parser then salvaged the longest valid prefix from it, so a reply that should
  have carried twelve wiki proposals could arrive as three — indistinguishable
  from a session that genuinely produced three, and logged as a successful
  recovery. Truncated structured responses are now rejected so the caller fails
  loudly and can retry, rather than persisting a quietly incomplete result.
  Truncated *prose* is still returned, since it is shortened rather than
  corrupted. Covers all four providers — llama.cpp, OpenAI, Anthropic and
  Ollama, each of which signals this condition differently. (#293)

## [3.11.3] — 2026-08-06

_Wiki entry summaries came out as JSON._

**v3.11.2 was tagged but never deployed to production** — this bug was caught on
the dev deploy and supersedes it. Upgrade straight to 3.11.3. No migrations;
`BOT_CONTRACT_VERSION` stays 1.

**Fixed**

- **[webapp] Wiki entry summaries were generated as JSON instead of prose.** The
  summary generator asked the model for "plain prose only" while the underlying
  transport was still in JSON mode with the lore-proposal instructions attached,
  so entries came out with a summary of `{"proposals":[]}`. The bug predates
  v3.11.2, but was only reachable through the manual "regenerate summary" button;
  v3.11.2 made summaries generate automatically on every approval, which would
  have written JSON into the summary of every entry a GM approved. (#285)

  Existing installs are unlikely to be affected — the generator had no automatic
  trigger before v3.11.2, so only entries where the manual button was used could
  carry a JSON summary. Re-running "regenerate summary" on such an entry now
  produces prose.

## [3.11.2] — 2026-08-05

_The rest of the LLM trigger audit, and a test suite that stops waiting on a
broker that was never there._

Follow-ups to the audit that produced v3.11.1: five features that were wired to
the wrong event, or to no event at all. **No migrations**, and
`BOT_CONTRACT_VERSION` stays 1 — nothing touches `/api/bot/*`, so images can be
upgraded independently.

**Fixed**

- **[webapp] The session prep sheet only saw the opening of the last session.**
  Every recent summary was truncated to a flat 800 characters, against real
  summaries of 1700-2900 — so prep was drafted from roughly the first third and
  never saw where the party ended up. Truncation also kept the *beginning*,
  discarding the ending, which for prep is the most useful part of a summary.
  The most recent session now gets a near-full budget and, if it ever exceeds
  it, keeps both its opening and its closing. (#271)
- **[webapp] Lore generation could hang forever.** If a phase of the multi-pass
  lore pipeline ran out of retries, nothing cleared the session's `extracting` or
  `matching` status — the UI showed "generating…" indefinitely, with no error.
  A brief network blip to the LLM host was enough to trigger it. A missing LLM
  endpoint now also fails immediately instead of burning several minutes of
  backoff on a condition that cannot resolve itself. (#287)
- **[webapp] Wiki entries never got their one-line summary.** The generator had a
  single caller — the manual "regenerate summary" button — so every entry created
  by approving a bot proposal, promoting a shelf card, or picking a canonical
  name had an empty summary permanently. Summaries are now generated whenever an
  entry becomes canon. (#285)
- **[webapp] Relationship suggestions never saw the session that just happened.**
  They were generated the moment the lore pipeline finished, but only consider
  *approved* entries — and everything just produced was still an unapproved
  proposal. They now run when you approve entries, debounced so working through a
  batch produces one pass rather than one per click. (#286)
- **[webapp] Some GM Workbench generations were missing from history.** Three
  paths ran tools without recording them, so those generations never appeared in
  Workbench history and their token usage went uncounted. All inline tool runs are
  now recorded, including failed ones. Caches are unchanged. (#288)
- **[webapp] A queued background job could stall a request.** With an
  unreachable Redis, a single enqueue took about two minutes to fail, which
  presented as a hung request rather than a degraded background job. Now bounded
  to under 15 seconds.

**Changed**

- **[dev] The backend test suite runs in 36 seconds instead of 16 minutes** for
  the same 880 tests. Most of that time was never work — with no broker in the
  test environment, every queued job waited for a connection that could not
  happen. Applies to CI too, which runs Postgres but no Redis.

## [3.11.1] — 2026-08-05

_Approval was unreachable, and the quote board was failing silently._

Three bug fixes found while investigating why a recurring session was offered
no title suggestions. **One new migration (`e0f1a2b3c4d5`)**, additive and with
a best-effort backfill. `BOT_CONTRACT_VERSION` stays 1 — no `/api/bot/*` change,
so images can be upgraded one at a time.

**Fixed**

- **[webapp] GM approval was unreachable on a default install.** `sessions.
  audio_processing_status` conflated where the audio file is with whether the
  GM had signed off on the content. Under the default retention mode
  (`delete_after_processing`) the status jumps straight to `approved` — which
  means "audio deleted", not "GM approved" — so the approve endpoint, which
  required `ready`, could never be called. Everything gated behind it was dead:
  publishing session highlights to players, reposting the GM-corrected summary
  to Discord, journal entries, and next-session title suggestions. Content
  approval now has its own state and its own endpoint,
  `POST /sessions/{id}/approve`, gated on having a summary rather than on audio
  state. `POST /sessions/{id}/audio/approve` remains as a deprecated shim.
  Transcript editing and the feedback tally were gated the same way and are
  likewise fixed. (#278)
- **[webapp] Post-summary tasks fired from three places that didn't know about
  each other**, so a hand-edited summary rebuilt the campaign storyline and
  nothing else. Replaced with a single fan-out that distinguishes the initial
  transcription from a later edit — the recap email and lore extraction no
  longer re-fire because a GM fixed a typo. (#278)
- **[webapp] Title suggestions generated from nothing, and destroyed
  themselves on failure.** The task read context from `completed` sessions but
  runs while the session is still `confirmed`, and on any LLM error it
  overwrote a good suggestion set with an empty one plus a fresh timestamp.
  (#278)
- **[webapp] The quote board was silently empty.** Endpoints that accept
  `response_format: json_object` without enforcing it can return structurally
  invalid JSON, which the strict parser rejected — logging the result as
  "0 highlights", indistinguishable from the model finding nothing memorable.
  JSON parsing is now tolerant of a truncated or over-closed response, shared
  across every structured-output caller, and both repair and total failure are
  logged at WARNING. A related bug cleared existing highlights before checking
  whether the new extraction returned anything, so each retry of a failing
  session destroyed the previous good set. (#279)
- **[webapp] Admin retention warning** for "delete after processing" understated
  the consequences; it now tells you to correct the transcript before approving.
  (#278)

**Added**

- **[webapp] Title suggestions on the session edit form** — sessions created
  from a recurring series are materialized by a background task and never pass
  through the new-session form, so this is the only place they can be titled
  from a suggestion. (#278)

## [3.11.0] — 2026-07-27

_The Session Reference Shelf: everything relevant to tonight, in one place._

A per-session board the GM keeps open during play. Anything generated in the GM
Workbench persists on the shelf for the whole session — whether or not it ever
becomes canon — and existing wiki entries can be pinned alongside it, so there is
no hunting a large wiki mid-scene. Cards hold the position you drop them in and
are **never** auto-reflowed; the shelf is a spatial surface, not a list.

The whole feature works offline: no LLM and no transcription is required for any
of it (the transcript-driven layer is v3.12). One new migration
(`d9e0f1a2b3c4`), and `BOT_CONTRACT_VERSION` stays 1 — the one new bot event is
additive, so a mixed-version bot keeps working.

**Added**

- **[webapp] The shelf itself** — a per-session board of reference cards backed
  by a new `ShelfCard` model and GM-only API, with freeform drag-to-place
  positions that never auto-reflow, resizable cards, per-card "tonight" notes,
  and removal. (#239, #240)
- **[webapp] Add to shelf from anywhere** — a shared control on every GM
  Workbench generation result and on wiki entries, defaulting to the campaign's
  in-progress or next session. (#241)
- **[webapp] Glance-compressed cards** — each card shows a scannable face
  (name, a one-line want or hook, ~3 facts, a voice cue) with full detail one tap
  away, so cards read at arm's length instead of as walls of text. (#242)
- **[webapp] Spotlight / "now playing"** — promote a card to a large stage;
  number keys 1-9 or the card's stage button pick it, arrows or `[` `]` swap, Esc
  clears. The board card never moves. (#243)
- **[webapp] Scene packs** — bundle cards into named scenes during prep and swap
  the board's scene in one tap during play. Swapping hides cards, it never moves
  them, so every scene keeps the exact layout you left it in. (#244)
- **[webapp] Reveal to table** — show a card to the players on Discord, in Quest
  Board, or both. Each card carries a **player-safe layer** separate from its
  GM-only content; when you haven't written one, the server derives a
  conservative default from read-aloud text and public summaries only — never GM
  notes or secrets — and refuses to reveal rather than guess when nothing is
  confidently safe. Players get a new "At the table" view showing only what has
  been revealed. (#245)
- **[webapp] Fast retrieval** — a Ctrl-K fuzzy quick-switcher over tonight's
  shelf first and then the wiki, plus number-key hotkeys for the cards on
  screen. (#246)
- **[webapp] End-of-session sweep** — one pass over every card touched tonight:
  promote it to the wiki (an AI draft cleans and merges it through the existing
  review rail), carry it forward, or discard it. (#247)
- **[webapp] Carry-forward pins + session navigation** — pin a card and it rides
  forward onto every later session automatically, as an interval over the
  campaign's session timeline. Wiki cards render live; generated cards stay
  frozen to their snapshot. Completing a session harvests each wiki card's notes
  into that entry's GM notes; cancelling prunes untouched carried cards. Plus a
  session switcher, a Workbench entry point, and "copy from another session".
  (#252, #254)
- **[webapp] Warm cold-open** — the shelf opens with a "previously on" recap, the
  plot threads still open, and a count of the cards carried in, so session N+1
  starts warm. The recap steps over cancelled and unsummarised sessions to find
  the last one that actually has something to say. (#248)
- **[webapp] AI story-arc suggester** — a GM Workbench tool that reads recent
  sessions, arcs, threads, and wiki entries to propose candidate story arcs in
  the result rail; accepting one creates a `CampaignArc`. (#236)
- **[bot] Revealed cards post to Discord** — a new additive `shelf_reveal` event
  posts a card's player-safe layer to the campaign channel. The GM-only side of
  a card never leaves Quest Board. (#245)

## [3.10.0] — 2026-07-21

_GM Workbench: campaign-grounded generation, right where you plan._

GM Planning becomes a **GM Workbench** — a unified surface of AI tools that read
*your* campaign's lore, plot threads, and session history to generate material
you can drop straight into play or land into the wiki. Every tool runs through a
single generalized generation engine with a persistent per-campaign scratchpad,
and every result reuses the existing draft-review rail so nothing auto-overwrites
your canon. No new API contract — `BOT_CONTRACT_VERSION` stays 1. No new
migrations beyond the Phase-0 scratchpad table.

**Added**

- **[webapp] Generation engine + scratchpad foundation** — a tool registry and
  one generalized `POST …/workbench/{tool}/generate` endpoint (sync inline or
  async via Celery) behind every Workbench tool, an extracted LLM transport
  service, and a `GenerationResult` history/scratchpad (pin, filter, delete,
  re-open) with daily retention pruning. (#134, #136, #138)
- **[webapp] Read-aloud description generator** — table-ready boxed text (a hook
  one-liner + a sensory paragraph) for any place, person, object, or scene,
  optionally grounded in an existing wiki entry; save as lore, append to an
  entry as a review draft, or copy. (#141)
- **[webapp] Rumor mill** — a batch of tavern-ready hooks each tagged
  true / false / distorted, grounded in your open plot threads and picked lore;
  one click turns a rumor into a GM-private plot thread. (#144)
- **[webapp] Random table generator** — a d6/d12/d20 table for any prompt,
  optionally lore-grounded, savable to the wiki as a reusable document. (#147)
- **[webapp] Loot parcel generator** — an itemized parcel scaled to source and
  party; save magic items as artifact wiki entries or push them straight into
  the party loot ledger. (#149)
- **[webapp] Session prep sheet** — the flagship: reads your upcoming session's
  beat notes, recent recaps, and open threads to draft a strong start, scenes,
  secrets & clues, likely NPCs (linked to the wiki), and loose ends — reviewed,
  then appended or written to your beat notes; never auto-overwrites. (#158)
- **[webapp] Instant NPC + voice cues** — conjure a fully-formed NPC (name,
  pronouns, occupation, want, secret, voice cue) with zero wait from a
  background-warmed pool and save it to the wiki, plus quick voice/mannerism
  cues for any existing NPC. (#155)
- **[webapp] Recurring-series title suggestions** — after a session, get
  suggested titles (and blurbs) for the next occurrence of a recurring series,
  drawn from what just happened; accept one or type your own. (#191)
- **[webapp] Two-pane Workbench layout** — GM Planning is reorganized into a
  grouped tool palette, a center generation surface, and a persistent history
  rail, responsive down to a single mobile column. (#153)

**Changed**

- **[webapp] "GM Planning" is now the "GM Workbench"** — the page is renamed
  throughout (nav link and header), and its eight generator tools share one
  consistent, config-driven panel. (#234)
- **[webapp] Searchable lore grounding** — the tools that ground generation in
  your wiki (rumor mill, random tables, read-aloud, NPC voice) replace the flat
  checkbox list with a searchable, type-grouped picker that scales to large
  campaigns. (#234)

**Fixed**

- **[webapp] Reasoning LLMs no longer break structured generation** — when the
  configured model is a reasoning model served via llama.cpp / vLLM (e.g.
  Qwen3), JSON generations now disable its think block
  (`chat_template_kwargs.enable_thinking=false`) so reasoning tokens can't
  consume the whole output budget before any JSON is emitted; silently ignored
  by models that don't support the switch.
- **[webapp] "Nothing to convert" is no longer an error** — running stat
  conversion on an entry whose text has no mappable stats now shows a gentle
  informational note (nudging you to generate a stat block from scratch) rather
  than a red "the LLM failed to produce a draft" banner. (#233)

## [3.9.1] — 2026-07-18

_Game-Aware Systems polish: round-trip your stat blocks, and fix them in review._

**Fixed**

- **[webapp] Stat blocks survive export/import** — a campaign's structured stat
  blocks were silently dropped when the campaign was exported and re-imported;
  they now round-trip intact (and bundles from before v3.9.0 still import
  cleanly). (#214)

**Added**

- **[webapp] Edit stats during draft review** — when reviewing a generated or
  converted stat block, a GM can now correct individual stat values inline
  (schema-validated) before approving, instead of only approving as-is or
  re-running the LLM. (#213)

## [3.9.0] — 2026-07-18

_Game-Aware Systems: Quest Board now understands your game system._

Campaigns can link to a first-class registry of TTRPG systems instead of only
free text — unlocking richer AI context, versioned schema-validated stat blocks,
a typed stat-block editor, schema-targeted generation, and an opt-in wizard to
backfill structured stats from existing entries. Everything is opt-in and
reversible: free-text campaigns behave exactly as before. Foundation for the
upcoming FoundryVTT integration. Ships four Alembic migrations. No API contract
change — `BOT_CONTRACT_VERSION` stays 1.

**Added**

- **[webapp] Game system registry** — link a campaign to Dungeons & Dragons 5th
  Edition, Pathfinder 2e, or a system-agnostic "Generic" (or keep free text). A
  registry selector on the create and settings forms, plus a one-click "this
  looks like Pathfinder 2e — link it?" nudge for campaigns whose free text
  matches a known system. Linking never discards your free-text value. (#133, #135)
- **[webapp] System-aware AI** — for a linked campaign, session summaries, name
  suggestions, and lore extraction now get real system-specific context (e.g.
  Pathfinder's ancestry/heritage/class vs. D&D's classes and ability scores)
  instead of a bare system name. Free-text campaigns produce byte-for-byte
  identical prompts. (#137)
- **[webapp] Structured, schema-validated stat blocks** — versioned per-system
  stat schemas (D&D 5e and PF2e ship v1 schemas for NPCs and creatures) and a
  validated stat envelope on wiki entries, with a typed stat-block editor
  (grouped, per-field-type inputs) on NPC/creature articles and an infobox
  projection. Validation is server-authoritative; stat blocks are GM-only by
  default and snapshotted into version history. (#139, #140)
- **[webapp] Schema-targeted stat generation** — the one-click "Generate stat
  block" now produces schema-valid structured stats when a system is linked
  (validating with one retry, and falling back to the free-form generator
  otherwise). (#142)
- **[webapp] Stat conversion wizard** — a GM-driven, reviewed, append-only
  wizard that maps an existing NPC/creature's free-form text into a structured
  stat block via the LLM (map, not invent — with per-field confidence and
  source), driven from a per-campaign "review all" queue. Your original prose
  and notes are never rewritten. (#145)

## [3.8.0] — 2026-07-18

_Privacy & data lifecycle: you control what's kept, and for how long._

Configurable retention, per-player erasure, account deletion, and a completed
audit log — the data-lifecycle groundwork a privacy-respecting (and hostable)
deployment needs. Ships four Alembic migrations. No API contract change —
`BOT_CONTRACT_VERSION` stays 1.

**Added**

- **[webapp] Configurable data retention** — instance-wide defaults plus
  per-campaign overrides for how long raw audio and transcripts are kept. The
  recommended posture is transcript-only: raw voice recordings are deleted right
  after they're transcribed, and never-approved sessions can no longer hoard
  audio forever. Transcripts can optionally expire after N months (clearing the
  text + search index; summaries and wiki entries are untouched). (#119)
- **[webapp] Per-player erasure** — a GM or admin can scrub a departed player's
  contributions from a campaign: their transcript lines become `[removed]` (the
  timeline stays readable and their words become unsearchable), their voice
  recordings and attributed quotes are deleted, and affected sessions show an
  erasure notice. (#118)
- **[webapp] Account deletion** — self-service (Profile → Delete account) and
  admin-initiated. Your memberships and personal data are removed; authored
  content is anonymized to "Deleted user" so campaigns stay intact. You're
  blocked (with guidance) if you're the sole GM of a campaign, and prompted to
  export your data first. Deletion is local-only — signing in again starts a
  fresh, empty account. (#117)
- **[webapp] Audit log** — the admin audit log now covers destructive and
  administrative actions with campaign scoping and target identification, a new
  filterable **Audit log** admin view (by actor, event, campaign, date), and
  automatic pruning after a configurable window. (#120)

## [3.7.0] — 2026-07-18

_Table Tools: projecting the recording → recap → wiki pipeline onto new
player-facing surfaces._

Loot & XP tracking, a player-visible quest log, a session quote board, attendance
auto-fill from recordings, LLM session-title suggestions, one-click NPC/creature
flesh-out, and a "Previously on…" pre-session recap. Ships five Alembic
migrations. No API contract change — `BOT_CONTRACT_VERSION` stays 1 (every bot
change this release was purely additive).

**Added**

- **[webapp] Party loot ledger + XP & gold tracking** — track who's carrying
  what, party XP (pooled or per-member), and a running gold ledger, per campaign
  and per session. Optional "players can add entries" setting; loot can be
  transferred between members and the party pool; everything round-trips through
  campaign export/import. (#112)
- **[webapp] Player-visible quest log** — GM plot threads gained a status
  (`rumored/active/completed/failed/abandoned`), a player-visibility flag, and a
  player-facing summary, so a curated "Quests" view appears on the campaign page
  and via a new `/quests` bot command — while GM notes stay private. (#115)
- **[webapp] Quote board & session highlights** — memorable quotes and key
  moments are extracted from each recording's diarized transcript (hallucinated
  quotes that don't match the transcript are dropped), reviewed by the GM, and
  published to a per-session Highlights panel and a campaign-wide quote board.
  The bot can echo the top quote to Discord on summary approval. (#116)
- **[webapp/bot] Attendance auto-fill from recordings** — after a session is
  processed, Quest Board proposes attendance from who was in voice (spoke vs.
  present-but-silent), which the GM confirms in one click; unlinked speakers are
  surfaced, never auto-applied. A `propose / auto_apply / off` campaign setting;
  manually-set attendance is never overwritten. (#114)
- **[webapp] Thematic session-title suggestions** — after each transcript
  approval, Quest Board pre-generates a few on-theme next-session titles in the
  background, offered as instant one-click chips when scheduling (no LLM wait).
  GM-only manual regenerate. (#23)
- **[webapp] One-click "Flesh out" NPC/creature entries** — "Generate backstory"
  and "Generate stat block" actions on NPC/creature wiki articles, produced as
  reviewable drafts on the existing LLM draft rail. Append-only (never overwrites
  GM prose), stats are generated coherently from the backstory, and generated
  stat rows are hidden from players by default until the GM opts them in. (#130)
- **[webapp/bot] "Previously on…" pre-session recap** — the final pre-session
  Discord reminder now carries a recap: the last approved session's summary plus
  a few open player-visible quests. Campaign toggle (default on); skipped
  automatically until a session has been approved. (#110)

## [3.6.1] — 2026-07-17

_Patch: make the calendar feed reachable behind nginx._

**Fixed**

- **[ops] The iCal calendar feed (#107) is now proxied to the backend.** The
  feed lives at the app root (`/calendar/feed/{token}.ics`), but nginx only
  proxied `/api`, `/auth`, `/public`, and `/media` — so the feed URL fell
  through to the SPA catch-all and returned the app HTML instead of the
  calendar. Added a `location /calendar/` proxy block. (Caught on the dev
  deploy before v3.6.0 reached production.)

## [3.6.0] — 2026-07-17

_Scheduling: timezones, recurrence, availability & calendar sync._

Campaign-anchored timezone correctness, recurring session series, standing
player availability with quorum-based at-risk warnings, a subscribable iCal
feed, and emailed calendar invites. No API contract change
(`BOT_CONTRACT_VERSION` stays 1). Ships four Alembic migrations.

**Added**

- **[webapp] Emailed calendar invites** — opt in (Profile → "Email me calendar
  invites") to receive a real calendar invite by email when a session is
  confirmed. It adds straight to Gmail, Apple Calendar, or Outlook, updates in
  place when the session is rescheduled, and is removed if it's cancelled — no
  Google sign-in or setup required. (#189)
- **[webapp] Subscribable calendar feed** — each user can generate a personal
  iCal feed URL (Profile → Calendar subscription) and subscribe to it in Google
  Calendar, Apple Calendar, or Outlook to see all their confirmed sessions,
  updated automatically when a session is rescheduled or cancelled. (#107)
- **[webapp+bot] Standing availability, absences, and session-at-risk warnings** —
  players can set recurring weekly availability (in their own timezone) and mark
  date-range absences on their profile; when a GM proposes times, the voting grid
  and create form flag who is unavailable. Campaigns can set a minimum-players
  quorum, and when a confirmed session is likely to fall below it (from absences
  or explicit "no" votes) the GM gets a one-time Discord warning and the session
  is flagged in the web app. (#104)
- **[webapp] Recurring session series** — GMs can set a game to repeat (weekly,
  every other week, or monthly on the same weekday) at a fixed campaign-time,
  and Quest Board auto-creates the sessions a few weeks ahead. Times stay put
  across daylight-saving changes. Individual occurrences can be rescheduled,
  cancelled, or detached without affecting the rest, and editing the series can
  either apply to just future sessions or also update upcoming unmodified ones.
  Reminders work exactly as they do for one-off sessions. (#98)

**Fixed**

- **[webapp] Session times are now anchored to the campaign's timezone** — the
  scheduler previously read the naive picker value in the *browser's* zone, so a
  GM scheduling "7:00 PM" from a different timezone than the campaign stored (and
  everyone saw) the wrong instant. Scheduling inputs now convert from campaign
  time to UTC correctly (DST-aware), every displayed time carries an explicit
  zone label, and the session detail page and voting grid add a "your time" line
  when your zone differs from the campaign's. Milestone dates are treated as
  floating calendar dates so they never shift a day across zones. Campaign
  settings offer the full IANA timezone list. Backend and bot were already
  correct (UTC storage; Discord dynamic timestamps). (#95)

## [3.5.0] — 2026-07-17

_Frontend platform & PWA._

Modernises the SPA foundation: a shared API client with session-expiry
handling, route-level code splitting, real ESLint enforcement, and installable
PWA scaffolding. Frontend suite grew 69 → 106 tests. No API contract change.

**Added**

- **[webapp] Quest Board is installable** — a web manifest, icons (including a
  maskable one) and a service worker mean you can add it to a phone home screen
  and open it as a standalone app. The app shell and every route chunk are
  precached, so a refresh with no signal renders the real UI instead of the
  browser's offline error. Authenticated API responses are deliberately **never**
  cached: they always go to the network, so nothing stale is ever shown as
  current. New deploys activate immediately rather than leaving anyone on a
  stale bundle. (#108)

**Changed**

- **[webapp] First visit now follows your system light/dark setting** instead of
  always starting dark, and the theme is applied before first paint, so
  light-mode users no longer get a dark flash on every load. An explicit choice
  via the toggle still wins and persists; until you make one, the app keeps
  following the OS. (#108)
- **[webapp] Pages now load on demand** — routes are code-split, cutting the
  initial JavaScript download by **64%** (686 kB → 244 kB; 172 kB → 78 kB
  gzipped). Opening the dashboard no longer downloads the admin panel and the
  entire markdown toolchain first: the wiki's 169 kB markdown renderer is
  fetched only when you actually open a wiki article. (#105)

**Fixed**

- **[webapp] An expired session now sends you to the login page** — every
  `src/api/*` module runs through a shared client that handles 401 centrally.
  Previously auth was only checked once at mount, so when the 8h session expired
  mid-use every request failed while the app carried on rendering a dead page.
  The client also aborts in-flight requests on navigation (a slow response from
  a route you already left can no longer resolve late and overwrite fresher
  state) and de-duplicates identical concurrent GETs behind a short TTL cache,
  so a dashboard with N campaigns no longer issues N uncached requests per
  mount. (#103)
- **[frontend] ESLint now actually enforces the React hooks rules** — the config
  had registered a no-op stub for `eslint-plugin-react-hooks`, so
  `exhaustive-deps` had never linted anything. Wiring up the real plugin
  surfaced five genuine findings, including a recording-dashboard effect that
  would have rebuilt its live-status EventSource on every render. (#21)
- **[deps] Renovate no longer decouples `pydantic` from `pydantic-core`** — the
  compiled `bot/requirements.txt` lockfile is now managed by Renovate's
  `pip-compile` manager (which regenerates the lock) instead of
  `pip_requirements` (which edits pins in place, one package per PR). pydantic
  pins `pydantic-core` to an exact version, so in-place bumps broke every
  pydantic update with `ResolutionImpossible`. Lock regenerated to a consistent
  pair (`pydantic 2.13.4` / `pydantic-core 2.46.4`), which also picked up a
  missing `pyjwt` pin required by `redis`. (#178)

## [3.4.1] — 2026-07-16

_Patch: deploy healthcheck fix._

**Fixed**

- **[ops] Frontend healthcheck probes `127.0.0.1` instead of `localhost`** — the
  `nginx:alpine` image maps `localhost` to IPv6 `::1` only, but nginx binds IPv4
  `0.0.0.0:80`, so the #84 `wget --spider http://localhost/` healthcheck got
  connection-refused and flapped the container unhealthy even though nginx
  served fine. (backend/bot use Debian images where `localhost` resolves to
  `127.0.0.1`, so they were unaffected.)

## [3.4.0] — 2026-07-16

_Reliability, operations & self-hosting._

All 14 milestone issues. Makes failures visible and recoverable and smooths
deploy/upgrade for self-hosters. Backend and bot suites green (backend 395,
bot 186).

**Added**

- **[webapp+bot] At-least-once bot event delivery** — backend→bot session events
  now flow over a durable Redis Stream (`qb:bot:events`) with a consumer group
  and per-event `event_id` idempotency, replacing fire-and-forget pub/sub that
  silently dropped events while the bot was down and could double-post on the
  HTTP fast path. (#81)
- **[webapp] Automatic ordered migrations on deploy** — a one-shot `migrate`
  service runs `alembic upgrade head` before backend/worker/beat start; fresh
  installs self-provision and app services never boot against an old schema. (#89)
- **[webapp+bot] Version handshake** — `GET /api/bot/meta` plus a bot startup
  check refuse to run on a contract-version mismatch and warn on drift. (#93)
- **[webapp] VAD silence-trim before transcription** (opt-in, Admin → Bot
  Settings) cuts Whisper time/cost by transcribing only speech spans, with exact
  session-relative timestamp offsets. (#101)
- **[webapp] Pagination** (`limit`/`offset` + `X-Total-Count` header) on list
  endpoints, backward compatible. (#99)
- **[webapp] Background-job failure counters** (`backup_failed_total`,
  `celery_task_failed_total`, `bot_event_delivery_failed_total`), example
  Prometheus alert rules, and an optional Sentry hook. (#86)
- **[ops] Container hardening** — worker/beat/frontend healthchecks, memory
  limits, and Redis AOF persistence. (#84)
- **[ci] Versioned Docker images** published to the Forgejo container registry
  on tag. (#91)
- **[ops] Disaster-recovery docs** — restore runbook, off-host backup copies,
  and media-volume backup. (#80)

**Changed**

- **[bot] Recording streams to disk** instead of buffering whole sessions in RAM
  — memory is now bounded (was ~20 GB for a 5-person/6-hour session), and audio
  survives a crash. (#82)
- **[webapp] Backend hot-path performance** — module-level Redis connection
  pools, SSE releases its pooled DB session, N+1 vote/NPC queries replaced with
  grouped aggregates, and a `sessions (status, confirmed_time)` composite
  index. (#96)
- **[webapp+bot] Pinned Python base image to 3.12** to match CI and avoid the
  3.13+ stdlib `audioop` removal that discord.py voice needs. (#87)
- **[webapp] Tree-wide `ruff format`** applied and enforced as a CI gate. (#20)

**Fixed**

- **[webapp] Celery event-loop crashes** — every task now uses a per-call
  NullPool session (`task_session()`), fixing intermittent "Future attached to a
  different loop" failures in recap-email and vote auto-close. (#129)

## [3.3.0] — 2026-07-14

_Hardening: bugs & security._

Correctness and security fixes from the July 2026 full-project review. All 13
milestone issues; backend and bot test suites green.

**Security**

- **[webapp] Discord webhook SSRF allowlist** — `discord_webhook_url` (campaign
  and admin-fallback) is validated with real URL parsing against a Discord host
  allowlist (`discord.com`, `discordapp.com`, `ptb.discord.com`,
  `canary.discord.com`; scheme `https`; path `/api/webhooks/`) at write time,
  and re-checked immediately before every server-side POST so legacy rows are
  neutralised — a non-Discord URL is logged and skipped, never fetched. Closes a
  server-side request forgery vector against the deployment's internal network.
- **[webapp+bot] Recording authorization** — `/record start|stop` now require the
  invoker to hold Discord Manage Server or be the campaign's verified-linked GM
  (fails closed on lookup error); the audio-upload endpoint verifies the
  session's campaign belongs to the supplied `guild_id` (404 on mismatch, no
  task queued), preventing cross-guild audio attachment. New
  `GET /api/bot/guilds/{guild_id}/gms` supports the bot-side check.
- **[webapp] Reject placeholder/weak secrets at startup** — `SECRET_KEY` (rejects
  the `.env.example` placeholder, requires ≥ 32 chars), `DATABASE_URL` /
  `DATABASE_MIGRATE_URL` (reject `changeme`/`changeme_migrate` passwords, parsed
  not substring-matched), and `bot_api_key` (rejects placeholders / < 16 chars
  when set) fail fast with an actionable message.
- **[webapp] DML-only app DB role** — the app now connects as a non-superuser
  `questboard` role (DML only); `POSTGRES_USER` becomes a dedicated superuser
  `questboard_admin` used only for break-glass; `pg_dump` backups run as the
  schema-owning `questboard_migrate` role. **Breaking for existing installs** —
  see the "Existing Installs" runbook in `docs/OPERATIONS.md`. Requires
  `POSTGRES_USER=questboard_admin` and a new `POSTGRES_APP_PASSWORD` in `.env`.
- **[webapp] Recap-email HTML escaping** — GM- and LLM-supplied values
  (`session_title`, `campaign_name`, `summary`) are HTML-escaped in recap
  emails, and CR/LF are stripped from the subject (header-injection guard).
- **[webapp] Stop echoing raw LLM errors** — the `/ask` endpoint returns a
  generic `detail` and logs the real exception server-side.
- **[bot] HTTP server binds loopback by default** — `HTTP_HOST` defaults to
  `127.0.0.1` (compose overrides to `0.0.0.0` for the internal network); the
  aiohttp request-body cap is now pinned explicitly.

**Bug fixes**

- **[bot] `/record start` guard leak** — a bad session UUID (or the user not
  being in voice) no longer strands the guild in the "starting" set, which had
  permanently locked out recording until a bot restart.
- **[bot] Audio cleanup no longer deletes queued recordings** — the `audio_temp`
  sweep runs once per process (not on every gateway reconnect) and skips any
  session directory the bot has marked as handed off to the backend, so
  recordings awaiting or undergoing processing survive reconnects and restarts.
- **[webapp] Duplicate reminder delivery removed** — the legacy ETA-scheduled
  reminder path is retired; the `poll_session_reminders` Beat task (deduped by
  `session_reminders_sent` rows) is the sole delivery mechanism, so a rescheduled
  session is reminded exactly once per offset. `celery_task_ids` is no longer
  written.
- **[webapp] Deterministic lore-match chunk index** — replaced `PYTHONHASHSEED`-
  salted builtin `hash()` with a SHA-1 digest, so lore consolidation survives a
  worker restart mid-pipeline instead of failing with a consolidation timeout.
- **[bot] Discord embed size budget** — a shared `fit_embed` helper keeps the
  whole embed (title + description + fields + footer) under Discord's 6000-char
  total, so `/recap` and summary embeds no longer fail outright on long content.
- **[webapp] Public analytics share page** — the frontend now proxies `/public/`
  to the backend (nginx + Vite dev), so analytics share links load instead of
  returning the SPA HTML.

**Docs**

- Corrected the recording architecture (per-speaker WAV + `/audio` pipeline, no
  longer "not yet implemented"), the DB-role model, frontend stack versions, and
  Python base-image version across `CLAUDE.md`, `webapp/CLAUDE.md`,
  `bot/CLAUDE.md`, `ARCHITECTURE.md`, `docs/API.md`, and `docs/DEVELOPMENT.md`.

## [3.2.0] — 2026-06-17

_Scheduling polish._

- Tighten the reminder poll window to avoid early delivery
- Allow cancelling not-yet-started sessions and reopening them for a fresh vote
- Wiki link / lore dedupe fixes

## [3.1.0] — 2026-05-19

_Notifications & memory._

- **[webapp] Session summary and transcript search** — campaign pages now have
  a session search panel backed by Postgres full-text search; summaries are
  searchable by all campaign members, GMs can opt into transcript search, and
  result snippets link back to the matching session without exposing
  transcripts to players.

- **[webapp] Visibility-aware character sidebar and timeline items** — wiki
  sidebar fields and timeline events now support public, GM-only, and
  player-private visibility; article responses, version history, lore search,
  and export/import respect those visibility rules while preserving hidden GM
  items during player edits.

- **[webapp+bot] Default-on vote non-responder reminders** — vote-mode
  sessions now schedule a one-time nudge three days after voting opens when the
  session is still proposed; the task detects player members who have not voted
  on any proposed slot, directly notifies the bot before falling back to Redis,
  pings linked Discord users, and includes unlinked player names for GM context.

- **[webapp] Optional fourth session reminder** — campaign settings now allow
  GMs to add a fourth reminder offset for earlier planning nudges while keeping
  the existing three-reminder default; the API accepts up to four reminder
  offsets and rejects five or more.

- **[webapp] Imported member assignment preserves character wiki links** —
  assigning an imported member stub to a real user now recovers the character
  page link from an exact matching preserved lore-owner row when the stub's
  direct character FK is missing.

- **[webapp+bot] Vote-mode session proposals use direct bot delivery first** —
  `send_session_proposed` now POSTs to the configured bot `/notify` endpoint
  with `X-Bot-Key` before falling back to Redis pub/sub, avoiding lost proposal
  embeds when the bot's Redis subscriber is briefly disconnected.

## [3.0.0] — 2026-05-07

_Collaborative GM & player tooling. Players can own and edit their own content, and GMs get a dedicated planning workspace._

- **[webapp] GM Campaign Planning Workspace** — GM-only `/campaigns/:id/planning`
  with a Redis-cached name generator, arc board (CRUD + reorder), session beat
  planner, and plot-thread tracker
- **[webapp] Player-editable wiki (ownership model)** — primary/secondary owner
  roles with player-private notes, permission-aware API responses, player and
  owner editing flows, and a GM owner-management UI
- **[webapp] Alias and name-history** — non-destructive rename with effective
  date/session ranges
- **[webapp] Wiki-native editing** — article edit/create move into the article
  view (`/wiki/:entryId/edit`, `/wiki/new`) with a Markdown formatting toolbar
- **[webapp] Responsive 3-column layouts** across major pages

- **[webapp] GM-triggered LLM rephrase of wiki articles** — new "Rephrase with
  LLM" button on the wiki article read view (GM-only, mirrors the Delete button
  gating). The LLM produces a draft of the article body which the GM reviews on
  a new `/campaigns/:id/wiki/:entryId/draft` page. The GM can edit the draft
  inline (autosaved), send it back to the LLM with comments for another pass,
  approve it (which snapshots the previous version into `LoreEntryVersion` and
  replaces the article body), or discard it.

- **[webapp] Bot proposal approval routes through draft review** — approving a
  bot lore proposal that targets an existing entry (via `WikiProposals` or the
  campaign-detail proposal queue) now creates a draft and redirects to the
  review page instead of overwriting the article in one click. New-entry
  proposals still approve directly. The legacy `approve_lore_proposal` merge
  branch is retained as a fallback for direct API callers.

- **[webapp] Wiki link + markdown preservation in LLM passes** — the rephrase
  and merge system prompts now explicitly instruct the model to preserve every
  `[[Title]]` / `[[Title|Display]]` wiki link verbatim and to keep all markdown
  formatting (headers, lists, emphasis, blockquotes, hr, tables, images, code
  blocks, `[text](url)`). Regression-guarded by a snapshot test on the prompt
  text.

- New `lore_entry_drafts` table (one draft per entry, enforced by unique index
  on `lore_entry_id`); new Celery task `generate_lore_entry_draft` runs the LLM
  asynchronously so the request returns immediately and the frontend polls.

- **[webapp] Wiki editor link suggestions** — the lore create/edit forms can
  manually refresh internal-link suggestions for article body text using
  approved same-campaign entries and aliases; ambiguous alias/title collisions,
  bot proposals, existing wiki links, markdown links, and shorter overlapping
  matches are skipped; each occurrence shows context with `Apply`, `Dismiss`,
  and `Apply all`; accepted matches rewrite the body to `[[Entry Title]]`
  before the normal save flow, and suggestion state is cleared whenever the
  body changes so stale offsets cannot be applied

## [2.1.0] — 2026-05-04

_Import/restore & live recording dashboard._

- **[webapp] Campaign import/restore** from a backup zip (lossless `data.json` + Markdown)
- **[webapp] Bundle lore/wiki media files** into export zips (schema 3); timezone-aware export timestamps
- **[webapp+bot] Redis pub/sub bot messaging** — backend events publish to Redis and the bot dispatches
- **[webapp] Recording status over Server-Sent Events**, replacing the 2s polling loop; shows captured plus present-but-silent voice-channel members
- **[ops] Guarded production migration workflow** (`make backup-now` / `make migrate-safe` with DB preflight + snapshot); hardened drifted-dev-DB migrations; install libmagic in backend images

## [2.0.0] — 2026-04-24

_Wiki & Lore knowledge base — the largest feature system to date._

- **[webapp] Lore extraction pipeline** — async LLM lore-generation with inline
  proposal editing; lore types expanded from 6 to 13 categories; multi-pass
  chunked extraction (parallel per-chunk extract, LLM dedup, per-category
  matching, consolidation, with checkpointing)
- **[webapp] Wiki redesign** — dedicated `/campaigns/:id/wiki` with
  Wikipedia-style navigation; NPC tracker merged into lore as `entry_type=npc`
  (standalone `npcs` tables dropped); per-entry AI summary; session-appearance
  join table; directed labelled entry relationships with GM CRUD and bot
  auto-proposals; article view with `[[Entry Title]]` links and an infobox
- **[webapp] Full campaign storyline** built by concatenating session summaries
  into chapters (no LLM — reliable at any session count); lore entry image
  upload / URL import

- **[webapp+bot] Re-post approved summary to Discord** — when the GM approves a
  session transcript, the bot's draft summary embed (with 👍/⚠️/❌ feedback
  reactions) is deleted and a clean approved embed is reposted with a footer
  reading "Approved by the GM"; `summary_discord_message_id` stored on the
  session so the bot can find and delete the draft; `NotFound`/`Forbidden`
  handled gracefully if the message was already removed

- **[webapp] Campaign journal auto-update** — after transcript approval,
  `generate_journal_entry` Celery task calls the configured LLM to produce a
  single short paragraph summarising the session and saves it as a public
  `SessionNote` attributed to the GM; idempotent — skips if a public note
  already exists; `backfill_journal_entries` runs on worker startup to catch
  sessions summarised before this feature shipped

- **[webapp] Per-campaign journal entry toggle** — `journal_entry_enabled`
  boolean on `Campaign` (default `false`) gates journal auto-generation; GM
  enables it in campaign settings; startup backfill respects the flag and only
  queues sessions from enabled campaigns (migration `w3x4y5z6a7b8`)

## [1.1.0] — 2026-04-22

_Campaign management expansion._

- **[webapp] Campaign archive mode** with GM archive / admin restore and archived-state labeling
- **[webapp] GMs can add members directly** without an invite code
- **[webapp] New `in_progress` session status** with a recording-console attendance roster; session completion controls
- **[webapp] Recurring milestones and an NPC tracker**; GMs can set character names and pronouns for other members
- **[webapp+bot] GM can edit summary and transcript before approving**; per-speaker timestamp alignment in attributed transcripts
- **[webapp] Replace countdown-based reminders with a polling beat task**; early bot-proposed lore additions/updates
- **[webapp] Frontend page regression coverage** with GM-vs-player permission tests

## [1.0.0] — 2026-04-07

_First production-grade release: security hardening, observability, and a production-by-default deployment._

- **[webapp] Production hardening** — rate limits, structured logging, OIDC validation, encrypted secrets at rest; allow trusted homelab AI service URLs
- **[webapp] Audit trail** with an admin audit-log endpoint; Prometheus metrics; production compose is now the default stack
- **[webapp] Reminder scheduling and delivery de-duplication**; llama.cpp requests require a model name (removed `max_tokens` cap); session-detail and in-progress GM-control fixes

## [0.12.0] — 2026-03-25

_Recording pipeline reliability._

- **[bot] Enable members intent** so voice-recv can resolve audio speakers
- **[bot] Per-packet Opus decode** in the sink to survive corrupted/DTX/silence frames, with decoder reset on error; pre-strip WebRTC extension headers before decode; preserve audio buffers after `stop_listening()`
- **[bot] Adopt discord-ext-voice-recv PR #56 (DAVE fix)**, pinned to an exact commit; WhisperX custom server endpoints
- **[bot] llama.cpp support** for summarisation and Q&A (raise on empty summary, log `finish_reason`)
- **[webapp] NullPool engine in Celery tasks** to avoid asyncpg event-loop conflicts; install git in the bot image for `pip` git+ dependencies

## [0.11.0] — 2026-03-21

- **[webapp] Milestone graphical indicators** — each milestone on the campaign
  timeline can now display an emoji icon (⭐ Achievement, 💀 Death, 📍 Location,
  ⚔️ Combat, 📜 Story, 👑 Power, ⚡ Event, 🎲 Twist); icon picker added to both
  create and edit forms; icon nodes render larger and styled differently from
  plain diamond nodes; `icon` nullable Text column added to `milestones`
  (migration `c1d2e3f4a5b6`)

- **[webapp] Lore entry version history** — every content edit to a lore entry
  (title, body, or type) now snapshots the pre-edit state to a new
  `lore_entry_versions` table before applying the change; GMs and players can
  expand a "History" panel on any entry to see all previous versions with author
  and timestamp; clicking a version restores it via the existing update endpoint
  (no extra endpoint needed); `edited_by` FK records who made each change
  (migration `d2e3f4a5b6c7`)

- **[webapp] Automated database backup** — optional scheduled `pg_dump` backup
  for self-hosters; configured in Admin → Backup tab (enable/disable, destination
  path inside the worker container, retention count); Celery Beat runs daily and
  no-ops when disabled; admins can trigger an immediate backup from the UI; run
  history (status, size, destination, error) shown in a log table; backup config
  stored in `app_settings`; run history stored in new `backup_logs` table
  (migration `e3f4a5b6c7d8`)

- **[webapp] Copy cancelled session notes** — "Merge notes" button on every
  cancelled session row (GM only, alongside the existing "Reuse" button); opens
  a modal pre-filled with the cancelled session's GM public note (fetched on
  demand); GM selects any non-cancelled session as the target, edits the text
  freely, and saves; writes the result as the target session's GM public note
  via the existing `PUT /api/sessions/{id}/my-note` endpoint; no backend
  changes required

- **[webapp] Shareable campaign analytics link** — GMs can generate a public
  share token for the analytics page (`POST /api/campaigns/{id}/analytics/share-token`);
  anyone with the link can view session stats and member attendance without
  logging in; token can be rotated or revoked at any time from the analytics page
  header; public endpoint at `GET /public/analytics/{token}` returns full
  analytics including campaign name; new `/analytics/share/:token` frontend route
  renders a standalone no-auth page (migration `f4a5b6c7d8e9`)

- **[bot+webapp] Attributed transcripts** — each Discord user's audio is now captured,
  converted to 16 kHz mono WAV (Whisper's native rate) using FFmpeg, and stored in a
  per-session directory (`{audio_temp}/{session_id}/{user_id}.wav`) alongside a
  `speakers.json` mapping Discord user IDs to display names; the backend transcribes
  all tracks in parallel via Whisper `verbose_json` output, merges segments by timestamp
  into a `[HH:MM:SS] Speaker: text` attributed transcript, then summarises; on retry the
  directory is re-scanned automatically; cleanup task updated to `shutil.rmtree` for
  directory paths (backward compatible with legacy MP3 paths)

- **`bot/tests/`** — comprehensive pytest suite for the Discord bot; ~85 tests
  covering all cogs, the HTTP server, the API client, and the audio mixer

- **`bot/pytest.ini`** — `asyncio_mode = auto`, `testpaths = tests`

- **`bot/tests/conftest.py`** — shared mock fixtures for bot, settings, API
  client, Discord channel/message/interaction, and common response objects;
  all tests are pure unit tests with no Discord gateway or real HTTP connections

- **`test_api_client.py`** — QuestBoardClient HTTP calls, response parsing, and
  404→None handling for `get_platform_link`, `get_next_session`,
  `delete_platform_link`; context manager and `close()` lifecycle

- **`test_notifications.py`** — `on_bot_notify` dispatch, all event handlers
  (`session_proposed`, `session_confirmed`, `session_reminder`,
  `session_cancelled`, `session_completed`, `session_summarised`, `vote_update`,
  `test`), message-mapping storage/retrieval (in-memory), `_reminder_label`

- **`test_voting.py`** — bot-own-reaction filtering, untracked message pass-through,
  unlinked-user DM prompt, voting/attendance/transcript_feedback routing,
  legacy mapping backwards-compatibility, reaction add/remove listener delegation

- **`test_sessions_cog.py`** — `/next`, `/recap`, `/note`, `/ask` happy paths,
  invalid UUID handling, unlinked user guard, API error fallbacks

- **`test_linking.py`** — `/link` token registration, DM send, DM-forbidden
  fallback, polling task creation/cancellation, `/unlink` success and not-linked

- **`test_recording.py`** — `/record start` guards (no guild, already active,
  invalid UUID, not in voice), start success, `/record stop`, `_process` pipeline
  (no audio, success, API error, WAV cleanup), `_auto_stop`

- **`test_audio.py`** — `mix_to_mp3` single/multi-file FFmpeg command
  construction, empty input, FFmpeg not found, non-zero exit

- **`test_http_server.py`** — `GET /health`, `POST /notify` auth enforcement
  (no key, empty key, wrong key, empty stored key), valid key dispatches event,
  invalid JSON returns 400

- **`webapp/backend/tests/`** — first comprehensive pytest suite for the backend;
  ~110 tests covering all routers, auth/authz enforcement, session lifecycle,
  voting, bot endpoints, admin panel, and user/platform-link management

- **`pytest.ini`** — `asyncio_mode = auto`, `testpaths = tests`

- **`conftest.py`** — session-scoped PostgreSQL engine (`Base.metadata.create_all`),
  per-test transactional rollback (`session.commit → flush`), client fixtures for
  GM / player / admin / bot / anon personas; Celery tasks and outbound httpx calls
  are mocked per test with `unittest.mock.patch`

- Tests run against a real PostgreSQL database (configured via `TEST_DATABASE_URL`)
  to avoid the mock/prod divergence that bit us on previous projects

- **[webapp] `POST /api/admin/settings/bot/test-notify`** — new admin endpoint
  that forwards an `event_type: "test"` event to the bot's `/notify` endpoint for a
  given guild ID and channel ID; returns `{"ok": true}` or `{"ok": false, "error": "…"}`

- **[bot] `_handle_test` in `notifications.py`** — posts a "Quest Board is connected"
  confirmation embed to the target channel

- **[webapp] Admin → Bot Settings** — "Send test notification" subsection with Server ID
  and Channel ID inputs; button disabled until both fields and the bot URL are filled

- **[webapp] CampaignDetail edit form** — "Send test message" button appears inline
  below the notification channel ID field whenever both guild ID and channel ID are
  non-empty; uses the campaign's current form values so the channel can be verified
  before saving

## [0.10.0] — 2026-03-20

- **Audio upload via shared volume** — bot no longer calls Whisper or LLMs directly;
  it writes per-speaker WAVs to the shared `audio_temp` volume and POSTs the session
  directory path to `POST /api/bot/sessions/{id}/audio`; all transcription and
  summarisation now happen on the backend via a Celery task

- **`process_audio` Celery task** — reads the MP3 from `audio_temp`, transcribes with
  remote Whisper, summarises with configured LLM (Anthropic/OpenAI/Ollama auto-detected
  from endpoint URL), saves transcript + summary to the session, and fires a
  `session_summarised` notification back to the bot; on failure, stores the error and
  notifies the admin panel for manual retry (`max_retries=0`)

- **`cleanup_trashed_audio` Celery Beat task** — runs daily; reads the admin-configurable
  grace period from `app_settings`; permanently deletes MP3 files for sessions past the
  retention window and sets their status to `approved`

- **MP3 file lifecycle managed by the backend** — files are never deleted automatically
  after processing; GMs approve the transcript from SessionDetail, which moves the file
  to a trash state with a configurable grace period (default 7 days); admins can restore
  files from the Recordings console before permanent deletion

- **`AudioProcessingStatus` enum** — `processing / ready / failed / trashed / approved`
  added to the `Session` model along with `audio_file_path`, `audio_processing_error`,
  `audio_trashed_at`, and `audio_trashed_by_id` columns

- **`TranscriptFeedback` model** — party members react 👍/⚠️/❌ to the summary embed;
  votes are stored per `(session_id, user_id)` and visible to the GM before approval

- **Transcript visibility gating** — summary is visible to all campaign members as soon
  as it is ready; full transcript is GM-only (stripped at the `GET /api/sessions/{id}`
  endpoint for non-GMs)

- **[webapp] Bot endpoints** — `POST /api/bot/sessions/{id}/audio`,
  `PUT/DELETE /api/bot/sessions/{id}/transcript-feedback`,
  `POST /api/bot/guilds/{guild_id}/sessions/ask`

- **[webapp] GM session endpoints** — `POST /api/sessions/{id}/audio/approve`,
  `POST /api/sessions/{id}/audio/retry`

- **[webapp] Admin endpoints** — `GET /api/admin/recordings`,
  `POST /api/admin/sessions/{id}/audio/restore`,
  `POST /api/admin/sessions/{id}/audio/retry`,
  `GET/PUT /api/admin/settings/audio-retention`

- **[webapp] `audio_trash_retention_days` app setting** — admin-configurable grace
  period for the trash stage; default 7 days; editable in Admin → Recordings

- **[bot] Recording cog slimmed** — `_process()` now just mixes WAV→MP3 and calls
  `post_audio_file()`; posts an "uploaded" embed instead of a local summary

- **[bot] `session_summarised` notification handler** — new `_handle_session_summarised`
  in `notifications.py`; posts a summary embed with 👍/⚠️/❌ feedback reactions seeded;
  stores message mapping with type `transcript_feedback`

- **[bot] Transcript feedback reactions** — `voting.py` handles `transcript_feedback`
  map type, calling `put_transcript_feedback` / `delete_transcript_feedback`

- **[bot] `/ask` now uses backend LLM** — `SessionsCog.ask` calls
  `api.ask_question(guild_id, question)` instead of running a local Q&A chain

- **[bot] `services/transcription.py`, `services/summarisation.py`, `services/qa.py`
  deleted** — all AI work moved to `webapp/backend/app/services/audio_service.py`

- **[bot] Config simplified** — removed `whisper_mode`, `whisper_api_url`,
  `openai_api_key` (whisper), `summariser_mode`, `ollama_url`, `ollama_model`,
  `anthropic_api_key`; Whisper/LLM config lives entirely in the backend admin panel

- **[webapp] `SessionResponse` schema extended** — new fields `audio_processing_status`,
  `audio_processing_error`, `transcript_feedback_counts` surfaced to the frontend

- **[webapp] `SessionDetail` recording panel** — shows audio status badge, party feedback
  tally (👍/⚠️/❌), Approve/Retry buttons (GM only), summary (all members), and full
  transcript (GM only)

- **[webapp] Admin → Recordings tab** — lists all sessions with audio on disk (status,
  error, trashed-by, deletion deadline) with Restore/Retry actions; audio retention
  setting editable inline

- **Docker** — `beat` service now mounts `audio_temp` volume in both
  `docker-compose.yml` and `docker-compose.prod.yml` so `cleanup_trashed_audio` can
  delete files

- **Alembic migration `a4b5c6d7e8f9`** — creates `audioprocessingstatus` and
  `transcriptrating` enums; adds 5 columns to `sessions`; creates `transcript_feedback`
  table

- **[bot] Session title in confirmed and reminder embeds** — `_handle_confirmed`
  and `_handle_reminder` now read `title` and `campaign_name` from the notify
  payload's `extra` field; embed titles include the session name and footers
  show the campaign name without a redundant API round-trip

- **[bot] `session_completed` event handler** — new `_handle_session_completed`
  in `notifications.py`; posts a grey "Session Complete" embed; if no summary
  exists yet, the embed prompts the GM to run `/record`

- **[bot] `/unlink` now calls the API directly** — uses
  `DELETE /api/bot/platform-links/discord/{id}` instead of redirecting to the
  web profile; confirms success or "not linked" via ephemeral reply

- **[bot] `SessionTimeslotsResponse` gains `title` and `description`** —
  `api_client.py` now captures these fields from the timeslots endpoint so
  future cog code can use them without silent data loss

- **[bot] `QuestBoardClient.delete_platform_link`** — new async method wrapping
  `DELETE /api/bot/platform-links/discord/{id}`; returns `False` on 404

- **`docs/questboard-improvements.md`** — all previously tracked items are
  now implemented; file retains the entry template for future additions

- **Unified Dockerfile** — single root `Dockerfile` with named targets (`backend-dev`,
  `backend-prod`, `frontend-dev`, `frontend-builder`, `frontend-prod`, `bot-dev`,
  `bot-prod`); per-component Dockerfiles removed

- **Docker Compose** — root `docker-compose.yml` now covers the full stack (webapp +
  bot); fixed legacy pre-consolidation build context paths (`./backend` → `./webapp/backend`
  etc.); `docker-compose.prod.yml` updated to match; `docker-compose.override.yml`
  adds bot port binding for development; `docker-compose_monorepo.yml` removed

- **`bot/bot/` renamed to `bot/questboard_bot/`** — eliminates the confusing nested
  package; all internal imports updated; entry point is now
  `python -m questboard_bot.main`

- **Single `.env.example`** — root file now covers both webapp and bot env vars;
  `bot/.env.example` removed

- **Single `.gitignore`** — root file is now canonical; missing patterns from the
  bot's gitignore merged in (audio files, private keys, transcripts, secrets);
  `bot/.gitignore` removed

- **Single `.pre-commit-config.yaml`** — merged general file hygiene hooks from the
  bot's config; `pip-audit` now runs for both `webapp/backend/requirements.txt` and
  `bot/requirements.txt`; `bot/.pre-commit-config.yaml` removed

- **Unified README** — root `README.md` rewritten to cover both the webapp and the
  Discord bot (setup, configuration, Discord Developer Portal walkthrough, recording
  pipeline, troubleshooting); `bot/README.md` removed

- **Unified CHANGELOG** — bot changelog folded into root `CHANGELOG.md` with
  `[webapp]`/`[bot]` component tags; `bot/CHANGELOG.md` removed

- **Docs consolidated** — `bot/docs/questboard-improvements.md` removed (superseded
  by `docs/questboard-improvements.md`); `bot/BotBuildPlan.md` moved to
  `docs/BotBuildPlan.md`; `quest-board-plan.md` moved to `docs/quest-board-plan.md`

- **`bot/.claude/settings.local.json` untracked** — removed from version control;
  covered by the root `.gitignore`

- **CLAUDE.md files updated** — root, `bot/`, and `webapp/` CLAUDE.md files updated
  to reflect new paths, package name, and unified Dockerfile

## [bot-0.9.0] — 2026-03-14

Session commands and campaign Q&A. All four slash commands are implemented
bot-side; `/next`, `/recap`, and `/note` require the Quest Board v0.9.0
backend endpoints; `/ask` requires the v0.10.0 endpoint. Until those are
deployed the commands return a clear error rather than crashing.

### Added

- **[bot] `bot/cogs/sessions.py`** — new cog with four slash commands:
  - **`/next`** — fetches the next confirmed session for the guild via
    `GET /api/bot/guilds/{guild_id}/next-session` and posts a green embed
    with `<t:{ts}:F>` / `<t:{ts}:R>` countdown; graceful 404 handling
  - **`/recap <session_id>`** — fetches summary and GM notes via
    `GET /api/bot/sessions/{session_id}/summary`; shows summary as embed
    description, GM notes as a field, or a prompt to use `/record start`
    if neither is present yet
  - **`/note <text> [session_id]`** — verifies the user is linked,
    auto-resolves to the next upcoming session if no session_id is given,
    calls `POST /api/bot/sessions/{session_id}/notes`; all responses
    ephemeral (notes are private)
  - **`/ask <question>`** — fetches up to 10 completed sessions with
    summaries, passes them to `services/qa.answer_question`, and posts
    the answer as an embed; footer shows how many sessions were searched

- **[bot] `bot/services/qa.py`** — campaign Q&A service:
  - `answer_question(question, sessions, campaign_name, game_system, settings)`
  - Reuses the same Ollama / Anthropic / OpenAI backends and mode selection
    as `summarisation.py`; no new config required
  - System prompt instructs the LLM to answer only from provided summaries
    and say clearly when it lacks information

### Changed

- **[bot] `bot/api_client.py`** — four new response models and async methods:
  - `NextSessionResponse` + `get_next_session(guild_id)`
  - `SessionSummaryResponse` + `get_session_summary(session_id)`
  - `post_session_note(session_id, discord_user_id, note)`
  - `SessionHistoryItem` + `get_session_history(guild_id, limit=10)`

---

## [bot-0.8.0] — 2026-03-14

Attendance RSVP. Session-confirmed embeds now include ✅ / ❌ reactions so
players can indicate attendance directly from Discord.

### Changed

- **[bot] `bot/cogs/notifications.py`** — `_handle_confirmed` adds ✅/❌
  reactions and stores the message→session mapping with `type: "attendance"`
- **[bot] `bot/cogs/voting.py`** — `_handle_reaction` reads `mapping["type"]`
  and branches between attendance and vote reaction handling

---

## [webapp-0.3.3] — 2026-03-15

### Added

- **[webapp] Light / dark theme** — the theme toggle now actually works. All
  pages and components use Tailwind `dark:` variants so the UI switches cleanly
  between a light palette and the existing dark palette. Preference persisted in
  `localStorage`; new visitors default to dark mode.

---

## [webapp-0.3.2] — 2026-03-15

### Added

- **[webapp] Campaign Wiki** — GM-editable lore entries (locations, factions,
  NPCs, items, events, and "other") attached to a campaign; all members can
  read, only GMs can create/edit/delete. Entries are filterable by type and
  expand inline to show body text. Linked from CampaignDetail.

### Migration

Run `alembic upgrade head` to apply migration `930af97f5798` which adds the
`lore_entries` table.

---

## [webapp-0.3.1] — 2026-03-15

### Added

- **[webapp] Post-session recap emails** — when the Discord bot uploads a
  transcript, an AI-generated summary email is sent to session attendees who
  have opted in. Two independent opt-ins required: `recap_email_enabled` on the
  campaign (GM-controlled) and `recap_email_opt_in` on the user (in Profile).
- **[webapp] Character sheet storage** — `character_sheet_url` and
  `character_sheet_notes` fields on campaign members; editable inline in the
  member list.
- **[webapp] `docs/ENHANCEMENTS.md`** — backlog of deferred features.

### Migration

Run `alembic upgrade head` to apply migration `98520cae8a4b` which adds
`character_sheet_url`, `character_sheet_notes`, `recap_email_enabled`, and
`recap_email_opt_in`.

---

## [webapp-0.3.0] — 2026-03-15

### Added

- **[webapp] Campaign Analytics Dashboard** — `GET /api/campaigns/{id}/analytics`
  returns session counts by status, average gap between sessions, sessions in the
  last 30 days, and per-member attendance and vote-participation rates.
- **[webapp] `/campaigns/:id/analytics` page** — stat cards and member table
  with colour-coded attendance and vote-participation percentages.

---

## [bot-0.7.0] — 2026-03-14

Polish and hardening. Remote settings, pre-commit security hooks.

### Added

- **[bot] Pre-commit hooks** — trailing-whitespace, end-of-file-fixer,
  check-yaml, check-added-large-files, check-merge-conflict,
  detect-private-key, and `pip-audit` on every `requirements.txt` change.

### Changed

- **[bot] `bot/main.py`** — `on_ready` now calls `_apply_remote_settings`,
  which fetches `GET /api/bot/settings` from Quest Board and applies
  admin-configured Whisper/LLM endpoints, models, and API keys on top of
  env-var defaults.

---

## [bot-0.6.0] — 2026-03-14

Voice recording, transcription, and summarisation pipeline.

### Added

- **[bot] `bot/cogs/recording.py`** — `/record start <session_id>` and
  `/record stop`; full voice pipeline: WaveSink → FFmpeg MP3 mix →
  Whisper transcription → LLM summarisation → Quest Board upload → embed
- **[bot] `bot/utils/audio.py`** — `mix_to_mp3` FFmpeg wrapper
- **[bot] `bot/services/transcription.py`** — Whisper local and OpenAI API modes
- **[bot] `bot/services/summarisation.py`** — Ollama, Anthropic, and OpenAI modes

---

## [bot-0.5.0] — 2026-03-14

Reaction voting.

### Changed

- **[bot] `bot/cogs/voting.py`** — full implementation: `on_raw_reaction_add`
  records `availability="yes"`, `on_raw_reaction_remove` records `availability="no"`;
  resolves emoji position to `slot_id` via Redis-backed message mapping.

---

## [bot-0.4.0] — 2026-03-14

Discord account linking.

### Changed

- **[bot] `bot/cogs/linking.py`** — full `/link` implementation: generates a
  one-time token, registers it in Quest Board Redis, sends a DM, polls for
  confirmation, and sends a success or expiry DM.

---

## [webapp-0.2.1] — 2026-03-15

### Fixed

- **[webapp]** Profile page now shows a success banner when redirected back
  from the Discord account linking flow.

---

## [webapp-0.2.0] — 2026-03-15

App-side changes required by the v0.2.0 Discord bot integration.

### Added

- **[webapp] `guild_id` / `notification_channel_id` on campaigns** — two new
  nullable Text columns; editable in campaign settings
- **[webapp] Bot-routing for Celery tasks** — confirmed and reminder tasks POST
  to the bot's `/notify` endpoint when a campaign has `guild_id` set
- **[webapp] `send_session_proposed`** — fires when a vote-mode session is
  created on a bot-connected campaign
- **[webapp] `send_session_cancelled`** — fires when any session is cancelled
- **[webapp] Discord account linking token flow** — Redis helpers +
  `GET /auth/link?token=<token>` endpoint
- **[webapp] Bot API — 5 new endpoints** (all require `X-Bot-Key`):
  `GET /bot/sessions/{id}/timeslots`, `GET /bot/platform-links/{platform}/{id}`,
  `GET /bot/link-status/{token}`, `GET /bot/settings`,
  `POST /bot/linking-tokens`
- **[webapp] `QUESTBOARD_BOT_URL` and `BOT_API_KEY` env vars**

### Fixed

- **[webapp]** `send_session_confirmed` task signature positional argument mismatch

---

## [bot-0.3.0] — 2026-03-15

Bot-driven Discord notifications.

### Added

- **[bot] `bot/cogs/notifications.py`** — full implementation: routes
  `session_proposed`, `session_confirmed`, `session_reminder`,
  `session_cancelled`, and `vote_update` events to rich Discord embeds.

---

## [bot-0.2.0] — 2026-03-15

Aligns the API client with Quest Board v0.2.0 bot endpoints.

### Changed

- **[bot] `bot/api_client.py`** — `BotSettingsResponse` updated to match the
  actual shape returned by `GET /api/bot/settings`.

---

## [webapp-0.1.1] — 2026-03-14

### Added

- **[webapp]** Apple Calendar (`webcal://`) link on confirmed sessions
- **[webapp]** Dependency update configuration for Python, JavaScript, and CI

### Fixed

- **[webapp]** `release.yml`: tag name was not stripped of leading `v` before
  changelog lookup
- **[webapp]** Milestone PATCH endpoint now uses `exclude_unset=True`

---

## [webapp-0.1.0 / bot-0.1.0] — 2026-03-14

Initial release of both components.

### webapp — v1.0 Core Scheduling

- OIDC authentication (Authentik, Keycloak, Google, etc.)
- Campaign management (create, join, edit, delete; GM and player roles)
- Three scheduling modes: vote / direct / tentative
- Vote notifications (each_vote / all_voted modes) with auto-close
- Session time picker (custom 12-hour / 15-min / AM-PM component)
- Calendar exports (.ics, Google Calendar, Apple Calendar)
- Session status auto-complete (Celery Beat every 5 min)
- Session notes (private + GM public, per-session)
- Campaign journal
- Attendance tracking
- Configurable reminders (up to 3 per campaign, value + unit)
- Per-campaign Discord webhook with global fallback
- User profiles (display name, timezone, character names)
- Admin panel (user management, SMTP and webhook config)
- Dark / light theme toggle (dark default)
- Next-session countdown on campaign cards

### webapp — v2.0 App-Side Foundations

- Platform links (`platform_links` table; Profile "Connected Accounts" section)
- Bot API key generation; `require_bot_auth` FastAPI dependency
- Bot settings admin tab (Discord bot token, Whisper/LLM config)
- Bot API router (`/api/bot/`) with 5 endpoints
- Transcript and summary display in SessionDetail
- Campaign milestones (GM create/edit/delete)

### bot — Initial Scaffold

- Project structure: `questboard_bot/` package with main.py, config.py, api_client.py, cogs/, services/, utils/
- Discord client + aiohttp HTTP server (`POST /notify`, `GET /health`)
- Typed async API client for all Quest Board bot endpoints
- Stub cogs: notifications, linking, voting, recording
- Dockerfile, requirements.txt, requirements.in, requirements-dev.txt

---

[Unreleased]: https://git.rhoving.com/rbrooks/Quest-Board/compare/v0.3.3...main
