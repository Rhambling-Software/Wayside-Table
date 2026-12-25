# The journeys: Wayside Table's end-to-end suite

The brief's seven journeys are the acceptance bar for the redesign — "a build
that makes one of them harder than today is a regression whatever else it
improves" (`docs/design/v4.5.0-brief.md` §2). This directory is what makes them
executable: Playwright driving a real browser against the real Docker stack,
signing in through the product's own OIDC code, with an accessibility scan on
every page it visits.

Issue **#726**. Introduced with lane 1 of the v4.5.0 build plan; every lane after
it keeps its journeys green.

---

## Run it

```sh
make journeys
```

That is the whole thing, and it is exactly what CI runs:

1. tears down anything left from last time, volumes included;
2. builds and starts the stack with the e2e overlay (see "The stack" below);
3. seeds the fiction through the product's own API;
4. runs every journey three times — desktop, an emulated Pixel 7, keyboard-only;
5. tears it all down again.

Useful variations:

```sh
make journeys ARGS="--project=phone"        # one project
make journeys ARGS="--grep J0"              # one journey
KEEP_STACK=1 make journeys                  # leave the stack up afterwards
NO_BUILD=1 make journeys                    # skip the image build (specs only)
QB_E2E_DEV=1 make journeys                  # edit specs/fakes without rebuilding
sh scripts/journeys.sh --headed             # anything Playwright takes
```

### Nothing is mounted from the host

The specs, the fakes and the seed are **copied into images**, not bind-mounted:
`e2e-db`, `e2e-fakes` and `e2e-playwright` in the root `Dockerfile`. So is
postgres's init script, and `./backups` is a named volume.

That is not tidiness. The CI runner executes the job inside a container talking
to the *host's* Docker daemon, so a `./webapp/...` source in a compose file
names a path the daemon cannot see — and Docker creates an **empty directory**
there instead of failing, which means the symptom surfaces later and elsewhere.
The first run of the `journeys` job died exactly there: postgres exited 126,
because `/docker-entrypoint-initdb.d/init.sh` was a directory. (The
`synthetic-session` job bakes its checkout into an image for the same reason.)

`webapp/backend/tests/test_e2e_stack_is_bind_mount_free.py` keeps it true: it
fails if `docker-compose.e2e.yml` grows a host path, or if a service the *base*
compose file mounts into is not restated with `volumes: !override`.

The cost is a rebuild when you edit a spec, so there is an opt-in escape:

```sh
QB_E2E_DEV=1 make journeys
```

adds `docker-compose.e2e.dev.yml`, which mounts `e2e/` into the fakes and the
seed and `webapp/frontend` into the runner, with `node_modules` in a named
volume. **CI never sets it**, and the default is deliberately what CI runs.

Because nothing is mounted, traces come back by `docker cp` from the stopped
runner container — a stream from the daemon, needing no shared filesystem —
which `scripts/journeys.sh` does on every path, pass or fail, before the
teardown. They land in `e2e/test-results` and `e2e/playwright-report` as before.

To keep the stack up and poke at it:

```sh
make journeys-up          # up + seeded, and left running
make journeys-down
```

Ports published while the stack is up (nothing else is):

| Port | What |
|------|------|
| 8099 | the app — the production nginx frontend, the same image CI builds |
| 9000 | the fake OIDC issuer |
| 8098 | the fake bot, including its request log at `/__e2e/requests` |
| 8097 | the fake AI service, including `/__e2e/requests` |
| 8096 | Mailpit's web UI — every email the stack has sent |

All five are for *you*. The suite reaches the stack by service name
(`baseURL` is `http://frontend`), so **CI publishes none of them**:
`QB_E2E_NO_PORTS=1` adds `docker-compose.e2e.ci.yml`, which resets them, and the
job names its Compose project after the run. Both are what let two runs share a
runner — before that, two overlapping runs were one project on one set of ports,
and the second `up` restarted the first's containers out from under it. Do not
set `QB_E2E_NO_PORTS` locally: these ports are the whole point of `KEEP_STACK=1`.

### Signing in from your own browser

`http://localhost:8099` serves the app and its signed-out pages, but **sign-in
will not complete from the host by default**, and the reason is worth
understanding rather than working around: `APP_URL` and the issuer are Compose
service names (`http://frontend`, `http://oidc:9000`) because that is what makes
the suite behave identically on Windows, on Linux and on a runner. Your host
browser cannot resolve either.

If you want the full flow in a real browser, make the host agree with the
network. Add to your hosts file (`C:\Windows\System32\drivers\etc\hosts`, or
`/etc/hosts`):

```
127.0.0.1 frontend oidc
```

and bring the stack up with the frontend on port 80, which is what `APP_URL`
says:

```sh
FRONTEND_HTTP_PORT=80 make journeys-up
# then: http://oidc:9000/pick?who=dana   (choose who you are)
#       http://frontend/auth/login       (and sign in as them)
```

Most of the time you want the trace instead, which needs none of this:

```sh
npx playwright show-trace webapp/frontend/e2e/test-results/<test>/trace.zip
```

There is no `node` on the Windows work machine and none is needed: everything
runs in containers. If you have to touch `package.json`, run npm in
`node:24-alpine` with `node_modules` in a named volume, as
`docs/` and the CI workflow do.

---

## The stack

