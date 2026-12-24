# Quest Board — Web App

Self-hosted TTRPG session scheduling tool. Players vote on proposed time slots,
the GM confirms the winner, and the group gets reminded via Discord before every
session. A companion Discord bot (separate package in this monorepo) handles
reaction-based voting and session recording.

---

## Tech stack

| Layer | Technology |
|---|---|
| Backend API | Python 3.12 (base image pinned to match CI — #87), FastAPI 0.115, SQLAlchemy 2 (async), Pydantic v2 |
| Database | PostgreSQL 18, Alembic migrations |
| Async driver | asyncpg |
| Task queue | Celery 5 + Redis 7 (broker on db 1, results on db 2) |
| Auth | Generic OIDC via authlib (Authentik, Keycloak, Google, etc.) |
| Sessions | Redis (db 0), server-side, opaque cookie |
| Frontend | React 19, Vite 8, Tailwind 4, react-router-dom 7 |
| Container | Docker Compose — dev (bind mounts) and prod (pre-built images) |

TLS is terminated externally. Do **not** add TLS/cert logic to this project.

---

## Repository layout

```
webapp/backend/
  app/
    auth/           # OIDC flow, Redis sessions, auth dependencies
    middleware/     # Security headers
    models/         # SQLAlchemy ORM models (one file per table)
    notifications/  # Discord webhook + email backends
    routers/        # FastAPI routers (one file per resource)
    schemas/        # Pydantic request/response schemas
    services/       # Business logic (one file per domain)
    tasks/          # Celery tasks (reminder_tasks.py is the main one)
    config.py       # Pydantic Settings singleton (`settings`)
    database.py     # Async engine, AsyncSessionLocal, Base, get_db()
    main.py         # App factory, middleware, router registration
  alembic/
    versions/       # Migration files (never edit existing ones)
  requirements.txt
  requirements-dev.txt
  # No per-component Dockerfile — see root Dockerfile (backend-dev / backend-prod targets)

webapp/frontend/
  src/
    api/            # Fetch wrappers (one file per resource)
    components/     # Shared UI components
    hooks/          # useAuth, useTheme
    pages/          # One file per route
  nginx.conf        # Production: serves SPA + proxies /api and /auth
  nginx-security-headers.conf  # Headers shared by its server block and file locations
  # No per-component Dockerfile — see root Dockerfile (frontend-dev / frontend-prod targets)

webapp/postgres/
  init.sh           # Creates questboard_migrate (DDL) and questboard (DML-only) app roles
```

---

## Running locally

```bash
cp .env.example .env   # .env.example is at the monorepo root
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

The `migrate` service applies `alembic upgrade head` automatically on `up`
(from the bind-mounted source in dev) before the backend starts — no manual
migrate step. To apply a migration you just generated without restarting the
stack: `docker compose ... exec backend alembic upgrade head`.

- Frontend: `http://localhost:$FRONTEND_PORT` (default 5173)
- Backend API: `http://localhost:$BACKEND_PORT` (default 8000)
- Swagger docs: `http://localhost:$BACKEND_PORT/docs`

### Minimum required env vars

| Variable | Notes |
|---|---|
| `SECRET_KEY` | `openssl rand -hex 32` |
| `DATABASE_URL` | `postgresql+asyncpg://questboard:pw@postgres/questboard` |
| `DATABASE_MIGRATE_URL` | Same but using the `questboard_migrate` user |
| `OIDC_DISCOVERY_URL` | Provider's `.well-known/openid-configuration` URL |
| `OIDC_CLIENT_ID` | From your OIDC provider |
| `OIDC_CLIENT_SECRET` | From your OIDC provider |
| `OIDC_REDIRECT_URI` | `http://localhost:8000/auth/callback` in dev |
| `APP_URL` | Frontend origin — `http://localhost:5173` in dev |

---

## Database conventions

- **Three DB roles**: `questboard_admin` (the `POSTGRES_USER` bootstrap
  superuser — break-glass admin only, never used by the app or Alembic),
  `questboard_migrate` (Alembic + `pg_dump` backups, DDL, owns the schema),
  and `questboard` (app, DML only via `DATABASE_URL`). Never use the admin
  or migrate credentials from application code. Enforced by
  `webapp/postgres/init.sh` for fresh installs — `questboard` is created
  without SUPERUSER/CREATEDB/CREATEROLE and can only
  SELECT/INSERT/UPDATE/DELETE on tables and sequences that exist now or that
  `questboard_migrate` creates in the future. Installs whose data directory
  predates this change (init scripts only run once, on an empty data dir)
  must apply the one-time migration in `docs/OPERATIONS.md` ("Existing
  Installs — DML-only App User") to get the same guarantee.
- **All PKs are UUIDs** (`UUID(as_uuid=True)`) — prevents enumeration attacks.
- **Never edit an existing migration.** Always generate a new one:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic revision --autogenerate -m "describe change"
  docker compose -f docker-compose.yml -f docker-compose.dev.yml exec backend alembic upgrade head
  ```
- **Import every new model** in `backend/app/models/__init__.py` so Alembic's
  autogenerate picks it up.
- The migrate URL uses `postgresql+asyncpg://` but Alembic `env.py` strips the
  `+asyncpg` driver prefix for synchronous use.

### Current migration chain (in order)

> Authoritative source: `alembic history` (run it in the backend container).
> **Current head: `f1672a1b2c3d`** (a party can't be deleted while it is an audience, #1672: `audience_party_id` on `atlases`, `maps`, `map_markers` and `shelf_reveals` refuses instead of going empty, which means the main party; the downgrade restores `ON DELETE SET NULL`), which revises `f1673a1b2c3d` (when an open vote closes, #1673: nullable `sessions.vote_closes_at`, filled in for the open votes that had a closing task, in place of `vote_close_task_id`; the downgrade puts that column back, empty, so votes open then don't close by themselves), which revises `f1597a1b2c3d` (a shelf card that is off because its pin ended, not because the GM took it off, #1597: `shelf_cards.off_with_pin` BOOLEAN NOT NULL default false; the downgrade deletes those cards, as unpinning used to, and drops it), which revises `f1609a1b2c3d` (the speech a transcript is missing, #1609: nullable `summarisation_runs.transcription_losses` JSONB; the downgrade drops it), which revises `f1644a1b2c3d` (who could read a wiki page when each old version was the page, #1644, D409: nullable `lore_entry_versions.audience` JSONB, NULL on older versions; the downgrade drops it), which revises `f1636a1b2c3d` (when a vote opened and which sessions the clock leaves alone, #1636, D405: nullable `sessions.voting_opened_at`, backfilled from `created_at` for open votes, and `sessions.auto_complete_skipped_at`; `ck_notifications_kind` gains `vote_undecided`; the downgrade deletes those rows and drops both columns), which revises `f1727a1b2c3d` (the size of a room recording's parts, #1727), which revises `f1714a1b2c3d` (a quoted block's old records, #1714), which revises `f1582a1b2c3d` (how an erasure ended, #1582: `ck_notifications_kind` gains `erasure_finished` and `erasure_incomplete`; the downgrade deletes those rows), which revises `f1634a1b2c3d` (an attendance answer somebody decided, kept apart from an RSVP, #1634: nullable `session_attendance.attended_set_at`; the downgrade puts an undecided "yes" back to `attended` and drops it; revises `f1602a1b2c3d`, administrators are told when a scheduled backup fails, #1602; revises `f1553a1b2c3d`, turns and lines on the shared screen, #1553, #1555, D398–D401: `session_fights` (one row per session while a fight runs: unique `session_id` FK sessions ON DELETE CASCADE, TEXT `source` + CHECK `quest_board`/`foundry`, `foundry_combat_id`, `round`, `current`, JSONB `entries` in turn order) and nullable `sessions.screen_lines_shown_at`; the downgrade drops both; revises `f1552a1b2c3d`, the shared screen, #1552: `table_screens` (sha256 `token_hash` unique, `code` unique while set and its expiry, nullable `session_id` FK sessions ON DELETE CASCADE, `paired_at`, `paired_by_id`, `number`, `last_seen_at`, `revoked_at`) and a partial index on live screens per session; `shelf_reveals.targets` gains the value `screen` with no schema change; the downgrade drops the table; revises `e1541a1b2c3d`, recording the room, #1541, D392–D396: nullable `sessions.recording_source` TEXT + CHECK `discord`/`room` and `.voices_named_at`, `room_recording_parts` (the pieces a browser sent, unique `(session_id, seq)`), `session_voices` (the voices of a room recording, what the GM named each, and `removed_lines` for a voice named noise), nullable `transcript_segments.voice_number`, and `ck_notifications_kind` gains `voices_to_name`; the downgrade deletes those bell rows and drops the tables and columns; revises `d1382a1b2c3d`, Foundry's clock, handouts and "Previously on…", #1382, D387–D390: nullable `foundry_worlds.world_time` / `.date_label` / `.clock_reported_at`, `foundry_session_clock` (per session: world time at start and end, the GM's "Keep", when the recap was queued), and `foundry_commands` gains the kind `show_journal` and the source types `shelf_reveal` and `session_recap`, `foundry_links` the same two source types; the downgrade deletes those commands and links and drops the table and columns; revises `b689a1b2c3d4`, a scene and its Foundry map, #689, D383: nullable `scenes.foundry_scene_id` / `.foundry_scene_name` and a partial unique index so one map pairs with one live scene of a campaign, nullable JSONB `foundry_worlds.scenes` (the world's maps) and `.active_scene`, and `foundry_commands` gains the kind `view_scene` and the source type `scene`; the downgrade deletes those commands and drops the columns; revises `b1376a1b2c3d`, the pronoun mix for a campaign's generated people, #1376, D378: nullable `campaigns.pronoun_mix` JSONB, NULL the default mix; revises `f1513a1b2c3d`, a campaign's optional sheet rules, #1513: `campaigns.sheet_options` JSONB NOT NULL default `{}`, `{option key: bool}` for the options its sheet definition declares, read by sheets as `@ext.option_<key>`; the downgrade drops it; revises `e1513a1b2c3d`, Honey Heist, #1513: one `game_systems` row, `honeyheist`, no table change; the downgrade deletes it only when no campaign uses it and refuses otherwise; revises `d1377a1b2c3d`, former names, #1377: `lore_entry_aliases.kind` TEXT NOT NULL default `alias` + CHECK `alias`/`former`, and nullable JSONB `audience`; the downgrade deletes the former-name rows and drops both; revises `c1502a1b2c3d`, the bot's chimes switch, #1502: `campaigns.recording_chime` BOOLEAN NOT NULL default true; revises `a1491b2c3d4e`, session transcript versions, #1491: `session_transcript_versions`, every text `sessions.transcript` held, the last five per session, TEXT `source` + CHECK `pipeline`/`gm_edit`/`put_back`/`import`/`erasure`/`legacy`, a `legacy` backfill of every existing transcript; the downgrade drops it; revises `f1464a1b2c3d`, the party ledger and Foundry, #1464: `foundry_links.ledger` JSONB, `loot_entries.foundry_item_id`, `gold_ledger_entries.foundry_origin` + CHECK `change`/`opening`, and `foundry_suggestions`, what Foundry shows that the ledger doesn't, unique per character, kind and item so a dismissal is remembered; revises `d371a1b2c3d4`, which D&D 5e rules a campaign uses, D371: `campaigns.dnd5e_rules` TEXT NOT NULL DEFAULT `2024` + CHECK `2024`/`2014`; revises `e9007a1b2c3d`, character sheets and Foundry, #1249: no new table; `foundry_links` keeps a linked character's observed and baseline build and report, the queue gains `create_character`/`update_character`/`set_play` and the source type `character_sheet`, `foundry_link_source` gains `sent`, sheet version kind gains `foundry`; revises `c9006a1b2c3d`, the origin a Foundry world was paired from, #1428: nullable `foundry_worlds.origin`, the only place a portrait is fetched from, and `.local_network_trusted_at` / `.local_network_trusted_origin` / `.local_network_trusted_by_id`, an administrator's per-world approval to fetch from a private address, cleared on re-pairing; revises `d9006a1b2c3d`, Foundry users, #1427, D368: `foundry_users`, a world's users and the member each is linked to (TEXT `link_source` + CHECK `auto`/`gm`), `foundry_actors.owner_ids`, and `foundry_events.author_user_id` / `.whisper_user_ids`; the downgrade drops them; revises `c8005a1b2c3d`, the public form of a Foundry play event, #1415, D366: nullable `foundry_events.public_summary`, `.public_actor_name` and `.public_data`, what players and the summariser read when an event names a creature the players can't see; the downgrade first marks those rows GM-only; revises `c7004a1b2c3d`, the Foundry play record, #1382: `foundry_events` (TEXT `kind` and `audience` + CHECK, JSONB `data`, unique `(session_id, source_id)` so a re-sent event is a no-op, FKs to campaigns and sessions ON DELETE CASCADE and foundry_worlds SET NULL) and nullable `sessions.recording_t0`, the recording's t0 in UTC from the bot's `t0_utc`; revises `c6004a1b2c3d`, Foundry journals, #13: widens two CHECKs, `foundry_commands.kind` gains `create_journal`/`update_journal` and `foundry_links.document_type` gains `'JournalEntry'`, with no table or column change; the downgrade deletes the journal rows the narrow CHECKs could not hold; revises `b6003a1b2c3d`, Foundry member sync, #7 #8: `foundry_actors`, the latest snapshot of a world's player characters, and `campaign_characters.foundry_document_id` / `.foundry_link_source` (CHECK `auto`/`gm`); revises `a5002b3c4d5e`, the Foundry push, #9 #146 #7: `foundry_commands`, the queue of what Quest Board has asked a paired world to do (TEXT `status`/`kind`/`source_type` + CHECK, JSONB `payload`, partial unique index one queued-or-sent per source), and `foundry_links`, which Foundry document a source became, unique per world and source, `last_push_hash` for the unchanged short circuit; revises `f5001a1b2c3d`, the Foundry connection, #5 #6: `foundry_worlds`, one per campaign, and `foundry_tokens`, one per paired Foundry GM, sha256 `token_hash` unique, `revoked_at`; revises `d958c0a1b2c3`, which game system a sheet version was written for, #958: nullable `character_sheet_versions.system_id` FK `game_systems` ON DELETE SET NULL, backfilled from the sheet; revises `b0011d1ae570`, the weekly email digest, #11: `users.digest_email_opt_in` boolean not null default false, `users.digest_weekday` smallint not null default 0 with CHECK 0 to 6, and nullable `users.digest_sent_at`; revises `a1257b0c1d2e`, names already offered in a campaign, #1257: `name_offers (campaign_id FK campaigns ON DELETE CASCADE, name_key TEXT, created_at; PK (campaign_id, name_key))`, the memory behind the built-in name generator's "never twice"; revises `f1280a0b1c2d`, facts the session may have changed, #1280: `fact_suggestions` (TEXT `status` + CHECK, partial unique index one pending per session, page and lower(label), `previous_row` JSONB for Undo) and nullable `summarisation_runs.fact_suggestions` JSONB; revises `e1279a0b1c2d`, the page infobox, #1279: `lore_entries.image_caption` text, `.image_map_id` FK `maps.id` set null, `.facts_dismissed` JSONB not null default `[]`; revises `d1321c0e5a7b`, copies of a creature on the shelf, #1321: `shelf_cards.copy_number` not null default 1, and `uq_shelf_cards_session_reference` now includes it; revises `b1242c0d1e2f`, the rules browser's filter values, #1242: `reference_entries.facets` JSONB not null default `{}` and one GIN index, filled by the worker at start from the shipped browse definitions; revises `a1269b0c1d2e`, trail stops ordered by session, reorderable and marked as a jump, #1269 #1275 #1273: nullable `trail_stops.after_session_number`, backfilled, nullable `.position`, and `.jumped` not null default false; revises `f1263a0b1c2d`, maps and atlases soft delete, and trail stops keep their place, #1263).
> Keep this list in sync when adding migrations, or at least update the head.

1. `e3a8f2c1d9b4` — initial schema
2. `a1b2c3d4e5f6` — feature columns (user profile fields, campaign timezone/reminders, session_notes table)
3. `b3c4d5e6f7a8` — v1 completion and v2 groundwork
4. `c5d6e7f8a9b0` — vote notifications and autocomplete
5. `d6e7f8a9b0c1` — session notes per-visibility
6. `e7f8a9b0c1d2` — milestones
7. `f8a9b0c1d2e3` — bot campaign fields
8. `98520cae8a4b` — character sheets and recap email
9. `930af97f5798` — lore entries
10. `a4b5c6d7e8f9` — audio pipeline (audio columns on sessions, transcript_feedback table)
11. `b0c1d2e3f4a5` — bot lore proposals (proposed_by_bot, bot_proposed_at on lore_entries)
12. `c1d2e3f4a5b6` — milestone icon (icon nullable Text on milestones)
13. `d2e3f4a5b6c7` — lore entry versions (lore_entry_versions table)
14. `e3f4a5b6c7d8` — backup log (backup_logs table, backupstatus enum)
15. `f4a5b6c7d8e9` — analytics share token (analytics_share_token nullable Text on campaigns)
16. `g5h6i7j8k9l0` — session in_progress status
17. `h6i7j8k9l0m1` — audit log
18. `i7j8k9l0m1n2` — platform link uniqueness
19. `j1k2l3m4n5o6` — NPC tracker (merge branch)
20. `j8k9l0m1n2o3` — campaign archive mode (merge branch from i7j8k9l0m1n2)
21. `e4f5a6b7c8d9` — lore proposal targets (proposed_for_entry_id on lore_entries)
22. `f6g7h8i9j0k1` — merge lore targets and NPC tracker
23. `k1l2m3n4o5p6` — session canonical names
24. `l2m3n4o5p6q7` — NPC pronouns
25. `m3n4o5p6q7r8` — session reminders sent
26. `n4o5p6q7r8s9` — NPC pronouns (additional fields)
27. `o5p6q7r8s9t0` — lore generation status (lore_generation_status, lore_generation_error on sessions)
28. `p6q7r8s9t0u1` — expand lore types from 6 to 13 categories (replaces loretype enum)
29. `q7r8s9t0u1v2` — multi-pass lore pipeline (extracting/matching enum values, lore_extract_cache table)
30. `r8s9t0u1v2w3` — wiki redesign phase 1 (lore_session_appearances table, gm_notes/summary/pronouns on lore_entries, drops npcs and npc_appearances tables)
31. `s9t0u1v2w3x4` — lore relationships (lore_relationships table)
32. `t0u1v2w3x4y5` — lore entry image_url (nullable image_url column on lore_entries)
33. `u1v2w3x4y5z6` — campaign storyline (campaign_storylines table)
34. `v2w3x4y5z6a7` — session summary_discord_message_id (nullable text on sessions)
35. `w3x4y5z6a7b8` — campaign journal_entry_enabled (boolean toggle on campaigns)
36. `x4y5z6a7b8c9` — member character_pronouns
37. `y5z6a7b8c9d0` — campaign narrative_style
38. `z6a7b8c9d0e1` — drop narrative_style from campaign_storylines
39. `a0b1c2d3e4f5` — unlinked_members table (campaign import stubs)
40. `b1c2d3e4f5a` — restore NPC tracker tables from lore data when missing
41. `c9d0e1f2a3b4` — lore entry owners, private notes, member wiki links
42. `d4e5f6a7b8c9` — preserve imported character wiki links on unlinked member stubs
43. `e5f6a7b8c9d0` — preserve imported lore entry owners for unlinked member stubs
44. `f6a7b8c9d0e1` — lore entry aliases (non-destructive renames)
45. `a7b8c9d0e1f2` — lore entry structured sidebar and timeline fields
46. `a1b2c3d4e5f7` — campaign arcs and plot threads (campaign_arcs, plot_threads)
47. `b2c3d4e5f6a8` — lore entry drafts (LLM rephrase / proposal-merge review)
48. `c3d4e5f6g7h8` — session vote_reminder_sent_at timestamp
49. `d4e5f6g7h8i9` — session summary and transcript search vectors
50. `e5f6g7h8i9j0` — composite index on sessions (status, confirmed_time)
51. `a8b9c0d1e2f3` — recurring session series (#98): session_series table, sessions.series_id/series_occurrence_date + partial unique index
52. `b9c0d1e2f3a4` — standing availability, absences, session-at-risk (#104): user_weekly_availability, user_absences, session_at_risk_notified tables; campaigns.quorum_min_players
53. `c0d1e2f3a4b5` — calendar feed token + session updated_at (#107): users.calendar_feed_token, sessions.updated_at
54. `d1e2f3a4b5c6` — calendar invite opt-in (#189): users.calendar_invite_opt_in
55. `e2f3a4b5c6d7` — party loot ledger, XP & gold tracking (#112): loot_entries, xp_awards, gold_ledger_entries; campaigns.players_can_add_loot
56. `f2a3b4c5d6e7` — player-visible quest log (#115): plot_threads gains queststatus enum status / player_visible / player_summary; drops resolved
57. `b4c5d6e7f8a9` — quote board & session highlights (#116): session_highlights (highlightkind enum); campaigns.highlights_max_quotes / highlights_in_discord
58. `c6d7e8f9a0b1` — attendance auto-fill (#114): attendance_proposals (attendanceproposalsource enum); campaigns.attendance_autofill (attendanceautofillmode enum); sessions.attendance_unmatched_speakers
59. `d7e8f9a0b1c2` — session title suggestions (#23): campaigns.next_session_title_suggestions / …_generated_at
60. `e8f9a0b1c2d3` — lore draft mode + staged stat-block sidebar (#130): lore_entry_drafts.mode (loredraftmode enum) / current_sidebar_fields
61. `f9a0b1c2d3e4` — campaign recap_in_reminder (#110)
62. `a1c2d3e4f5a6` — audit log campaign scoping (#120): audit_logs.campaign_id / target_type / target_id + composite index
63. `f1a2b3c4d5e6` — configurable retention overrides on campaigns (#119): audio/transcript retention mode+amount columns
64. `a2b3c4d5e6f7` — per-member erasure notes on sessions (#118): sessions.erasure_notes JSONB
65. `a3b4c5d6e7f8` — account deletion tombstone (#117): users.is_system + seeded "Deleted user" row
66. `b5c6d7e8f9a0` — game system registry + campaign linkage (#133): game_systems table (seeded dnd5e/pf2e/generic, fixed UUIDs); campaigns.game_system_id FK (ON DELETE SET NULL)
67. `c7d8e9f0a1b2` — versioned stat schemas (#139): game_system_schemas table (seeded dnd5e/pf2e v1 from app/game_systems/*/schema_v1.json); lore_entries.stats / lore_entry_versions.stats JSONB
68. `d8e9f0a1b2c3` — lore draft staged stats envelope (#142): lore_entry_drafts.current_stats JSONB (schema-targeted stat-block generation stages the validated stats envelope for GM review)
69. `e9f0a1b2c3d4` — lore draft convert_stats mode + review notes (#145): adds 'convert_stats' to the loredraftmode enum (via autocommit ADD VALUE IF NOT EXISTS) and lore_entry_drafts.current_stats_notes JSONB (review-only per-field confidence/source for the opt-in free-form → schema stat conversion wizard)
70. `f0a1b2c3d4e5` — GM Workbench generation results (#138): generation_results table (TEXT status + CHECK pending/ready/failed, params/output/token_usage JSONB, campaign_id FK CASCADE, session_id/created_by FK SET NULL, indexes on campaign_id and (campaign_id, tool_id)) — the persistence + async-status layer the Workbench polls
71. `5a6b7c8d9e0f` — Session Reference Shelf (#239): shelf_cards table (TEXT card_kind + CHECK generation/lore/note, snapshot/position JSONB, session_id FK CASCADE, generation_result_id/lore_entry_id/created_by FK SET NULL so a card survives retention pruning of its source)
72. `b7c8d9e0f1a2` — shelf carry-forward pins (#254): shelf_pins table (campaign-scoped interval over the session timeline), shelf_cards.pin_id / .notes_harvested_at, and the partial unique index enforcing one wiki card per session
73. `c8d9e0f1a2b3` — lore draft `promote` mode (#247): adds 'promote' to the loredraftmode enum for the shelf's end-of-session sweep
74. `d9e0f1a2b3c4` — shelf reveal-to-table (#245): shelf_reveals table (frozen title/player_text, JSONB targets, revoked_at, shelf_card_id FK SET NULL so a reveal outlives a discarded card) + shelf_cards.player_text
75. `e0f1a2b3c4d5` — session content approval: sessions.content_approved_at / content_approved_by_id (FK users, SET NULL) — GM sign-off on transcript/summary content, deliberately independent of audio_processing_status (which now tracks only the audio file's location); backfills content_approved_at/_by_id from audio_trashed_at/_by_id for pre-existing approvals
76. `f1a2b3c4d5e7` — session `pre_timeline_fix` marker (#328): boolean NOT NULL DEFAULT false on sessions, backfilled true for every session that already had a transcript. Those recordings predate the recording-clock fix (#320) — per-speaker tracks did not share a session clock, so their event ordering and speaker attribution are unreliable. They cannot be repaired (source audio is gone), so the marker is provenance, not a to-do. The backfill needs no date comparison because the fix ships in the same release.
77. `a2b3c4d5e6f8` — transcript segment rows (#335): `transcript_segments` table, one row per transcribed utterance (`seq`, `track_owner_id`, `speaker_label`, `start_seconds`, `end_seconds`, `text`), CASCADE on session. Additive — `sessions.transcript` is untouched and remains what the UI renders and the GM edits; the rows are what erasure, highlight validation and per-speaker QA query instead of re-parsing that text. Deliberately **not** backfilled: the structure old blobs would need was never captured, and a best-effort re-parse would produce rows that look authoritative and are not.
78. `b3c4d5e6f7a9` — per-campaign transcription language (#419): nullable `campaigns.transcription_language`, an ISO 639-1 code, or NULL to detect from the audio. NULL is the default and must stay so — a default of `en` would silently mistranscribe every non-English group until someone found the setting, replacing a loud failure with a quiet one. Follows #347, where WhisperX identified three seconds of English as Icelandic at 0.95 confidence and raised on the missing aligner, costing a session; the value is validated against the set the alignment step actually supports, so a GM cannot configure that same crash.
79. `c4d5e6f7a8b0` — multiple characters per player (#330): `campaign_characters` (composite FK to `campaign_members` so a character cannot outlive its membership; partial unique index `uq_campaign_characters_one_active` enforcing at most one active per member) and `session_character_overrides` (which character a member was running for one session, so correcting a mid-campaign swap does not relabel old recordings when they are reprocessed). **Expand only** — the five `campaign_members.character_*` columns are backfilled and then left in place, unmapped by the ORM, so a downgrade is two `DROP TABLE`s and no data is ever at risk. It also avoids inventing a name for the one row shape a contract would lose: a member who set a sheet URL but never named their character. Dropping those columns is a later contract migration.

80. `d5e6f7a8b0c1` — the verified events behind a summary (#332, #333, #329): `summarisation_runs` (one per summarisation, carrying the model, the resolved speaker legend *as it was used*, beat counts and extraction passes) and `session_beats` (one per extracted event, with the validator's verdict in `problems`). Runs are appended, never replaced — two runs over the same audio genuinely differ (#423), so overwriting would destroy the record of what an earlier summary was built from at exactly the moment a GM is comparing. `created_at` uses `clock_timestamp()`, not `now()`: `now()` is transaction-start time, so two runs written in one transaction tie and "newest first" stops meaning anything. Not backfilled — beats for past sessions were never captured and a plausible re-derivation would look authoritative and not be.
81. `e6f7a8b0c1d2` — summary truncated marker (#338): boolean NOT NULL DEFAULT false on `summarisation_runs`. Prose cut off at the provider's output cap is **returned, not raised** — half a summary a GM can read and correct beats none at all, and unlike a partial JSON object, partial prose is merely short. That leniency is only defensible while the truncation is visible, and its only trace was a worker log, so a summary that stopped mid-sentence looked exactly like one that ended there.
82. `f7a8b0c1d2e3` — summarisation run provenance (#332, #333, #334): `summarisation_runs.used_beats` (False when the run fell back to prose, i.e. chronology and attribution were *trusted* rather than checked — the one case that previously left no row at all), `.unsupported_sentences` (the critic pass's count, which #334's commit message claimed was persisted and was not), `.schema_degraded` (the extractor's JSON needed repair, so the `json_schema` grammar was **not** enforced and the beats came from the tolerant parser — #281 showed that can happen silently while every unit test stays green), and `session_beats.repairs` (what the validator corrected so a beat could be trusted, distinct from `problems`, which says why one could not be; a repaired beat passed). All additive with defaults and not backfilled: false/0 is honest for existing rows, since nothing observed those runs.
83. `a8b0c1d2e3f4` — lore run progress timestamp (#416): nullable `sessions.lore_generation_progress_at`, stamped when a run is queued and again at each phase transition. The UI hid the re-run action for every in-progress state, so a run killed mid-flight was unreachable from the GM's chair; relaxing that needs an answer to "how long has this been going", and nothing could give one. `updated_at` cannot — it carries `onupdate=func.now()`, so any unrelated write to the session resets it, and it is not exposed in `SessionResponse` anyway. Named for *progress*, not start, deliberately: a long but healthy run keeps proving it is alive instead of ageing into "stuck" and inviting a duplicate, which a start-only stamp would force by making the threshold exceed the slowest legitimate run. Nullable with no backfill — NULL reads as "unknown, leave alone", so an old row never triggers a spurious retry offer.

84. `c1d2e3f4a5b7` — storyline manual-edit marker (#400): nullable `campaign_storylines.manually_edited_at`, set by the GM manual-edit endpoint. The storyline body was rebuilt from raw session summaries on every transcription, summary edit and canonical-name pick — for any session in the campaign — and `storyline.body = new_body` was unconditional, with no history table to recover from. An hour spent turning six AI summaries into a readable chronicle was one recorded session away from being gone. The `full_regenerate` flag did not help: both branches computed the identical string, so no path preserved an existing body at all. The presence of this timestamp is the generated-versus-authored distinction the rebuild never had; the automatic trigger now leaves an authored body alone, and the GM's explicit regenerate rebuilds and clears it — which is the first behaviour `full_regenerate` has ever actually had. A timestamp rather than a boolean because it costs the same and answers "when", which is what a GM asking why their storyline stopped updating wants to know. Nullable, not backfilled: nothing recorded manual edits before this column, and guessing that an existing body was authored would freeze automatic updates on campaigns that never asked.

85. `d2e3f4a5b6c8` — audio deletion warning marker (#402): nullable `sessions.audio_deletion_warned_at`. A failed transcription's audio is the only copy of anything for that session — no transcript was produced — and retention removes it when the grace expires, with nothing telling the GM; the countdown lived only on the admin recordings page, so noticing required knowing to go and look. The warning task runs daily, and a daily notice for the whole grace period trains a GM to ignore exactly the message they must not ignore, so this makes it once per trip through the trash. Cleared wherever audio leaves the trash, so a restored-then-retrashed recording is warned about again rather than silently skipped — the failure a plain boolean would have. Nullable, not backfilled: NULL means "not warned yet", true of every existing row, and treating them as already warned would suppress the first warning for exactly the recordings closest to deletion.

86. `e3f4a5b6c7d9` — lore entry soft delete (#408): nullable `lore_entries.deleted_at` / `.deleted_by_id`, plus two partial indexes. Deleting a wiki entry was a hard delete, and `lore_entry_versions.lore_entry_id` is ON DELETE CASCADE — so the entry's entire edit history went with it in the same statement, and a GM who deleted the wrong entry had nothing to recover from, not even the version list they could have rebuilt it from by hand. The row and its versions now stay put; reads exclude it; `purge_trashed_lore_entries` does the real deletion once the grace elapses. **Every read path must filter `deleted_at IS NULL`** — there are 13 such queries and a test per surface (wiki list, search, proposal queue, single-entry getter, bot /ask, character matching, shelf, draft generation), because a missed one is a silent bug that surfaces much later as "the deleted entry is still in the search results". `get_lore_entry(..., include_deleted=True)` is the deliberate opt-in, and has exactly two callers: restore and purge. The partial index on live rows keeps the list queries where they were before the filter existed; the one on trashed rows serves the purge. Nullable, not backfilled: NULL means live, true of every existing row.

87. `f4a5b6c7d8ea` — campaign soft delete (#405): nullable `campaigns.deleted_at` / `.deleted_by_id`, plus two partial indexes. Deleting a campaign was `db.delete(campaign)` and a commit, and **17 tables** carry `ON DELETE CASCADE` back to `campaigns.id` — every session, transcript, summary, wiki entry, note, NPC, arc, plot thread and ledger row went in one statement, behind one native `confirm()`, available to any GM on the campaign rather than only its creator. The row and all its children now stay put; a scheduled `purge_trashed_campaigns` does the real cascade once the grace elapses. **Deliberately a separate column from `is_archived`, not a reuse of it** — archiving is a lifecycle state a GM picks and can still read, export and browse, and collapsing the two would make "archive for the season" and "destroy everything" the same database state. Note `is_archived` is *not* a read filter anywhere in the backend, so it never gave soft delete anything to build on.
    **The suppression mechanism differs from #408's on purpose.** A lore entry is only ever reached by selecting one, so filtering each of its 13 reads works. A campaign's children are routinely selected without the query mentioning `Campaign` at all (35 `select(Session)` sites alone), so "filter every read" would mean auditing every session, note, ledger and lore query and would still miss the next one written. Instead the gate is `_reject_if_trashed` in **`app/auth/dependencies.py`**, called by all four campaign/session authorisation dependencies — so every campaign-scoped and session-scoped route is covered at once, and a new route is covered by construction because it cannot authorise itself without passing through it. **Adding a campaign read path? Read that function first.** Five doors bypass the gate and therefore filter explicitly: the unauthenticated public analytics link, the bot's guild lookup (`X-Bot-Key`, not a cookie), the invite-code join, the dashboard list, and the scheduled tasks — which go through `campaign_service.get_live_campaign`, a `db.get` that returns `None` for a trashed campaign so the `if not campaign: continue` guard those tasks already had does the work. `enforce_retention` additionally skips trashed campaigns' sessions in all three of its passes, because a restored campaign must come back *intact*; note it does **not** do this by dropping them from the policy map, since `get_effective_retention(db, None)` falls back to instance defaults that can be *shorter* than the campaign's own override. Nullable, not backfilled: NULL means live, true of every existing row.

88. `a5b6c7d8e9fa` — the provider gaps a summary was written under (#358): `schema_degraded` alone was the *symptom* (set only when the tolerant parser had to repair the extractor's output), so a provider that declares it cannot enforce a schema now says so on the run itself.
89. `b6c7d8e9fa0b` — what a processing run cost (#357): `session_usage`. Nothing had ever recorded this, so both the managed-tier price and a self-hoster's bill were projections from public rate cards rather than measurements.
90. `c7d8e9fa0b1c` — per-word timings on transcript segments (#352): the bundled ASR returns one timing per word now that it does forced alignment, and #350's provider contract had already normalised every provider onto words.
91. `d8e9fa0b1c2d` — per-campaign AI providers (#128): Whisper and the LLM were one shared `app_settings` row each — right for one group on one box, wrong for several groups on it.
92. `e9fa0b1c2d3e` — the endpoint and model a run actually used (#502): `session_usage` recorded the *configured* provider string, which is not the same claim.
93. `f0ab1c2d3e4f` — campaign Discord delivery status (#369): nullable JSONB on `campaigns`, the last thing the bot could say about delivering to that campaign's `notification_channel_id`, so a mis-set channel id stops being silent.
94. `fa0b1c2d3e4f` — a member-facing RSVP on `session_attendance` (#370): RSVP is a named step of the lifecycle and could previously only be given as a ✅/❌ reaction on a Discord embed.
95. `0b1c2d3e4f5a` — a status for each of the four invisible post-session tasks (#380): the storyline rebuild, journal entry, title suggestions and recap email fan out from one summary event and, unlike audio and lore, had nowhere to report from.
96. `1c2d3e4f5a6b` — content packs and reference entries (#553): the two tables behind imported rules and bestiary lookup. Quest Board ships no game content of its own; provenance, licence and the importer's affirmation all live on the pack row.
97. `2d3e4f5a6b7c` — rightsholder notices (#555): the operator's file of claims made about imported content and what was done about each. It stands beside `content_packs` because acting on a notice can delete every row the notice names, and the record of *why* content went must survive the content going.
98. `3e4f5a6b7c8d` — what the hallucination filter removed (#569): additive JSONB on `summarisation_runs`. Whisper writes text for near-silent audio — caption credits, bare "Thank you.", lone dots, vocabulary-prompt echoes — and the counts are the provenance of a transcript that is now shorter than what the ASR returned.
99. `4f5a6b7c8d9e` — which ASR vocabulary mechanism a run used (#577): `initial_prompt` and `hotwords` are alternatives sharing one slot in the prompt, not layers, so which one a deployment chose is part of reading its results.
100. `6b7c8d9e0f1a` — GM-listed misspellings of a character's name, and what they corrected (#579): `campaign_characters.heard_as` is the input, and the companion column records what the snap actually changed.
101. `7c8d9e0f1a2b` — which extraction windows the summariser never answered for (#572): a window whose every call failed was logged and skipped, so a summary could be missing a stretch of the session with nothing on the run to say so.
102. `8d9e0f1a2b3c` — an empty closing hook, and exact duplicate beats, recorded per run (#595, #588).
103. `9e0f1a2b3c4d` — a GM's corrections to the events behind a summary, and the job that recomposes it (#424): strike, rewrite, and a new run composed from the corrected set, with the originals kept.
104. `a0f1a2b3c4d5` — relabel an event, or mark it essential, before recomposing (#607): story ↔ table note, plus emphasis that is added on top of the compose cap rather than competing for a slot.
105. `b1c2d3e4f5a6` — a character's "heard as" aliases on an import stub (#580), so moving a campaign between instances keeps how its names are transcribed.
106. `c2d3e4f5a6b7` — `sessions.audio_processing_started_at` (#534): the "Processing…" timer counts from the hand-off instead of the session's last edit.
107. `d3e4f5a6b7c8` — campaign invites (#643): `campaign_invites`, `invite_redemptions`, `campaign_join_requests`, `campaigns.join_requires_approval`; every old `campaigns.invite_code` becomes an invite expiring 7 days after upgrade, and the column is dropped.
108. `e4f5a6b7c8da` — campaign ownership (#644): `campaigns.owner_id` (NOT NULL, FK users ON DELETE RESTRICT) and `campaign_ownership_offers` (TEXT + CHECK `outcome`, partial unique index allowing one open offer per campaign). Backfilled from each campaign's earliest-joined GM (`joined_at`, then `user_id`); **the upgrade raises, naming the campaigns, if any has no GM** rather than leaving a NULL or inventing an owner. Not `e4f5a6b7c8d9`, which the naming pattern suggests: that id is already #21 in this chain, and a duplicate revision id gives Alembic two heads.

    *(The migrations from here to `c1007a1b2c3d` are not written up in this list; `alembic history` has every one.)*

157. `d1054a2b3c4e` — campaign imports read by the worker (#1054, D281): `import_jobs`, one row per import (UUID PK; `user_id` FK users ON DELETE CASCADE, who started it and the only person besides an administrator who may read it; TEXT `status` + CHECK `receiving`/`waiting`/`working`/`done`/`failed`, not a PG enum; `created_at`, `heartbeat_at`, `started_at`, `finished_at`; `limit_bytes`; `planned_campaign_id`, the id the new campaign is to have, written before any file is stored under it and with no FK because until the commit there is no such campaign; `campaign_id` FK campaigns ON DELETE SET NULL; `result` JSONB, the body the import route answered before; `status_code` and `detail`, the refusal's status and sentence; indexes on `(user_id, created_at)` and `status`). Revises `c1007a1b2c3d`. The backend receives the upload and the worker reads it (`app/tasks/import_jobs.py`): the campaign and the job's `done` are **one commit**, which is why a job that reads `working` is known to have no campaign and its files can be removed. The import limits (two on a server, one a person) are counted from this table. Additive; the downgrade drops the table.

158. `e5f6a7b8c9d1` — **(head)** series skips (#1156, D298): `session_series_skips (series_id FK session_series ON DELETE CASCADE, occurrence_date, created_at; PK (series_id, occurrence_date))`. A date the materialiser must not fill again because a GM deleted that empty occurrence. Revises `d1054a2b3c4e`. Additive; the downgrade drops the table.

Note: `i7j8k9l0m1n2` (18) is a branch point — `j1k2l3m4n5o6` (NPC tracker) and
`j8k9l0m1n2o3` (campaign archive) both descend from it, and `f6g7h8i9j0k1` (22)
is the merge point. Single linear head thereafter.

---

## Data model overview

| Model | Table | Notes |
|---|---|---|
| `User` | `users` | Unique on `(oidc_sub, oidc_issuer)`. Has `display_name_override`, `timezone`, `is_admin`, `recap_email_opt_in`. |
| `Campaign` | `campaigns` | Has `guild_id`, `notification_channel_id` for bot routing; `reminder_offsets_minutes` JSONB. |
| `CampaignMember` | `campaign_members` | PK is `(campaign_id, user_id)`. Roles: `gm`, `player`. Has `character_sheet_url`. A campaign may have no GM (#644). |
| `CampaignOwnershipOffer` | `campaign_ownership_offers` | An offer to transfer `campaigns.owner_id` (#644). One open per campaign (partial unique index); expiry is lazy, resolved on read by `ownership_service`. The owner is a campaign property, not a role, and always a member. |
| `Session` | `sessions` | `SchedulingMode`: vote/direct/tentative. `SessionStatus`: proposed/confirmed/completed/cancelled. Has `summary`, `transcript`, `recording_url`. |
| `TimeSlot` | `time_slots` | Proposed times for vote-mode sessions. |
| `Vote` | `votes` | `Availability`: yes/maybe/no. Unique on `(time_slot_id, user_id)`. |
| `SessionNote` | `session_notes` | Per-user notes. `NoteVisibility`: private/public. Unique on `(session_id, user_id, visibility)`. |
| `SessionAttendance` | `session_attendance` | PK is `(session_id, user_id)`. `attended` bool, defaults true. |
| `PlatformLink` | `platform_links` | Links a User to a Discord or Matrix account. |
| `Milestone` | `milestones` | Campaign milestones, optionally linked to a session. |
| `LoreEntry` | `lore_entries` | Campaign wiki entries. `LoreType`: location/faction/npc/item/event/other. |
| `AppSetting` | `app_settings` | Key-value store for admin-configurable settings (SMTP, bot key, LLM config, etc.). |
| `SessionSeries` | `session_series` | Recurrence rule (#98). `SeriesCadence`: weekly/biweekly/monthly_by_weekday; `weekday` 0=Mon; `time_of_day` in campaign zone. Materialized into sessions by a Beat task. |
| `UserWeeklyAvailability` | `user_weekly_availability` | Standing weekly availability window (#104), in the **user's own** timezone. |
| `UserAbsence` | `user_absences` | Date-range absence (#104), with optional note. |
| `SessionAtRiskNotified` | `session_at_risk_notified` | Sent-marker (#104) keyed on `(session_id, confirmed_time)`; one at-risk warning per session, re-arms on reschedule. |
| `ImportJob` | `import_jobs` | A campaign import from its upload to its answer (#1054). TEXT `status` + CHECK. Its states are moved by plain UPDATEs that say which state they move from, so read one with `import_jobs.get_job`, never `db.get`. The upload itself is a file in `media/private/.imports/<id>.zip`, removed on every outcome. |
| `GenerationResult` | `generation_results` | GM Workbench output + async status (#138). TEXT `status` + CHECK, not a PG enum. Carries `session_id`, which is what let the shelf reference it. |
| `ShelfCard` | `shelf_cards` | One card on a session's shelf (#239). Always holds a self-sufficient `snapshot`, so it stays renderable when its source is pruned. Source FKs are SET NULL, not CASCADE. `position` is the GM's placement and is **never** auto-reflowed. |
| `ShelfPin` | `shelf_pins` | Campaign-level carry-forward interval over the session timeline (#254): `start_session_id` with optional `end_session_id`. Coverage is computed live by scheduled date, so rescheduling a boundary session moves the interval. |
| `ShelfReveal` | `shelf_reveals` | One showing of a card to the players (#245). `title`/`player_text` are **frozen at reveal time**; `shelf_card_id` is SET NULL so the record outlives a discarded card. `revoked_at` takes it down without deleting the history. |
| `CampaignCharacter` | `campaign_characters` | One character a member runs (#330). The **source of truth** — `CampaignMember.character_name` and its four siblings are read-only properties over the active one, so they cannot drift. Writes go only through `campaign_character_service`. |
| `SessionCharacterOverride` | `session_character_overrides` | Which character a member was running for one session (#330). Absent a row the active character applies. |

v3.6.0 also added columns: `sessions.series_id`/`series_occurrence_date`/`updated_at`,
`campaigns.quorum_min_players`, `users.calendar_feed_token` (#107) and
`users.calendar_invite_opt_in` (#189).

---

## Authentication and authorisation

### User auth (OIDC + session cookie)

- Login flow: `GET /auth/login` → OIDC provider → `GET /auth/callback` →
  session written to Redis → `qb_session` cookie set → redirect to frontend.
- Cookie: `qb_session`, HttpOnly, SameSite=Lax, Secure (in prod).
- Redis key: `session:{token}`, TTL 8h sliding window.
- PKCE state key: `oidc_state:{state}`, TTL 10 min, deleted on first use.
- After callback: redirect to `{APP_URL}/dashboard`.

### Auth dependencies (use these in routers)

```python
get_current_user         # Returns User or raises 401
require_campaign_member  # Returns User or raises 403 (needs campaign_id path param)
require_gm               # Returns User or raises 403 (needs campaign_id path param)
require_owner            # Returns User or raises 403 — the campaign's owner (#644); NOT implied by GM, and grants no content
require_owner_or_admin   # As require_owner, but an instance admin passes too (un-archive only)
require_membership_manager  # Returns Campaign; "GM or owner" via invite_service.can_manage_membership (#643, #644)
get_session_for_member   # Returns Session or raises 403/404 (needs session_id path param)
get_session_for_gm       # Returns Session or raises 403/404 (needs session_id path param)
require_admin            # Returns User or raises 403
require_bot_auth         # Validates X-Bot-Key header; raises 401 on mismatch
```

### Bot auth

The bot authenticates with `X-Bot-Key: <key>` on all `/api/bot/*` endpoints.
The key is stored in `app_settings` and validated via `secrets.compare_digest`.
Generate/rotate it in the Admin → Bot Settings panel.

---

## API organisation

Routers are mounted in `main.py`:

| Prefix | Router file | Who uses it |
|---|---|---|
| `/auth` | `routers/auth.py` | Browser (OIDC flow) |
| `/api` | `routers/users.py` | Frontend + admin |
| `/api/campaigns` | `routers/campaigns.py` | Frontend |
| `/api` | `routers/sessions.py` | Frontend |
| `/api` | `routers/timeslots.py` | Frontend |
| `/api` | `routers/votes.py` | Frontend |
| `/api` | `routers/series.py` | Frontend — recurring series CRUD + detach (#98) |
| `/calendar` | `routers/calendar.py` | **Unauthenticated** per-user iCal feed by token (#107) |
| `/api` | `routers/shelf.py` | Frontend — Session Reference Shelf (#239); GM-only except `GET /sessions/{id}/revealed`, which any member reads (#245) |
| `/api` | `routers/bot.py` | Discord bot only (`X-Bot-Key`) |

Availability endpoints (#104) live on the existing `campaigns.py`
(`/campaigns/{id}/availability`) and `users.py` (`/me/availability`,
`/me/absences`, `/me/calendar-feed`) routers.

Route ordering matters inside campaign router: literal paths (`/join`, `/me`)
must be declared **before** parameterised paths (`/{campaign_id}`).

---

## Celery tasks

Most tasks live in `backend/app/tasks/reminder_tasks.py`; a map's tiles are in `map_tiles.py` and a campaign import's reading in `import_jobs.py` (#1054: tried once, never retried after a worker's death, and under the lock a map's picture takes). Key tasks:

| Task name | When fired |
|---|---|
| `send_session_confirmed` | Session confirmed; routes to bot or webhook |
| `poll_session_reminders` | Celery Beat, every minute; delivers due reminders, deduped by `session_reminders_sent` rows (sole reminder path) |
| `send_session_proposed` | Vote-mode session created on a bot-connected campaign |
| `send_session_cancelled` | Session cancelled on a bot-connected campaign |
| `send_session_completed` | Session auto-transitions confirmed → completed |
| `send_vote_notification` | Each vote cast (mode=each_vote) or all votes in (mode=all_voted) |
| `send_recap_email` | After bot uploads a transcript |
| `poll_votes` | Celery Beat, every minute; closes the votes whose `vote_closes_at` has passed, and reminds people who haven't voted three days after a vote opened (#1673) |
| `auto_complete_sessions` | Celery Beat, every 5 min; confirmed → completed when time passes |
| `materialize_session_series` | Celery Beat, hourly; creates recurring-series occurrences a rolling 4 weeks ahead, idempotently (#98) |
| `poll_session_at_risk` | Celery Beat, every 5 min; warns the GM once when a confirmed session is likely below quorum (#104) |

### Bot notification routing pattern

Every task that sends a notification follows this pattern:

1. If `guild_id` and `bot_url` are both set → POST to `{bot_url}/notify` with
   `X-Bot-Key`. On success, return early. On HTTP failure, log a warning and
   **fall through** to the webhook (do not silently drop).
2. Otherwise → post to the Discord webhook directly.

---

## Adding a new feature — checklist

1. **Model** — add a file in `backend/app/models/`, import it in `models/__init__.py`.
2. **Migration** — `alembic revision --autogenerate -m "..."`, then `alembic upgrade head`.
3. **Schema** — add Pydantic request/response models in `backend/app/schemas/`.
4. **Service** — add business logic in `backend/app/services/`. Keep DB access out of routers.
5. **Router** — add endpoints in `backend/app/routers/`. Register in `main.py` if it's a new file.
6. **Frontend API client** — add fetch functions in `frontend/src/api/`.
7. **Frontend page/component** — add in `frontend/src/pages/` or `components/`. Register route in `App.jsx`.

---

## Important constraints

- **No local passwords.** Auth is OIDC-only; never store or accept passwords.
- **No TLS in this codebase.** It's terminated by the external reverse proxy.
- **All UUIDs, no integer PKs.**
- **`votes.updated_at` has `server_default` only** — the service layer must set
  it manually on UPDATE.
- **`session.status` server_default** uses `text("'proposed'")` (quoted, for
  PostgreSQL ENUM).
- **`celery_task_ids`** on Session is a legacy JSONB column, no longer written.
  Reminders are delivered by the `poll_session_reminders` Beat task and
  deduplicated by `session_reminders_sent` rows; the old ETA-scheduled
  `send_session_reminder` path (and its task-ID revocation) was retired in v3.3.0.
- **Settings singleton** — import `from app.config import settings`. Never
  instantiate `Settings()` directly.
- **Admin-configurable secrets** (SMTP password, bot API key, LLM API key) are
  stored in `app_settings` via `settings_service`, not in env vars, so they can
  be rotated without a redeploy.
- **`overrides.@babel/plugin-transform-runtime` in `webapp/frontend/package.json`
  is deliberate, and constrains a package that is not installed (#316).**
  `@vitejs/plugin-react` 6.1.1 declares `@rolldown/plugin-babel` as an *optional*
  peer, whose own optional peer `@babel/plugin-transform-runtime` resolves to
  8.0.1, which peers on `@babel/core@^8`. The tree has 7.29.7, so npm's
  incremental resolution fails with ERESOLVE — and Renovate's lockfile step
  fails with it, which is why #316 sat red for six runs with a `package.json`
  that said 6.1.1 and a lockfile that said 6.0.5. None of those packages end up
  in the tree; the override exists purely to stop npm speculatively resolving
  that chain. Without it, a full from-scratch regen is the only way to move
  `@vitejs/plugin-react`, and that drags 61 unrelated transitive bumps with it.
  **Remove this when the frontend moves to Babel 8** — at that point it would
  hold `@babel/plugin-transform-runtime` back rather than unblock anything.
  JSON has no comments, which is the only reason this note lives here.
