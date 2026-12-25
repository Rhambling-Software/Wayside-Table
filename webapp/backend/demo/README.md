# The dev demo campaign seed (#821)

One rich, invented campaign, **The Amberwake Accord** (the prototype's fiction), is written into the **dev**
database so the redesign can be reviewed against data that looks like a real table's. It has 21 played
hour-long sessions with transcripts, recaps and events, upcoming sessions in every state, loot, gold, XP,
quests, 106 wiki pages (as they're written), the shelf, the bell, invites and the rest. The owner's own
dev account is one of the 8 players.

Alongside it, a small second campaign, **The Tuesday Tide**, which the owner's account **owns** and plays in
(D93: a player-owner sees Settings with only Ownership, and Archive, export & delete).

There's also **The Amberwake Accord (GM copy)** (#951): the whole of The Amberwake Accord again, row for row, with two
seats swapped. **The owner's account owns and runs it**, in Dana's GM seat, and **Dana plays the owner's
character** in the owner's player seat. Everything the GM did in Amberwake (confirmed and canceled sessions,
approvals, reveals, prep sheets, the shelf, GM notes, the wiki's GM-side authorship, bot tests, the house rules
pack…) is the owner's in the copy; everything the owner's seat did (RSVPs, notes, loot, XP, the downtime entry,
the map note, "shown to you by name") is Dana's. It exists so every GM-only surface can be reviewed with Amberwake's data, which Dana's invented account could never sign in to see. Those surfaces are the table board, prep, Planning and History, the GM's Review of a played session, the wiki's GM views, drafts, health, suggestions and trash, taking a handout back, discussion moderation and the safety queue, bot tests, and Settings. The same code writes it as the original (`engine.Variant`), under its own ids, so the two never share a row.

Two thin campaigns exist only for Admin's own pages (#879, D145): **The Salt Crown** (archived) and **Brinewatch**
(a one-shot, in the trash). An invented person, Rook Tallis, owns and runs both and hasn't signed in since. Without them, Admin's
Campaigns, Users, Recording & retention, Instance health, the audit log and Content notices have only
Amberwake and the Tuesday Tide to show, and neither is archived, in the trash, stale-owned or has a failed recording.
Nobody plays these two tables, and neither has a wiki, shelf, quests or discussions.

One more thin campaign covers the second sheet definition (lane 11, #737, D248): **Hollow & Ash**, the prototype's D&D 5e
table. Tomás runs it, and **the owner's account plays Tam Ridley**, the drawing's 5e sheet. It has 5
characters with their pages and sheets, 2 blocks and the SRD 5.2.1 mini pack, and no sessions, shelf, quests or
discussions. Every campaign above plays Pathfinder 2e, so without it the 5e sheet would have nothing to show.

Everything is fiction. The invented people have `@demo.invalid` addresses and the `demo-seed` issuer, so none
of them can sign in. No audio exists anywhere.

| File | What |
|---|---|
| `seed.py` | The CLI: `python -m demo.seed`. |
| `engine.py` | Writes every row, through the ORM, in foreign-key order. |
| `engine_wiki.py` | The same, for lane 8's wiki (parties, quests, handouts, maps, the feed) and lane 10's bot tests; a mixin of `engine.Builder`. |
| `engine_sheets.py` | Lane 11's character sheets and stat blocks, and Hollow & Ash; a mixin of `engine.Builder`. Unlike the rest, it makes every sheet **through the sheet services** the routes call (below). |
| `sheets.py` | What each sheet holds, and the saves that got it there: the structured half of the bible for sheets. |
| `world.py` | The structured half of the bible: cast, sessions and their states, loot, gold, XP, quests, NPC cards, milestones, arcs, storyline, shelf, invites, notifications. |
| `content/` | The writers' files: `wiki/<slug>.md`, `sessions/session-NN.md`. See `CONTENT.md`. |
| `filler.py` | Expands a 25–40 line scene script into an hour of table talk, deterministically. |
| `tripwires.py` | Makes every door out of the process raise while the seed runs. |
| `bible.py` | Regenerates the session and wiki lists in `BIBLE.md` from `world.py`. |
| `packs/` | Sample content packs for the owner to import by hand (below). |
| `BIBLE.md`, `CONTENT.md` | The fiction, and the file formats, for writers. |

It lives outside `app/`, and the root `.dockerignore` excludes it, so it's **never in an image**. On dev, it's
bind-mounted into a one-off backend container.

## Running it on dev

Back up the dev database first (Admin → Backups, or `make backup`). Then, from the repo on the dev host
(`/home/claude/projects/Quest-Board`), with the stack up:

```sh
docker compose run --rm --no-deps \
  -v "$PWD/webapp/backend/demo:/app/demo:ro" \
  backend python -m demo.seed --member-user-id <your-user-uuid>
```

- `backend` is the production-safe default service (`backend-prod`, `WORKDIR /app`, `.env` for the database);
  `--no-deps` uses the running database rather than starting anything.
- Your user id: Admin → Users, or `docker compose exec db psql -U questboard -c "select id, email from users"`.
- `--reset` deletes every demo campaign (the GM copy too) and the invented people, then rebuilds them. Re-run with `--reset` to
  move the calendar: dates are relative to the run, so upcoming sessions are upcoming again and the most
  recent session is back inside the 36-hour star-and-wish window.
- `--dry-run` builds everything in a transaction and rolls it back, printing what it would have written.
- Without `--reset`, if the campaign exists it says so and exits 0.

The run prints the rows it wrote per table, the tripwires armed (and attempts: always 0), and the wiki articles
and session scripts still to write.

### What it touches, and what it never does

- It writes six campaigns and twelve invented people. It **reads** your user row to check it exists and **never
  modifies it** (name, pronouns, timezone, availability, preferences). For you it adds only memberships, a
  character in Amberwake, the Tuesday Tide and Hollow & Ash, and campaign-scoped rows about you: RSVPs,
  attendance, notes, loot you hold, XP, notifications addressed to you, your character's wiki page, and the
  Tuesday campaign's ownership; lane 8's: a downtime entry, two wiki suggestions, a note on the map, notes on a
  quest and a handout, and a handout, an objective and a page shown to you by name; and lane 11's: the sheets of
  your two characters (Hollis, Tam), and the saves on them written as yours.
- **It makes you the GM and owner of the GM copy** (#951). There, the rows above that are about your seat are
  Dana's instead, and every row Dana wrote as Amberwake's GM is written as yours: sessions you made, confirmed,
  canceled and approved, the shelf and its reveals, prep sheets and Workbench runs, GM notes, wiki pages,
  versions and drafts, handout reveals, map drawings, downtime approvals, invites and ownership offers, the
  house rules pack (its import affirmation names you), bot tests, and the copy's audit trail. Its bell is a
  GM's: transcript to review, recording that failed, wiki suggestions, a member joined, an ownership answer,
  a new question and rumour, "something is waiting" in safety, and two the original has no row for — **the
  session short of players** and **the recording about to be deleted** (D151). Dana's player seat gets what
  your seat has in Amberwake (confirmed, "are you in?", the vote…), addressed to her invented account.
- It never reads, writes or joins any other user or campaign. `--reset` refuses if an invented person has been
  added to a real campaign since.
- **Brinewatch sits in the trash, and the nightly purge beat is real.** `campaign.trash_purged` permanently
  deletes a campaign once its retention window elapses, and Brinewatch's `deleted_at` is only days old — well
  inside the default window on a run day, but the campaign, its one session and its members do go for good if
  the seed is never re-run before the window closes. That is an ordinary database write, exactly what the beat
  would do to a real trashed campaign; `--reset` writes Brinewatch back the same way it moves every other date
  forward.
- **`content_notices` has no foreign key to a campaign** (a notice must outlive whatever it names — see the
  model's own docstring), so it is the one table a campaign's cascade delete never reaches. `delete_demo` deletes
  the seed's four notices by their own ids for that reason; nothing about that changes what a real notice's
  lifecycle looks like.
- **Nothing outbound.** SMTP, the bot (its HTTP client, the `qb:bot:events` stream, Redis), Celery
  (`apply_async`, `delay`, `send_task`) and every HTTP client (the AI, Whisper, webhooks) raise while it runs.
  It calls no service that notifies; the only app code it calls is pure (`series_service`'s date helpers,
  `audio_service.render_transcript_from_rows`) — and, for lane 11's sheets, the sheet services themselves
  (`sheet_service.create_sheet`, `patch_sheet`, `apply_resources`, `convert_legacy_page`, `make_sheet`,
  `sheet_reveal.show`, and wave B's `sheet_creation.start` and `roll` and `sheet_levelup.apply`), which write
  rows and nothing else. A seeded roll's dice are the seed's own: the server rolls them through the service's
  injectable RNG, so a rebuild keeps the same dice. Show the table would also post a live reveal to the
  players while a session is being played (D206); the seed refuses to run it on a campaign with one in progress,
  and the two campaigns with sheets have none.
- **Sheets keep stable ids anyway.** The sheet services mint random ids; while the seed writes sheets it gives
  each sheet the id of its page, each version the id of its sheet and number, and each entry row its place in the
  sheet (`engine_sheets.stable_sheet_ids`), so `--reset` writes the same rows; a character still being started
  has no page to be named after and is named by the seed, as are a kept roll and a level's milestone. The
  histories are dated over the campaign (each save moved to its moment after it is made).
- **A character left half-made is cleared after 30 days**, by the product (D249), counted from the seed's
  "two evenings ago". On a dev server seeded more than four weeks back, "Carry on with …" has gone from
  Members: `--reset` puts it back.
- **Nothing outbound afterwards either**, as far as the live beat tasks go: the campaigns have no Discord guild,
  channel or webhook; every future confirmed session already has its reminder rows marked sent (so the reminder
  poller never falls back to an instance webhook) and the at-risk session its warning; retention is "keep
  indefinitely"; the weekly series is complete (`count` reached), so it materialises nothing new; no session is
  left `processing`; the invented people have every external notification channel explicitly off.
- **Discussions and Table rules & safety are rows, not events.** No discussion or safety service runs, so
  nobody is told of a thread, a reply or a submission: the bell rows above are written directly, and no
  delivery is queued for any of them. Neither feature has a beat task that could send anything later.
- **The session being played changes by itself.** The Tuesday Tide's Session 4 is in progress with no end
  time, so the lifecycle poller marks it played eight hours after it started. That is a database write and
  nothing more: the campaign has no Discord, so the poller's "session completed" notice is never sent, and it
  has no shelf cards whose notes would be harvested. `--reset` puts it back in progress.
- **Nothing is recording.** No recording status is written to Redis, so Table mode's bar and the session
  page's recording panel say "Not recording" for the session in progress, and nothing appears live.
- **Nothing is drafted.** No Workbench run is queued, so nothing reaches the model: every run is written
  finished or failed, and none is `pending` (nothing would ever finish it, and it would say "Writing…" for
  ever). History's daily sweep takes the one that "clears in 3 days" when its time comes, which is a database
  delete and nothing more; `--reset` writes it again.
- **The GM pages show to your account in the GM copy only.** Prep sheets, Planning and Generation history are
  the GMs' (P7), and you are a player in The Amberwake Accord (and in The Tuesday Tide, which you own and Dana
  runs), so there they do not show — as expected. **The bot tests are the same** (lane 10, D124): a test run is
  the GMs' only. Open **The Amberwake Accord (GM copy)** to see all of them, with the same data (#951).
- **It writes files, on the media volume, and only its own.** Page pictures, handouts (a PNG, a four-page PDF,
  text), map images and their tiles — 76 files for Amberwake and the same 76 again, in its own folder, for the
  GM copy; all drawn at seed time with Pillow — go under `media/private/campaigns/<a demo campaign>/`, the private store nginx never serves directly (#894, #927).
  They are written only **after** the database commit, so a failed run or `--dry-run` writes none; each run
  first removes the demo campaigns' own directories (and nothing else: `write_media` refuses any other
  path), so `--reset` leaves nothing behind. The `backend` service already mounts the media volume at
  `/app/media`, so the command above needs nothing extra.
- **Maps are tiled here, not by the worker.** Celery is tripwired, so the seed calls the tiling task's own
  function (`app.tasks.map_tiles.cut_tiles`) directly: every map with an image is `ready`. One map, *The
  Sallow Reach survey*, is `failed` with no image ("No image was uploaded for this map.") — the state the map
  page tells a GM about plainly.
- **Reveals and bot tests stay quiet afterwards.** Handout reveals carry no Discord targets or message ids,
  so taking one back asks the bot for nothing (the campaigns have no guild in any case). Every bot test is
  finished, kept, and its audio already deleted, with no directory under `audio_temp/tests/`, so the
  stale-test sweep has nothing to settle, forget or delete.
- **A second trashed wiki page is "going soon"**: deleted 28 days before the run, inside the default 30-day
  trash window. The nightly purge deletes it for real if the seed is not re-run; `--reset` writes it back.
- The invented people appear in admin user lists and member search on dev. That is the price of a realistic
  campaign; `--reset` removes them with it.

## Coverage

Every feature with a model, and what the seed writes for it. Counts are with every article and script
written; rows that come from scripts or articles grow as writers add them. **Counts are The Amberwake
Accord's**: the GM copy (#951) has every one of its rows again (bar two more bell rows), so a table's total
across the database is about twice what is written here for Amberwake's own rows.

### Seeded

| Feature | Model(s) | Seeded |
|---|---|---|
| Campaigns | `campaigns` | 6: The Amberwake Accord (Dana owns and runs it; you play), **The Amberwake Accord (GM copy)** (you own and run it; Dana plays your character, #951), The Tuesday Tide (you own it and play; Dana and Priya co-run it), and two thin ones purely for Admin's own pages (#879, D145) — **The Salt Crown**, archived, and **Brinewatch**, a one-shot in the trash; and **Hollow & Ash** (lane 11, D248), the thin D&D 5e table Tomás runs, where you play Tam Ridley |
| Members and roles | `campaign_members` | 36: 1 GM + 8 players, and the same in the GM copy with you and Dana swapped; 2 GMs + 3 players (Priya co-runs the Tuesday Tide too); the Salt Crown's 1 GM + 3 players; Brinewatch's 1 GM + 2 players; Hollow & Ash's 1 GM (Tomás) + 5 players (you too) |
| The GM copy (#951) | every Amberwake table | The Amberwake Accord again, row for row under its own ids (`engine.Variant`: salted `did` keys), its files in its own media folder. **You**: owner and GM, credited with everything Dana did as GM. **Dana**: a player, holding your character (Hollis) and everything your seat did; the `:::for` block for Hollis reads for her, and for you as GM. Its bell adds a GM's **session short of players** and **recording about to be deleted** (D151). Not mirrored: the Tuesday Tide's share of lanes 6 and 8 (its sheet, party, suggestions), and the two Admin audit events that name Amberwake's pack |
| Characters | `campaign_characters` | 17, including a **retired** one (Brother Aldous Penn, inactive) and a second character for the same player; Hollow & Ash's five, each with a page (you play Tam Ridley) |
| Character pins (#422) | `session_character_overrides` | 13: Aldous pinned for Sessions 1–15 |
| Invented people | `users` | 12 (GM, 7 players, a former player, 2 applicants, and Rook Tallis); pronouns, timezones. Every one has `last_login_at` NULL except Rook (below); Saoirse's account is a week old rather than the usual thirty days, so Users has one row that never signed in *and* joined recently |
| Weekly availability, time away | `user_weekly_availability`, `user_absences` | 23 windows, 5 absences, placed so the vote shows clash names |
| Sessions: played | `sessions` | **21 played**, hour-long (60 min, transcripts 0–3600 s), weekly into the past, numbered (D86) |
| … after-states | `sessions` | approved with audio deleted (18); **awaiting the GM's review** (23: transcribed, summary draft, answers from the table, pending corrections, wiki suggestions, attendance proposals, an unmatched speaker); audio still **in the trash** (22); **rewritten after corrections** (2); erasure notes (1–6) |
| Sessions: canceled past | `sessions` | 2 (5, 9) with reasons (D101) |
| Sessions: upcoming | `sessions` | confirmed (24, reinstated after a cancellation, D101); confirmed **at risk below quorum** (25); **vote** (26); **pencilled in** with soft answers (27); **canceled with a reason and notes to move** (28) |
| Admin's own surfaces (#879, D145) | `campaigns`, `campaign_members`, `sessions`, `session_usage`, `audit_logs`, `content_packs`, `reference_entries`, `content_notices` | The Salt Crown (archived) and Brinewatch (a one-shot, in the trash), both owned and GM'd by Rook Tallis, who has not signed in since. 6 played sessions on the Salt Crown, 3 of them with transcripts **older than 12 months** (for the retention cap-confirm to name) and the transcript side kept **"for good"** as a campaign override; the latest session's audio is **failed** ("The transcriber answered with an error: model not loaded"), with a `session_usage` row **failed after 2 tries**. The hosted-rate dollar estimate is on neither table: it sits on The Tuesday Tide's latest played session, because AI usage & speed shows only the last 30 days. A second, small campaign pack (Salt Crown marginalia, 2 entries) is **disabled** after a content notice named it. 9 more `audit_logs` events (archived, trashed, an ownership reassignment, a member leaving, the pack disable/enable pair, a notice create/update, and a `retention.enforced` row from "the system"), none about Amberwake or the Tuesday Tide. Nobody plays these tables: deliberately no wiki, shelf, quests or discussions for either — they exist only so Admin's own pages (Campaigns, Users, Recording & retention, Instance health, the audit log, Content notices) have more than one live row, not to be reviewed as campaigns in their own right |
| Sessions: being played (D116) | `sessions.status`, `sessions.started_at` | 1: The Tuesday Tide's Session 4, **in progress** since 40 minutes before the run, `started_at` three minutes after its time and no end time; and Session 23's `started_at`, six minutes late, which its quick-note stamps count from |
| The recording start window (D123) | `campaigns.recording_start_window_minutes` | The Amberwake Accord's is **45** minutes; The Tuesday Tide keeps the default 30 |
| Weekly series | `session_series` | 1, weekly, 8 occurrences: Sessions 18–25 were made by it |
| Time slots, votes | `time_slots`, `votes` | 35 slots; 32 votes on Session 26's four evenings: a tie on the first two, clashes from time away, and **your vote left open** |
| RSVPs, attendance | `session_attendance` | 202: who was there for every played session, RSVPs (yes/maybe/no) on upcoming ones; **yours left open** on 24 and 25 |
| Attendance proposals | `attendance_proposals` | 7 on Session 23 (spoke, in channel but silent) |
| Reminders sent, at-risk warned | `session_reminders_sent`, `session_at_risk_notified` | 6 and 1 (written so the live pollers stay quiet) |
| Transcripts | `transcript_segments`, `sessions.transcript` | ~330 per scripted session, per speaker, attributed; 997 for 3 scripts |
| Events (beats) and runs | `summarisation_runs`, `session_beats` | per scripted session: a run and 10–12 events of several kinds, a `table_admin` one, one that **failed verification**, repairs; Session 2 has a **recomposed** run with struck, rewritten, relabelled and emphasised events |
| Corrections waiting (D31) | `session_pending_corrections` | 3 on Session 23: strike, rewrite, relabel |
| Summaries and versions | `session_summary_versions` | every played session; pipeline, GM edit, and Session 2's rewrite "after two corrections"; summaries cite transcript times through their events (D104) |
| Highlights | `session_highlights` | quotes (players' and the GM's) and moments, approved and awaiting approval, one GM-edited |
| Star and wish | `session_feedback` | 82: signed, unsigned, "not this time"; **none from you on Session 23**, which is inside the 36-hour window so you see the prompt |
| "Does this look right?" | `transcript_feedback` | 15: accurate / issues / wrong; **none from you on Session 23** |
| Notes (D97, D98, D106) | `session_notes`, `session_note_versions` | 91 notes, 73 versions: players' private notes (yours too), the table note with history, the GM-only note |
| The quick note (IS-381, D112) | `session_notes` (the GMs'), `session_note_versions.source = quick_note` | Session 23's GMs' note ends with 5 lines from Table mode: 4 stamped with the time into the recording (`[0:12:40] …`, all inside its hour) and 1 written before the recording started, unstamped; one `quick_note` version |
| Usage | `session_usage` | 1 per scripted session (self-hosted compute time), plus the Salt Crown's **failed after 2 tries** (#879, D145) and a **hosted-rate dollar estimate** on the Tuesday Tide's latest played session (inside the 30-day usage window); and 5 bot-test rows (below) |
| Loot | `loot_entries` | 35: weapons, armor, consumables, treasure and **custom/homebrew** (5+ each), held by a character (yours too), the pool, **an NPC** (the amber brooch, sold to Jory Callander) and **a place** (the Accord-year coins, behind the Drowned Lantern's charter) (IS-120); 5 with their own page (IS-119); **the unidentified ring** (IS-122: players read "A tarnished silver ring"); one deleted |
| Who has had it (IS-121) | `loot_custody` | 9 on 5 items: found, given, taken, sold; to the pool, a character, an NPC and a place |
| Parties (D168) | `parties`, `party_members` | 4: **The Lowmoor Irregulars** (the main party, its own page, **home base** Lowmoor) and **The Tuesday Watch** on the Amberwake Accord, the Tuesday Tide's one, and Hollow & Ash's (The Kiln Street lot). 19 spans: everyone in play (yours too), **retired** (Aldous, Session 15), **swapped** (Hesper, to the Tuesday Watch at Session 7), **died** (Garrow, hireling, at Nobody's Bridge), **left** (Wick, hireling), Pike the **companion** (Wren's), Sim Ashgrove hired at Session 21; each with its session and place |
| Reputation (IS-088) | `reputation_changes` | 8 across 5 organizations (the Tidewatch Company three times, the ferrymen twice): table, **party-only** and **GM-only** changes, on Pathfinder's seven levels |
| Downtime (IS-218 to IS-221) | `downtime_entries` | 6: approved, one **approved after Dana edited it**, and two pending — **one yours** (Hollis copying the twelfth landing) |
| Gold | `gold_ledger_entries` | 31: income and spend per session, gp and sp, party and member |
| XP | `xp_awards` | 34: party per session, member awards (yours too). A Pathfinder sheet's XP **is** this ledger (D204): every award to the character or their party since the sheet was made, less what its levels have spent (1,800 each). Wren stands at 900 of 1,000, Bastian and Quill at 930, Hollis at 980, and **Ossian at exactly 1,000**, carried there by his own award at Session 23 |
| Quests and rumours | `plot_threads` | 29: 10 completed, 8 in progress, 6 **rumored**, 1 failed, 2 abandoned; visible and hidden; linked to wiki entries and to introducing and resolving sessions. Kept, as a migrated database keeps them until lane 8's clean-up |
| Quests as pages (#925, D242) | `lore_entries` (kind `quest`), `quest_details`, `quest_objectives`, `quest_objective_audience_people`, `lore_personal_notes` | 29 pages, one per thread, in migration `8f6a7b8c9d0e`'s shape (its own `_quest_body`: the notes as a `:::gm` block, then the summary; hidden threads GM-only; a "concerns" link) but with stable ids. Arcs as chapters, **5 main**, **givers** (9) and **rewards** (10), **3 with the truth in a GM block**, one **"Posted by"** from a confirmed rumour (D196). 32 objectives: done at a session, open, **9 hidden** (GM-only), 2 party-only, **one only you and the GMs read**, 5 noted "Revealed at Session N". Lane 7's rumours now name their quest's page, and a new one about **no quest** waits for Dana (W10). 4 personal notes: on 3 quests (**one yours**) and on your handout |
| NPC cards | `npcs`, `npc_appearances` | 16 and 27 |
| Milestones | `milestones` | 9, across the marks (people, lore, xp, good, loot, map, places); and in Hollow & Ash, **"Tam Ridley reached level 3"**, made by Level up itself (D210) — with no session to sit on, since that campaign has none |
| Arcs | `campaign_arcs` | 6: concluded, active, planned; in the GM's order on Planning (IS-351), which is not the order they were made in; one **soft-deleted** (its Undo would bring it back) |
| Storyline | `campaign_storylines` | 1 per campaign (the model's limit), five chapters |
| Wiki articles | `lore_entries` | **one per written article** (all 106), across 13 kinds; plus the ring, three handout pages, **two trashed** (one **going soon**) and the suggestions below |
| Wiki versions | `lore_entry_versions` | 1–3 earlier versions per article, and **one GM-only change** on Odile Marsh (only inside a GM block), so your History and Recent changes show one fewer change than Dana's |
| Wiki suggestions | `lore_entries` (proposed) | 6 from Session 23: new entries and updates to existing ones |
| Wiki drafts | `lore_entry_drafts` | 5: ready (rephrase, expand backstory, promote), failed, generating |
| Players' suggestions (IS-054) | `lore_entry_drafts` (mode `suggestion`), `campaigns.wiki_edit_mode` | The Tuesday Tide is set to **"Players suggest, I decide"** (the Amberwake Accord keeps "own pages"), so you see the other setting; 5 suggestions waiting for Dana or Priya, each against the page's version, **two yours**, Ines's two and Jun's |
| Aliases, owners, appearances, links | `lore_entry_aliases`, `lore_entry_owners`, `lore_session_appearances`, `lore_relationships` | from the articles; relationships appear as both ends are written |
| GM-only wiki content | blocks in `lore_entries.body` (lane 8), sidebar and timeline visibility | GM notes as a `:::gm` block at the top, a character page's private notes as a `:::for <character>` block at the foot, `gm` and `private` sidebar fields and timeline events on every written article |
| Blocks mid-text (IS-028, IS-127) | `lore_entries.body` | Written in the articles themselves (`CONTENT.md` now allows them, and the validator checks every name): **10 mid-text `:::gm` blocks** (Odile, the ledger, the Drowned Halls, Tamsin, the Tidewright, Jory, Petronella, Mott, the sea wall, Sabine); **5 `:::for` blocks** — **one for Hollis Fenwright, which only you and the GMs read** — and Wren's, Ossian's, Idra's and Quill's; **2 `:::party`** (Lowmoor, the Drowned Lantern) |
| Who sees a page (D166, D167) | `lore_entries.audience_kind`, `lore_entry_audience_people` | Every audience: **5 GM-only pages** (the first survey, the customs-house fire, the great flood of 640, Halvard Crane, Dagny Holm), 29 quest pages' hidden ones too; **2 party-only** (the Lowmoor Irregulars, the twelve landings); **1 for you and Priya** (a marker returned). Mercy Adlam stays the table's: lane 7's "Theories: who is Mercy Adlam?" is a table thread about her page |
| Page pictures (#894) | `lore_entries.image_url` + files | 6, drawn at seed time, stored **privately** (`media/private/campaigns/<id>/lore/<page>/image.png`) and addressed by the authorized route — one on a page of each audience (table, party, chosen, GM-only) |
| Handouts (§3.8, W7, W8, #916) | `lore_attachments`, `shelf_reveals` (`lore_entry_id`, `piece_label`, audiences), `shelf_reveal_audience_people` | 6 handouts, each a file and each shown by a reveal with its session: **an image** (the ledger's map), **a four-page PDF** (the Accord), **a text file shown and taken back** the same night, **a torn letter in three pieces** (the top half to everyone, the middle strip **to Wren alone**, the bottom corner never shown), **one for you alone** (a note left at the chandlery), and **one Priya uploaded** (the wanted poster). 7 reveals. No Discord: no targets, no message ids |
| "Based on …" (IS-068) | `lore_entries.source_reference_entry_id` | the surveyor's warrant, made from the house rules' *Survey warrant* |
| Links and references (IS-033, IS-130 to IS-134) | `lore_links`, `lore_references` | 485 links, indexed from every page's text with the save path's own parser and name index (so "Mentioned in" and Wiki health have something to count), each with the block it sits in; 9 footnotes: 3 web links, a **"decided in"** on the canon answer in lane 7's ledger thread, 3 session moments and 2 rules |
| Recent changes, History (IS-051, D60) | `wiki_events` | 351: made, every saved version, the **two deletions** and **three reveals** |
| The map (§3.9, WIKI-11) | `atlases`, `maps`, `map_markers`, `map_links`, `trail_stops` | 3 atlases: **The Amber Coast** (the coast, then Amberwake), **The Drowned Halls** (their own underground atlas, the party's) and **The Glass Archipelago** (GM-only). 5 maps: four drawn with Pillow and **cut into tiles** (`ready`), and one **failed** with no image. 38 markers, **at least 5 of every kind** (place, quest, note, holding, portal, danger): **your own note** ("just me and Dana"), players' notes, party-only, GM-only, **one revealed** from GM-only, zoom links between the maps. 4 travel links (one GM-only). **The trail**: 21 stops, one per played session, with days on the road |
| Bot tests (D124, D150, #824) | `recording_tests` | 6 on the Amberwake Accord, run by Dana, **all finished and kept**, audio deleted, **no files**: worked (four voices, a transcript, a summary); stopped at recording ("Nobody spoke…", Marcus there and silent); at transcription (60 seconds, no answer); at the summary ("that model isn't loaded"); worked with **someone not linked to Wayside Table**; stopped early. GM-only, so not on your account (O17) |
| What a test spent (D227) | `session_usage.purpose = test`, `recording_test_id` | 5: the four runs that reached the transcriber (succeeded and failed), and **one whose results Dana deleted** — its spend stays, attached to no test |
| Stat blocks (#139) | `lore_entries.stats` | from `## Stats` in npc and creature articles (8): the old block, as a migrated database kept it — and every one converted by the seed as the upgrade converts them (D205, below), so none is left in the old shape |
| Character sheets (lane 11, #737) | `character_sheets`, `character_sheet_versions` | 18 in the Amberwake Accord (and the same 18 in the GM copy) and 8 in Hollow & Ash, all made **through the sheet services** and read back through them in `tests/test_demo_seed.py` (every sheet validates against its definition and reads for its GM, its player and another member). **Pathfinder 2e characters** (7): **Ossian Vale**, Rogue 6, exactly the drawing (AC 23, HP 51 of 68, Fort +12 / Ref +16 / Will +12, Perception +12, Class DC 22, the rapier +13 / 2d6+4 P, Bulk 4.9 — decided in the build, the drawing's 4.6 being corrected), with "Just Priya and the GM" private notes; **Wren Halloway**, Druid 6, the Spells page (prepared primal, slots by rank, cantrips, a focus pool of 2 with 1 left); **Bastian Crowe**, Fighter 6; **Sister Quill**, Cleric 6 (the class typed by hand, L8); **Hollis Fenwright**, yours, Investigator 6, with **Level & XP locked by the GM** (IS-407), **Campaign notes "just you and the GM"** (chosen by you), and a **gone row**: the Signatory's seal, from the Salt Crown marginalia pack, which is disabled (IS-411: its name and last numbers kept); **Brother Aldous Penn**, Monk 4, **retired** and still readable; and **Hesper Doyle**'s old sheet (Wizard 2), typed in by Dana. **Conditions and hurt HP on two**: Wren (41 HP, drained 1 — which takes 6 from her 62 — and stupefied 1) and Bastian (53 of 80, frightened 1); Ossian is hurt too, as drawn. **Blocks** (10): **Odile Marsh**, converted then filled out by Dana to the drawing, at the table's 44 of 58 and frightened 1; **the Drowned Sexton**, **partly shown** to the party (name and traits, AC/saves/HP, strike names: D206); **the Tidewright**, **wholly the GMs'**; **Hesper Doyle, at the Tuesday table**, a GM-only NPC page **projected from Hesper's old sheet** (IS-421); **the tide-wraith**, a **converted legacy block** left as it came out (D205), and five more converted (the Blackfen adder, the fog-drinker, Pike, the reed-stalker and the salt mephit — the table's, as their old blocks were). **Version histories** of 3 to 6 rows on every character and three of the blocks (made or converted, levels, rows added, a GM's lock, Show the table), dated over the campaign. **Hollow & Ash, D&D 5e (SRD 5.2.1)**: **Tam Ridley**, Fighter 3 (Champion), yours, exactly the drawing (AC 18 = chain mail 16 + shield 2, HP 24 of 31 — the rolls decided in the build: 8 and 7 — 2 of 3 Hit Point Dice, proficiency +2, Athletics +5, 900 of 2,700 XP as XP before the sheet, GM-locked; **level 3 reached on the sheet's own Level up** — the d10 rolled a 7 and is kept with the sheet, the sheet as it was at level 2 is a version, and the milestone is in the campaign's history); Wynn Cadell (Rogue 3), Oswin Marl (Cleric 3, prepared spells and slots), Nell Brask (Wizard 3, class and background typed by hand) and Pell Rudd (Ranger 3, half caster); and two blocks: Maren Oake, the watch captain (the GMs'), and the grey hill wolf, partly shown. **Wave B.** **"Level 7 is waiting"** on Ossian's sheet, for Priya and for the GM (Level up and Not yet; the XP row above says how the ledger gets him there), and on nobody else's — Brother Aldous, retired and out of the party, has only his own 30. **A milestone campaign's level, handed over (D255, #1007)**: after those levels Hollow & Ash went over to **levels by milestone** (so its sheets' headers show no XP), and Tomás has said Tam's next level is yours to take: **"Level 4 is waiting"** on Tam Ridley's sheet, with Level up and Not yet, and a row in your bell, "Level 4 is waiting for Tam Ridley"; as Tomás the header reads "Level 4 is waiting for …" with Take it back, and every other character there has his "Let … level up". The mark is not sheet content: Tam's versions are as they were. **Two characters begun and not finished**, each waiting on Members & characters as "Carry on with …" for you and for the GM, with no page yet (D202): **Perrin Loake** in the Amberwake Accord (yours; Dana's in the GM copy, where you see it as GM), an elf rogue chosen from the loaded content, left at Attributes with two of the four free boosts still to place; and **Corwin Hale** in Hollow & Ash, left at Ability scores with **the dice kept**: 4d6 six times, every die shown and the lowest of each struck (15, 14, 15, 12, 12, 8), three of them placed, and no second roll allowed |
| Scenes (#689, D33) | `scenes`, `shelf_cards.scene_id`, `shelf_pins.scene_id` | 6: four the cards are filed in ("The Provost's Door" on **two sessions'** cards, 23's and 24's), one **made in prep and empty** (D126) — made on Session 24's sheet, so Planning says "Made for Session 24" (IS-349) — one **deleted** with a card still filed in it (it reads as Unfiled); 2 pins carry their scene, so a carried card arrives filed |
| The shelf (TABLE-1) | `shelf_cards`, `shelf_pins`, `shelf_reveals` | 23 cards. Session 24's shelf has 17: **two of its plan's secrets** (IS-330, notes named in the plan), the **Survey warrant riding it from a pin** made on Session 23's sheet (P3), lore (3), generated (2), **rules cards from the house rules pack** (4, IS-177: one with its player text written, three without, so Show the table's "nothing here for the players yet" is reachable; one a **rules creature**, the sluice eel, keeping **its own hit points** on the card — 27 of 45, off-guard: D207), **notes written on the shelf** (3, D119: a title and text, text alone, one in the deleted scene) and the GM's older note, and one **taken off** (`removed_at`, D12: restorable, never brought back by a pin). They sit where a GM put them (D37), two **far to the right** (x 1680 and 2480), so the canvas's edge counts and Whole board have something to do. Plus 8 carry-forward pins (open and closed; 3 made on sheets, below) and 6 reveals (one taken back), each from a card on that night's shelf |
| Prep sheets (PREP-1, D38–D40) | `prep_sheets`, `sessions.beat_notes` | 6, one per state: Session 24 **complete** (what the GM wants, three beats, a drafted plan, two secrets on the shelf); 25 **stale** (its beats changed after the plan was drafted, IS-329); 26 **what I want and beats only** ("Nothing drafted yet"); 23 and 21 **played**, kept as the record (D39); The Tuesday Tide's Session 5 **blank**. Session 27 (pencilled in) has **no sheet**, so Planning offers "Start its sheet" |
| What a sheet keeps (D39) | `prep_items` | 14: Generated (read-aloud, random table, Instant NPCs, loot, names), Rules & bestiary (three house rules) and Wiki (two articles); **For later** (IS-352: a names run and a random table) and one moved from For later onto Session 24; one **removed** (its run back in History, clearing 30 days from then); **the old keep-pinned runs** (names, read-aloud, random table) as items, where P4(a)'s migration puts them |
| Pins made on a sheet (D39, P3) | `shelf_pins`, `prep_items.pin_id` | 3: Sim Ashgrove travelling with the party (**sheets only**, open, from Session 23); the Survey warrant (pinned on 23's sheet, **on the shelves from 24**); Wendel Hask (**ended**: carried Sessions 21 to 23). The 5 shelf pins above ride the sheets too |
| Workbench and History (PREP-3) | `generation_results` | 17: names (Names included, IS-343), read-aloud, rumours, random tables, Instant NPCs, loot, arc suggestions, plans. **In a sheet** (and pinned), **For later**, a **replaced** plan (IS-332), one **clearing in 3 days**, one **failed** ("The model took too long."), loose ones made for a sheet and not kept; **none pending**, and no keep-pin (D39) |
| Planning (PREP-4, D41) | the rows above | Sessions ahead in every sheet state (24–27), everything pinned and the pins that ended, the scene library with "Made for Session 24", the arcs in order, For later, and **two arc suggestions** waiting in a run |
| Reference entries | `content_packs`, `reference_entries` | 3 campaign packs — Amberwake house rules (7 entries: rule, condition, action, item, hazard, feat, and a creature with its stats and block fields, D207), the Salt Crown's marginalia (2 entries, **disabled** after a content notice, #879/D145), and lane 11's **mini character packs** (`tests/fixtures/packs/`) as campaign packs: the Pathfinder 2e one on the Amberwake Accord (68 entries, ORC) and the D&D 5e SRD 5.2.1 one on Hollow & Ash (63 entries, CC BY 4.0), which the sheets' rows come from |
| Invites (#643) | `campaign_invites`, `invite_redemptions`, `campaign_join_requests` | 5 invites (**never expires**, D92; active; used up; expired; revoked), 7 redemptions, 2 join requests waiting |
| Ownership offers (#644) | `campaign_ownership_offers` | 5: accepted, declined, canceled, expired, one open |
| The bell (#655) | `notifications` | 32 rows, 13 kinds; **yours**: confirmed, "are you in?" ×2, vote opened, scheduled, canceled, recap ready, calendar invite (6 unread), and 13 older read write-ups, so the owner's bell runs past one page of twenty (#1000); and lane 7's 7 below |
| Discussions (#733, #654) | `discussion_threads`, `discussion_posts` | 15 threads and 51 posts on the Amberwake Accord: questions (open with **2 unread for you**; answered and **made canon** into *The Tidewatch Ledger*; **Dana's question to you, Priya and Tomás**, which is Home's "A question for you"), discussions (table-wide, the party's, **yours with Dana**, Priya's and Tomás's own, the GMs'), rumours on quests (open, **confirmed**, **denied**); about Session 23 (its Talk tab has a count), Session 13, Session 4 and two articles; one **locked**, one **deleted**, one **hidden post**, a **GM note** for GMs only and one for you and Priya, an edited post, and a thread started by Jun, who has left. **You cannot see four**: Priya's and Tomás's own, the GMs', and the deleted one |
| … audiences, follows, reads | `discussion_audience_people`, `discussion_follows`, `discussion_reads` | the chosen people; you follow one thread and have unfollowed one; you are read up to date on all but two, so the Contents says 2 |
| … the bell | `notifications` | yours: 2 replies and "a question for you" (unread), a verdict (read); Dana's: a new question and a new rumour |
| Lines and veils (#121) | `safety_entries` | 3 lines and 3 veils (the drawing's), and 1 line removed |
| Anonymous submissions | `safety_submissions` | 3 waiting: a veil suggestion, a "not sure", and a concern about Session 22 — each with **only a day, and no sender** (the table has no column for one); Dana's one "Something is waiting" bell row, dated to the day |
| Notification settings, mutes | `notification_settings`, `campaign_mutes` | 33 settings (all external channels off, invented people only), 1 mute |
| Audit trail | `audit_logs` | 7 campaign-scoped events on the Amberwake Accord, plus 9 more about the Salt Crown, Brinewatch and their people (#879, D145): archived, trashed, an ownership reassignment, a member leaving, a content-pack disable/enable pair, a content-notice create/update pair, and a `retention.enforced` row from "the system" |
| Title suggestions | `campaigns.next_session_title_suggestions` | 3 |

**Things waiting on you** (the bell and Home's *Needs you*): Session 26's vote, "Are you in?" for Sessions 24
and 25, Session 23's "Does this look right?" and its star and wish, **Dana's question for you** ("What did you
tell the Sallow Reach ferrymen?"), and nine unread bell rows.

**The Tuesday Tide has no discussions and no lines or veils, on purpose**: it is where you see both empty states
("Nothing yet. Ask Dana something…" and "Nothing agreed yet").

### Deliberately not seeded

| Model | Why |
|---|---|
| `platform_links` | A Discord link routes bot actions (DMs, reactions) to an account. The transcripts use obviously fake track ids instead. |
| `campaign_ai_settings` | A campaign-level AI endpoint would send "Try again" and every Workbench tool to it. Dev's instance AI settings apply. |
| `notification_deliveries` | The proof that an email or DM went out. Nothing went out. |
| `unlinked_members`, `unlinked_lore_entry_owners` | Only an import makes them, and they would sit in the GM's queue as "pending assignment". |
| `lore_extract_cache` | A pipeline cache with no surface. |
| `app_settings`, `backup_logs`, `game_systems`, `game_system_schemas`, `sheet_definitions` | Instance-level, not the campaign's. `backup_logs` doubly so: a fake backup history on a real server is a lie an administrator could restore from. The seed reads `game_systems` (pf2e, dnd5e) and the built-in sheet definitions, and writes none of them (the sheet services would self-heal a missing built-in definition, as on any first use; every server already has them from the migration). |
| `shelf_reveal_messages`, `shelf_reveals.discord_message_id` | The bot's own Discord posts and DMs of a reveal (#896). A row is the proof that a message went out, and nothing did: the campaigns have no guild. Seeded, a fake id would also give "take it back" a message to ask the bot to delete. |
| Email tokens | Stateless (signed on the fly); there is nothing to store. |

### Not built yet

The owner asked for these; they have no model, so the seed writes nothing for them. The lane that builds each
one adds it here and to the seed.

| Feature | Lane | Issue |
|---|---|---|
| The in-world calendar and dates | lane 8, The wiki | #734 |
| Plan and billing | later | #642 |

### Deferred by decision

Drawn in lane 5 (#731), and deferred by the owner rather than built (D113, D115): nothing is drawn in their
place, so there is nothing to seed until their home issue builds them.

| Feature | Row | Home | Decision |
|---|---|---|---|
| Table mode's shared screen, and the reveal's third target | IS-016, IS-324 | #542 | D115 |
| A recording source other than Discord ("Record from") | IS-015 | #542 | D115 |
| "Out of AI credits" on the recording panel | IS-365 | #642 | D115 |
| The Foundry map mark on a scene, and "Pair a Foundry map" | IS-321, CAMP-16 | v5.0.0 (#5, #6) | D113 |

## Sample content packs, to import by hand

In `packs/`. Download them from Forgejo and import each through **Settings → Content packs** (choose Pathfinder 2e
if asked). The seed does not import them.

| File | What happens |
|---|---|
| `amberwake-bestiary.json` | Imports cleanly: 10 records (6 creatures, a hazard, an item, a condition, an action), no warnings. |
| `amberwake-oddities.csv` | Imports with **2 warnings**: an unknown kind (`trinket`, stored as `other`) and a repeated name (renamed). |
| `broken-pack.json` | **Refused**: "Record 4 has no name." Nothing is imported. |

The seed's own campaign pack (Amberwake house rules) has a different key, so importing these never collides with it.

**Character content for sheets** (lane 11, #737) is not copied here: the two mini character packs — Pathfinder 2e
(ORC, 68 entries) and D&D 5e SRD 5.2.1 (CC-BY-4.0, 63 entries), mechanics only, each entry with the structured
`fields` the sheet definitions read — live once, in `webapp/backend/tests/fixtures/packs/<name>/` (`manifest.json` +
`records.jsonl`), and the seed (which loads each as a campaign pack) and the journeys read them from there. To import one by hand, zip the two files into a
`.qbpack` and upload it through **Admin → Content packs**.

## How a lane extends the seed

A lane that adds or changes a feature extends this seed **in the same PR series**, and updates the coverage
table above (build plan §7).

1. **Model the data in `world.py`** if it is structured (a list of tuples or a small dataclass, as the rest are),
   or add a section to the content format if writers should write it (update `content.py`, `CONTENT.md` and a
   worked example).
2. **Write the rows in `engine.py`**: one method, called from `main_campaign()` (or `tuesday_campaign()`), using
   `self.add(...)` and ids from `self.did("<kind>:<stable key>")` — never the bare `did`, which would give
   the GM copy (#951) the original's id. People through `self.uid(key)`, the GM as `self.gm`, the campaign as
   `self.main_id`: then the GM copy mirrors the feature, seats swapped, with nothing more to write. Never call
   a service that notifies; write rows. (Lane 11's sheets are made through the sheet services instead, which
   validate and notify nobody — see `engine_sheets.py`; do the same for a feature whose rows only its service
   can shape.)
   Random choices go through `rng("<purpose>")`. Dates are relative to `self.now` / `self.start_of(n)`.
3. **At least five rows**, across the feature's types and states, and at least one about the owner's account
   where the feature is per-person (always a campaign-scoped row; never their own user row).
4. **Extend `tests/test_demo_seed.py`** with the feature's count, and run it.
5. **Move the feature from "Not built yet" to "Seeded"** above, with its count.
6. If the feature can reach the outside world after the seed has run (a beat task, a reminder), make sure the
   seeded rows cannot trigger it, and say how in "What it touches".

Run the test locally: `pytest tests/test_demo_seed.py` in the backend test image (it takes a few seconds).