`docker-compose.e2e.yml` overlays the root `docker-compose.yml`. Read its header
for the reasoning; in short:

| Service | What it is |
|---------|------------|
| `redis`, `migrate`, `backend`, `worker`, `frontend` | the product, from the same production image targets CI builds, with `.env.e2e` for an environment |
| `db` | postgres, built (`e2e-db`) so its init script is baked in rather than mounted |
| `oidc` | **fake OIDC issuer** — the real sign-in code signs in against it |
| `fakebot` | **fake Discord bot** — the bot's HTTP contract and its Redis stream, plus a log of everything |
| `fake-ai` | **fake Whisper + LLM** — deterministic, instant, no GPU |
| `mailpit` | a real SMTP server that keeps what it is sent |
| `seed` | one-shot: creates the fiction through the API |
| `playwright` | the suite, built (`e2e-playwright`) from the official image with the specs and `node_modules` in it |

The three fakes and the seed all run the `e2e-fakes` image — the backend image
plus this directory at `/e2e` — because it already carries fastapi, uvicorn,
authlib, httpx and redis.

`bot` and `beat` are **not started** — the real bot needs a Discord gateway and a
guild; beat is a clock, and a journey that waits on a scheduled task is really a
unit test. Both are kept in the file behind a profile nothing enables, so it is
visible that they were a decision.

The Playwright container is on the Compose network and reaches the app at
`http://frontend`. That is deliberate: host-port juggling is where "works on my
machine" lives, and this arrangement behaves the same on Windows, on Linux and
on a CI runner.

### Nothing in the product exists for these tests

No test-only login endpoint, no seeded data in any image, no environment flag
that changes application behaviour. The fakes are *configuration*: URLs an
operator fills in anyway, pointed somewhere else. The one thing the harness
needed from the repository outside this directory is a `.gitattributes` line
keeping `*.sh` at LF, because a CRLF `webapp/postgres/init.sh` stops the
database container from starting on a Windows checkout.

---

## The fakes

### `fakes/oidc_issuer.py` — the identity provider

Serves `/.well-known/openid-configuration`, `/jwks`, `/authorize`, `/token` and
`/userinfo`, signing RS256 ID tokens with a key generated at start. Real PKCE
S256 verification, single-use codes, client secret checked, `redirect_uri`
checked, `state` echoed. The product's `app/auth/oidc.py` and
`app/routers/auth.py` run unmodified against it.

**Picking who signs in.** A real IdP would show a login form; this one keeps its
own session cookie, set by `GET /pick?who=<identity>`:

```js
await signInAs("dana");     // in a spec — does both hops for you
```

```sh
curl -s localhost:9000/identities | jq      # who this issuer can authenticate
curl -s localhost:9000/health               # and that it is up
```

By hand in a browser: see "Signing in from your own browser" above.

With no cookie and no `?login_hint=`, `/authorize` **refuses** rather than
defaulting to somebody — a run that silently signed in as the wrong person would
be worse than a red one.

The people live in `identities.json`, which the issuer, the seed and the specs
all read, so an ID token, a seed row and an assertion cannot disagree about who
somebody is:

| key | who | role |
|-----|-----|------|
| `dana` | Dana Whitlock (she/her) | GM of The Amberwake Accord, and the instance admin |
| `priya` | Priya Raghunathan (she/her) | player, plays Ossian Vale |
| `newcomer` | Wren Abiodun (they/them) | has never signed in — for journeys that need a stranger |
| `joaquin` | Joaquín Ferreira (he/him) | player in J4's campaign only, plays Lio Tanner — so J4's bell rows are nobody else's |
| `ines` | Ines Carvalho (she/her) | J2's own player (lane 10): in no seeded campaign, Discord linked, zone Europe/London — the one whose grid J2 changes (Sessions by DM on, Sessions email stopped) |

Dana is first in the list on purpose: the backend makes the first non-system user
it ever sees an admin, which is what lets the seed write the instance settings
through the real admin API.

### `fakes/fake_bot.py` — the Discord bot

The same routes the real bot serves (`/health`, `/notify`, `/test-channel`,
`/record/status`, `/record/start`, `/record/stop`, `/record/test`,
`/discord/guilds`, `/discord/channels`), the same `X-Bot-Key` check
with `secrets.compare_digest`, the same response shapes — **and the same Redis
stream consumer, and the same recording status** — plus a record of everything it
was asked.

**The D226 pickers.** `/discord/guilds` and `/discord/channels` answer from a
small fixed table (`DISCORD_PICKER_GUILDS`/`DISCORD_PICKER_CHANNELS`), keyed by
Discord user id — there is no real Discord membership to compute here, so the
fake just holds the answer the real bot would give. No seeded identity owns
the id the table lists (`900000000000000201`) on purpose: none of them needs
Settings → Discord's pickers by default, so a spec (or an operator poking at a
throwaway stack) links whichever GM it wants to test them with, through the
product's own `/api/bot/linking-tokens` + `/auth/link` flow — the same one
`seed.py`'s `link_discord()` uses for Priya and Joaquín — and gets this
fixture's two guilds and their channels back. A guild id the table doesn't
list for that user 404s, exactly as the real bot's guild-membership re-check
does.

