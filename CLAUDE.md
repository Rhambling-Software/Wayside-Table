# Quest Board

Quest Board is a tabletop RPG session management web app with a Discord companion bot.
Both components are always deployed together on the same Docker host.

## Repository structure

```
questboard/
├── webapp/                  FastAPI web application + React frontend (Python 3.12)
│   ├── backend/             FastAPI app, Celery tasks, Alembic migrations
│   ├── frontend/            React SPA (Vite, Tailwind)
│   └── postgres/            PostgreSQL init scripts
├── bot/                     Discord bot (Python 3.12, discord.py)
│   └── questboard_bot/      Python package (cogs/, services/, utils/)
├── docs/                    Architecture, API, and improvement docs
├── Dockerfile               Unified multi-stage (backend-dev/prod, frontend-dev/prod, bot-dev/prod)
├── docker-compose.yml       Default (production-safe) stack — prod settings live here
├── docker-compose.dev.yml   Development overrides (bind mounts, dev ports) — opt in explicitly
├── docker-compose.prod.yml  No-op compatibility overlay (retained for old deploy scripts)
├── docker-compose.override.yml  Intentionally empty (auto-loaded); dev lives in docker-compose.dev.yml
├── .env.example             Canonical env template (webapp + bot combined)
└── CLAUDE.md                ← you are here
```

