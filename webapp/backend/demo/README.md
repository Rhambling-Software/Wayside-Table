# The dev demo campaign seed (#821)

One rich, invented campaign — **The Amberwake Accord**, the prototype's fiction — written into the **dev**
database so the redesign can be reviewed against data that looks like a real table's: twenty-one played
hour-long sessions with transcripts, recaps and events, upcoming sessions in every state, loot, gold, XP,
quests, 106 wiki articles (as they are written), the shelf, the bell, invites and the rest. The owner's own
dev account is one of the eight players.

Alongside it, a small second campaign, **The Tuesday Tide**, which the owner's account **owns** and plays in
(D93: a player-owner sees Settings with only Ownership, and Archive, export & delete).

And two thin ones purely for Admin's own pages (#879, D145) — **The Salt Crown** (archived) and **Brinewatch**
(a one-shot, binned), both owned and GM'd by an invented person, Rook Tallis, who has not signed in since. Admin's
Campaigns, Users, Recording & retention, Instance health, the audit log and Content notices otherwise have only
Amberwake and the Tuesday Tide to show, and neither is archived, binned, stale-owned or has a failed recording.
Nobody plays these two tables — no wiki, shelf, quests or discussions for either.

Everything is fiction. The invented people have `@demo.invalid` addresses and the `demo-seed` issuer, so none
can ever sign in. No audio exists anywhere.

| File | What |
|---|---|
| `seed.py` | The CLI: `python -m demo.seed`. |
| `engine.py` | Writes every row, through the ORM, in foreign-key order. |
| `world.py` | The structured half of the bible: cast, sessions and their states, loot, gold, XP, quests, NPC cards, milestones, arcs, storyline, shelf, invites, notifications. |
| `content/` | The writers' files: `wiki/<slug>.md`, `sessions/session-NN.md`. See `CONTENT.md`. |
| `filler.py` | Expands a 25–40 line scene script into an hour of table talk, deterministically. |
| `tripwires.py` | Makes every door out of the process raise while the seed runs. |
| `bible.py` | Regenerates the session and wiki lists in `BIBLE.md` from `world.py`. |
| `packs/` | Sample content packs for the owner to import by hand (below). |
| `BIBLE.md`, `CONTENT.md` | The fiction, and the file formats, for writers. |

It lives outside `app/` and the root `.dockerignore` excludes it, so it is **never in an image**; on dev it is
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
- `--reset` deletes both demo campaigns and the invented people, then rebuilds them. Re-run with `--reset` to
  move the calendar: dates are relative to the run, so upcoming sessions are upcoming again and the most
  recent session is back inside the 36-hour star-and-wish window.
- `--dry-run` builds everything in a transaction and rolls it back, printing what it would have written.
- Without `--reset`, if the campaign exists it says so and exits 0.

The run prints the rows it wrote per table, the tripwires armed (and attempts: always 0), and the wiki articles
and session scripts still to write.

### What it touches, and what it never does

- It writes four campaigns and twelve invented people. It **reads** your user row to check it exists and **never
  modifies it** (name, pronouns, timezone, availability, preferences). For you it adds only memberships, a
  character in each campaign, and campaign-scoped rows about you: RSVPs, attendance, notes, loot you hold, XP,
  notifications addressed to you, your character's wiki page, and the Tuesday campaign's ownership.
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
  `audio_service.render_transcript_from_rows`).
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
- **The GM pages don't show to your account.** Prep sheets, Planning and Generation history are the GMs'
  (P7), and you are a player in The Amberwake Accord (and in The Tuesday Tide, which you own and Dana runs).
  That is expected: the lane 6 rows below are there for a GM's view, and Dana's account is invented and
  cannot sign in.
- The invented people appear in admin user lists and member search on dev. That is the price of a realistic
  campaign; `--reset` removes them with it.

## Coverage

Every feature with a model, and what the seed writes for it. Counts are with the thin slice written (10
articles, 3 scripts); rows that come from scripts or articles grow as writers add them.

### Seeded