That last part matters more than it sounds. A notification for a campaign with a
`guild_id` is published to the durable stream `qb:bot:events`
(`app/services/bot_pubsub.publish_bot_event`) and consumed by the bot through a
consumer group; HTTP `/notify` is a fast path only some tasks use. A fake
listening on HTTP alone would see **nothing** for the ordinary case, and a
journey asserting "the player was notified" would be asserting against silence.
Stream events appear in the same log with `"method": "STREAM"` and
`"path": "stream:qb:bot:events"`, so a spec filters them the same way.

```js
const events = await botRequests("stream:qb:bot:events");
expect(events.at(-1).body.event_type).toBe("session_confirmed");

const posted = await botRequests("/notify");   // the HTTP fast path
```

```sh
curl -s localhost:8098/__e2e/requests | jq              # everything
curl -s 'localhost:8098/__e2e/requests?path=/notify'    # one route
curl -sX DELETE localhost:8098/__e2e/requests           # start again
```

The shared key is **never** recorded — only whether it was right
(`"authorised": true`), so a CI artefact cannot leak it.

**It records, too (lane 5, #731).** The backend never asks the bot whether it is
recording: the recording panel, Table mode's bar, the live bar and the quick note's
stamp all read the status the bot *publishes* — `SET qb:recording:{guild}:status`
(15-second expiry) and `PUBLISH recording:{guild}`, every two seconds. So
`/record/start` keeps a recording per Discord server and publishes its status on those
keys, in the real bot's shape (`elapsed_seconds`, and `speakers` with `in_channel` —
J4's campaign's `table.voices` on its server and the two of `recording.tracks` anywhere
else, which is what "1 of 1 here" is counted from,
D120), until `/record/stop` publishes `{"active": false}`. A second start on a server
already recording is the real bot's 409, in its words; `/record/status?guild_id=`
answers from the same state. Nothing is handed to the backend on a session's stop —
that audio handoff is J5's, and the seed plays it (a test's is the fake's; see below).

```sh
curl -s localhost:8098/__e2e/recordings | jq     # what is being recorded now
curl -sX POST localhost:8098/__e2e/reset         # stop everything, drop queued answers
```

J4 resets before it starts and after it ends: the three projects share one stack, and a
project that died mid-recording would otherwise have the next one's Start refused.

A start answers `announced_in` — `"channel"` with the campaign's channel, `"voice_chat"`
without — and the live status carries it too, as the real bot's does. To make the next
start one whose announcement landed nowhere (D171: the bot records anyway, and the
recording panel tells the GM to tell the table), `curl -sX POST
localhost:8098/__e2e/announce-fails`. One start only; a reset disarms it.