Both components build from `python:3.12-slim` (see root `Dockerfile`), the same
interpreter CI tests against. Keep the base image and the CI `python-version` on
the same version (resolved in **#87**); Renovate is pinned to hold the image on
the 3.12 line. Move both together, deliberately.

Changes that touch the API contract between `webapp/` and `bot/` should update
both sides in the same commit. The canonical contract is `webapp/backend/app/routers/bot.py`
and `bot/questboard_bot/api_client.py` — keep these in sync.

**Bot API contract version.** Both components carry a `BOT_CONTRACT_VERSION`
integer — backend in `webapp/backend/app/version.py`, bot in
`bot/questboard_bot/api_client.py`. It must be bumped on **both sides together,
in the same commit**, whenever the bot API (`/api/bot/*`) changes in a
backwards-incompatible way (removed/renamed endpoint, changed request/response
shape, or changed semantics an older bot would mishandle). Purely additive
changes do not need a bump. The bot fetches `GET /api/bot/meta` once at startup
and refuses to start if the contract versions differ, so a self-hoster who
upgrades only one image gets a clear error instead of undefined behaviour.

The bot also carries `BOT_EXPECTED_APP_VERSION` — the backend release it was cut
alongside. It never blocks startup (a mismatch only logs a warning), but it must
be set to the backend's `APP_VERSION` in every release commit.

**Both invariants are enforced by CI** (`scripts/check_version_sync.py`, run by
the "Bot/backend version sync" job). Run `make check-versions` locally before a
release commit. See `docs/OPERATIONS.md` → "Cutting a Release".

**Changelog.** New entries go in `changelog.d/` as a small fragment file, never
directly into `CHANGELOG.md` — direct edits to `[Unreleased]` clash between PRs
that merge close together. See `changelog.d/README.md`. `make changelog`
gathers the fragments into `CHANGELOG.md` at release time.

## Shared infrastructure

| Service | Purpose |
|---------|---------|
| PostgreSQL | Application database |
| Redis DB 0 | Sessions, OIDC state, linking tokens (`discord_link:<token>`) |
| Redis DB 1 | Celery broker |
| Redis DB 2 | Celery result backend |
| `audio_temp` volume | Bot writes MP3s here; backend worker reads them for transcription |

Never use Redis DB 1 or 2 directly — those belong to Celery.

Whisper ASR and Ollama run on a **separate GPU server** and are not part of this
Docker Compose stack. Configure their URLs in Admin → Bot Settings.

## Cross-component authentication

Backend → Bot and Bot → Backend both use `X-Bot-Key: <BOT_API_KEY>`.
- Backend validates with the `require_bot_auth` FastAPI dependency (`webapp/app/auth/dependencies.py`)
- Bot validates with `secrets.compare_digest` in its HTTP request handler

`BOT_API_KEY` is in `.env` and must be set identically for both components.
Generate with `openssl rand -hex 32`. Rotate independently of all other secrets.
Never log this value.

## Error response format

All HTTP error responses across both components use:
```json
{"detail": "Human-readable message"}
```
No stack traces in responses. 4xx for client errors, 5xx for server errors.

## Recording architecture

The bot records **per-speaker** audio rather than mixing to a single track:

1. The bot joins voice and streams each Discord user's audio **straight to
   disk** as it arrives, converting it from Discord's 48 kHz stereo to
   Whisper's 16 kHz mono in the capture path (#176) — one headerless
   `.16k-mono.s16le` track per speaker, in the `audio_temp` root. Nothing is
   buffered in memory for the length of the session (#82). The conversion
   low-pass filters before decimating; a naive resample folds everything above
   8 kHz back into the speech band, so `utils/resample.py` is not replaceable
   with two lines of `audioop`.
2. On stop, each raw track gets a WAV header written around it — it is already
   16 kHz mono, so there is no re-encode — at
   `{audio_temp_dir}/{session_id}/{discord_user_id}.wav`.
3. A `speakers.json` mapping `discord_user_id → display_name` is written
   alongside the WAVs in the same per-session directory, for backend speaker
   attribution.
4. The bot notifies the backend via `POST /api/bot/sessions/{session_id}/audio`
   with the session directory path (`bot/questboard_bot/cogs/recording.py`,
   `webapp/backend/app/routers/bot.py`).
5. The backend queues the Celery `process_audio` task, which:
   - Reads the WAV tracks and `speakers.json` from the shared `audio_temp` volume
   - Transcribes each speaker's WAV independently via the configured remote
     Whisper endpoint
   - Drops the segments Whisper produced for silence (caption credits,
     "Thank you." runs, lone dots, and echoes of the vocabulary prompt)
     before merging; counts land on the summarisation run (#569)
   - Merges all per-speaker segments into a single attributed transcript,
     sorted by timestamp
   - Summarises the merged transcript with the configured LLM (Ollama or API)
   - Saves transcript + summary to the session record
   - Tells the campaign's GMs in Quest Board: a transcript to review, or a
     recording that could not be transcribed. **Nothing goes to Discord yet**
     (D96): players can read the summary in Quest Board, and its accuracy
     check ("Does this look right?") is asked there.
6. When a GM approves the session, the backend sends the bot a
   `session_summary_approved` event and the bot posts the approved summary to
   the campaign's channel. That is the first time it reaches Discord. A summary
   already posted as a draft before D96 counts as cleared (D105)
   (`app/services/discord_summary.py` holds the rule every Discord-bound route
   uses).

The per-session audio directory is **not** deleted automatically — it is kept
until a GM approves it, so it can be re-processed if transcription fails.

**"Test the bot" (D124, #824)** uses the same capture path and the same invariants
(one t0, absolute placement, streamed to disk), but writes under
`{audio_temp}/tests/{test_id}/` and hands off to `POST /api/bot/recording-tests/{id}/audio`.
A test is attached to no session, its audio is deleted as soon as it is transcribed
(D150), and nothing it produces reaches players. Crash recovery and the bot's startup
sweep must **never** look inside `tests/` — the sweep once would have deleted handed-off
test directories as empty sessions.

**Crash recovery (#399).** Steps 2–4 all happen at stop, so a bot that dies
mid-session leaves only the raw per-speaker capture tracks
(`{audio_temp}/{session_id}_{user_id}_raw.16k-mono.s16le`) — no session dir, no
manifest, no handoff marker. Their presence at startup is therefore a reliable
signal on its own that a recording never finished, since the normal stop path
deletes each raw track the moment it converts.

Two startup passes handle the two failure shapes, and neither ever deletes
audio:

- `_retry_pending_handoffs` (`main.py`, in `setup_hook`) re-posts a *converted*
  session directory whose upload failed.
- `recover_interrupted_recordings` (`cogs/recording.py`, a background task
  started from `on_ready`) converts and hands off raw tracks from a crash
  during capture. It runs after `on_ready` rather than in `setup_hook` because
  resolving guild nicknames needs a warm member cache, and once per process
  because `on_ready` re-fires on every gateway reconnect.

The recovery says so afterwards (#393). Each `/record start` writes the guild,
channel, session, title and start time to Redis DB 0 under
`qb:bot:recording:<guild_id>`, and `announce_interrupted_recordings` runs
straight after the recovery pass to tell that channel which of three things
happened — the audio was recovered and is being transcribed, it is kept but has
not reached the backend yet, or nothing had been captured. Without that record
the bot knows a session's audio exists but not who to tell, because the channel
id lived only in the dead process.

Recovery is safe to automate only because placement in the raw tracks is
**absolute** — each is silence-padded from the session's t0 before every append
— so the tracks are already mutually aligned and the session length is exactly
`max(file size) / BYTES_PER_SECOND`. Do not change that property without
revisiting this; per-speaker private clocks are the whole of #320.

All Whisper and LLM configuration belongs to the backend (`Admin → Bot Settings`).
The bot only owns capture, per-speaker WAV encoding, and the volume write.

## Consent model
All members of each group have given standing consent to be recorded. There is no
per-session individual opt-in flow. When recording begins the bot announces it: in the
campaign's channel (or, for `/record start`, the channel the command was run in), else
in the voice channel's own chat. If neither post lands, it **records anyway** and tells
the GM plainly — on the recording panel and privately in Discord — to tell the table
(D171; the owner's choice over refusing to record). The announcement is always attempted
first; it is not a gate. Do not add consent gates.

## What NOT to do
- Do not call the Discord API from the backend — route all Discord actions through the bot
- Do not hardcode reminder timing values — read reminder_offsets_minutes from the campaign
- Do not expose Redis, PostgreSQL, or the bot's internal HTTP server on public ports
- Do not commit .env, or any audio of real people — see the one carve-out below
- Do not split a cross-component change (bot API + backend endpoint) across separate PRs

## Synthetic audio fixtures — the one committed-audio exception

**Recorded audio is never committed.** Not a session, not a clip, not a
"harmless" three seconds for debugging. That rule is unchanged and absolute:
real audio is the most sensitive data this project touches, it is covered by a
standing consent to be *recorded*, not to be published, and once it is in git
history it cannot be taken back.

The single exception, added for the transcription eval harness (**#433**):

**Invented speech, generated by TTS, under `webapp/backend/evals/fixtures/`,
committed as `.opus`.** No real voices, no real session content, no line taken
from a real transcript — every utterance is written for the fixture. Timing is
sampled from statistics with a fixed seed rather than copied from a real
session.

Three reasons it has to be committed rather than generated at test time:

1. **piper has no `--seed`.** Re-rendering the same text produces different
   audio, so a regenerated clip is not the fixture the scorers were calibrated
   against. The clip *is* the artifact; the manifest alone cannot reproduce it.
2. **The Opus encode is the test.** It is how the harness simulates Discord's
   codec, and Opus decode is bit-exact per RFC 6716, so a committed lossy file
   decodes identically everywhere — which is the property that makes a golden
   transcript meaningful.
3. **Voice models are 63 MB each.** Making them a test-time dependency would put
   190 MB of model downloads in CI for no gain.

Constraints on anything added under this exception:

- **Path-scoped.** Only under `webapp/backend/evals/fixtures/`. Audio anywhere
  else in the tree is a mistake, whatever its provenance.
- **Opus only.** `.wav`, `.mp3`, `.pcm` and `.ogg` stay ignored, so the format
  itself is a signal that a file was deliberately authored rather than captured.
- **Budget ~10 MB total.** The 30-minute scene is about that; a fixture set
  growing past it wants a rethink, not another commit.
- **The manifest is the source of truth for *content*** — text, speakers,
  registers, timing — and is reviewed as code. The clips are build output that
  happens to be committed, and a diff to them without a matching manifest change
  should be treated as suspicious.

If you are about to commit audio and cannot point at this section, the answer is
no.