| Feature | Model(s) | Seeded |
|---|---|---|
| Campaigns | `campaigns` | 4: The Amberwake Accord (Dana owns and runs it; you play), The Tuesday Tide (you own it and play; Dana and Priya co-run it), and two thin ones purely for Admin's own pages (#879, D145) — **The Salt Crown**, archived, and **Brinewatch**, a one-shot in the bin |
| Members and roles | `campaign_members` | 21: 1 GM + 8 players; 2 GMs + 3 players (Priya co-runs the Tuesday Tide too); the Salt Crown's 1 GM + 3 players; Brinewatch's 1 GM + 2 players |
| Characters | `campaign_characters` | 12, including a **retired** one (Brother Aldous Penn, inactive) and a second character for the same player |
| Character pins (#422) | `session_character_overrides` | 13: Aldous pinned for Sessions 1–15 |
| Invented people | `users` | 12 (GM, 7 players, a former player, 2 applicants, and Rook Tallis); pronouns, timezones. Every one has `last_login_at` NULL except Rook (below); Saoirse's account is a week old rather than the usual thirty days, so Users has one row that never signed in *and* joined recently |
| Weekly availability, time away | `user_weekly_availability`, `user_absences` | 23 windows, 5 absences, placed so the vote shows clash names |
| Sessions: played | `sessions` | **21 played**, hour-long (60 min, transcripts 0–3600 s), weekly into the past, numbered (D86) |
| … after-states | `sessions` | approved with audio deleted (18); **awaiting the GM's review** (23: transcribed, summary draft, answers from the table, pending corrections, wiki suggestions, attendance proposals, an unmatched speaker); audio still **in the bin** (22); **rewritten after corrections** (2); erasure notes (1–6) |
| Sessions: cancelled past | `sessions` | 2 (5, 9) with reasons (D101) |
| Sessions: upcoming | `sessions` | confirmed (24, reinstated after a cancellation, D101); confirmed **at risk below quorum** (25); **vote** (26); **pencilled in** with soft answers (27); **cancelled with a reason and notes to move** (28) |
| Admin's own surfaces (#879, D145) | `campaigns`, `campaign_members`, `sessions`, `session_usage`, `audit_logs`, `content_packs`, `reference_entries`, `content_notices` | The Salt Crown (archived) and Brinewatch (a one-shot, binned), both owned and GM'd by Rook Tallis, who has not signed in since. 6 played sessions on the Salt Crown, 3 of them with transcripts **older than 12 months** (for the retention cap-confirm to name) and the transcript side kept **"for good"** as a campaign override; the latest session's audio is **failed** ("The transcriber answered with an error: model not loaded"), with a `session_usage` row **failed after 2 tries**. Brinewatch's one session bills like a hosted deployment (`session_usage` with a dollar estimate), so both cost shapes draw on AI usage & speed. A second, small campaign pack (Salt Crown marginalia, 2 entries) is **disabled** after a content notice named it. 9 more `audit_logs` events (archived, trashed, an ownership reassignment, a member leaving, the pack disable/enable pair, a notice create/update, and a `retention.enforced` row from "the system"), none about Amberwake or the Tuesday Tide. Nobody plays these tables: deliberately no wiki, shelf, quests or discussions for either — they exist only so Admin's own pages (Campaigns, Users, Recording & retention, Instance health, the audit log, Content notices) have more than one live row, not to be reviewed as campaigns in their own right |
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
| Usage | `session_usage` | 1 per scripted session (self-hosted compute time), plus the Salt Crown/Brinewatch's own: **failed after 2 tries** and a **hosted-rate dollar estimate** (#879, D145) |
| Loot | `loot_entries` | 34: weapons, armour, consumables, treasure and **custom/homebrew** (5+ each), party-held and member-held (yours too), one deleted |
| Gold | `gold_ledger_entries` | 31: income and spend per session, gp and sp, party and member |
| XP | `xp_awards` | 33: party per session, member awards (yours too) |
| Quests and rumours | `plot_threads` | 29: 10 completed, 8 in progress, 6 **rumored**, 1 failed, 2 abandoned; visible and hidden; linked to wiki entries and to introducing and resolving sessions |
| NPC cards | `npcs`, `npc_appearances` | 16 and 27 |
| Milestones | `milestones` | 9, across the marks (people, lore, xp, good, loot, map, places) |
| Arcs | `campaign_arcs` | 6: concluded, active, planned; in the GM's order on Planning (IS-351), which is not the order they were made in; one **soft-deleted** (its Undo would bring it back) |
| Storyline | `campaign_storylines` | 1 per campaign (the model's limit), five chapters |
| Wiki articles | `lore_entries` | **one per written article** (10 now, 106 when done), across 13 kinds; plus a trashed one and the proposals below |
| Wiki versions | `lore_entry_versions` | 1–3 earlier versions per article |
| Wiki suggestions | `lore_entries` (proposed) | 6 from Session 23: new entries and updates to existing ones |
| Wiki drafts | `lore_entry_drafts` | 5: ready (rephrase, expand backstory, promote), failed, generating |
| Aliases, owners, appearances, links | `lore_entry_aliases`, `lore_entry_owners`, `lore_session_appearances`, `lore_relationships` | from the articles; relationships appear as both ends are written |
| GM-only wiki content | blocks in `lore_entries.body` (lane 8), sidebar and timeline visibility | GM notes as a `:::gm` block at the top, a character page's private notes as a `:::for <character>` block at the foot, `gm` and `private` sidebar fields and timeline events on every written article |
| Stat blocks (#139) | `lore_entries.stats` | from `## Stats` in npc and creature articles (2 now) |
| Scenes (#689, D33) | `scenes`, `shelf_cards.scene_id`, `shelf_pins.scene_id` | 6: four the cards are filed in ("The Provost's Door" on **two sessions'** cards, 23's and 24's), one **made in prep and empty** (D126) — made on Session 24's sheet, so Planning says "Made for Session 24" (IS-349) — one **deleted** with a card still filed in it (it reads as Unfiled); 2 pins carry their scene, so a carried card arrives filed |
| The shelf (TABLE-1) | `shelf_cards`, `shelf_pins`, `shelf_reveals` | 22 cards. Session 24's shelf has 16: **two of its plan's secrets** (IS-330, notes named in the plan), the **Survey warrant riding it from a pin** made on Session 23's sheet (P3), lore (3), generated (2), **rules cards from the house rules pack** (3, IS-177: one with its player text written, two without, so Show the table's "nothing here for the players yet" is reachable), **notes written on the shelf** (3, D119: a title and text, text alone, one in the deleted scene) and the GM's older note, and one **taken off** (`removed_at`, D12: restorable, never brought back by a pin). They sit where a GM put them (D37), two **far to the right** (x 1680 and 2480), so the canvas's edge counts and Whole board have something to do. Plus 8 carry-forward pins (open and closed; 3 made on sheets, below) and 6 reveals (one taken back), each from a card on that night's shelf |
| Prep sheets (PREP-1, D38–D40) | `prep_sheets`, `sessions.beat_notes` | 6, one per state: Session 24 **complete** (what the GM wants, three beats, a drafted plan, two secrets on the shelf); 25 **stale** (its beats changed after the plan was drafted, IS-329); 26 **what I want and beats only** ("Nothing drafted yet"); 23 and 21 **played**, kept as the record (D39); The Tuesday Tide's Session 5 **blank**. Session 27 (pencilled in) has **no sheet**, so Planning offers "Start its sheet" |
| What a sheet keeps (D39) | `prep_items` | 14: Generated (read-aloud, random table, Instant NPCs, loot, names), Rules & bestiary (three house rules) and Wiki (two articles); **For later** (IS-352: a names run and a random table) and one moved from For later onto Session 24; one **removed** (its run back in History, clearing 30 days from then); **the old keep-pinned runs** (names, read-aloud, random table) as items, where P4(a)'s migration puts them |
| Pins made on a sheet (D39, P3) | `shelf_pins`, `prep_items.pin_id` | 3: Sim Ashgrove travelling with the party (**sheets only**, open, from Session 23); the Survey warrant (pinned on 23's sheet, **on the shelves from 24**); Wendel Hask (**ended**: carried Sessions 21 to 23). The 5 shelf pins above ride the sheets too |
| Workbench and History (PREP-3) | `generation_results` | 17: names (Names included, IS-343), read-aloud, rumours, random tables, Instant NPCs, loot, arc suggestions, plans. **In a sheet** (and pinned), **For later**, a **replaced** plan (IS-332), one **clearing in 3 days**, one **failed** ("The model took too long."), loose ones made for a sheet and not kept; **none pending**, and no keep-pin (D39) |
| Planning (PREP-4, D41) | the rows above | Sessions ahead in every sheet state (24–27), everything pinned and the pins that ended, the scene library with "Made for Session 24", the arcs in order, For later, and **two arc suggestions** waiting in a run |
| Reference entries | `content_packs`, `reference_entries` | 2 campaign packs — Amberwake house rules (6 entries: rule, condition, action, item, hazard, feat) and the Salt Crown's marginalia (2 entries, **disabled** after a content notice, #879/D145) |
| Invites (#643) | `campaign_invites`, `invite_redemptions`, `campaign_join_requests` | 5 invites (**never expires**, D92; active; used up; expired; revoked), 7 redemptions, 2 join requests waiting |
| Ownership offers (#644) | `campaign_ownership_offers` | 5: accepted, declined, cancelled, expired, one open |
| The bell (#655) | `notifications` | 19 rows, 13 kinds; **yours**: confirmed, "are you in?" ×2, vote opened, scheduled, cancelled, recap ready, calendar invite (6 unread); and lane 7's 7 below |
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
| `app_settings`, `backup_logs`, `game_systems`, `game_system_schemas` | Instance-level, not the campaign's. `backup_logs` doubly so: a fake backup history on a real server is a lie an administrator could restore from. The seed reads `game_systems` (pf2e) and writes none of them. |

### Not built yet

The owner asked for these; they have no model, so the seed writes nothing for them. The lane that builds each
one adds it here and to the seed.

| Feature | Lane | Issue |
|---|---|---|
| Per-paragraph GM and player blocks in wiki bodies, GM-only articles | lane 8, The wiki | #734 |
| The wiki map | lane 8, The wiki | #734 (#593) |
| Handouts as their own page | lane 8, The wiki | #734 (#123) — seeded meanwhile as `document` articles |
| Quest objectives, givers and rewards; the party page | lane 8, The wiki | #734 (#593) |
| The in-world calendar and dates | lane 8, The wiki | #734 |
| Character sheets | lane 11, Stat blocks and character sheets | #737 |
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

## How a lane extends the seed

A lane that adds or changes a feature extends this seed **in the same PR series**, and updates the coverage
table above (build plan §7).

1. **Model the data in `world.py`** if it is structured (a list of tuples or a small dataclass, as the rest are),
   or add a section to the content format if writers should write it (update `content.py`, `CONTENT.md` and a
   worked example).
2. **Write the rows in `engine.py`**: one method, called from `main_campaign()` (or `tuesday_campaign()`), using
   `self.add(...)` and ids from `did("<kind>:<stable key>")`. Never call a service that notifies; write rows.
   Random choices go through `rng("<purpose>")`. Dates are relative to `self.now` / `self.start_of(n)`.
3. **At least five rows**, across the feature's types and states, and at least one about the owner's account
   where the feature is per-person (always a campaign-scoped row; never their own user row).
4. **Extend `tests/test_demo_seed.py`** with the feature's count, and run it.
5. **Move the feature from "Not built yet" to "Seeded"** above, with its count.
6. If the feature can reach the outside world after the seed has run (a beat task, a reminder), make sure the
   seeded rows cannot trigger it, and say how in "What it touches".

Run the test locally: `pytest tests/test_demo_seed.py` in the backend test image (it takes a few seconds).