**Test the bot (J4b, D124).** `/record/test` records a test on the same keys, with
`test_id` in its status, and after its `seconds` — or `/record/stop` with its `test_id` —
it **hands the test over as the real bot does**: one WAV per voice and a `speakers.json`
in `audio_temp/tests/{test_id}/`, then `POST /api/bot/recording-tests/{id}/audio` on the
backend with `X-Bot-Key`. So `fakebot` mounts the named `audio_temp` volume, as the seed
does. The WAVs are generated at run time by the stdlib `wave` module — never committed,
never a voice — and are **near-silence**, a tone about 44 dB below full scale: the
backend drops a track with no audible sample in it (#348), so a test of pure silence
could only ever end "Nobody was heard". The fake AI never listens; it answers from the
file names, so the lines are the fiction's. The handoff lands in the request log as
`"path": "handoff:/api/bot/recording-tests/audio"` with the backend's `answered` status;
a 404 (the GM closed the test first) deletes the folder, as the real bot does. A reset
stops a test *without* handing it over.

To make the bot fail on purpose (a channel the bot cannot see, say):

```sh
curl -sX POST localhost:8098/__e2e/next-response -H 'content-type: application/json' \
  -d '{"path":"/test-channel","body":{"ok":false,"reason":"not_found","message":"…"}}'
```

### `fakes/fake_ai.py` — Whisper and the LLM

`GET /health` + `POST /transcribe` in the bundled WhisperX server's shape, and
`POST /v1/chat/completions` in the OpenAI/llama.cpp shape. A request carrying a
JSON schema gets a **minimal instance generated from that schema**, so the fake
satisfies whichever of the product's structured calls it is serving without
knowing which one it is; a request without one gets prose.

Its header explains why this is a *server* rather than the `StubAsrProvider`
adapter that already exists: registering that adapter would put back the
foot-gun `app/providers/stub.py` deliberately removed, and `LlmProvider` is a
capability declaration rather than a transport, so there is no LLM adapter to
swap in at all. Faking the endpoint runs the real adapters instead, and needs no
product change.

Three calls are **scripted** instead, from the `recording` block of
`identities.json`, because J5 reads what they produce: the transcript (one
script per track, recognised by the Discord user id in the uploaded file's
name), the beats (recognised by their schema; each cites the stamp of the line
holding its phrase in the prompt it was sent, and one cites a second no line
starts on, so it fails verification), the highlights, and the recap — written
from the list of events the compose prompt carries, so a GM's strike or
rewording changes the next version. And the **wiki run** an approval starts
(#610): its three calls ask for JSON by prompt rather than by schema, so they
are recognised by how their prompts open, and propose `recording.wiki_suggestion`
from the chunk that mentions it. Unscripted, they got prose, and the run retried
for minutes before failing.

J3's three (lane 6, #732) are scripted from the `prep` block and recognised by the
output schema their tool sends: **the plan** (a minimal instance is one scene, one
secret and one NPC, all the same sentence), **a read-aloud**, and **names**, which
refuses fewer than two options where a minimal instance has one.

`GET /__e2e/requests` records what it was asked, including which field the
campaign's vocabulary arrived in (#577) and which scripted answer it gave.

### `mailpit` — the mail catcher

The backend sends through `smtplib` to a real SMTP server
(`app/notifications/email.py`), so this is a real one. The seed points the
instance's SMTP settings at it with `use_tls: false` — Mailpit's listener is
plain SMTP, and STARTTLS would fail the handshake and make every send a silent
no-op.

```js
const messages = await mail();
expect(messages[0].Subject).toContain("Session Confirmed");
```

Or read `http://localhost:8096` while the stack is up.

---

## The seed

`seed/seed.py`, run by `docker compose run --rm seed`.

It creates the fiction **through the product's own API, as the people
themselves** — signing in through the fake issuer with a cookie jar, then doing
what they would do in the UI. It does *not* use `app/cli.py` (which has three
commands, none of which creates a campaign — adding seed commands to it would put
code in the product that exists only for tests) and it does *not* write rows
directly (which would skip every validator and service the product applies, and
leave the journeys running against a database shape the app cannot produce).

If a seed step starts failing, the product broke. That is the right signal.

What it makes:

- Dana signs in first and is therefore the instance admin;
- Priya signs in, so she exists to be added;
- instance settings: SMTP → Mailpit, bot → `fakebot`, ASR and LLM → `fake-ai`;
- **The Amberwake Accord**, Pathfinder 2e (from the game-system registry if a
  content pack has been loaded, free text otherwise), owned by Dana, with Priya
  as a player, connected to a Discord guild that does not exist;
- **The Salt Marshal** and **The Tidewright's Bargain**, two weeks and one week
  in the past, played and recapped;
- **The Amberwake Council**, a week ahead, confirmed. The three are made in that
  order into a fresh campaign, so the product numbers them Session 1, 2 and 3
  (#760, D86); `identities.json` carries those numbers and the seed checks the
  server agrees. Session 3 is pencilled in when it is made and **confirmed as the
  seed's last act**, so "Session 3 is on" is the newest row the seed puts in
  Priya's bell: J2 reads it among her twenty latest in the third project too, after
  the first two have told her of a dozen more things;
- and what the campaign has *kept* — the `canon` block in `identities.json`,
  which J6 reads: the two recaps, four approved highlights over the two played
  sessions, a milestone, and one wiki entry carrying four timeline events;
- and what the table said about Session 2 afterwards, `canon.talk` (lane 7,
  #733): Priya's question to the table, answered by Dana and marked by Priya;
  Dana's note for GMs only inside it, and a GMs-only thread about the same
  session — both there to be *absent* for Priya in J6 — and one line and one
  veil in Table rules & safety. Made as the people themselves, through the
  discussions and safety APIs;
- **Sessions 4, 5 and 6** — "The Customs House at Low Tide", "The Ledger Room
  at Low Tide" and "The Water Gate at Low Tide" — played ten to twelve days ago
  (between Sessions 1 and 2, so `Last time` and `Previously on` stay Session
  2's) and **recorded**, one for each Playwright project to review — J5's
  fixture, the `recording` block in `identities.json`. See "The recording"
  below;
- **The Lanterns of Cortal**, J4's campaign (the `table` block): Dana's, with
  Joaquín playing — signed in here for the first time and his Discord linked the
  way Priya's is, and not Priya, because every evening J4 makes tells its players
  in the bell and J2 reads Priya's twenty latest rows. Pathfinder 2e from the
  registry (the rules search needs a system), its
  own invented Discord server, a wiki entry, a rules pack imported through the GM's
  own import with the affirmation, and two scenes — one for the night's cards, one
  made in prep and empty. It ends by asking Find's own search for "curfew", and
  stops unless both the wiki and the rules answer. See "The table" below.
- **The Saltglass Survey**, J3's campaign (the `prep` block): Dana's, with **no
  players and no Discord**, because prepping makes sessions and every session made
  tells its players — J2 reads Priya's bell and J4 Joaquín's. Pathfinder 2e from the
  registry, one session played a fortnight ago and recapped (the sheet's "Where we
  left it"), two open quests, one of them the players', and a rules pack with a
  creature and a rule imported through the GM's own import. It ends by asking the
  rules search for the creature. See "The prep" below.
- **The Blackfen Warrant**, J7's campaign (the `sheets` block, lane 11, #737):
  Dana's, with Priya playing, Pathfinder 2e from the registry and an invented
  Discord server of its own. The **mini character pack**
  (`webapp/backend/tests/fixtures/packs/pf2e-characters`, read out of the
  backend's own tree, which the seed's image carries) imported through the GM's
  own import, so there are ancestries, backgrounds, classes and feats to choose;
  and **Odile Marsh**'s page, the table's to read, with her block made through
  the sheet's own route from the built-in definition's fixture — and nothing of
  it shown. It ends by asking the rules search for the class J7 chooses, and by
  reading Odile's page as Priya, who must be handed no line of the block. See
  "The character" below.
- **Ines**, J2's own player (lane 10): signed in for the first time, her pronouns
  and zone set, and her Discord linked the way Priya's is. In no campaign — J2 adds
  her to the ones it makes — because J2 turns her Sessions × Discord DM on and stops
  her Sessions email, and Priya's grid is what every other journey's notices go by.

Two of those wiki events are `gm` and `player_private`, and they are seeded **so
that they can be absent**: the server filters a timeline by its reader, and a
player handed a GM's event is a leak on a page every member of the campaign
reads. A fixture with only public events would prove nothing about the rule. The
recaps are written with `PATCH /sessions/{id}`, the highlights published by
`POST /sessions/{id}/approve` (which is the only thing that sets `approved` —
there is no flag on a highlight), and **the story is not written at all**:
setting a summary fans out to `update_campaign_storyline`, which rebuilds the
body from every summarised session with no model involved, so the seed waits for
it. Writing one by hand would set `manually_edited_at` and take that path out of
the run.

And it *asserts each fake is wired*, through the product's own buttons rather
than by poking the fake: the admin bot ping, the LLM test, the Whisper test, the
test email arriving in Mailpit, and the `session_confirmed` event reaching the
fake bot over the stream. Each of those is one line and each turns a silent
mis-wiring into a failure that names itself, instead of into a journey failing
three lanes later for a reason nobody can see.

The campaign has Discord connected because the prototype's does, and because
that is what puts its notifications on the durable path. A journey that needs the
no-Discord case — the brief's constraint 3, "a group that does not use Discord
must be able to schedule by email" — creates a campaign of its own without a
guild.

### The recording (J5's fixture)

J5 is "after the session: the checklist, transcript and summary review", and
there is nothing to review unless the backend has transcribed, extracted,
validated and composed something. So the seed plays the bot at `/record stop`.

**Three times, one evening per project.** J5 is the one journey that has to
mutate seeded state — approving is the thing it is about, and a GM does not
approve an evening she made a minute ago — and approving publishes the
highlights, moves the audio to the bin and posts to Discord, while its strikes,
rewordings and rewrite change the summary. The three projects run one after
another against one database, so each reviews an evening of its own
(`recording.sessions`, keyed by project: 4 is `desktop`'s, 5 `phone`'s, 6
`keyboard`'s). It is the only arrangement in which a failure half way through
one project cannot hand the next something already approved. Restoring in an
`afterAll` was the alternative, and it is exactly the step a failed run skips.
What J5 changes still shows elsewhere: an approved evening's highlights are
published, so J6 asks the server which of the three are approved before it
counts the "Said by" choices (`publishedSpeakers`), and takes everything else
— the chapters, the timeline's rows — from the fixture.

**The instance default bins audio on approval, not on transcription** (#834),
so the audio is `ready` when J5 opens it with no campaign override needed to
arrange that, and approving is what bins it: the case D95's one question names
the bin in.

Then, once for all three evenings and then for each:

1. **Priya's Discord account is linked through the bot's own flow** (once). The seed
   stores a one-time token as the bot does (`POST /api/bot/linking-tokens`,
   which lands as `discord_link:<token>` in Redis DB 0), opens
   `/auth/link?token=` as Priya and confirms it, and polls `GET /api/bot/link-status/{token}`.
   Dana's is left unlinked, so one track resolves to a campaign member and the
   other stays an unmatched speaker (SE-142).
2. **It writes the tracks at run time.** One 16 kHz mono WAV per speaker, named
   by the Discord user id, and a `speakers.json`, into
   `/tmp/questboard-audio/<session_id>/` — the **named** `audio_temp` volume,
   which the `seed` service mounts as the backend and worker do. Each track is a
   quiet tone while its speaker's lines are spoken and silence elsewhere: the
   fake transcriber never listens, but the pipeline drops a track with no
   audible sample in it (#348). **No audio is ever committed** (repo
   `CLAUDE.md`); these files exist for the length of one run and `down -v`
   removes them. The `e2e-fakes` image owns the directory, as the bot's image
   does, because a fresh volume takes its owner from the first image that has
   the path and the product images do not.
3. **It hands them over as the bot does**, `POST /api/bot/sessions/{id}/audio`
   on the backend's own address with `X-Bot-Key` from `.env.e2e`, and waits for
   `audio_processing_status` to leave `processing`.
4. **It asserts what came out**: `ready`, because the campaign keeps its
   recordings (worked out from the retention settings, not assumed — and the
   seed stops if the instance cap would bin them anyway); every scripted line
   in the transcript; the recap's paragraphs; the run's beats — five that
   verify, one of them `table_admin`, and one that fails; Priya proposed as
   having spoken and `Dana` unmatched; and every post-session task settled,
   none failed.

The fake AI scripts all of it from the same `recording` block (see
`fakes/fake_ai.py`), so a spec can assert the strings.

### The table (J4's campaign)

J4 is "a live session: start recording, run the table, reveal, take notes, stop", and
**running an evening moves the calendar**: Start puts the session in progress (D116), and
the evening ends played. In The Amberwake Accord that session would become This week
and then Last time for every journey after J4, and J0, J2 and J6 assert Session 3 and
Session 2 there. So J4 runs in a campaign of its own, and **each project makes its own
evening at run time**, confirmed ten minutes ahead, with the cards it needs put on its
shelf through the API. Ten minutes is not arbitrary: This week lists a confirmed session
only while its time is still to come (`home_service.this_week_candidates`), and the
start window (D123) opens thirty minutes before it — a session the seed made would have
left both by the time the keyboard project runs, forty minutes later.

A project that fails half way leaves an evening unfinished, so J4 marks any J4 evening
still on the calendar, or still being played, as played — before it starts and after it
ends — and resets the fake bot both times.

### The prep (J3's campaign)

J3 is "a GM preps: notes, the prep sheet, cards on the shelf, open quests" (#732, lane
6). **Each project makes the two sessions it preps**, three and four weeks out, under
names unique to the run, and finds them by their numbers: Planning's Sessions ahead,
the Contents' "Prep · Session n" and the scene list all show the other projects' too,
because the three share the campaign. Nothing else J3 makes is anybody else's: its
scenes, quests and runs carry the run's stamp.

Its one piece of shared state is a **pin**. A pin rides every later sheet, and the
next project's sessions are later sheets, so J3 ends every open pin in the campaign
where it started — before it begins (a project that failed half way) and after it
ends — through Planning's own Unpin.

The fake AI answers **the plan, the read-aloud and names** from the `prep` block,
recognised by the output schema each tool sends (every tool has sent one since lane 6's
PR 2). The rest of the tools get a minimal instance of their schema, as before. J3 also
asserts the invisible half of a refused Read-aloud — nothing reached the model — with
`aiRequests()`.

### The character (J7's campaign)

J7 is "a character: started, shown a block at the table, and levelled up" (#737,
lane 11). Reach level 2 adds a milestone to the campaign's history, and J6 counts
the timeline's rows; a block is shown at the table only while an evening is being
played, which moves the calendar; an XP award to the party would be Ossian Vale's
too. So it happens in a campaign of its own, and **each project makes the
character it levels**, under a name unique to the run, and the evening it shows
the block in (started through the API: J4 walks Start).

**Pathfinder, so no dice.** PF2e's attributes are boosts and its hit points a
sum, so nothing J7 asserts depends on what a die came to. The dice — 4d6 drop the
lowest, a level's hit-point die — are the backend's unit tests', where the RNG is
injected.

Three things one project does would be in the next one's way, so J7 **puts the
campaign back** before it starts and after it ends, through the API the pages
use: a block shown is shown for good (D206), so it is taken back; a player's
first character is the one she plays and a second is not (and so is in no party
to be awarded anything), so Priya's characters here are removed, and anything
she left half-made is thrown away; the XP it awarded is removed from the ledger;
and an evening still on is ended, with the fake bot reset.

**A save is awaited from the server, not read off "Saved at …".** The step
saves itself 800 ms after the last change, and for those 800 ms the page still
says "Saved at" of the save *before*. A spec that trusted the words left the
page while the save was on its way — which is how J7 found that a draft the
server already held was sent again on return and refused as "someone else
changed this sheet" (`editState.js`, `unsavedOf`). J7's `saved()` asks the
server for the character and waits until it has what was chosen.

It is deliberately not a reconciler: run against a stack whose volumes survived,
it finds what exists and leaves it alone, but it will not repair a half-seeded
one. `make journeys` starts from `down -v` every time, so that is the only case
that matters.

**Every test that mutates creates what it mutates, under a name unique to the
run.** The seeded campaign, its three sessions and its canon are read-only
scenery. A spec that renames Session 3, or approves a recap that is seeded
unapproved, breaks every other spec — in an order-dependent way, because the
three projects share one database and run one after another. J0 and J6 are
deliberately read-only for that reason, and so is J2's first test; J2's lane 4
half creates the sessions it votes on, and the campaign without Discord it
schedules by email, under names unique to the run. Its lane 7 half asks its
question on the session it made, under a title unique to the run, and sends its
anonymous suggestion into a campaign of its own: the GM's count of what waits is
per campaign, and three projects sending into the seeded one would each count
the others'. Its lane 10 half (#736) uses a Discord campaign and a no-Discord one
of its own, each made **once per stack** and found by name after that, with
every project making its own sessions inside: `POST /api/campaigns` is limited
to twenty an hour, and the three projects of a local run spend one allowance — a
campaign per test per project took the keyboard project over it. It changes only
Ines's grid, and turns her Sessions email back on before relying on it, because
the previous project ended by stopping it. The bell check in the first test asks
the server, page by page, for the seeded Session 3 row rather than the panel's
newest twenty, which every earlier J2 run — and any retry — pushes it out of
(#887). J4b tests the bot in the seeded campaign because a test attaches to
nothing and changes nothing; it deletes every run it makes, before it starts as
well as as it goes, and records its D171 evening in a campaign of its own (once
per stack, the same way). J5 cannot create what it
reviews — a recording is the seed's to make — so the seed makes one per
project, and J5 touches only its own.

---

## Writing a journey

```js
import { test, expect, campaign } from "./fixtures.js";

test.describe("J3 a GM preps", () => {
  test("Dana writes notes and puts cards on the shelf", async ({
    page, signInAs, axe,
  }) => {
    await signInAs("dana");
    await page.getByRole("link", { name: campaign.name }).press("Enter");
    await expect(page.getByRole("heading", { name: "Prep" })).toBeVisible();
    await axe();
  });
});
```

Rules, all of which have a reason:

- **Roles and visible names, never CSS classes.** `getByRole("button", { name:
  "Send my votes" })`. A spec written against a class is a spec that breaks when
  a lane restyles something and passes when a lane breaks the label an assistive
  technology reads out.
- **`axe()` on every page the journey reaches.** That is the rule from #726 and
  the reason the scan is a gate rather than an audit somebody does once.
- **Wait for the slowest thing on the page before you scan it**, and pick that
  thing deliberately — the last request the page makes, not the first. A page
  that loads in two waves will happily pass a scan of its first one. This cost
  J6 a red CI run (#726): the session page fails `color-contrast` on thirteen
  nodes, every one of them in a second wave (the roster's chips, the
  post-session checklist), and the two assertions before its `axe()` were
  satisfied by the first wave alone. The chips then landed *inside axe's own
  injection window*, so whether the scan saw them was decided by how fast the
  machine was: twelve green runs locally, red on the runner. A scan whose
  target is a race certifies nothing, and it fails in the place least likely
  to be believed.
- **Create what you mutate**, under a unique name (`` `Session ${Date.now()}` ``
  or similar). See the seed section above.
- **Three projects, one spec.** Do not write a phone variant; write the journey
  so it works on all three. If a step genuinely cannot be done by keyboard, that
  is the bug — WCAG 2.2 AA, 2.1.1 Keyboard.
- **Assert the invisible half.** "The player was notified" is `botRequests()` or
  `mail()`, not a banner. The banner is what the GM sees; the notification is
  what actually has to happen.

### The fixtures

| Fixture | What |
|---------|------|
| `signInAs(who)` | the two-hop real sign-in, for a key from `identities.json` |
| `axe(options?)` | scan this page, fail on a WCAG 2.2 AA violation |
| `openAccount()` | open whatever carries "you" here, and return that region |
| `closeAccount()` | shut it again (Escape) |
| `openContents()` | open the Contents — rail or sheet — and return that `nav` |
| `goVia(name, url)` | follow a Contents entry by name, and wait for the address |
| `botRequests(path?, since?)` | what the backend asked the bot to do |
| `aiRequests(kind?, since?)` | what the backend asked the fake AI (`"chat"` or `"transcribe"`), each with the `scripted` answer it got |
| `aiNow()` | the fake AI's clock, for `since` — "nothing was sent after this" on one clock |
| `mail()` | what Mailpit has caught |

And one for a journey with two people in it: `openAs(browser, testInfo, who)`
opens a second browser context with this project's device, signs `who` in, and
returns `{ context, page, person }` — guarded in the `keyboard` project exactly
as the fixture's `page` is. J2 uses it for Dana and Priya taking turns, signed
in once each for the whole act: a sign-out and back in at every turn would cost
a sign-in per turn against the limiter.

Also exported: `expect`, `people`, `campaign`, `canon`, `recording`, `fiction` (J3's, J4's and
J7's blocks are read off it: `fiction.prep`, `fiction.table`, `fiction.sheets`), `signOut(page)`, and
the origins (`FAKEBOT_ORIGIN`, `FAKE_AI_ORIGIN`, `MAILPIT_ORIGIN`, and
`OIDC_ORIGIN` for a journey that signs in through a page's own door).

### The shell has two shapes, so ask by meaning

Lane 1 (#727) put `src/shell/AppFrame.jsx` around every signed-in page, and two
of its pieces are **different controls** depending on the width:

| | wide (`desktop`, `keyboard`) | phone |
|---|---|---|
| who you are | the identity disc — a button named **"Your account"** opening a `role="menu"` named "Account" | no disc; the account rows ride inside the Contents sheet |
| where you can go | the Contents **rail**, a `nav` named "Contents" | a button named **"Contents"** opening that sheet |
| what is waiting | a button named **"Notifications"** (`, N unread` when there are any) | the same |

It switches on a container query at 640px, not on a media query and not on the
project's name. `openAccount()` therefore chooses by what is *visible* and hands
back the region, so a spec that wants Profile, Admin, the theme or Sign out asks
for the row and lets the helper find the door. It opens with Enter, so the same
call works in the `keyboard` project.

One wrinkle worth knowing: the two shapes expose the same rows with different
roles — the popover is a `menu`, so its rows are `menuitem`s; the sheet is a
`nav`, so its rows are ordinary links and buttons. `j0-smoke.spec.js` has a
three-role `accountRow()` helper for exactly this. Both spellings are
defensible, so it is a fact to work with rather than a bug to file.

### The keyboard project is enforced, not requested

In the `keyboard` project the `page` fixture is a proxy whose `click`, `dblclick`,
`tap`, `hover`, `check`, `dragTo`, `mouse` and `touchscreen` **throw**, and the
same applies to every locator derived from it. A journey that passes there passes
without a pointer, as a matter of mechanism rather than of the author's
discipline. Use `press("Enter")`, `keyboard.press("Tab")`, and assertions on
`:focus`.

### The accessibility baseline

`a11y-baseline.js` lists what is already wrong, page by page, element by
element, with who fixes it. Anything not on that list fails the run — including
a new violation of the same rule on the same page, because a tolerated entry has
to name every element the violation reports.

Keys are exact pathnames, `"*"` for something the shell puts on every page, or
a **pattern** in react-router's own `:param` spelling — `/campaigns/:id` — for
a page whose address carries a per-run id or UUID that no literal key could
ever match. Lookup for a pathname tries the exact key first, then the first
pattern key (declaration order) whose shape matches; `"*"`'s entries are not
part of that fallback and apply in addition, always, because a shell-wide
defect isn't about which page you're on.

**Every entry must name the issue that clears it**, inside `owner` (e.g.
`owner: "lane 2 (#728) rebuilds the signed-out pages"`). This is enforced at
import time — an entry with no `#<number>` in its `owner` throws as soon as
the module loads, failing every test file, rather than sitting as debt nobody
is on the hook for.

Entries come in two kinds and the difference is the point:

- **`legacy`** — a page the redesign has not reached. Expected to fail; the lane
  that rebuilds it deletes the markup.
- **`bug`** — a defect in code already built to the bar. Printed as `BUG` on
  every run so it cannot quietly become furniture. There are two right now, both
  found by this harness on its first run against lane 1's shell, both in lane 0's
  `Menu`: `aria-required-children` on the account menu's panel, and the person's
  own name in it at **1.14:1** (`.menu` sets a paper background and no `color`,
  so it inherits `--chrome-ink` from the app bar it hangs off). See the file for
  the diagnosis and the one-line fix.

A count-based ceiling was tried instead of the element list, because axe's
selectors churn when an ancestor changes. It hid the 1.14:1 bug within one run —
with the menu open the "New Campaign" button is covered and drops out of the
scan, so the count stayed under its ceiling while a real defect took the free
slot. The list is the gate; re-reading it when markup moves is the price.

The baseline exists because the harness lands *before* the lanes that rebuild
the pages it walks. Making the scan advisory would have made the gate decorative
on the day it was introduced; re-colouring markup that lane 1 deletes would have
been churn decided by eye.

Removing an entry is the deliverable. To see how far a page still has to go:

```sh
QB_E2E_STRICT_A11Y=1 make journeys ARGS="--grep J0"
```

The failure message carries axe's own sentence for each element — the measured
ratio, the missing child role — so a red run is diagnosable from the log without
re-running the scan by hand.

---

## Things that will bite

- **The Playwright image tag and `@playwright/test` must match.** The image ships
  the browsers that version expects. The image is named once, in the
  `Dockerfile`'s `e2e-playwright` stage (CI's pull step reads it from there), and
  the package in `webapp/frontend/package.json`. `make check-versions` fails when
  they differ, and Renovate moves both in one PR.
- **`PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`** is set in the `frontend-dev`,
  `frontend-builder` and `e2e-playwright` Dockerfile stages and in the CI
  frontend job. Without it, every `npm ci` downloads ~400 MB of browsers — which
  nothing in the frontend images can launch, and which `e2e-playwright` already
  has at `/ms-playwright`.
- **Never add a `volumes:` entry with a host path to `docker-compose.e2e.yml`.**
  See "Nothing is mounted from the host" above; a test enforces it. If you want
  one for a local loop, it belongs in `docker-compose.e2e.dev.yml`.
- **`POST /api/campaigns` accepts eight fields and silently drops them.**
  `CampaignCreate` declares `guild_id`, `notification_channel_id`,
  `vote_notification_mode`, `vote_auto_close_hours`, `recap_email_enabled`,
  `journal_entry_enabled`, `narrative_style` and `transcription_language`;
  `campaign_service.create_campaign` copies only name, game system, description,
  webhook, timezone and reminder offsets onto the row. A create that looks like
  it connected Discord leaves the campaign with no guild. The seed therefore
  creates and then `PATCH`es. Worth a product issue — the API should honour them
  or refuse them.
- **Sign-in is rate limited to 10/minute per client IP** (`app/limiter.py`), and
  every Playwright worker in the container shares one IP. That is why the suite
  runs one worker by default; raise `PLAYWRIGHT_WORKERS` deliberately. Since
  lane 3 filled in the rest of J1 the suite signs somebody in eight times per
  project — four of them J1's, one of those Wren through the invitation's own
  "Sign in to join" — so twenty-four a run, which is over the limit; `signInAs`,
  and J1's invitation step, wait out a 429 and try again rather than failing —
  **a sign-in added to this suite costs three, not one**. The limiter is real
  product behaviour and is deliberately not turned off for the stack. (The
  two-person journeys since — J2's lane 4 half, J4, J5 — sign each person in once
  for the whole journey, through `openAs`, for exactly this reason.)
- **Git Bash rewrites a leading-slash argument** into a Windows path, so the
  runner is invoked as `sh e2e/run-suite.sh` (relative), never
  `sh /app/e2e/run-suite.sh`.
- **`.env.e2e` is committed and contains nothing secret.** Read its header before
  adding a line. It is un-ignored by exact name in `.gitignore`; a real `.env` is
  still ignored, and this stack cannot read one — the overlay replaces every
  service's `env_file` rather than appending to it.
- **`npm ci` happens at image build time**, in the `e2e-playwright` stage, which
  also writes the lockfile hash `run-suite.sh` checks — so the default run
  installs nothing and starts the suite immediately. Under `QB_E2E_DEV=1` the
  `node_modules` volume starts empty, `run-suite.sh` installs once, and every
  run after that skips it because the hash matches. That volume **survives
  `down -v`** (Compose does not consider volumes belonging only to a profiled
  service, and `playwright` is in the `tools` profile), which is the behaviour
  worth having: correctness is the hash, not the teardown. To force it:
  `docker volume rm questboard-e2e_qb_e2e_modules`.
