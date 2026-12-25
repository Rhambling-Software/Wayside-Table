# Wayside Table Operations

This guide covers production deployment, updates, backups, migrations, and routine admin operations.

---

## Prerequisites

- Docker 24+
- Docker Compose v2
- A configured OIDC provider
- A public domain and reverse proxy for TLS termination
- A Discord application and bot token if you want bot features

See [INTEGRATIONS.md](INTEGRATIONS.md) for OIDC and Discord setup.

---

## Initial production deployment

### 1. Clone and configure

```bash
git clone https://git.rhoving.com/rbrooks/Wayside-Table.git wayside-table
cd wayside-table
cp .env.example .env
```

Update `.env` with real secrets and public URLs.

Important values:

| Variable | Purpose |
|---|---|
| `APP_URL` | Public frontend URL |
| `QUESTBOARD_PUBLIC_URL` | Public URL used in Discord account-linking flows |
| `OIDC_REDIRECT_URI` | Must match `{APP_URL}/auth/callback` |
| `SECRET_KEY` | App/session secret **and** the key that encrypts sensitive settings at rest. Back it up with the database: a dump without it can't recover those settings. See "Restoring from a backup". |
| `POSTGRES_PASSWORD` | Application DB password |
| `POSTGRES_MIGRATE_PASSWORD` | Migration DB password |
| `BOT_API_KEY` | Shared secret between webapp and bot |
| `DISCORD_BOT_TOKEN` | Discord bot token when bot features are enabled |

### 2. Start containers

```bash
docker compose up -d
```

Or:

```bash
make up
```

### 3. Migrations

Migrations apply automatically. The `migrate` one-shot service runs
`alembic upgrade head` (as `questboard_migrate`) after the database is healthy
and before `backend`/`worker`/`beat` start, so a fresh install creates its
schema on the first `up` with no manual step, and app services never boot
against an old schema.

For a **major** upgrade where you want a preflight check and a pre-migration
backup, run the guarded flow explicitly **before** bringing up the new stack
(the automatic path does neither):

```bash
make migrate-safe
```

It runs from the **new** release (#1045), without touching the running
services. It first fetches the new image (`docker compose pull` on an image
host, `docker compose build` on a source build, decided by asking Compose
whether the `migrate` service has a `build:` section), then runs, each in a
throwaway container of that image:

1. `python -m app.cli db_preflight`
2. `python -m app.cli backup_now` (to `./backups`, where `make backup-now`
   writes)
3. `alembic upgrade head` (the `migrate` service, with its own credentials)

It stops at the first step that fails and says which one. Afterwards
`docker compose up -d` starts the new release; the `migrate` service then finds
nothing to do.

### 4. Configure reverse proxy

TLS termination happens externally. Point your reverse proxy at the frontend HTTP port exposed by the Wayside Table stack.

**Foundry needs WebSockets and TLS (v5.0, #5).** Wayside Table's Foundry module
connects from the GM's open world to `wss://<your Wayside Table>/api/foundry/ws`
and holds that connection while the world is open. Your proxy must pass
WebSocket upgrades on that path (Caddy and Traefik do by default; nginx needs
`proxy_http_version 1.1` and the `Upgrade`/`Connection` headers, as
`webapp/frontend/nginx.conf` already has for the stack's own nginx) and must not
close an idle connection in under a minute. The module is served with your
`APP_URL`, so set that to the public `https://` address: a Foundry page on
`https` can't open a plain `ws://` connection.

**Foundry portraits on a home network (#1428).** A linked character's Foundry
portrait becomes its wiki page's picture when the page has none. Wayside Table
fetches it only from the https origin the world was paired from, and refuses
private and loopback addresses. If your Foundry is on your own network
(`foundry.lan` and the like), an administrator opens Admin → Discord, goes to "Foundry
worlds on your network" and chooses Trust on that world: that one world's own
host may then resolve to a private address, and nothing else may. The approval
is per world, so another GM's world claiming the same host gets nothing. It
names the address the administrator saw, so it never carries to another
address, and Wayside Table withdraws it whenever the world is paired again.
Cloud-metadata addresses are refused even when trusted. A world paired before this release has no
recorded origin until it is paired again.

#### Anonymous submissions and your logs

Table rules & safety lets anyone in a campaign send the GMs a suggestion or a
concern **anonymously** (#121). Wayside Table stores no sender and only the day it
was sent, and keeps the one request that sends it out of every log it controls:

- **uvicorn's access log** and **slowapi's rate-limit warning** drop it
  (`UNLOGGED_PATHS` in `webapp/backend/app/logging_config.py`);
- **the frontend image's nginx** turns `access_log` and `error_log` off for it
  (`webapp/frontend/nginx.conf`).

**Your own reverse proxy in front of the stack logs it unless you tell it not
to**, and its line is the sender's address and the second they sent it. On a
self-hosted server the GM is very often the person who can read those logs, so
the page's promise ("Not even the GM can see who sent it") depends on this.
Turn logging off for exactly this path:

```
POST /api/campaigns/<campaign id>/safety/submissions
```

As a regex: `^/api/campaigns/[^/]+/safety/submissions/?$`. For example:

```nginx
# nginx
location ~ ^/api/campaigns/[^/]+/safety/submissions/?$ {
    access_log off;
    error_log /dev/null;
    proxy_pass http://questboard-frontend;   # your usual upstream
}
```

```caddy
# Caddy 2.8+ (older releases call the directive skip_log)
@safety path_regexp ^/api/campaigns/[^/]+/safety/submissions/?$
log_skip @safety
```

Traefik's access log can filter by status code and duration but not by path, so
behind Traefik the only way to keep this request out of it is to leave the access
log off.

A load balancer, a CDN or a WAF in front of the server is one more log with the
same line in it; check each of them. Error reporting (`SENTRY_DSN`) sends no
client address unless you have turned on Sentry's `send_default_pii`, which
Wayside Table doesn't.

#### Campaign imports and your proxy's upload limit

A campaign's export can be imported into another Wayside Table (New campaign →
Import a file, and Admin → Import a campaign). The file can be large: the limit
is **1 GB unless an administrator changes it**, on Admin → Import a campaign,
between 100 MB and 4 GB.

Wayside Table enforces that limit in one place, the backend, which counts the
upload as it arrives and refuses one that is too large with a message the
person importing can read. The frontend image's nginx therefore sets **no body
limit on that one route** and passes the upload through without buffering it
(`location = /api/campaigns/import` in `webapp/frontend/nginx.conf`). Every
other `/api/` route keeps nginx's own limit.

**Your own reverse proxy has a limit too, and it is usually much smaller**
(nginx: 1 MB; Cloudflare's free plan: 100 MB). An import larger than it is
refused by the proxy with its own error page, before Wayside Table sees it, and
the import form can only say that the file was too large for the server. For
exactly this path, raise the proxy's limit to at least the import limit, and
give it time: a gigabyte takes minutes to upload and then to read.

```
POST /api/campaigns/import
```

```nginx
# nginx
location = /api/campaigns/import {
    client_max_body_size 0;          # or the import limit, with room to spare
    proxy_request_buffering off;     # do not hold the upload in a file first
    proxy_http_version 1.1;
    proxy_read_timeout 1800s;
    proxy_send_timeout 1800s;
    proxy_pass http://questboard-frontend;   # your usual upstream
}
```

```caddy
# Caddy: no body limit by default. If you set one, exempt this path:
@import path /api/campaigns/import
request_body @import {
    max_size 5GB
}
```

Traefik has no body limit unless a `buffering` middleware sets one
(`maxRequestBodyBytes`); leave that middleware off this route. Behind a CDN or
tunnel with a fixed upload cap, the cap is the real limit: set Wayside Table's to
match, so the refusal is the one in words.

Exports go out through the same proxies as a download with a `Content-Length`.
They need no setting, but a proxy that buffers responses needs the disk for it.

### 5. Finish admin setup

After first sign-in:

- set up your transcription and summary models under `Admin → AI models`
- check the bot's address and key under `Admin → Discord`
- configure any campaign Discord settings you need
- optionally grant another admin with `make set-admin EMAIL=user@example.com`

---

## Choosing a transcription provider

`Admin → AI models → Turning speech into text` picks what listens to your
recordings. There are 2 options and the difference between them isn't
mainly about quality.

| Provider | What it is | Model field |
|---|---|---|
| **Bundled WhisperX (local)** | The transcription server you run yourself, on your own hardware. The default, and what every deployment before v4.2.0 used. | Ignored: the server loads one model at startup. |
| **OpenAI-compatible (OpenAI, Groq, …)** | Anything speaking `POST /v1/audio/transcriptions`: OpenAI, Groq, or a compatible server of your own (faster-whisper-server, speaches, LiteLLM, a gateway). | `whisper-1` on `api.openai.com`, `whisper-large-v3-turbo` on `api.groq.com`, **required** on any other host. |

The provider is detected from the endpoint's **host**, and only
`api.openai.com` and `api.groq.com` are recognized: everything else is treated
as the bundled server, which is what an unset provider has always meant, so
**nothing changes for an existing deployment on upgrade**. If you run your own
OpenAI-compatible transcription server on your own domain, select the provider
explicitly; no URL can tell Wayside Table that.

### The thing to decide before you switch

**With a managed provider, your session audio leaves your machine.** Every
per-speaker track of every recording is uploaded to a third party, who
transcribes it under their own retention and training policies. If you
self-host Wayside Table *because* your table's recordings shouldn't go to a
cloud service, this is the setting that undoes that, and no amount of
transcription accuracy is worth it. Nothing forces the change: the bundled
server remains the default and is a fully tested path.

What you get in exchange is real: measured word-level timestamps rather than
timings interpolated across each sentence (so jumping to a quote lands on the
word), no GPU to own or keep running, and (on Groq's turbo model) a session
transcribed in a fraction of the time. `Admin → AI models` will show the
difference in the "What your AI can and can't do" panel: the
bundled server lists two gaps there, the OpenAI-compatible one lists none.

**The numbers behind that trade** (published list rates per hour of audio for
every candidate transcription and summarization provider, what a 3.5-hour
5-player session costs on each, and a side-by-side of what each one keeps and
for how long) are in the provider evaluation attached to issue #360 (an internal working
document, kept out of the published tree). Two
findings from it are worth knowing even without the file: ASR dominates a
managed session's bill, so the silence-trimming pre-pass is the biggest cost
lever you have; and every managed provider evaluated keeps your audio or its
transcript for up to 30 days by default, with the cheapest headline rate in the
market conditional on letting that provider train on it. Wayside Table doesn't
recommend or ship pointed at any managed provider, and the evaluation doesn't
change that.

### The 25 MB limit and what the pipeline does about it

OpenAI and Groq both accept at most 25 MB in one request. That is about
**13.6 minutes** of the 16 kHz mono audio the bot writes, so a per-speaker
track from a 3-hour session is far too large to send whole.

Wayside Table handles this itself, and you don't need to configure anything:

- Each track is cut into its **speech spans** (the same silence-trimming
  machinery as the VAD option) and each span is transcribed on its own, with
  its timestamps mapped back onto the session timeline. This happens **even if
  you have silence trimming switched off**, because otherwise every track would
  be refused unsent; you will see a warning in the worker log saying so, and
  the default thresholds are used. Turn trimming on yourself if you would
  rather choose them.
- A span that is *still* too long (which is what you get if your noise floor
  is set so high that no silence is detected at all, and the whole track comes
  back as one span) is cut again into fixed windows that overlap by two
  seconds, so the model hears a word straddling a cut from both sides. Each
  window keeps only the half of the overlap nearer to it, so nothing is
  transcribed into the transcript twice and nothing is dropped at a seam.
- If a chunk is refused anyway, that span is skipped and counted, and a track
  that loses more than a quarter of its spans **fails the run** rather than
  producing a transcript that is quietly missing a third of the evening.

With trimming off, a track longer than thirty minutes is also sent in
overlapping windows, whatever the provider accepts, so each request can finish
within its time limit. Nothing is trimmed from it.

**ffmpeg is required for all of this.** It is present in the worker image; this only matters if you run the worker
somewhere custom.

A track's spans are cut twenty-five at a time by one ffmpeg process, not one
process per span: a 3-hour, 5-speaker session is around 1,300 spans,
and starting ffmpeg that many times used to cost minutes before transcription
began. A batch is a short burst of about 65–80 MB in the worker, against
56 MB for a single cut; twenty-five rather than more because the worker runs
under a 1 GB limit and larger batches save only a second or two per track. If
a batch fails for any reason the worker logs
`Cutting N span(s) of '<speaker>' in one ffmpeg run failed (…); cutting them
one at a time instead` and does exactly that, so the line is worth knowing
about only because it means that track was cut the slow way: the transcript is
the same either way.

### Pointing at Groq

Groq's base URL contains its own `/openai/v1`, and Wayside Table appends the rest
of the path itself:

- **Where it runs:** `https://api.groq.com/openai/v1`
- **Key:** your Groq key
- **Kind of server:** leave on "Work it out from the address" (the host is
  recognized) or set `openai` explicitly
- **Model:** blank for `whisper-large-v3-turbo`, or name another

For OpenAI, use `https://api.openai.com/v1` and leave the model blank for
`whisper-1`. For your own server, give the full base URL and **name the model**:
there is no way to guess what a private endpoint serves, and a save without one
is rejected with a message saying so rather than failing hours later on a
recording that has already been made.

Use **Test it** after saving. It now sends a second of silence through
the provider you configured, so it tests the endpoint the pipeline
will use rather than a wire format it might not speak.

---

## Recording a table in one room

A GM can record a table that plays in one room from a phone or laptop
microphone, or upload a recording they already have (#1541). On the session's
Recording panel, **Record from** offers Discord, this device's microphone, or a
file. After the audio arrives, a room recording follows the same path as a
Discord recording (transcript, summary, highlights, notices, retention), with
one difference. A room is one track, so the transcription server has to tell the
voices apart. Wayside Table writes the transcript as Voice 1, Voice 2 and so on,
and the GM names each voice before the summary is written.

**A transcription server that separates voices.** This is the one hard
requirement, and Admin → AI models doesn't show it. Wayside Table sends the
whole recording in one `POST /transcribe` with `diarize=true` (and no `speaker`
field) to the bundled WhisperX server, which must run its API version 3
(iac-repo #1271). Check it:

```bash
curl -s http://<your-asr-host>:8091/health
```

The answer must show `"api_version": 3` and `"diarization": true` under
`capabilities`. A server that doesn't, and every OpenAI-compatible endpoint,
makes the recording fail with "The transcription server can't separate voices.
An administrator can update it."

The voice separation uses pyannote models, which Hugging Face serves only with
a token, so the transcription server also needs a Hugging Face token. The token
belongs to that server, not to Wayside Table: nothing in Wayside Table's `.env` or
Admin settings holds it. Setting it up is part of that server's own deployment
(iac-repo). A Discord recording doesn't need any of this.

**Time and slots.** A room recording is one long request. Wayside Table waits for
the longer of `QB_ASR_TIMEOUT_SECONDS` and 1 hour for the server to answer (a
3-hour recording takes about 10 minutes on the bundled server). It takes one
transcription slot like any other session, so it queues behind the cap in "AI
Concurrency Caps" below.

**The microphone and your proxy.** The browser only offers the microphone on an
`https` page (or `localhost`), and only if the response says the site may use
it. The frontend image's nginx sends
`Permissions-Policy: microphone=(self)` (it sent `microphone=()` before 5.4.0).
If your own reverse proxy sets a `Permissions-Policy` header, make sure it
allows `microphone=(self)` as well, or the browser blocks the microphone and the GM sees "The browser blocked the
microphone". Uploading a file doesn't need it.

**Uploads.** The browser sends the audio in pieces of at most 8 MB as it
records, so a closed page or a lost connection costs minutes of audio, not the
session. One session's room recording is limited to 2 GB in all. The frontend
image's nginx accepts 110 MB per `/api/` request, far above a piece. **Your own
reverse proxy must accept bodies of at least 8 MB on `/api/`.** nginx's default
limit is 1 MB and would refuse every piece. Files are accepted as `.mp3`,
`.m4a`, `.wav`, `.opus`, `.ogg`, `.flac`, `.webm`, `.mp4` or `.aac`, and
`ffmpeg` (already in the backend image) joins the parts into one 16 kHz mono
WAV, about 115 MB for each hour.

**Where it is stored, and for how long.** The parts and the joined WAV sit in
the session's own directory on the `audio_temp` volume (`<session id>/room/`).
They follow the same retention, trash and backup rules as a Discord recording:
see "How retention removes recordings and transcripts" and "What gets backed up
(and what does not)" below. Parts of a recording that nobody finished count
from the day the last one arrived: they go to the trash when the campaign's
window for audio runs out. Restoring them puts the session back to waiting for
its recording to be finished. Erasing a member also deletes a room recording they
are named in, because one shared track can't lose a single voice.

**The work runs on the worker.** The Celery tasks are
`app.tasks.room_tasks.process_room_audio` (join, transcribe, find the voices,
cut the clips the GM listens to) and `app.tasks.room_tasks.summarise_session`
(write the summary once the voices are named). When a room recording fails,
`docker compose logs worker` names the cause with the session id.

---

## Choosing an LLM

The summarization and lore pipelines talk to whatever endpoint you set in
`Admin → AI models → Summaries, recaps and drafts`. The provider is detected from the URL:

| Endpoint contains | Provider | Model field |
|---|---|---|
| `anthropic.com` | Anthropic Messages API | e.g. `claude-opus-5-6`; defaults to `claude-haiku-4-5-20251001` |
| `openai.com` | OpenAI Chat Completions | e.g. `gpt-6-luna`, which is also the default |
| `:11434` or `ollama` | Ollama | e.g. `llama3`: **set the context window too**, see below |
| anything else | llama.cpp / vLLM (OpenAI-compatible) | required, no default |

Self-hosted backends are a first-class target, not a fallback. Where the shape
of a response is known, Wayside Table sends a JSON schema with the request; on
llama.cpp and Ollama that becomes a decoding grammar, so a small local model
can't emit malformed JSON at all. That is what makes the accuracy-critical
paths (beat extraction and quote highlights) work on a 7B model rather than
only on a frontier one.

**What the LLM is sent.** With a hosted provider, all of this leaves your
machine:

- a session's transcript, with its speaker labels (character names, and the
  Discord display name of a player who has no one character);
- the campaign's name and game system, and wiki pages: what the whole table can
  read of them, or the GM's view when it is one of the GM's own prep tools;
- **the pronouns people have given** (#999): each member's own, each
  character's, and those on a wiki page the text names, so that a recap, a wiki
  suggestion or a `/ask` answer doesn't misgender anyone.

Pronouns are personal data. Only people who have set some are listed, a player's
and their character's are sent as two separate labeled lists, and the model is
told not to guess for anyone else. They are read from the member's account each
time a prompt is built and aren't copied anywhere, so clearing them, leaving
the campaign or deleting the account takes them out of every later prompt. A
player's own pronouns go only to prompts that read a transcript (the summary,
its event log and key moments, and wiki suggestions); `/ask` and the wiki's
rewrite tools are sent characters' and pages' only. There is no switch to turn
this off: the same prompts already carry the names and everything that was said.
If your instance makes a data-handling promise to its groups, this belongs in
it, and `/privacy` says it to every member.

**Set the context window.** `Admin → AI models → How much it can read at once` must match
what the endpoint serves. Ollama in particular defaults to a few
thousand tokens and **silently truncates** anything longer, which produces a
confident summary of the first few minutes of a session. On llama.cpp the usable
figure is `--ctx-size` divided by `--parallel`, not `--ctx-size`.

**What hardware do you need?** See "Hardware profiles" below: three named
configurations (CPU-only, modest GPU, workstation GPU) with measured accuracy
scores, measured throughput, and the expected processing time for a 3.5-hour
session on each. Running without a GPU at all is a supported configuration, and
`docs/examples/docker-compose.cpu-llm.yml` is a working one.

**A note on Anthropic model ids.** Dated snapshots and current ids don't behave
identically. Wayside Table no longer uses the assistant-prefill trick to force JSON
(that was removed on Claude 4.6 and the 5-family and returns a 400) so both
old and current ids work. If you pin an older snapshot for cost reasons, check
its release notes rather than assuming parity.

### What your AI configuration can and cannot do

`Admin → AI models` opens with a panel of that name ("What your AI can and can't do"). It reads what your
configured transcription and LLM providers *declare* they can do and lists
anything Wayside Table has to work around, with the consequence you will
notice rather than the mechanism. It appears on the **Test it** results
too: an endpoint can answer in 300 ms and still be unable to hold a session in
one prompt.

Nothing here measures the *quality* of your endpoint. The LLM side is what the
adapter says about itself and takes no request at all. The transcription side
asks the bundled server one cheap question (`GET /health`, cached for ten
minutes) because 2 versions of that server exist and they differ in what
they can do; see below. If the health check doesn't answer, the panel reports
the pessimistic answer rather than assuming the better server.

The panel can report:

| Gap | Severity | What you would otherwise experience |
|---|---|---|
| Schema not enforced | high | Beats, highlights and wiki suggestions are read out of whatever the model wrote, so events can be dropped, merged or mis-attributed with nothing failing. Summaries from such an endpoint are marked degraded. |
| Window too small for one pass | medium | A 3.5-hour, 5-player session is summarized in *N* consecutive pieces rather than one. Chronology is safe (the pieces are recombined in order by code) but a callback spanning the whole evening can be missed, and it costs *N* calls. |
| Prompt tokens not reported | medium | Nothing can check whether the whole transcript arrived, so an over-large context setting can produce a summary of part of a session that looks completely normal. |
| Prompt is front-truncated | low, or medium when tokens are also unreported | An over-long request is answered from its *end*, discarding the campaign context and speaker legend at the start. |
| Provider guessed from the URL | low | The endpoint was classified by URL substring, which is wrong for a gateway or reverse proxy on your own domain. Set **Kind of server** explicitly. |
| No word timestamps | medium | Quote timings and beat ranges are interpolated across each sentence, so jumping to a quote lands within a few seconds rather than on it. |
| No vocabulary hints | medium | Invented proper nouns (characters, places, the NPC everyone argues about) come back mis-heard and spelled differently each time, and nothing downstream can repair them. Measured at roughly ten to twenty-five points of proper-noun recall, at no cost to the rest of the words: the largest single effect measured in v4.2.0. |

The gaps that applied are also **stored on each summarization run**
(`summarisation_runs.capability_gaps`), so the record shows which gaps applied
to a summary written before you fixed something. The session page doesn't show
them. That record is never re-derived:
changing a setting today doesn't rewrite the provenance of last month's
summary.

### Upgrading the bundled transcription server

The transcription server ships alongside Wayside Table but is a separate image on
a separate host (typically the GPU box, not the Docker Compose stack) so it
doesn't move when you update the app. Two versions are supported, and Wayside
Table works out which one you are running rather than assuming.

**Which version am I on?** Ask it:

```bash
curl -s http://<your-asr-host>:8091/health
```

An older server answers something like:

```json
{"status": "ok", "device": "cuda", "model": "large-v3", "model_loaded": true}
```

The current one adds two fields:

```json
{"status": "ok", "device": "cuda", "model": "large-v3-turbo", "model_loaded": true,
 "api_version": 2,
 "capabilities": {"word_timestamps": true, "initial_prompt": true, "hotwords": true,
                  "vad": true, "alignment": true, "concurrency_limit": 1}}
```

No `api_version` field means version 1. That isn't a broken configuration (version 1 is supported and transcribes exactly as it always has) but two
features are unavailable on it, and the capability panel says so.

**What the panel shows until you update.** Both `No word timestamps` and
`No vocabulary hints`, with the second naming the fix. The second one is worth
explaining, because it looks like a regression and isn't: a version 1 server
*accepts* the vocabulary field and silently ignores it. Wayside Table used to send
it anyway. Declaring a capability the server doesn't have meant assembling a
list of your campaign's proper nouns on every session for a request nothing
read, and, worse, it hid the reason your NPC names kept coming back spelled
phonetically. Saying "this server takes no vocabulary hints" is the honest
version of the same situation, and it stops the pointless work.

**What changes when you update.** Two things:

- **Word timings become measured.** Quote timestamps on the quote board point at
  the word the quote starts on rather than at the start of the whole utterance,
  which matters most in a long turn: a quote thirty seconds into somebody's
  monologue used to be captioned with the moment they started talking.
- **Campaign vocabulary reaches the model.** Character, place and NPC names from
  the campaign wiki are sent as a transcription hint, so invented proper nouns
  are spelled consistently instead of phonetically. This has been measured, on
  a 30-minute 6-speaker synthetic session with 24 invented proper nouns and
  known ground truth: **72.2% of their occurrences survived transcription
  without the hint and 96.3% with it**, on identical audio against the same
  server. That upper figure is a ceiling (the hint list named exactly the words
  being scored) and a run that diluted the same names among 76 others that are
  never spoken still recovered 81.5%, which is closer to what a real campaign
  wiki will do. Word error rate didn't suffer in either case, and no name was
  invented: of the 76 prompted names that nobody said, none appeared in a
  transcript. The full comparison is in
  `webapp/backend/evals/synthetic_session/README.md`.

**Nothing is reprocessed.** Both apply to sessions recorded *after* the update
only. Existing transcripts keep the segment-level timings they were written
with, and their stored word column stays empty: the words were never measured
for those recordings, and Wayside Table won't fill the column with estimates
when its whole purpose is to tell a measured timing from an estimated one.
Existing quote-board captions are left alone for the same reason.

If you do want an old session upgraded, reprocess it from the session page after
the new server is live. That re-transcribes the kept audio, so it is only
possible while the per-session audio directory still exists: audio is kept for as
long as the retention setting says, not deleted on success.

**Rolling back is safe.** Point the endpoint at an older server and the panel
goes back to reporting the two gaps on the next probe; sessions recorded in
between keep their word timings. The probe is cached for 10 minutes and
re-taken after a failed transcription, so a swapped server is noticed without a
restart.

### Which field the campaign names ride in on

The current server takes the campaign's proper nouns 2 ways, and they aren't
the same mechanism:

- **`initial_prompt`**: a sentence the decoder is told it has just
  transcribed. Whisper's own mechanism, and what every release before 4.7.0 sent.
  Because it is a *prompt*, the model conditions on the style of the list as
  well as its contents.
- **`hotwords`**: faster-whisper's dedicated bias for exactly this job.

They are alternatives, not layers: both occupy the same slot in the prompt, and
a request carrying both is served as though only the initial prompt were there.
Wayside Table therefore sends exactly one.

Which is better is a question about *your* audio, *your* model and *your*
campaign's names, and nothing in the software can answer it. So it is a switch,
and the runs record which arm they were on:

```bash
# .env — unset is hotwords since 4.7.0 (#506: 89-90% of names right against
# 80-82% for the prompt on a 100-name list); a server without hotwords gets the
# prompt, quietly. initial_prompt is what every release before 4.7.0 sent.
QB_ASR_VOCABULARY_STYLE=initial_prompt     # or: hotwords (default) / none
```

`none` sends no vocabulary at all: the control arm of a comparison, and
genuinely free: the wiki isn't even queried, because nothing would read the
answer. While it is set, the capability panel reports **Campaign names
cannot be given to the transcriber**. That is accurate about what your sessions
are getting, but its suggested fix (update the bundled server) isn't the fix
here; unset this instead.

`hotwords` needs a server that declares it (`"hotwords": true` in the
capabilities block above). One that doesn't gets the initial prompt instead.
If you set `hotwords` yourself, the worker log says so on every capability probe
rather than quietly running your comparison on the arm you were trying to move
off; as the default, it falls back quietly.

Changing this needs a restart of `backend` and `worker`, like the other `QB_*`
settings, and it takes effect on sessions transcribed afterwards: nothing is
reprocessed.

**Reading the comparison back.** Each summarization run stores the style it used
in `summarisation_runs.vocabulary_style`, exposed as `vocabulary_style` on
`GET /api/sessions/{id}/summarisation-runs`. `NULL` means the run recorded
nothing: it predates the column, or it was a re-summarization, which reads a
transcript some earlier run's ASR produced. So:

```sql
-- how many sessions are on each arm
SELECT vocabulary_style, count(*)
FROM summarisation_runs
WHERE vocabulary_style IS NOT NULL
GROUP BY vocabulary_style;
```

The count of terms sent isn't stored beside it (it is in the worker log, on
the `ASR vocabulary: N term(s) … style=…` line) so a run whose campaign wiki
was empty records the style it *would* have used.

## Hardware profiles

The one question this document couldn't answer until now: **what hardware do I
need, and what will I get?** The honest way to find out used to be to record a
3-hour session and be disappointed. What follows is measured instead:
against the accuracy harness in `webapp/backend/evals/`, on named hardware, with
the command that produced every number.

**The headline, because it is not what people expect: a modern desktop CPU runs
this pipeline fine.** A Ryzen 7 9800X3D with no GPU at all summarizes at
~18 tokens/second and scores *better* on attribution and chronology than the
GPU does. What it loses is **coverage** (it finds fewer of the events in a
session) and that is a trade you can look at and decide about, rather than a
surprise you discover in a summary.

### The three profiles

| | **CPU-only** | **Modest GPU** | **Workstation GPU** |
|---|---|---|---|
| Hardware | 8 modern CPU cores, no GPU. Measured on a Ryzen 7 9800X3D (AVX-512), 8 threads, ~4 GB RAM for the model | 8-16 GB VRAM: an RTX 3060 12 GB, 4060 Ti 16 GB or equivalent | 24 GB VRAM. Measured on an RTX 3090 |
| Model | Qwen2.5-3B-Instruct, Q4_K_M (~2 GB) | A 7-9B instruct model at Q4/Q5 | Qwen3.5-9B, Q8_K_XL |
| Practical window | **8,192** (`--ctx-size 8192 --parallel 1`) | 16,384-32,768 | **65,536** usable (`--ctx-size 131072 --parallel 2`) |
| Passes over a 3.5 h session | ~12 | ~3-6 | 1 |
| Generation rate | **18.0 tok/s** measured in-pipeline (15.6 tok/s on the preflight's short probe) | *not yet measured*: expect 20-35 tok/s | **65.4 tok/s** measured in-pipeline (49.7 tok/s on the short probe) |
| Summarizing 3.5 h / 5 speakers | **~11-13 min** | *not yet measured* | **~2-4 min** |
| Coverage | **0.50** | *not yet measured* | **0.85** |
| Attribution | **0.83** | *not yet measured* | **0.73** |
| Chronology (0-1) | **1.00** | *not yet measured* | **0.98** |
| Beat validation rate | **0.90** | *not yet measured* | **0.97** |
| `QB_AI_PROFILE` | `auto` is correct here: this hardware measures in the middle band and does **not** need the longer timeouts. Pin `cpu` on anything slower | `auto` | `auto` |

Scores are the mean over the four synthetic fixtures in
`webapp/backend/evals/fixtures/synthetic/`, one run each. Both runs are appended
to `webapp/backend/evals/results/history.jsonl` under the `git_sha` values
`47c31d7-353-cpu` and `47c31d7-353-gpu`, with their wall times and token counts.

**The modest-GPU row is honestly empty.** No 8-16 GB card was available to
measure. Filling it in needs one (an RTX 3060 12 GB or a 4060 Ti 16 GB is the
cheapest thing that would settle it) running a 7-9B model at Q4/Q5 with
`--ctx-size 16384 --parallel 1`, then the same harness command below. A guessed
row in a table of measured ones would be worse than a gap.

### The commands that produced those numbers

Both were run from `webapp/backend` inside the backend image, with the repo
mounted. The `SECRET_KEY` / `DATABASE_URL` / `OIDC_*` values are dummies: the
harness imports `app.services`, which validates settings at import, but it opens
no database and needs no real credentials (CI's `evals` job does the same).

```sh
# Workstation GPU — llama.cpp router, RTX 3090, qwen3.5-9B Q8_K_XL
QB_EVAL_ENDPOINT=http://10.3.0.28:8090 \
QB_EVAL_MODEL=qwen3.5 \
QB_EVAL_PROVIDER=llamacpp \
QB_EVAL_CONTEXT_TOKENS=131072 \
QB_EVAL_GIT_SHA=47c31d7-353-gpu \
python -m evals --provider live --record

# CPU-only — llama.cpp on the CPU, Qwen2.5-3B-Instruct Q4_K_M
#   docker run -d --name qb-cpu-llm -p 8092:8080 ghcr.io/ggml-org/llama.cpp:server \
#     -hf bartowski/Qwen2.5-3B-Instruct-GGUF:Q4_K_M \
#     --host 0.0.0.0 --port 8080 --ctx-size 8192 -np 1 -t 8
QB_EVAL_ENDPOINT=http://host.docker.internal:8092 \
QB_EVAL_MODEL=bartowski/Qwen2.5-3B-Instruct-GGUF:Q4_K_M \
QB_EVAL_PROVIDER=llamacpp \
QB_EVAL_CONTEXT_TOKENS=8192 \
QB_EVAL_GIT_SHA=47c31d7-353-cpu \
python -m evals --provider live --record
```

The GPU run declares 131,072 because that is what the router advertises;
`--parallel 2` means 65,536 is the figure to put in **How much it can read at once**. Neither
window binds on these fixtures (they are 5-minute session excerpts) so the
declaration doesn't affect the scores. It affects a real session, which is why
the practical-window row above is the number to configure from.

### What the scores say

This is the part worth reading twice, because it is the argument for a CPU tier
existing at all.

**Coverage falls and nothing else does.** Going from a 9B on a GPU to a 3B on a
CPU costs coverage: 0.85 to 0.50, so about four of every ten events the big
model finds, the small one doesn't. Every other axis holds or improves:
chronology 0.98 → 1.00, beat validation 0.97 → 0.90, attribution 0.73 → 0.83.

That shape isn't luck, it is the architecture. Chronology comes from a
**code-side sort** of validated beats and attribution from a **code-side
validator** against the transcript (v4.0.0), and the JSON schema Wayside Table
sends becomes a **decoding grammar** on llama.cpp, so a small model can't emit
a malformed or unexpectedly-shaped beat at all. What a weaker model loses, it
loses to *validation* (a beat that fails the check is dropped, and the beat
validation rate says so) rather than to plausible invention. A CPU-tier summary
is **shorter**, not **wronger**.

Attribution rising is the same effect seen from the other side: it is scored
over the events that *were* covered, and a conservative model that reports less
gets more of what it does report right. Read it alongside coverage, never alone.

**The pipeline notices, too.** The CPU run made five LLM calls per fixture where
the GPU made three. The extra two are the dropped-event recovery pass (#423)
firing: compose left verified events out, the code detected it, and asked again.
That is the CPU tier costing more calls to reach a lower coverage: visible in
`llm_calls` in the history file.

One run each, not an average. Beat extraction is greedy (`temperature: 0`) so it
is deterministic; compose isn't, so treat the third decimal place as noise and
use `--repeat N` if you are deciding something on a small difference.

### The floor: your CPU needs AVX2

The one configuration measured that **does not work**: six generic QEMU vCPUs
exposing nothing above SSE4.2 (no AVX, no AVX2, no FMA) which is what a VPS
gives you when the hypervisor is configured for live-migration compatibility
rather than for performance. The same 3B model, same quantization, same
llama.cpp image:

| | Fast desktop CPU (AVX-512) | Generic QEMU vCPU (SSE4.2 only) |
|---|---|---|
| Prompt processing | 226 tok/s | **2.2 tok/s** |
| Generation | 20.8 tok/s | **0.78-0.85 tok/s** |

(Two runs on the slow box, at load average 6.7 and 3.1 on its six vCPUs, gave
0.785 and 0.848 tok/s. Contention accounts for about 8% of it; the missing
instruction set accounts for the rest. `grep "^flags" /proc/cpuinfo` on that host
lists nothing above `sse4_2`.)

That isn't "slower", it is a different order of magnitude: roughly **100x** on
prompt processing, which is the half a summarization prompt is made of. A
3.5-hour session would take about **ten hours**, and a single extraction call
would exceed even the CPU profile's 30-minute timeout, so it would fail rather
than finish.

Check before you buy: `grep -o -m1 avx2 /proc/cpuinfo` on the host must print
something. If it doesn't, no `QB_AI_PROFILE` setting will rescue it: change the
hypervisor's CPU model (`host-passthrough` on libvirt/Proxmox) or use a managed
LLM provider.

### Running the CPU-only profile

`docs/examples/docker-compose.cpu-llm.yml` is a complete, runnable overlay: one
llama.cpp service on the CPU, joined to the stack's network, with the model
downloaded on first boot.

```sh
docker compose -f docker-compose.yml -f docs/examples/docker-compose.cpu-llm.yml up -d
```

Then in `Admin → AI models → Summaries, recaps and drafts`:

| Field | Value |
|---|---|
| Where it runs | `http://llamacpp:8080` |
| Kind of server | `llamacpp` |
| Model | `bartowski/Qwen2.5-3B-Instruct-GGUF:Q4_K_M` |
| How much it can read at once | `8192`: must match `--ctx-size`; see the overlay's comments for why over-declaring is the dangerous direction |
| Key | *(blank)* |

Transcription is configured separately and is usually on different hardware:
the LLM profile says nothing about it. Whisper on a CPU is viable for a small
model but is the slower half of the pipeline; if you have one GPU, spend it
there rather than on the LLM. See "Choosing a transcription provider" above,
including what changes if you send your audio to a managed one.

Set `QB_AI_PROFILE` in `.env` only if your box is slower than the reference
above. See ".env.example" for the three timeout settings and what `auto` does.

### Measuring your own deployment

`Admin → AI usage & speed → How fast this server is` has a **Measure it** button (**Measure again** once it has run). It
makes one `/health` round trip to your transcription endpoint and one short
generation against your LLM, and reports:

| Reported | Where it comes from |
|---|---|
| Detected profile | The measured generation rate, banded: **CPU-class** under 10 tok/s, **modest GPU or fast CPU** 10-40, **workstation-class GPU** above 40. Named for throughput rather than silicon, because a fast desktop CPU lands in the middle band and calling that "CPU-class" would be misleading in both directions. |
| Generation rate | Completion tokens over wall clock, on a fixed prompt. Lower than the in-pipeline figure above (49.7 vs 65.4 on the same GPU) because a short request doesn't amortize per-request overhead. Use it to compare deployments, not as a peak. The request is capped at 128 tokens, or 512 for a model that reasons before it answers: hidden thinking comes out of the same budget, so 128 buys such a model no visible output at all (#507). **The model does not have to finish.** A local reasoning model will often spend the whole 512 thinking and never write a sentence; it still decoded 512 tokens at this endpoint's real speed, so that is the rate, and the panel says where the number came from. The rate counts reasoning tokens: they are decoded at the same speed as the rest, and a real summarization run pays for them too. Only a probe that reports *no* tokens at all reads as a failure. |
| Transcription real-time factor | ASR seconds per second of audio, pooled over your **last ten processed sessions** (the usage telemetry described below). A deployment that has processed nothing reads "not yet measured": a synthetic clip's RTF is overhead, not throughput, so nothing is invented in its place. |
| Expected session time | Extrapolated for 3.5 h / 5 speakers from the rate, the RTF, and your own runs' token counts where they exist. Prompt tokens are charged at 10 times the generation rate (measured, and the lowest ratio of the viable configurations) because a summarization prompt is 10 times the size of its answer. Validated against all 3 configurations above and within ~30% of each. |
| Capability gaps | The same list as the panel above it. |

Only the bottom band changes behavior, and only when `QB_AI_PROFILE=auto`: a
CPU-class measurement switches the per-request timeouts to the longer set. The
Celery task limits are read once at worker start, so if you want those to move
too, pin `QB_AI_PROFILE=cpu` and restart the backend and worker. The panel says
so when it detects the case.

## Per-campaign AI providers (bring your own)

Whisper and the LLM are instance-wide by default: one endpoint each, set in
`Admin → AI models`, used by every campaign on the box. On a host that runs
several unrelated groups that is one bill for everyone's play, which is fine
until it isn't. Turning on **Admin → AI models → Campaigns' own models → "Let campaigns bring their
own"** adds a panel to each campaign's settings where its GM can
point transcription and summarization at endpoints of their own.

**The switch is yours, and it is off by default.** An override means a
non-admin can cause this instance to make outbound requests to a host they
choose, so it is a decision for whoever runs the box. While it is off the
campaign panel doesn't appear and the API refuses with 403.

**What a GM can set,** independently for each of the two sides:

| Side | Fields |
|---|---|
| Summarization (LLM) | endpoint URL, API key, provider, model, context window |
| Transcription | endpoint URL, API key, provider, model |

Leaving a side's endpoint blank means that side uses the instance default, so
"our own OpenAI key for summaries, your Whisper box for transcription" is an
ordinary configuration. Clearing an endpoint returns that side to the
default; **Clear all** removes the campaign's row outright, keys included.

Everything a GM enters goes through the same checks an admin's does: the URL
policy that rejects private-range and link-local addresses (with the same
allowance for the bundled `whisper` / `ollama` / `llamacpp` compose hostnames,
plus anything in `TRUSTED_INTERNAL_SERVICE_HOSTS`), and validation of the
provider name against the adapter registry.

A GM's address is checked a second time when Wayside Table connects to it, by the
address its host name leads to. A name that leads to this machine or to a
private address is refused, and the run fails with a message that says so. If a
group's own server really is on your network, set
`ALLOW_PRIVATE_SERVICE_URLS=true`, which allows private addresses but not this
machine. A single-label name can go in `TRUSTED_INTERNAL_SERVICE_HOSTS`
instead. Cloud-metadata addresses are refused either way. Your own addresses in
Admin aren't checked this second time.

### The four things to know before you enable it

**Campaign keys are encrypted with the same key as your own.** They use
AES-256-GCM under a key derived from `SECRET_KEY`, exactly like the instance's
Whisper, LLM and bot credentials. The API never returns a key in any form: only
whether one is set. The corollary is the usual one: a database restored onto a
host with a different `SECRET_KEY` can't read them, and Wayside Table will log an
error naming the campaign and carry on calling that campaign's endpoint *without
a credential* rather than quietly falling back to yours.

**Audio leaves this server when a campaign points at a managed provider.** That
is the whole feature, but it is worth stating plainly: a group that configures a
hosted transcription service is uploading their session recordings to that
service, under their contract, not yours. The same goes for transcripts sent to
a hosted LLM, and for the names and pronouns of the campaign's members and
characters that go with them (see "What the LLM is sent" under
[Choosing an LLM](#choosing-an-llm)). If your instance has a data-handling promise to its groups, this
switch is the thing that lets them opt out of it: deliberately, and only for
themselves.

**Turning the switch off disables every override at once, without deleting
anything.** Every campaign immediately resolves to the instance defaults again.
Nothing is erased, so switching it back on restores exactly what each GM had
configured. This is the lever to reach for if you discover your instance is
fanning out to endpoints you didn't expect.

**An override that is in effect never falls back.** If a campaign's endpoint is
rejected by URL policy, that campaign's summaries fail with a message naming its
own settings: Wayside Table doesn't silently substitute the instance's endpoint,
because doing so would send a group's session audio somewhere they didn't
choose. Failures here are visible and the GM can fix them without you.

Per-campaign runs still appear in `Admin → AI usage & speed → What it has used` with the
provider and model each one used, so you can see which groups are on their own
providers and which are on yours.

## AI usage and cost

`Admin → AI usage & speed` shows what the pipeline has
consumed: a per-campaign rollup, a line per calendar month, and the
individual runs behind them. `GET /api/admin/ai/usage?days=30` is the same data
if you would rather have it as JSON, and
`/api/admin/ai/usage/campaigns/{id}?days=…` narrows it to one group.

**What is recorded.** One row per *processing run* of a session: a retry, an
admin reprocess and an erasure regenerate are separate rows, because each one is
separately paid for. Each row holds:

| Recorded | Why it is the number that matters |
|---|---|
| Audio seconds submitted / transcribed | Summed **across per-speaker tracks**, not the length of the session: 5 players for 3 hours is fifteen track-hours, and that is what a managed ASR provider bills. The 2 columns are before and after the VAD pre-pass. |
| VAD reduction | Derived from those two. ASR dominates a managed session's cost, so this is the biggest lever there is, and it is now measured on your deployment rather than assumed. |
| ASR / LLM wall seconds | The self-hosted currency. This is the GPU time the run occupied. |
| Transcription and LLM adapter, model and endpoint host | What **ran**, resolved, not what the settings page stored: those differ whenever you left the provider on "Detect from the URL", which is the default. It is also what makes a managed run priceable: the adapter name is a wire format shared by several vendors, so the rate lives at (host, model). |
| LLM calls, prompt / completion / cached tokens | Cached prompt tokens are billed at a fraction of the input rate, so a cost that ignores them is several times too high. |
| Retry count, status | **Failed runs are recorded.** Transcription completes long before most failures do, so a run that transcribed 3 hours and then fell over has already been paid for. |
| Estimated cost, and the date of the rates | See below. |

**The dollar figures are estimates, and dated.** No provider Wayside Table bundles
reports what it charged: they return token counts, not prices. So
costs are computed from a small table of published **list rates** held in
`webapp/backend/app/services/ai_pricing.py`, and every row stores the date of
the table it was priced against. That date is shown on the panel and every
figure carries an "est." badge. List rates ignore volume discounts, committed
use, batch mode and free tiers, so treat these as a scale, not an invoice,
and re-check the published prices before quoting anyone.

A model the table doesn't know gets **no cost at all** rather than a plausible
guess. If you have pinned a recent model and see no figure, add it to
`TOKEN_RATES` in that file (per 1M tokens, input / output / cached) and bump
`PRICING_AS_OF`. Names have to match exactly, apart from the date a vendor adds
to pin one snapshot (`claude-haiku-4-5-20251001` is priced as
`claude-haiku-4-5`): a new model whose name extends an old one is a different
model, usually at a different price.

Some models charge more for a long prompt, and then for the whole request. A run
is priced request by request, so a session with a few long prompts and many
short ones comes out right.

**Transcription is priced by endpoint host *and* model**, in `ASR_HOURLY_USD`,
not by the provider name you selected. "OpenAI-compatible" is a wire format,
not a vendor: OpenAI, Groq and a server of your own all speak it, at rates that
differ by an order of magnitude or don't exist. So each run records the host
and the model it used, and an endpoint the table doesn't know (your
own gateway, or a model added since) is priced at nothing rather than at
somebody else's rate. Add the host and model there if you want the figure.

**On Groq the transcription figure is a floor.** Groq bills a minimum of ten
seconds per request, and the silence-trimming pre-pass sends one request per
speech span, most of which are shorter than that. Wayside Table records seconds
rather than request counts, so the correction can't be applied: expect a real
Groq invoice to run appreciably above the estimate shown, while OpenAI's, which
has no per-request minimum, should track it.

**Self-hosters see compute time instead.** Ollama, llama.cpp and the bundled
Whisper server have no list rate, so their runs show the seconds they occupied
rather than a price. That is deliberate and not a gap: `$0.00` would say the run
was free, and it wasn't: you paid for it in electricity and in a GPU that
could have been doing something else. Those seconds are the figure to size
hardware against and to compare with a managed API before moving.

Usage rows are deleted with their session and their campaign (`ON DELETE
CASCADE`), so an account deletion or a campaign purge takes the telemetry with
it. Historical rollups therefore change when a campaign is purged, which is the
right way round.

---

## AI Concurrency Caps

Session processing is bursty and correlated: most groups play Friday or
Saturday evening, so a week's recordings arrive within a few hours of each
other. Every AI endpoint has a limit, and they aren't the same limit. Wayside
Table caps how many requests it will have in flight against each one, and
**queues the rest rather than failing them**.

A burst therefore costs latency, not errors. Nobody needs their recap within
thirty seconds; what they need is for it to arrive, which is why a session that
lands in a busy window shows "Queued behind 3 other sessions, about 20 minutes"
on its page instead of an unexplained spinner.

### The defaults

| Provider | Cap | Why |
|---|---|---|
| Ollama | 1 | `OLLAMA_NUM_PARALLEL` defaults to 1 for a model that doesn't fit twice in VRAM; a second generation halves both rather than doubling throughput |
| llama.cpp / vLLM | 2 | matches the documented `--parallel 2` |
| Bundled WhisperX ASR | 1 | one model on one GPU, serialized; a CPU deployment is more serial still |
| Anthropic | none | published per-account rate limits Wayside Table can't know: back off on the 429 instead |
| OpenAI | none | as above |

The cap is per **endpoint**, not per adapter: two llama.cpp servers on different
hosts have 4 slots between them, not two.

### Overriding them

Two optional `.env` settings, both unset by default:

```bash
QB_LLM_CONCURRENCY_LIMIT=4     # you run llama.cpp with --parallel 4
QB_ASR_CONCURRENCY_LIMIT=2     # you run two ASR replicas behind one URL
```

They win over the declared default in both directions: raise it if your
endpoint does serve more at once, lower it if you have measured your box
thrashing. `0` or a negative number is read as *unset* rather than as "never run
anything", which would stop the pipeline with the queue as its only explanation.

There is deliberately no admin UI for these. The right value is a fact about how
you started your inference server, not a preference: same class of setting as
`RESTART_POLICY`. Changing them needs a restart of `backend` and `worker`.

### What "queued" means

- **Transcription**: the whole ASR phase holds one slot. With none free the
  Celery worker hands itself straight back to the pool and tries again in
  20-40 s (jittered, never exponential, so a burst drains in roughly the order
  it arrived). The session stays in `processing`; nothing has failed. After
  roughly 2 hours of a permanently full queue it gives up and marks the
  session failed with a message saying so: at that point the transcriber is
  down, not busy.
- **Summarization and the rest of the LLM work**: each call takes a slot and
  waits in place for up to 15 minutes if they are all busy. It waits rather than
  re-queueing because by then the transcription is already paid for.
- **`/ask` and Admin → AI models → Test it**: take a slot and never wait.
  Somebody is watching a spinner, so a full queue returns an immediate message
  saying that nothing was sent and the endpoint itself is fine.
- **A provider that answers 429**: Wayside Table's cap said there was room and the provider
  disagreed, which is what a shared GPU box, a gateway in front of one, or a
  managed endpoint's per-account limit all look like. The slot is released
  first, because sitting on one while a provider has told Wayside Table to stop starves
  everyone else for nothing, and `Retry-After` is honored when the provider
  sends it (capped at 10 minutes: that number comes from someone else's
  server). An LLM call retries in place up to 3 times before the error
  surfaces; a 429 from the *transcriber* re-queues the whole session on the
  same budget as a full slot, so the GM sees "queued" rather than a failed
  transcription with nothing to fix.

If Redis is unreachable the caps are skipped and everything runs uncapped, with
a warning per call. The cap governs how fast a backlog drains, not whether the
output is correct, and an outage that also froze every transcription would be
much worse than a briefly oversubscribed GPU. The app's own Redis clients give
up after 2 s to connect and 10 s waiting for a reply, so a paused or unreachable Redis ends
a request instead of hanging it.

### Seeing the queue

```bash
curl -s -H "Cookie: $ADMIN_SESSION" https://your-host/api/admin/ai/queue | jq
```

```json
[
  {"kind": "asr", "provider": "local_whisper", "host": "whisperbox:9000",
   "limit": 1, "in_use": 1, "waiting": 3, "estimated_wait_seconds": 1800},
  {"kind": "llm", "provider": "llamacpp", "host": "qwen35:8080",
   "limit": 2, "in_use": 2, "waiting": 0, "estimated_wait_seconds": 0}
]
```

Admin-only. It answers the question you have during a burst: is
anything stuck, or is it busy? That used to be indistinguishable from
outside. `estimated_wait_seconds` is a median of recent hold times against the
queue length: right to the order of magnitude and no more, which is why the UI
rounds it to minutes and hedges it with "about". An empty list means nothing has
run against any provider recently, not that the queue is healthy.

The endpoint reads Redis only and never contacts a provider, so it stays honest
and instant when a provider is exactly what has gone wrong.

---

## The shared screen

A TV or tablet can show a table what the GM sends to it: handouts, the turn
order, and the table's lines and veils (#1552, #1553). Nobody signs in on it.

- **`/screen` is public.** Anyone who can reach your Wayside Table can open it.
  The page makes a screen on the server and shows a 6-character pairing code,
  valid for 10 minutes (it shows a fresh one when the code lapses). The GM, in
  Table mode, chooses **Show on a screen** and types the code. Until then the
  screen can see nothing but the code. After pairing it sees only what the GM
  shows to it, for that session.
- **The screen holds a secret, not an account.** Wayside Table stores only a
  SHA-256 hash of the screen's token, and the screen keeps the token in its own
  browser storage.
- **Making a screen is rate-limited.** `POST /api/screens` allows
  `10/minute;30/hour` for each client address, and pairing from the GM's side
  allows 10 a minute for each signed-in person. The screen then polls every 3
  seconds while paired and every 5 seconds before, which is far inside the
  limits for its other calls.
- **Behind a reverse proxy, the client address comes from `X-Forwarded-For`.**
  When the request reaches the backend from a private address (your proxy and
  the frontend image's nginx are), Wayside Table counts it against the
  **rightmost public** address in `X-Forwarded-For`. Each proxy in the chain
  appends the address it saw, so anything to the left of that could have been
  written by the client. Your proxy must therefore pass `X-Forwarded-For` on
  (it is the default in nginx with `$proxy_add_x_forwarded_for`, and in Caddy
  and Traefik). If it strips the header, every screen on your instance shares
  the proxy's one limit.
- **A screen is unpaired 12 hours after its session is played or canceled.** An
  hourly task (`app.tasks.screen_tasks.sweep_screens`) does that, and also
  deletes screens that were never paired once their code has been lapsed for
  more than a day. A screen that loses its pairing shows a new code. A GM can
  also unpair a screen at any time from the same dialog.
- **Nothing to configure.** There are no environment variables or Admin
  settings. The migration (`f1552a1b2c3d`) runs with the rest.

---

## Handling a rightsholder notice

Wayside Table ships no game content. Everything in a content pack was loaded by
someone on your instance, who affirmed at the point of import that they were
entitled to and that **you** may remove it on a rightsholder's request. Sooner
or later someone will make that request, and this section is what the software
gives you to work with.

> **This is not legal advice, and Wayside Table is not making any of the
> decisions.** What follows describes buttons.

### What the software does

- **Records the notice.** Who wrote in, their organization and contact, what
  they claim, what they say it is about (pack ids, record ids, or a
  description), when it arrived, and your notes. Filing a notice changes no
  content and moves no status.
- **Applies the actions you choose**, across every scope on the instance: an
  instance-wide pack, a pack in *any* campaign including one you didn't
  import, or individual records inside either. Four actions: `disable`,
  `enable`, `remove_pack`, `remove_records`.
  - **Disable is immediate and reversible.** The pack leaves every search
    result and every record fetch on the next query; every row is kept, so you
    can put it back.
  - **Removal is final.** `remove_pack` deletes the pack and its records;
    `remove_records` deletes the named records and recounts the pack. Neither
    is undoable, and Wayside Table keeps no copy of what was uploaded.
  - A batch is all-or-nothing. If one action in it fails, none of them applied.
- **Tells the importer, in the app.** Every action that leaves a pack standing
  writes the reason onto the pack itself, where its importer sees it: *"Disabled
  on 2026-09-08 following rightsholder notice 0f3b…. The affirmation you made
  at import (version 2026-09) noted that the operator may remove content on
  such a request."* The version quoted is the one on *their* pack row: the
  wording they agreed to, not whatever the current wording is.
  Removing a pack outright leaves no row to carry a message, which is the
  practical reason to disable first.
- **Writes every action to the audit log**, with the notice id, the pack's
  scope and key, who imported it and which affirmation version they made. The
  audit row survives the content, so the log can still answer "why did this
  go?" a year after the pack was deleted.
- **Publishes a contact.** One operator-set address for notices, shown to any
  signed-in user so a licences page can print it. Empty until you set it.

There is no per-user notification channel in Wayside Table (its notification
backends are session-scheduling shaped (a Discord webhook, scheduling email))
so the in-app message on the pack and the audit row are the whole of the
telling. If you want the importer emailed, do it yourself.

### What the software does not decide

- **Whether the claim is valid.** Nothing is disabled automatically, nothing
  expires, and no notice ever moves its own status.
- **Whether a counter-notice answers it.** You can record one against the
  notice; it is stored, not weighed. Nothing is reinstated because one arrived.
- **Repeat-infringer policy.** There is no counter, no threshold, no automatic
  consequence for an importer who is named twice.
- **The order of the statuses.** `received`, `reviewing`, `actioned`,
  `rejected`, `counter-noticed` can be set in any order, because no single
  order is right in every jurisdiction.
- **What your obligations are.** Wayside Table doesn't implement any notice
  regime. Whether you must act, how fast, what you must tell whom, and what
  records you must keep are yours to establish, with a lawyer, if the notice
  is serious.

Applying actions deliberately does **not** set a notice to `actioned`. You
having acted and you considering the matter answered are two different facts,
and only the first is one the software is entitled to record on its own.

### The steps

1. **Publish a contact before you need one.**
   `PUT /api/admin/content-notices/contact` with a name, email, URL, postal
   address and any instructions. It appears on
   `GET /api/content-packs/notice-contact` for every signed-in user.
2. **File the notice as it arrived.** `POST /api/admin/content-notices` with
   the reporter, the claim, whatever it names, and `received_at`. Keep the
   original wherever you keep correspondence and say where in `notes`: Wayside
   Table stores your summary, not the letter.
3. **Find what it is about.** `GET /api/admin/content-packs/{id}` for a named
   pack, or search the system's reference content. The pack row carries the
   license it declared, who imported it, when, and which affirmation they made.
4. **Decide.** This is the step with no API call. Move the notice to
   `reviewing` with a `PATCH` while you do it.
5. **Act, if you are going to.**
   `POST /api/admin/content-notices/{id}/actions`. Prefer `disable` first: it
   takes the content out of reach immediately, is reversible if the claim turns
   out to be wrong, and leaves the pack in place carrying the explanation for
   its importer. Remove once you are sure.
6. **Record what you decided.** `PATCH` the notice to `actioned` or `rejected`,
   with `notes` saying why. If the importer disputes it, `PATCH` a
   `counter_notice` and set the status to `counter-noticed`. None of this
   changes any content; it is the file you will want if the same reporter
   writes again.
7. **Answer the reporter.** Also not an API call.

Backups matter here: a removal is final in the live database, but a pack you
removed today is still in yesterday's backup, and a restore brings it back.
If a notice ends in removal, note it somewhere your restore procedure will
reach.

---

## Cutting a Release

### Where a release is built (owner, 2026-11-28)

- **A feature release (X.Y.0) is built on its own branch from `main`:**
  `develop/X.Y`, e.g. `develop/5.1`. Feature PRs target that branch, not
  `main`. Its prereleases (`vX.Y.0-rcN`) are tagged on the develop branch and
  tried on dev from there.
- **It merges into `main` only when it ships:** a `develop/X.Y → main` PR, then
  the release steps below on `main`. Until then `main` holds only what has
  been released, so a patch cut from `main` can never ship a feature early.
- **A patch (X.Y.Z) is built from `main`**, released, and then merged (or
  rebased) into any open `develop/*` branch so the next release carries it.
- **One release following another:** a branch for work that follows a release
  still in progress may start from that release's develop branch instead of
  `main`.
- CI runs on `develop/**` and on pull requests into it as it does on `main`.

### A tag's green run, and not running CI twice

A tag needs a full green CI run **on its exact commit**. A pull request's run
tests the PR's head commit itself. So when a PR is merged by **fast-forward**,
the commit that lands on `main` or `develop/*` is the commit its PR run already
passed. The push run then sees that green PR run, by the same commit SHA,
through the Actions API. It skips every job the PR run passed (they report
`skipped`) and runs only what the PR run didn't: the phone and keyboard
journeys, and the harness when the PR didn't touch the recording path. See
`scripts/ci_plan.py`.

For the tag rule, the green run on that commit is then the PR run, plus that
short push run. With a merge-commit merge the commit is new, so no PR run
matches and the push run tests everything as before. Either way the tagged
commit has a full green run on it.

What a push changed is measured from the last push run that passed on the same
branch, not from the push before it. A run that failed, or that the next push
cancelled, tested nothing for good, so its changes are counted again until a
run passes. When no such run can be found, everything runs.

Fast-forward merging needs the PR branch to be up to date with its base:
"Update branch" by rebase first, and that new head gets its own PR run. Making
fast-forward the repository's default merge style is a repository setting, not
something this workflow changes.

### The steps

Releases are tagged from `main`. Pushing a `v*.*.*` tag fires
`.forgejo/workflows/release.yml`. Its first job, `check`, stops the release
before anything is published (#1674) when:

- the tag isn't the `APP_VERSION` at that commit, or the version files disagree;
- CI has no passed push run (or run started by hand) on that exact commit. Wait
  for it to pass, then re-run the workflow: there's no need to tag again;
- `CHANGELOG.md` has no section for the version, or an empty one. So **the
  changelog entry must land before the tag**.

The other jobs then publish a Forgejo release with that section, and the images.
`:latest` moves only to the newest final release: a patch to an older version
leaves it alone.

1. **Update the version constants: both of them.**

   | file | constant | rule |
   |---|---|---|
   | `webapp/backend/app/version.py` | `APP_VERSION` | the new semantic version |
   | `bot/questboard_bot/api_client.py` | `BOT_EXPECTED_APP_VERSION` | set equal to `APP_VERSION` |
   | `docker-compose.images.yml` | the six `image:` tags | set equal to `APP_VERSION` (`make check-versions` fails if any differs, or if the count isn't six) |
   | both files | `BOT_CONTRACT_VERSION` | **only** on a backwards-incompatible `/api/bot/*` change, and then on both sides in the same commit |

   Verify before committing:

   ```bash
   make check-versions
   ```

   CI runs the same check in the "Quick checks" job, so a missed
   bump fails the release PR rather than reaching a deploy.

2. **Gather the changelog fragments, then write the version header.**

   ```bash
   make changelog
   ```

   This assembles every file in `changelog.d/` into `CHANGELOG.md`'s
   `[Unreleased]` section and deletes the fragments: the release publishing
   step (below) reads `CHANGELOG.md` itself, not the fragments, so this must
   run first. Commit the result, then add a `## [X.Y.Z] — YYYY-MM-DD` section
   at the top of `[Unreleased]`. Note in the preamble whether there are
   migrations and whether `BOT_CONTRACT_VERSION` changed; self-hosters read
   that to decide whether they can upgrade one image at a time.

3. **Open a `chore(release): vX.Y.Z` PR** and merge it once CI is green.

4. **Tag and push:**

   ```bash
   git checkout main && git pull --ff-only
   git tag -a vX.Y.Z -m "vX.Y.Z — <milestone name>"
   git push origin vX.Y.Z
   ```

5. **Check the release page exists** once the tag's workflow run is done: open
   the release for `vX.Y.Z` on Forgejo and see that it carries a body. The
   job's last step fails when it doesn't, but a red run nobody opens is no
   alarm. A section over 60,000 characters is cut to its preamble, a count per
   heading and a link to `CHANGELOG.md` at the tag (`release-notes` in
   `scripts/changelog.py`; #1154). Then deploy: dev first, then production
   (see "Updating Production" below).

### Cutting a prerelease

A prerelease (`vX.Y.Z-rcN`) is how a change reaches the dev server before
production. The dev host runs prereleases, not `main` (see "Updating
Production").

1. **The rc commit sets the versions to `X.Y.Z-rcN`:** `APP_VERSION`,
   `BOT_EXPECTED_APP_VERSION` and the 6 image tags in
   `docker-compose.images.yml`. Run `make check-versions`.
2. **Do not run `make changelog`.** The fragments stay in `changelog.d/` for the
   final release; gathering them now would leave the final with nothing to
   gather. `release.yml` renders the prerelease's notes from the fragments
   (`python3 scripts/changelog.py render`, which writes and deletes nothing),
   under a first line saying it is a prerelease of `X.Y.Z` for the dev server and
   not for production.
3. **Open a `chore(release): vX.Y.Z-rcN` PR** and merge it once CI is green.
4. **Tag and push:** `git tag -a vX.Y.Z-rcN -m "vX.Y.Z-rcN"` then
   `git push origin vX.Y.Z-rcN`.
5. **Check the release page exists** after the tag's workflow run: the
   prerelease for `vX.Y.Z-rcN`, flagged as a prerelease, with a body. Over
   60,000 characters the body is the first line, a count per heading and a link
   to `changelog.d/` at the tag.
6. **The images are `:X.Y.Z-rcN` only.** A prerelease never moves `:latest`.
7. **Deploy it to dev** (the `/qb-deploy-dev` skill, or "Running from Published
   Images" below).

The final release then follows the steps above: the same changelog fragments,
and `APP_VERSION`, `BOT_EXPECTED_APP_VERSION` and the image tags set to
`X.Y.Z`.

### Building the starter packs

Admin → Content packs lists the **starter packs**: the Pathfinder 2e core
(ORC), and two D&D 5e starters, one per rules edition (D371): the SRD 5.2.1
for the 2024 rules and the SRD 5.1 for the 2014 rules (both CC-BY-4.0): from
`starters()` in
`webapp/backend/app/routers/content_packs.py`. Nothing is bundled in the image
(owner answer L1): each release serves them as assets on its own release page.
The repository commits only the scripts and a ~60-entry mechanics-only sample
per system (`webapp/backend/tests/fixtures/packs/`, for tests, the journeys and
the demo). The starters carry the character content the sheets read (classes,
ancestries/species, heritages, backgrounds, feats and equipment (D203)) with
each record's structured `fields` filled by the same adapters an admin's own
import goes through.

When a release should ship (or refresh) them:

1. **Pin the upstreams.** Pathfinder: the latest `pf2e-X.Y.Z` tag of
   [foundryvtt/pf2e](https://github.com/foundryvtt/pf2e) (not `sf2e-*`; its
   compendia are at `packs/pf2e/<pack>`). 5e: the date you crawl the
   [Open5e API](https://api.open5e.com/v2/), or a saved copy of its pages.

2. **Build** on a host with network access that isn't production (the dev
   host), in the backend image (`--target backend-dev`) with the repo mounted.
   The scripts import the adapters, which read `app.config`, so the container
   needs the settings variables set to any dummy value (`SECRET_KEY`,
   `DATABASE_URL`, `DATABASE_MIGRATE_URL`, `OIDC_DISCOVERY_URL`,
   `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`), and the output
   directory must be writable by the image's unprivileged user (`chmod a+rwx`).

   ```bash
   git clone --depth 1 --branch <pf2e-tag> https://github.com/foundryvtt/pf2e.git pf2e
   python scripts/content/build_pf2e_starter.py \
       --source pf2e --pin <pf2e-tag> --out dist/pf2e/pf2e-orc.qbpack
   python scripts/content/build_5e_starter.py \
       --source https://api.open5e.com/v2/ --pin <yyyy-mm-dd> \
       --out dist/open5e/open5e-srd.qbpack
   python scripts/content/build_5e_starter.py --edition 2014 \
       --source https://api.open5e.com/v2/ --pin <yyyy-mm-dd> \
       --out dist/open5e-2014/open5e-srd-2014.qbpack
   ```

   Give each its own output directory: every build writes `SOURCES.md` beside
   the pack, so a shared one would be overwritten by the next build. Run each
   with `--dry-run` first to see the counts (the Pathfinder build needs the
   clone, about 600 MB; the 5e build crawls the API).

   **Read `SOURCES.md` before publishing**: the Pathfinder build keeps only ORC
   records, only the Player Core books' character options, and strips setting
   prose (ancestry, heritage, background and class descriptions always; any
   other description that names a term in `RESERVED_TERMS`); each 5e build keeps
   only its own document, `srd-2024` (the default) or `srd-2014`
   (`--edition 2014`), and never mixes the two. The "Withheld" table says how many records
   each rule removed: a sudden jump means upstream changed shape. Keep the
   reviewed copies in `docs/content-packs/<version>/`. The `.qbpack` files are
   never committed. A pack must stay under the 50 MiB fetch cap and the
   20,000-record limit.

3. **Import each into a dev instance** (Admin → Content packs → upload) and
   check that a PF2e and a 5e sheet can add a weapon and an armor from it with
   the numbers you expect. A pack over 2 MiB is imported by the worker, not
   in the request. Note any warnings the import reports in the release notes.

4. **Publish** all three `.qbpack` files as assets on **every release that
   should offer them**, named exactly `pf2e-orc.qbpack`, `open5e-srd.qbpack`
   and `open5e-srd-2014.qbpack`. There
   is nothing to add to the code at release time: the fetch address is built
   from the running `APP_VERSION` (`starter_url()`), as
   `<forge>/rbrooks/Wayside-Table/releases/download/v<APP_VERSION>/<file>`, so a
   release candidate fetches from its own release and the final from its own.
   A release without the assets makes the fetch fail with a not-found error
   instead of offering the wrong pack, so upload them to the rc **and** to the
   final tag (the same files, when the pins are unchanged). The release has to
   exist first (the tag's `release.yml` run creates it). Upload with the
   Forgejo API, once per file:

   ```bash
   REL=$(curl -s -H "Authorization: token $FORGEJO_ACCESS_TOKEN" \
     "$FORGEJO_URL/api/v1/repos/rbrooks/Wayside-Table/releases/tags/v<version>" | jq .id)
   curl -s -H "Authorization: token $FORGEJO_ACCESS_TOKEN" \
     -F "attachment=@pf2e-orc.qbpack" \
     "$FORGEJO_URL/api/v1/repos/rbrooks/Wayside-Table/releases/$REL/assets?name=pf2e-orc.qbpack"
   ```

   The instance fetches anonymously, so the repository must be public. The ORC
   Notice and the CC-BY attribution travel inside each pack's manifest; don't
   shorten them. The license objects in `starters()` are only the preview shown
   before the fetch.

5. **Tell the owner** to fetch both starters from Admin → Content packs once
   the release is deployed (a line in the release notes).

---

## Updating Production

Production runs the published images, not a build from source (#1043; see
"Running from Published Images"). **Never build from source on production.**

The order is always: **dev first, with a prerelease, then ask the owner** before
production. The dev host runs prereleases (`vX.Y.Z-rcN`), not `main`; a change
reaches it only through a prerelease tag. Production gets the final `vX.Y.Z`.

A routine update, on the production host:

```bash
make backup-now        # snapshot the running (pre-update) database first
git fetch --tags && git checkout vX.Y.Z
docker compose pull && docker compose up -d
```

`up -d` can take up to 5 minutes when the worker is busy: it lets the jobs that
are running finish before it replaces the container. A longer job, such as the
transcription of a long session, is stopped. Its session is marked as failed
some hours later and can be tried again, so update when nothing is being
transcribed if you can.

For a **risky migration**, use `make migrate-safe` in place of the `pull` and
`up` pair. After checking out the tag:

```bash
make migrate-safe
docker compose up -d
```

It pulls the new images, then runs `db_preflight`, `backup_now` and
`alembic upgrade head` from them, in throwaway containers, while the old
release keeps serving (#1045). `db_preflight` is read-only: it lists the
tables, the Alembic revision and the user and campaign counts, and the command
stops if it reports a stamped-but-empty database. It works on an image host
because Compose reads `COMPOSE_FILE` from `.env` and the target asks Compose
whether to pull or build. The routine `make backup-now` first is still the
snapshot of the running, pre-update database; `migrate-safe` takes its own,
from the new release's tooling, before it migrates.

To check which version is running without shell access to the host:

```bash
curl -s https://<host>/api/meta     # {"version": "X.Y.Z"}, no login needed
```

The `migrate` service applies pending migrations in order before the app
services start; if there are none it is a no-op. If the migration fails, the
`migrate` container exits non-zero and `backend`/`worker`/`beat` do **not**
start (their `depends_on` requires `migrate` to complete successfully): the
old containers keep running until you resolve it, rather than serving a
half-migrated schema.

Notes:

- the automatic `migrate` service does **not** run `db_preflight` or take a
  backup; that is why `make backup-now` comes first, and a risky migration
  uses `make migrate-safe` above
- active user sessions usually survive container restarts because they live in Redis
- to inspect what the migrate step did: `docker compose logs migrate`

### Release notes for operators

#### Upgrading to 5.5.0

Quest Board is called **Wayside Table** from this release (#1798). An existing
install updates as usual, and three things need care:

- **Don't rename the directory the checkout is in**, unless you first add
  `COMPOSE_PROJECT_NAME=` with the current project name to `.env`. Compose names
  the volumes after the directory, so a renamed one starts with **empty
  volumes**. The old ones still exist, and setting the name brings them back.
  `docker compose ls` shows the current name, usually `quest-board`. The same
  goes for a fresh clone meant to replace an old one.
- **The images have new names**, `wayside-table-backend`, `-frontend` and
  `-bot`. A host that checks out release tags gets them from
  `docker-compose.images.yml`. If you wrote the image names somewhere yourself,
  change them now: 5.5 is also published as `quest-board-*`, and 5.6 won't be.
- **The repository moved** to `rbrooks/Wayside-Table`. The old address
  redirects. To update a checkout: `git remote set-url origin
  https://git.rhoving.com/rbrooks/Wayside-Table.git`.

Names that only software reads stay as they were, so nothing has to be migrated
and nobody is signed out: the `QUESTBOARD_*` and `QB_*` settings, the
`questboard` database and roles, `/tmp/questboard-audio`, the Redis keys, the
cookies, backup file names, `.qbpack` files, campaign exports and the Foundry
module's id. A paired Foundry world stays paired, and goes on using a journal
folder named "Quest Board" if it has one. Your address doesn't change either,
unless you change it.

#### Upgrading to 5.4.0

5.4.0 (In-Person Tables) needs no change to `.env` or the Compose files. Update
as usual (`make backup-now`, check out the tag, pull, `up -d`). It adds 3
migrations (`e1541a1b2c3d`, `f1552a1b2c3d` and `f1553a1b2c3d`), all additive.
`BOT_CONTRACT_VERSION` is unchanged (2), so the bot and backend images upgrade
together as usual. Then:

- **Update the Foundry module** in each GM's Foundry (Setup → Add-on Modules,
  from the manifest link on the campaign's **Settings → Foundry**). Turns
  follows the connected world's combat only with the module from this release
  (#1553). Without it, the GM runs turns by hand in Wayside Table.
- **Check your own reverse proxy** if you want microphone recording. A
  `Permissions-Policy` header you set must allow `microphone=(self)`, and the
  proxy must accept request bodies of at least 8 MB on `/api/`. See "Recording a
  table in one room".
- **Update the transcription server** only if you want room recording. It needs
  the WhisperX server at API version 3 and a Hugging Face token on that server.
  Discord recording is unchanged.
- **Check how your proxy forwards `X-Forwarded-For`** if screens are used. See
  "The shared screen".

---

## Upgrading PostgreSQL 16 → 18

Release 4.7.0 moves the database from PostgreSQL 16 to 18 (#1245). **An
existing install must run `make pg-upgrade` before it starts the new release.**
A fresh install needs nothing.

**Why a new volume.** The 18 image keeps its cluster in
`/var/lib/postgresql/18/docker`, so the compose file mounts the volume at
`/var/lib/postgresql`, and it is a **new** volume, `postgres18_data`. Pointed at
the old `postgres_data`, 18 would find nothing at that path, run `initdb`, and
start an empty database in the old volume: the app would come up looking as if
its data were gone.

**Why dump and restore, not `pg_upgrade`.** The old cluster may have been
initialized by a glibc (Debian) or a musl (alpine) image. `pg_upgrade` keeps
the on-disk indexes, so a change of C library can leave text indexes silently
out of order. A restore rebuilds every index on the new server.

### The guard

A one-shot service, `pg-upgrade-guard`, runs before `db` and `migrate`. It
**fails the start**, with a message that says to run `make pg-upgrade`, when the
old volume holds a PostgreSQL cluster and the new one holds none:

| `postgres_data` | `postgres18_data` | The guard |
|---|---|---|
| has a cluster | empty | **stops** the stack |
| empty | empty (a fresh install) | passes |
| any | has a cluster (upgraded) | passes |

So `docker compose up -d` on the new release before the upgrade stops with
`pg-upgrade-guard: STOP` and changes no data. (`docker compose ps -a` shows the
guard exited 1. If `db` was already running, Compose recreates it for the new
image before the guard fails, so it is left stopped: run `make pg-upgrade`, or
check out the previous tag to go back.) Don't look for a way round it: start `db` by hand and you get
the empty database described above.

### Upgrading (existing install)

Needs a downtime window: the app is stopped from step 3 until the end. At the
size of one table it is minutes; the dump and restore time scale with the
database.

```bash
git fetch --tags && git checkout vX.Y.Z      # the release that moves to 18
docker compose pull                          # image host: the new images
make pg-upgrade
docker compose up -d
```

`make pg-upgrade` (`scripts/pg-upgrade.sh`) prints each step:

1. Checks the volumes: the old one must hold a PostgreSQL 16 cluster and the
   new one none. It refuses otherwise (see below).
2. Runs `backup_now` from the running stack, if it is up.
3. Stops the app services and the old `db`.
4. Opens the old volume with a throwaway `postgres:16-alpine` container and dumps
   it with **that** container's `pg_dump`, to
   `./backups/pre-pg18-upgrade_<timestamp>.dump`. It counts every table.
5. Starts `db` on the new volume (`--no-deps`, which is how it passes the
   guard); `init.sh` creates the roles.
6. `pg_restore` (18), then `vacuumdb --analyze-only`.
7. Counts every table again and compares each one, and the Alembic revision.
   Any difference stops it.

It leaves the new `db` running and the app stopped. If any step fails, the new
volume is removed again (it was empty when the run began), so the guard still
protects you and `make pg-upgrade` can be run again. A failure before
step 5 leaves the old release's 16 `db` container alone. Once step 3 has stopped
the app, the script says so: to go back to the old release while you look into
it, `git checkout <previous tag> && docker compose up -d`. The old volume is
never changed beyond being opened by PostgreSQL 16, and is never removed by the
script.

**Before the window, check two things on the host:**

- `docker compose exec db printenv PGDATA` prints nothing or
  `/var/lib/postgresql/data`. A subdirectory (`.../data/pgdata`) is a layout the
  script doesn't handle: it stops at step 1. The guard still stops the stack,
  because it treats anything in the old volume as data.
- Roles. The restore stops (`--exit-on-error`) on an object owned by, or
  granted to, a role `init.sh` doesn't create, such as a hand-made reporting
  role. List them with `docker compose exec db psql -U "$POSTGRES_USER" -d
  "$POSTGRES_DB" -c '\du'`. For any role beyond `questboard_admin`,
  `questboard_migrate` and `questboard`: when the run stops, create the role in
  the 18 db, remove the new volume and run `make pg-upgrade` again.

**Running it again after a failed or rolled-back upgrade:** remove the new
volume (`docker compose down`, then `docker volume rm <project>_postgres18_data`)
and run `make pg-upgrade`. Don't use `FORCE=1` for this. If 4.7.0's migrations
ran on 18 before a rollback, a forced restore into that volume keeps their new
tables beside an older Alembic revision, and the next `up` fails with "relation
already exists".

Environment: `FORCE=1` allows a new volume that already holds a cluster, and
the restore then **replaces** the database in it. It is only for repeating a
restore into a volume that nothing has written to since. `BACKUP_DIR` and
`OLD_VOLUME` override the dump location and the old volume's name.
`NEW_VOLUME` must name the volume compose mounts on `db`. The script refuses
the same name for both, and a "new" volume laid out like the old one.

**Verify afterwards:**

```bash
docker compose ps                                   # every service running or healthy
docker compose exec backend alembic current         # at head
curl -fsS http://localhost:${FRONTEND_HTTP_PORT:-80}/api/meta
make backup-now                                     # the first backup written by pg_dump 18
docker compose exec db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c 'select version()'
```

Until the upgrade is done the new backend image (client 18) refuses to back up
against a 16 server (`check_dump_client_compatibility`), so `make migrate-safe`
fails safe. Don't `up -d` before `make pg-upgrade`; the guard enforces it.

### Production, as part of the 4.7.0 deploy

Only on the owner's say, in the agreed downtime window, after the same
upgrade has been rehearsed on the dev host with the release candidate.

1. `make backup-now`, and copy the newest dump and `.env` somewhere off the host.
2. `git fetch --tags && git checkout v4.7.0 && docker compose pull`.
3. `make pg-upgrade`. Read the per-table counts it prints.
4. `docker compose up -d`. The guard passes, `migrate` finds nothing to do (the
   restored schema is already at the Alembic revision of the old release) or
   applies 4.7.0's pending migrations, and the app starts.
5. Verify as above, and sign in.

### Rollback

The old volume is untouched, so before you have taken any new data on 18:

```bash
docker compose down
git checkout <previous tag>                  # its compose file mounts postgres_data again
docker compose pull && docker compose up -d
```

Anything written on 18 after the upgrade is **not** in the old volume. After the
app has been used on 18, going back means restoring a 18 backup into 16, which a
16 `pg_restore` can't read: take the data forward instead of back.

### The archive, and removing it

Keep the old volume and `./backups/pre-pg18-upgrade_*.dump` for as long as you
want a way back. The volume is plain disk; nothing reads it any more. When you
are satisfied (a few weeks of normal use and several 18 backups), remove it
yourself:

```bash
docker compose down
docker volume ls | grep postgres_data               # e.g. quest-board_postgres_data
docker volume rm quest-board_postgres_data          # your project name may differ
```

Keep the `pre-pg18-upgrade_*.dump` file with your other backups; it is a normal
custom-format dump of the 16 database, readable by `pg_restore` 16 or newer.
`postgres_data` stays declared in `docker-compose.yml` for the guard; an empty
volume of that name is created again and is harmless.

---

## Backups and migration safety

### Where backups go, and what they cover

Scheduled backups are **on by default** since #414. They run at 03:00 UTC and
write to the **`./backups` directory beside your `docker-compose.yml`**.

That location is deliberate. It used to be a Docker named volume, which lives
under `/var/lib/docker/volumes`: precisely the path people don't include when
they back up a machine. Most operators back up `/home` and their project
directories, so the dumps sat on the same disk *and* outside whatever backup
habit already existed. `./backups` is visible, is inside the directory you
already deploy from, and can be pointed at by `rclone`, `restic`, Duplicati or
a plain `rsync` without knowing anything about Docker.

The `migrate` one-shot creates the directory and fixes its ownership on every
`up`, so there is nothing to prepare by hand. It runs as root for that single
step; the long-running services stay unprivileged.

> **What is covered, and what is not.**
>
> | | Covered by the app |
> |---|---|
> | Database | **Yes**: a nightly `pg_dump` into `./backups` |
> | `media` volume (wiki and character images) | **Yes**: a snapshot beside the dump, unless you turn it off |
> | `audio_temp` volume (recordings) | **Only if you turn it on**: see below |
> | Off-host copy | **Only if you set a remote**: see "Off-host backup copies" |
>
> **A backup on the same disk is not a backup.** Everything above lands on the
> host it came from, so it protects against a bad migration, a mistaken delete,
> or a corrupted table: not against losing the machine. For that you need an
> off-host copy: set a remote in Admin → Backup, or point your own tooling at
> `./backups`.

A dump is given an hour. If yours needs longer, set `BACKUP_DUMP_TIMEOUT_SECONDS`
in `.env`. While it is being written the file ends in `.partial`; one with that
ending is unfinished and is never counted as a backup. When a scheduled backup
fails, every administrator gets a notification that links to Admin → Backup.

**Upgrading from a named volume.** Installs from before #414 have their dumps
in the `quest-board_backups` Docker volume. Nothing deletes them, and nothing
moves them automatically: relocating somebody's only backups unasked isn't
something a deploy should do quietly. To bring them across:

```bash
docker run --rm \
  -v quest-board_backups:/from \
  -v "$PWD/backups":/to \
  alpine sh -c 'cp -a /from/. /to/ && ls -l /to'
```

Then, once you have confirmed the files are present, remove the old volume with
`docker volume rm quest-board_backups`.

### Manual backup

```bash
make backup-now
```

### Direct CLI equivalents

```bash
docker compose exec backend python -m app.cli db_preflight
docker compose exec backend python -m app.cli backup_now
docker compose exec backend alembic upgrade head
```

### Safety rules

- before a production migration, take a backup (`make backup-now`), and for a risky one run `make migrate-safe`, which runs `db_preflight`, a backup and the migration from the new release's image (see "Updating Production")
- don't remove or recreate the production Postgres volume during routine deploys
- if `db_preflight` reports a stamped-but-empty database, stop and investigate before continuing

### What gets backed up (and what does not)

- **Database**: `pg_dump` custom-format dumps (`questboard_*.dump`) in the
  `./backups` directory, written by the scheduled `run_scheduled_backup` task and
  `make backup-now`. This is the authoritative record. Retention applies to the
  scheduled dumps only; `make backup-now`'s `questboard_manual_*.dump` files are
  yours and are never pruned, so delete old ones yourself.
- **`media` volume**: uploaded wiki and character images. Permanent user data, and
  **not** captured by the DB dump, but covered by the built-in backup by
  default since #795/A6 (`include_media`, on unless you turn it off). Upgrading
  from before that: the `worker` service needs `media:/app/media` (writable since
  v4.5.0: it cuts maps into tiles) in its volumes (already in
  `docker-compose.yml`; a customized `docker-compose.override.yml` that
  redefines `worker`'s volumes needs it
  added by hand), or the snapshot silently does nothing rather than failing:
  `snapshot_directory` logs and skips a volume that isn't mounted.
  An install whose `media` volume predates v4.5.0 and is still root-owned needs
  no manual step: the `migrate` service, which runs as root on every `up` and
  under `make migrate-safe`, hands it to the app user once (#1064).
- **`audio_temp` volume**: **not** transient, despite the name, and covered by
  the built-in backup only if you turn it on (below). A room recording's parts
  are here too, under `<session id>/room/`. Recordings here are
  frequently the only copy of something:
  - `process_audio` never deletes a session directory. It stays for as long as
    the campaign's retention setting says, counted from when it was first
    processed, whether or not a GM approves the session.
  - `retain_indefinitely` is a supported per-campaign audio retention mode, so
    a group can legitimately keep every recording here forever.
  - A session whose **transcription failed** has no transcript at all, so its
    audio is the only record that the session happened.
  - Trashed audio sits out a grace period (minimum 7 days) before deletion, and
    is restorable for the whole of it.

  > This entry used to read "deliberately excluded … transient scratch space …
  > nothing here needs to survive a restore". That was wrong by the time anyone
  > relied on it, and an operator who followed it lost every recording on the
  > instance during a restore. Retention behavior moved underneath the
  > sentence and the sentence didn't move with it.

### How retention removes recordings and transcripts

The nightly `enforce_retention` task removes both when their time is up. Audio
can also go in four other ways, so look there too if a recording is missing: a GM
discards it, a member's words are erased, the bot clears an empty session folder
when it starts, or the nightly `reconcile_audio_directories` task finds a folder
that no session claims. `enforce_retention`
never removes anything on the night a window runs out. Both go to the trash
first, with the same grace: **Admin → Recording & retention → The trash keeps
audio for** (`audio_trash_retention_days`, never less than 7). A room recording (see "Recording a table in one room") sits in
the same session directory as a Discord recording and follows every rule on this
page.

| | Recording (audio) | Transcript |
|---|---|---|
| Goes to the trash when | its campaign's audio window runs out, or a GM approves it under "Move it to the trash once approved". Under that setting a recording nobody approves goes when it reaches the longest a campaign may keep its own, if you set one in days | its campaign's transcript window runs out (#680) |
| While it is in the trash | the files stay on the `audio_temp` volume | the words stay in the database, but nobody can read or search them, they are in no export and Wayside Table sends them to no model |
| Who can take it back | an administrator (Admin → Recording & retention) | a GM of the campaign (the session's Review tab) |
| Warned about | 3 days before it is deleted, to the campaign's GMs. Nothing is deleted without that notice, so a shorter grace or a late restore delays the deletion rather than skipping the warning | the same, in the same notification when both are due together |
| Deleted for good | once the trash's grace has passed. Every take of a session recorded more than once goes together | once the trash's grace has passed **and** the campaign's window still reaches it |

The task takes one campaign at a time and saves each as it finishes. If one
campaign can't be swept, the others still are: the task logs which one and why,
writes how many failed in its `retention.enforced` audit entry, and tries that
campaign again the next night.

Three things to know before you change a window or the cap:

- **Lengthening a transcript window empties the trash of what it no longer
  reaches.** If a GM (or an administrator, with the cap) shortened a window by
  mistake and puts it back, the next nightly run lets out every transcript the
  new window keeps, however long it had been in the trash. Restoring one
  transcript by hand doesn't change the window, so the next night moves it to
  the trash again with a fresh grace.
- **A campaign in the trash is left alone.** Wayside Table moves, releases and
  deletes nothing of it until the campaign is restored or purged. That includes
  the wiki pages and maps in its own trash. The trash's clock keeps running
  meanwhile, so something moved to the trash before the campaign was trashed can
  be due as soon as the campaign is restored. A recording or a transcript is
  still warned about 3 days before it goes; a page or a map is deleted by the
  next nightly purge.
- **Erasing a member still reaches a transcript in the trash**, and moves
  neither the retention clock nor the trash's.

A transcript that has been deleted for good is recoverable only from a
database backup taken before the sweep that deleted it. The audit log's
`retention.enforced` entry counts, per run, what went to the trash, what was
let out and what was deleted.

> A dump you have never restored is an untested backup. Rehearse the restore
> below on a throwaway host at least once, and after any change to the DB roles
> or the compose stack.

### Restoring from a backup (disaster recovery)

> **`SECRET_KEY` is part of the backup set. A database dump alone is not a
> recoverable system.**
>
> Sensitive settings (the Whisper and LLM endpoints and keys, the SMTP
> password, the bot API key, the backup settings) are encrypted at rest with a key derived from
> `SECRET_KEY`. That value lives in `.env`, which is **not** in the database
> and therefore **not** in any database dump. (There is no stored Discord bot
> token any more, D139: the bot signs in with its own environment's
> `DISCORD_BOT_TOKEN`, which was never one of these.)
>
> Restore onto a host whose `SECRET_KEY` differs and every one of those settings
> becomes permanently unreadable. Since #430 the application degrades gracefully
> rather than crashing (the rows are reported at startup and behave as "not
> configured") but the values are **gone**, and only re-entering them fixes it.
>
> So: **back up `.env` alongside the database, and store it somewhere the
> database dump is not.** If you have lost the key, expect to re-enter every
> setting in Admin → AI models, Admin → Discord and Admin → Backup and to rotate the bot API key on both sides.
>
> After any restore, check the startup log for:
>
> ```
> Encrypted settings audit: N ok, N re-encrypted, N undecryptable
> ```
>
> A non-zero `undecryptable` count means exactly this situation. `GET
> /api/admin/settings/secrets-health` reports the same thing on demand.

> **Client and server versions must match.** `pg_dump` writes an archive format
> that only an equal-or-newer `pg_restore` can read, and the dump is written
> from the **backend** image while the restore runs against the **db** image.
> The backend image therefore pins `postgresql-client-18` (`ARG PG_MAJOR` in the
> `Dockerfile`) to match `postgres:18-alpine` in `docker-compose.yml`. **Move
> those two together**: a test asserts they agree. (Moving the major also
> needs a data move: see "Upgrading PostgreSQL 16 → 18".)
>
> This wasn't always so: the image previously took Debian's default client,
> which is 17, so every dump it wrote was rejected by the server's own
> `pg_restore` with `unsupported version (1.16) in file header`, while the job
> reported success (#429). Since that fix the backup **refuses to run** rather
> than writing a dump it knows can't be restored, so a failing backup with a
> version-mismatch message means the two have drifted apart again.
>
> To check what a dump was written by: `pg_restore --list <file> | head`, or
> `docker compose exec backend pg_dump --version` for the current client.

The dumps are PostgreSQL **custom-format** (`pg_dump --format=custom`), so they
are restored with `pg_restore`, which `make restore` runs for you. From the
repository root, with `db` running:

1. **On a brand-new host only,** bring up just the database first, so `init.sh`
   creates the roles and an empty `questboard` database:

   ```bash
   docker compose up -d db
   ```

2. **Restore.** Name the backup by its path under `backups/`:

   ```bash
   make restore FILE=backups/questboard_YYYYMMDDTHHMMSSZ.dump
   ```

   It asks before it goes on (`YES=1` skips the question), then:

   - stops `backend`, `worker`, `beat` and `bot`
   - restores into a **new** database beside the live one, all or nothing
   - checks that this release knows the backup's schema revision and that the
     app's own role can read the data
   - swaps the two databases in one step

   Until the swap the live database is untouched, so if anything fails it says
   what, and `docker compose up -d` starts Wayside Table as it was. Afterwards the
   database that was live is kept under another name, and the command that
   removes it is printed. The disk needs room for both.

   Use the release the backup came from, or a later one. An earlier release
   doesn't know the backup's schema and the script refuses.

3. **Start back up:**

   ```bash
   docker compose up -d          # db → redis → migrate → backend/worker/beat → bot
   ```

   The one-shot `migrate` service runs `alembic upgrade head` before the app
   services start, so an older backup is brought up to this release.

4. **Verify:**

   ```bash
   # Alembic revision matches the code's head (no pending/necessary migration):
   docker compose exec backend alembic current
   docker compose exec backend alembic heads
   # App is serving:
   curl -fsS http://localhost:${FRONTEND_HTTP_PORT:-80}/ >/dev/null && echo OK
   # Spot-check data is present:
   docker compose exec -e PGPASSWORD="$POSTGRES_MIGRATE_PASSWORD" db \
     psql -U questboard_migrate -d questboard -c "select count(*) from users;"
   ```

> **Don't run `pg_restore --clean` into a database that is in use.** This page
> used to say to. After an upgrade the backup knows nothing of the tables added
> since, their foreign keys stop the older tables being dropped, and the result
> is a mixture of both that the next `alembic upgrade head` fails on (#1671).

### Off-host backup copies

The `./backups` directory is on the **same host and disk** as `postgres18_data`, so
a single disk/host failure loses the database *and* every backup of it.

#### Built in: ship with rclone (recommended)

Set **Admin → Backup → And somewhere else** to an rclone destination and the
scheduled backup copies each finished artefact there itself. `rclone` ships in
the backend image; one binary covers S3, B2, Backblaze, SFTP, WebDAV and the
rest, so this works the same for a homelab NAS and for hosted object storage.

Credentials stay in **rclone's** own configuration, never in Wayside Table's
database. The backup task runs on the `worker` service, which already reads
`.env`, so the simplest route is to put rclone's own environment variables
straight in there:

```bash
# .env — one remote named "s3backups"
RCLONE_CONFIG_S3BACKUPS_TYPE=s3
RCLONE_CONFIG_S3BACKUPS_PROVIDER=Other
RCLONE_CONFIG_S3BACKUPS_ENDPOINT=https://s3.example.net
RCLONE_CONFIG_S3BACKUPS_ACCESS_KEY_ID=...
RCLONE_CONFIG_S3BACKUPS_SECRET_ACCESS_KEY=...
```

Or mount a config file and point `RCLONE_CONFIG_PATH` at it:

```yaml
# docker-compose.override.yml
services:
  worker:
    volumes:
      - ./rclone.conf:/etc/rclone/rclone.conf:ro
```
```bash
# .env
RCLONE_CONFIG_PATH=/etc/rclone/rclone.conf
```

Either way, set the remote to `s3backups:my-bucket/questboard`. Verify it before
relying on it (`docker compose exec worker rclone lsd s3backups:` should list
your buckets) then use **Back up now** and check **Backups that have run**.

The image ships Debian's `rclone`, which lags upstream. If you need a provider
or flag it doesn't have, mount a newer binary over `/usr/bin/rclone` or use the
manual route below.

Three behaviors worth knowing before you rely on it:

- **A backup that cannot be shipped is recorded as `failed`,** even though
  `pg_dump` succeeded. A dump sitting on the disk it was meant to protect is
  not a backup, and recording it as success is how an instance discovers it has
  none at the worst possible moment. The local dump is still kept.
- **Wayside Table runs `rclone copy`, never `rclone sync`.** `sync` mirrors, so a run whose
  local backup directory was empty (a fresh volume, a bad mount, the disk
  failure this exists for) would delete the entire off-host set at the moment
  it became the only copy.
- **So Wayside Table never prunes the remote.** Use a bucket lifecycle rule or a
  scheduled `rclone delete --min-age 90d <remote>`. Unbounded storage is
  recoverable; a deleted backup set isn't.

Avoid pasting an rclone *inline connection string*
(`:s3,access_key_id=…,secret_access_key=…:bucket`) into the remote field if you
can use a named remote instead. It works, and the credentials are **write-only**
(#795): `GET /api/admin/backup/config` and the audit log only ever return the
parameter block redacted, and saving the form again without touching the field
keeps what is stored rather than overwriting it with the redacted placeholder.
You can change the folder after `<redacted>:` and the stored credentials are
kept; to change anything before it, type the whole destination again. The
backup settings are encrypted at rest with `SECRET_KEY`. Even so, a named remote
keeps the credentials out of the application database entirely, which a
write-only field can't do.

#### Including the audio volume

**Admin → Backup → Include the recordings** adds a
`questboard_audio_<timestamp>.tar.gz` of the `audio_temp` volume to each run.
It is **off by default**, unlike scheduled backups themselves: audio is far
larger than a dump, and silently multiplying an existing install's disk usage
on upgrade could fill the volume and break the database backups too.

Turn it on if you keep recordings: see "What gets backed up" above for why
that volume isn't the scratch space it looks like. One caveat: a recording
being written while the snapshot runs is captured mid-write. Nothing is locked,
because the alternative is stalling a live session to take a backup; every
completed recording in the same archive is intact.

The archive's own path is recorded on the backup row (`audio_archive_path`,
#795) the moment it is written, alongside the dump's `destination`. A row from
before that column existed has no value there; `GET /api/admin/backup/verify`
falls back to deriving the same `questboard_audio_<timestamp>.tar.gz` name from
the dump's own, so older history still reads back without hunting for the file
by hand.

#### Manual alternative

If you would rather not give the app storage credentials at all, copy the
dumps off-host yourself. A pull-based cron on a second machine keeps the
credentials off the app host:

```bash
# On a separate backup host, hourly cron. Adjust the SSH target and the
# compose-project volume path (see `docker volume inspect <project>_backups`
# for the Mountpoint):
rsync -az --delete \
  quest-board-host:/var/lib/docker/volumes/questboard_backups/_data/ \
  /srv/quest-board-backups/db/
```

`rclone` to an object store (S3/B2/etc.) works equally well: swap the `rsync`
line for an `rclone sync`. Keep at least one copy in a different failure domain.

### Backing up the `media` volume

The DB dump does **not** include uploaded images. Snapshot the `media` volume
alongside each DB backup and ship it off-host the same way. A dependency-free
`tar` via a throwaway container (find the exact volume name with
`docker volume ls`: Compose prefixes it with the project name, e.g.
`questboard_media`):

```bash
docker run --rm \
  -v questboard_media:/media:ro \
  -v "$(pwd)":/backup alpine \
  tar czf /backup/media_$(date -u +%Y%m%dT%H%M%SZ).tar.gz -C /media .
```

Restore it by extracting back into the volume (with the app stopped):

```bash
docker run --rm \
  -v questboard_media:/media \
  -v "$(pwd)":/backup alpine \
  sh -c "rm -rf /media/* && tar xzf /backup/media_YYYYMMDDTHHMMSSZ.tar.gz -C /media"
```

Include the media tarballs in the same off-host copy job as the DB dumps.

### Restoring the `audio_temp` volume

If you enabled audio snapshots, each backup run leaves a
`questboard_audio_<timestamp>.tar.gz` beside the dump. Restore it the same way
as `media`, with the app stopped so nothing is writing:

```bash
docker run --rm \
  -v questboard_audio_temp:/audio \
  -v "$(pwd)":/backup alpine \
  sh -c "tar xzf /backup/questboard_audio_YYYYMMDDTHHMMSSZ.tar.gz -C /audio"
```

Extract **over** the existing contents rather than clearing first (note the
absence of the `rm -rf` used for `media`). A recording that arrived after the
snapshot was taken is real data that nothing else has a copy of: wiping the
volume to make the restore "clean" would destroy exactly the sessions most
likely to matter.

Restore the database dump **before** the audio, then check
Admin → Recording & retention → Every recording on disk: a session whose row says `processing` but whose directory
is present will be picked up by the stuck-task watchdog; one whose audio is
missing shows the error rather than failing silently.

---

## Running from Published Images

Every tagged release (`vX.Y.Z`) builds and pushes 3 images to the Forgejo
container registry (see `.forgejo/workflows/release.yml`):

- `git.rhoving.com/rbrooks/wayside-table-backend:{version}` and `:latest`
- `git.rhoving.com/rbrooks/wayside-table-frontend:{version}` and `:latest`
- `git.rhoving.com/rbrooks/wayside-table-bot:{version}` and `:latest`

`:latest` moves only for final releases; prereleases (`vX.Y.Z-rc1`) publish the
version tag only. Building from source (`docker compose up -d --build`) still
works and remains the default for a self-hoster. The Wayside Table hosts, dev and
production, run the published images (#1043): a host runs exactly what was
tested, and an update or a rollback is a tag checkout.

### Registry publishing credentials (CI)

The `images` job needs two Actions secrets (Settings → Actions → Secrets):

| Secret | Value |
|---|---|
| `REGISTRY_USER` | A Forgejo user that can write packages under `rbrooks/` (e.g. `rbrooks`) |
| `REGISTRY_TOKEN` | An access token for that user with the `write:package` scope |

Without them the `images` job fails at `docker login`; the release-notes job is
independent and still runs.

### Consuming published images

`docker-compose.images.yml` is committed at the repo root. It gives the six app
services (`migrate`, `backend`, `worker`, `beat`, `frontend`, `bot`) an `image:`
at the release's version and sets `build: !reset null`, which removes the base
file's `build:` so an image host can't build from source by mistake. The
release commit sets the tags, and `make check-versions` fails if any differs
from `APP_VERSION`. A host checks out the release tag, so the file it has names
that release's images. It never names `:latest`.

**Enable it on a host** with one line in the host's `.env`:

```
COMPOSE_FILE=docker-compose.yml:docker-compose.images.yml
```

Editing `.env` recreates the app's own services (`backend`, `worker`, `beat`)
on the next `docker compose up -d`, and `bot` or `db` when a value they use
changed. Do it once, at a moment when a short restart is fine. A self-hoster who builds from source
sets nothing, and nothing changes for them.

**Update** to a release:

```bash
git fetch --tags && git checkout vX.Y.Z && docker compose pull && docker compose up -d
```

The `migrate` service applies any pending migration first, as it does for a
source build. Before a major update, `make backup-now`; for a risky migration,
`make migrate-safe` in place of the `pull` and `up` pair (see "Updating
Production"): on an image host it pulls the new images and runs the preflight,
a backup and the migration from them.

**Roll back** by checking out the previous tag and running the same
`docker compose pull && docker compose up -d`, but **only between releases with
no migration in between**. An image rollback doesn't undo a migration: the
older code would meet a newer schema. If a migration ran, put the database back
**first**, while the newer release is still checked out, and then go back:

```bash
make restore FILE=backups/questboard_YYYYMMDDTHHMMSSZ.dump   # leaves the app stopped
git checkout vX.Y.Z && docker compose pull && docker compose up -d
```

Use a backup made before the update. Everything saved since is lost.

**Never build from source on an image host.** `docker compose up -d --build`
does nothing useful there (there is no `build:`), and a checkout of `main`
instead of a release tag would leave the host naming images for the wrong
version. Check the running version with `curl -s https://<host>/api/meta`.

## Existing installs: DML-only app user

`webapp/postgres/init.sh` now provisions three separate roles on fresh
installs instead of one:

- `$POSTGRES_USER` (e.g. `questboard_admin`): the dedicated administrative
  account. The postgres Docker entrypoint always creates this as the
  cluster's bootstrap superuser, and Postgres unconditionally refuses to ever
  strip SUPERUSER from it again. It's intentional break-glass admin access,
  never used by the application.
- `questboard_migrate`: LOGIN, DDL-capable, owns the schema/tables. Alembic
  and `pg_dump` backups both connect as this role (`DATABASE_MIGRATE_URL`).
- `questboard`: LOGIN, `NOSUPERUSER NOCREATEDB NOCREATEROLE`, DML-only. The
  application connects as this role (`DATABASE_URL`) and can only
  SELECT/INSERT/UPDATE/DELETE on tables/sequences that exist now or that
  `questboard_migrate` creates in the future.

Docker only runs `/docker-entrypoint-initdb.d/*` scripts once, against an
**empty** data directory: deployments with an existing volume were
originally set up with a single `questboard` role that **is** the bootstrap
superuser, and won't pick up this split automatically. Converge them with a
one-time, operator-run migration.

**Why this can't be a simple `ALTER ROLE questboard NOSUPERUSER`:** Postgres
permanently marks the initdb bootstrap role as needing SUPERUSER and refuses
to remove it (`ERROR: permission denied to alter role / DETAIL: The
bootstrap user must have the SUPERUSER attribute`), regardless of which role
issues the `ALTER ROLE`. The migration below works around this the same way
`init.sh` does for fresh installs: rename the existing `questboard` role
aside (into the new administrative identity, keeping SUPERUSER and LOGIN so
you retain break-glass access) and create a brand-new, DML-only `questboard`
role with a new app password.

### 1. Schedule a maintenance window

Any already-established backend/worker/beat DB connections keep using the
old role's privileges for the lifetime of that connection (Postgres binds a
session to a role by OID, not by name). Stop the app containers before
migrating, and restart them afterward so the pool reconnects fresh:

```bash
docker compose stop backend worker beat
```

### 2. Pick passwords and update `.env`

Add `POSTGRES_APP_PASSWORD` (a new password for the DML-only `questboard`
role) to `.env`, and decide on a password for the renamed administrative
role. Update `DATABASE_URL` to use `POSTGRES_APP_PASSWORD`; `POSTGRES_USER`
can stay `questboard` in `.env` if you don't also want to rename it at the
env-var level, but the **SQL role itself** must be renamed as below so the
in-database role structure matches fresh installs (`questboard_admin` /
`questboard_migrate` / `questboard`).

### 3. Apply the migration

Run this against the running `db` container, connected as the current
(pre-migration) `questboard` superuser. Postgres refuses to let a role
rename itself, so the script temporarily grants `questboard_migrate`
SUPERUSER to perform the rename, then demotes it back down at the end:
that temporary elevation is fine in a deliberate, operator-run migration (it
is only a problem as a silent, automatic default that leaves no
login-capable superuser behind, which this migration doesn't do).

```bash
docker compose exec -e PGPASSWORD="$POSTGRES_PASSWORD" db \
  psql -v ON_ERROR_STOP=1 -U questboard -d "$POSTGRES_DB" <<-EOSQL
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'questboard_admin') THEN
            ALTER ROLE questboard_migrate WITH SUPERUSER;
        END IF;
    END
    \$\$;

    \connect - questboard_migrate

    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'questboard_admin') THEN
            ALTER ROLE questboard RENAME TO questboard_admin;
            ALTER ROLE questboard_admin WITH LOGIN PASSWORD '<new-admin-password>';

            CREATE ROLE questboard WITH LOGIN PASSWORD '<POSTGRES_APP_PASSWORD-value>' NOSUPERUSER NOCREATEDB NOCREATEROLE;
        END IF;
    END
    \$\$;

    GRANT CONNECT ON DATABASE questboard TO questboard;
    GRANT USAGE ON SCHEMA public TO questboard;
    REVOKE CREATE ON SCHEMA public FROM questboard;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO questboard;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO questboard;
    ALTER DEFAULT PRIVILEGES FOR ROLE questboard_migrate IN SCHEMA public
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO questboard;
    ALTER DEFAULT PRIVILEGES FOR ROLE questboard_migrate IN SCHEMA public
        GRANT USAGE, SELECT ON SEQUENCES TO questboard;

    ALTER ROLE questboard_migrate WITH NOSUPERUSER;
EOSQL
```

Replace `<new-admin-password>` and `<POSTGRES_APP_PASSWORD-value>` with real
values (matching whatever you put in `.env`) before running. This is
idempotent: re-running it is a no-op once `questboard_admin` exists.

### 4. Restart the app

```bash
docker compose up -d backend worker beat
```

### 5. Verify

```bash
docker compose exec db psql -U questboard -d "$POSTGRES_DB" \
  -c "CREATE TABLE should_fail (id int);"
```

This must fail with `permission denied for schema public`. Also confirm the
renamed administrative role still works:

```bash
docker compose exec -e PGPASSWORD='<new-admin-password>' db \
  psql -U questboard_admin -d "$POSTGRES_DB" -c "SELECT rolsuper FROM pg_roles WHERE rolname = 'questboard_admin';"
```

This must return `t`.

---

## Alerting

A failed scheduled backup notifies every administrator in Wayside Table. For the
rest, and to be told somewhere else, `/metrics` exposes Prometheus metrics for
background jobs:

| Metric | Labels | What it says |
|---|---|---|
| `backup_failed_total` | — | how many backups have failed, from the backup log |
| `backup_completed_timestamp_seconds` | — | when the last successful backup finished, as a Unix time. `0` when there has never been one |
| `celery_task_failed_total` | `task_name` | any Celery task raises (via a `task_failure` signal handler, so new tasks are covered automatically) |
| `bot_event_delivery_failed_total` | — | a bot notification fails to deliver, over either the Redis stream or the HTTP `/notify` fast path |
| `bot_events_trimmed_unread_total` | — | bot events that aged out of the stream before the bot read them. Above `0`, raise `BOT_EVENTS_MAXLEN` |

The worker's counts are kept in Redis, so they survive a restart of either
container.

Example Prometheus alert rules (adjust `for:` and thresholds to taste):

```yaml
groups:
  - name: quest-board
    rules:
      - alert: QuestBoardBackupStale
        # run-scheduled-backup runs at 03:00 UTC; alert once it's clearly
        # missed a cycle rather than on every transient failure.
        expr: time() - max(backup_completed_timestamp_seconds) > 25 * 3600
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "Wayside Table: no successful backup in over 25 hours"

      - alert: QuestBoardCeleryTaskFailures
        expr: sum(rate(celery_task_failed_total[15m])) > 0
        for: 15m
        labels:
          severity: warning
        annotations:
          summary: "Wayside Table: Celery tasks have been failing for 15+ minutes"
          description: "{{ $labels.task_name }} is failing — check `docker compose logs worker`."

      - alert: QuestBoardBotDeliveryFailures
        expr: increase(bot_event_delivery_failed_total[15m]) > 0
        for: 15m
        labels:
          severity: warning
        annotations:
          summary: "Wayside Table: bot notification delivery is failing"
          description: "Check the bot's Redis stream consumer and BOT_API_KEY / bot URL configuration."
```

`QuestBoardBackupStale` also fires on an instance that has never been backed
up, and on one where backups are turned off.

Optionally, set `SENTRY_DSN` in `.env` to also report exceptions to
[Sentry](https://sentry.io) (or a self-hosted instance). It is unset by
default: `sentry-sdk` is only imported and initialized when a DSN is
configured, so this is fully opt-in.

### The monthly provider canary

Every provider call in Wayside Table happens on a path a GM triggered, so a
Whisper server that died in April is discovered by a failed session in July,
with a recording already made. The `provider-canary` Celery beat task closes
that gap: on the first of each month it makes the smallest possible round trip against
**whatever is configured** (one second of synthesized silence through the ASR
adapter, and a "reply with OK" prompt through the LLM) and records the result.

- **Where the result goes:** the `provider_canary` key in the `app_settings`
  table, as
  `{ran_at, asr_ok, llm_ok, asr_provider, llm_provider, error}`.
  `asr_ok`/`llm_ok` are `true`, `false`, or `null` for "nothing configured":
  a deployment that never set up transcription isn't broken.
- **What it logs:** a WARNING naming the side that failed and the error, which
  is picked up by `celery_task_failed_total` only if the task itself raises
  (it doesn't: a failed round trip is data, not an exception).
- **What it costs:** one second of audio and a handful of tokens per month.
- **What it does not do:** grade quality, retry, or alert. A canary that
  retried would hide the intermittent failure worth seeing.

To read the last result without waiting for an admin panel:

```bash
docker compose exec postgres psql -U questboard -d questboard \
  -c "SELECT value FROM app_settings WHERE key = 'provider_canary';"
```

To run it now rather than waiting for the schedule:

```bash
docker compose exec worker python -c \
  "from app.tasks.canary_tasks import provider_canary; print(provider_canary())"
```

The developer-side counterpart is the provider conformance suite, which proves
the adapters themselves are correct against deterministic fakes on every push:
see [DEVELOPMENT.md](DEVELOPMENT.md#adding-a-provider-adapter).

---

## Container resource limits

`docker-compose.yml` sets a `mem_limit` on the memory-hungriest services,
sized conservatively for a ~4 GB host:

| Service | `mem_limit` |
|---|---|
| worker | `1g` |
| backend | `512m` |
| bot | `512m` |
| beat | `256m` |

`db`, `redis`, and `frontend` are intentionally left unlimited (Postgres and
Redis need headroom driven by data size, not a fixed guess; nginx is
lightweight).

These are Compose v2 top-level `mem_limit`/`cpus` keys, which apply to a
plain `docker compose up` (non-swarm). They do **not** use
`deploy.resources.limits`, which Compose only enforces under `docker stack
deploy` / swarm mode and silently ignores otherwise.

If a service is OOM-killed (check `docker compose logs <service>` and
`docker inspect <container> --format '{{.State.OOMKilled}}'`), raise its
`mem_limit` in `docker-compose.yml` and redeploy with `docker compose up -d`.
There's no need to edit anything else: Compose recreates only the changed
service. To add a CPU limit, set `cpus: "1.5"` (or similar) alongside
`mem_limit` on the same service.

---

## Campaign exports and imports: size, time and disk

An export is built in a temporary file and sent from it, and an import is
received into a file and read from there (#991 part 2). Neither holds the
archive or its pictures in memory, however large the file is. What they need
instead is **disk**. The one part an import reads into memory is `data.json`:
see "`data.json` and the worker's memory", below.

**An import is read in the background, by the worker** (#1054, D281). The
backend receives the upload, checks that it is a zip an export could have
made, and answers at once with a job; the worker reads the file, makes the
campaign and says how it went on the job, which the import form follows. The
backend's memory doesn't move for an import. The worker has to be running
for an import to finish.

- **Where an export is built.** The backend container's temp directory
  (`/tmp`), which is the container's own writable layer, on the Docker host's
  disk. To put it somewhere else, set `TRANSFER_SPOOL_DIR` in `.env` to a
  directory inside the backend container that it can write to, and mount a
  volume there. Each export under way holds its own size: `data.json` plus
  the campaign's pictures, attachments and map images, and never more than
  the import limit (below). The file has no name (`O_TMPFILE`) and is gone
  when it is closed.
- **Where an import's upload waits: the media volume.** The worker can't see
  the backend's `/tmp`, so an upload is received into
  `media/private/.imports/<job id>.part` and renamed to `<job id>.zip` when
  it is whole, on the `media` volume the backend and the worker already
  share. `TRANSFER_SPOOL_DIR` no longer applies to imports. Nothing serves
  that directory: nginx answers `404` for everything under
  `/media/private/`, the files are named by a server-made id and nothing
  else, and they are readable by the server's own user only. They are **left
  out of the media backup**: a pending upload is someone's whole campaign in
  transit, not media.
- **How much.** An import under way holds up to the import limit (1 GB unless
  changed, at most 4 GB) on the media volume until it is read, and then what
  it stores (below). **Two imports are under way on a server at most, and one
  for any one person**, counted from the moment an upload begins until its
  job ends: while the file arrives, while it waits for the worker, and while
  it is read. A third is refused at once (`503`, with `Retry-After`) without
  a byte being stored, and a person's second with a `429`. So the media
  volume needs room for `2 ×` the import limit beside its media. (Until
  #1054 the two were counted in each backend process, of uploads only: a
  server with two processes took four at once, and one person could send
  another the moment their upload had been received. The count is now the
  server's, and it includes a file that is waiting.)
- **An upload is removed on every outcome.** When the import is done, when it
  is refused, when it fails, and when the request that was receiving it is
  refused or goes away. What that misses, the hourly task
  `unstick_lost_tasks` removes: it lists `media/private/.imports/`, and a
  file goes if its job has ended, or if **no job has that id** and the file
  is over an hour old (the job's row was removed, or never committed). A
  file whose job is still arriving, waiting or being read is left. It only
  ever removes a real file directly inside that directory: a link is never
  followed, and if the directory itself is a link nothing in it is touched.
  It is safe to delete a file there by hand once it is an hour old and no
  import is under way.
- **A full disk** while an upload is received is a `507` saying the server
  ran out of room, with nothing imported; while the import's files are
  stored it is the job's end, with the same words.
- **Time, and what ends an import that cannot finish.** The upload is the only
  part a proxy waits for now (the frontend's nginx waits 30 minutes on the
  import route); the reading isn't a request. An upload that sends nothing
  for 2 minutes is ended (`408`), and so is one that, 2 minutes in, has
  averaged under **64 KiB a second** (about half a megabit) since it began.
  The second bound is there because the first isn't enough: a client that
  sends one byte every hundred seconds is never silent for 2 minutes, and
  two accounts doing that held both of the server's places for as long as
  they liked. With it a place is held for at most the import limit at that
  rate, 4.6 hours for 1 GB, and only by sending the whole gigabyte. An
  honest slow line passes: 1 GB at 5 Mbit/s is 27 minutes, and at 1 Mbit/s
  2.3 hours. After that:
  - a job the worker hasn't got to is queued again every hour once it has
    waited a quarter of an hour (its message may have been lost), and ended
    as failed after 8 hours;
  - the worker reads **one import at a time, and never while it is checking a
    map's picture** (the two take the same lock). An import that finds the
    lock held gives its slot in the worker back and asks again, for up to
    about an hour, and then fails saying the server was busy. A map's check
    waits for an import the same way;
  - reading is stopped after 45 minutes, and the job says it took too
    long whatever the import was in the middle of. If the import doesn't
    hear that (Celery's "soft" limit), the worker kills the process two
    minutes later (the "hard" limit). The task is then handed back to the
    queue rather than dropped, and its next delivery ends the job within
    seconds, with the same words, and removes what it stored. Seen on a
    real worker: `Hard time limit (20s) exceeded for
    app.tasks.import_jobs.read_import[…]`, the process `exited with 'signal
    9 (SIGKILL)'`, the task `received` once more 2 seconds later, and the
    job failed, with no campaign, no files and no upload left;
  - **an import whose worker dies is not tried again.** A file that needed
    more memory than the worker has would otherwise be handed to the next
    process to kill that one too. The job says the server stopped while
    reading the file, what the import had stored is removed, and the person
    can try again. If no one ever says so (the whole container was killed and
    its queue lost), the hourly task ends a job that has been "being read"
    for an hour.

  Each of these ends the job in words the person importing reads
  (`docs/API.md`, "An import's job"), frees their place, and removes the
  upload. Because the campaign and the job's "done" are written in one
  database transaction, an import that didn't finish has made no campaign.

**Files in an archive, and the media volume (export schema 18).** An export
carries each page's picture and attachments and each map's original image
(#991 part 2). Three things follow for whoever runs the server.

- **An export fits the import limit.** A file that would take the archive past
  this server's import limit is left out, and the archive's `README.md` lists
  it with its page or its map. If a GM reports files missing from an export,
  that list says which, and raising the limit (Admin → Import a campaign)
  before exporting again brings them. An import leaves a file out the same
  way when it would unpack to more than the limit, and says so on its result
  screen.
- **The Workbench's run history is not carried.** An export holds what a GM
  kept from a Workbench run, not the run itself: its prompts, provider, model
  and cost stay on the server it was made on (D283).
- **An import writes to the media volume as it reads.** Files land under
  `media/private/campaigns/<new campaign id>/`, so an import needs room on the
  media volume for the archive's files as well as for the archive itself
  while it waits. A map's tiles aren't in the archive: the worker cuts them again,
  and they take about as much room again as the map's image.
- **A failed import removes what it wrote.** If an import is refused or fails
  at any point, everything under the new campaign's media directory is
  removed when the job ends. That includes a worker killed mid-import: the id
  the campaign was to have is written on the job before any file is stored,
  so the next delivery of the task, or the hourly task, removes the directory
  when it ends the job. The files go only once whatever was still reading
  the archive has finished (a read that outlives the import can't write a
  file after them), and only if no campaign has that id. The daily sweep of
  directories with no campaign (#1075, below) is still the backstop.
- **An account with an import under way cannot be deleted** until the import
  ends (`409`, "This account has a campaign import in progress…"): the
  import is making a campaign that account will own.

**Rules and content packs in an import (export schema 19, #1070).** A campaign
doesn't carry the content packs it used: Wayside Table ships no game content,
and each server's administrator loads its own. What the export carries is the
name of each rule's pack and record (the pack's key, the record's kind and
slug), and an import links each rule again where this server has that pack in
use and the record in it. Three things follow for whoever runs the server.

- **Load the packs first, then import.** A rule whose pack isn't here comes
  over with its own copy and no link, and the import's result screen says how
  many did. Loading the pack afterwards doesn't link them: import the file
  again. The pack must be an **instance** pack (Admin → Content packs) with
  the **same key**, for the same game system. A pack's key comes from its
  source (a Wayside Table pack's manifest, otherwise the file's name), so load
  the same file under the same name as the old server did.
- **Another version of the pack still links**, record by record, wherever a
  record of the same kind and slug is in it; the result screen says how many
  rules found a pack that isn't known to be the same version. A record the
  new version dropped or renamed leaves its rule standing alone.
- **A disabled pack is never linked to**, nor one named by a notice that is
  received or being reviewed, nor a campaign's own pack. To the person
  importing, each reads as a pack this server doesn't have.
- **A character sheet's rows are linked the same way since schema 20**
  (#1095): a feat or a weapon that came from a pack finds its record on this
  server, and otherwise reads from its own copy, marked as removed. A sheet
  never stores a pack's or a record's id from a file. **An export made before
  schema 20 brings its sheets' rows in unlinked, even on the server it was
  made on**, where they used to find their record by its id. To move a
  campaign and keep those links, export it again after updating.

**Map images are checked in the worker, not the backend.** Checking a picture
means decoding it, and decoding goes by pixels. Measured on the upload's own
check in a bare interpreter (70 MB before it starts), in a container held to
512 MB: a 10 MB JPEG of 4000×3000 peaked at 173 MB, a 70 MB PNG of 5000×4900
at 403 MB, a 54 MB JPEG of 7000×7000 at 500 MB, and a 60 MB PNG of 8192×6144
with transparency at 515 MB. The backend has 512 MB and runs at 340 to 425 MB
warm, so none of these fits there. An import therefore copies each map's image
to disk in pieces, without decoding it, and the worker (1 GB) checks it after
the import has committed, then cuts its tiles. **A map picture a GM uploads
goes the same way** (#1074): the upload is stored in pieces and answered at
once, with the map waiting, and the worker checks it.

Measured through nginx on a seeded stack at the default limits: an import of
five 70 MB maps answered in about 20 seconds with the backend at 374 MB (it
stood at 361 MB before), and the worker peaked at 562 MB; four 54 MB maps of
49 million pixels each took the worker to 702 MB. **The worker takes one
map's picture at a time**, an upload's tiles included, by a lock file on the
media volume (`media/private/.map-pictures.lock`), and hands the memory back
after each. Without that, two at a time, the same five maps took it to 806 MB
and left it holding 425 MB idle. A map task that finds the lock held doesn't
wait for it in the worker: it comes back later (#1077, below). Things to know:

- **The worker must be running** for a map to get its picture, imported or
  uploaded. Until it has checked the file the map shows no picture (or the
  one it had) and says its tiles are being cut. If the broker is down when
  the import commits or the upload arrives, the map says its picture could
  not be checked, and a GM adds it again.
- **A map picture larger than an 8K map export (8192×6144, about 50 million
  pixels) is not taken**: an upload is refused with a sentence that says so,
  and an import leaves it out and its result screen says so. A 450 KB PNG of
  12000×12000 was killed for memory at 512 MB and at 1 GB alike, so file size
  is no guide. A check that does kill its worker isn't retried: the next
  delivery marks the map's picture as failed instead of opening the file
  again.
- **A page's picture or an image attachment of more than 4080×3072 pixels
  (about 12.5 million, over all its frames) is not taken either**, uploaded
  or imported (#1074). Those are decoded in the backend. The bound takes a
  phone's 12 MP photograph (4000×3000, 4032×3024 or 4080×3072); see "How many
  pixels a picture may have", below, for what it was measured at and for the
  kinds of picture that count for more.
- **An import brings a picture for at most 200 maps, and at most 5,000
  attachments.** Each map's picture is a check and a set of tiles, taken one
  at a time; 200 large maps are under 2 hours of the worker's time. Past
  either number the maps and pages still come, and the result screen lists
  the files that didn't.
- **An import's maps are one worker task, and the rest of the worker's work
  goes on beside it** (#1077). See "Maps and the worker's two slots", below.
- **A map left waiting is failed after 8 hours.** If the backend stops
  between an import's commit and handing its maps to the worker, the maps
  would say their tiles are being cut for ever. The hourly
  `unstick_lost_tasks` sweep marks such a map's picture as failed and
  removes the file that was waiting; a GM adds the picture again. A map
  whose import is still being worked through isn't failed, however long
  ago it was made: the sweep goes by when the import's task last said where
  it was, not by the map's age.
- **If you have lowered the worker's `mem_limit`** below 1 GB, a large
  imported map may fail its check; the map then says so on its page and a GM
  adds its picture again. The lock needs a media volume that supports
  `flock`; on one that doesn't, one import's maps are still taken in turn,
  but an upload, or a second import, can be decoded beside them.

**Maps and the worker's two slots (#1077).** The worker is one Celery pool,
`--concurrency=2`, and everything runs in it: transcription, reminders, the
hourly sweeps, maps. Until #1077 an import queued a task for each map. Maps
are taken one at a time, so with a batch queued one slot was decoding a map
and the other held the next map's task, waiting for the lock: both slots were
the maps', and nothing else ran until the last map was done. A recording
handed off during an import waited for all of it.

Measured on a throwaway stack at the default limits (worker 1 GB, two
slots), an import of 30 maps of 4000×3000 (192 tiles each), with a quick task
that isn't a map's (`check_bot_event_stream`) sent 5, 15 and 25 seconds into
the batch. Before: the three ran together 39 seconds in, after 29 of the 30
maps; the batch took 41 seconds and the worker peaked at 585 MB. After: each
ran within 0.3 seconds of being sent; the batch took 36 to 45 seconds over
3 runs and the worker peaked at 534 to 579 MB. No out-of-memory kill
either way. With the pool process that held a map killed outright mid-batch,
the task was delivered again 0.2 seconds later and all 30 maps were done.

- **An import queues one task** (`restore_imported_maps`, by campaign), which
  takes that import's maps in turn. Each map still goes from "cutting" to
  ready or failed as it is done, so the map page fills in as before.
- **No map task waits in a slot.** One that finds another map's picture in
  the worker (an upload's task during an import, a second import's task)
  waits at most 3 seconds, then asks Celery to deliver it again in 5 to 30
  seconds and returns. In the worker's log that is `Retry in …s`, at the
  usual level for a retry; it isn't an error. A task for a single map asks
  up to 360 times, about 3 hours, and then the map says the server was
  busy with other maps for too long and a GM adds its picture again.
- **An upload during an import gets its turn** between two of the import's
  maps (a second file beside the lock, `media/private/.map-pictures.gate`,
  is what lets a waiting task in ahead of the import's next map).
- **The import's task steps out of the queue's way every 30 seconds**: it
  stops between two maps and goes to the back of the queue, so with a long
  transcription in the other slot a reminder still gets a turn.
- **Its place is on disk**, in `media/private/.map-imports/<campaign id>.json`
  (and a `.lock` beside it, which keeps a second delivery from walking the
  same import). Written at every map. The hourly sweep reads its age: under
  8 hours, the import is alive and its maps are left alone; over 15 minutes,
  the task is queued again in case it was lost (a second one finds the first
  at work, or nothing left, and returns); over 8 hours, the maps left are
  failed and the file removed. The file is removed when the last map is
  done. Nothing in it is a secret: a map's id and four counters.
- **A worker killed on a map** (out of memory on one picture) has the task
  delivered again. It doesn't open that picture a second time: the map is
  failed in words and the maps after it are done. A map whose tiles were
  being cut is tried once more, then failed. Six deliveries in a row that
  die without finishing a map fail the maps that are left.
- **A worker killed outright** (`docker kill`, or a `docker stop` that ran
  out its 10 seconds on a large map) keeps the task it held until the
  broker's visibility timeout, which is 8 days. The sweep's re-queue above
  is what brings the import back, within the hour.

**How many pixels a picture may have (#1074).** A page's picture and an image
attachment are checked in the backend, on upload and on import, and until
#1074 nothing bounded their pixels: a 450 KB PNG of 12000×12000 in one flat
color, well inside the 8 MB cap, ended the backend (and ended a container of
1 GB too), so anyone who could upload a picture could. Now every picture's
pixels are read from its header, which costs nothing, and one over the bound
is refused with a `422` that says its size and the largest taken, before
anything is decoded. The check is inside the one function every upload and
import goes through, which won't run without being told the bound.

The bound for a page's picture or an attachment is **4080×3072, about 12.5
million pixels**, over all its frames, and a side of at most 16,384. It takes
a phone's 12 MP photograph at each of its usual sizes (4000×3000, 4032×3024,
4080×3072). A picture over it is refused, and the sentence says so, unless it
is a JPEG, which since #1096 is made smaller on the way in ("A JPEG over the
bound is made smaller", below): a 24 MP or 48 MP photograph is taken that way.
It was chosen by measurement, in `docker run -m 512m` with the validator
alone, over the 57 MB a bare interpreter holds:

| Picture | Before #1074 | Now |
|---------|-------------:|----:|
| 4032×3024 JPEG, 3.6 MB | 95 MB | 53 MB |
| 4032×3024 PNG with transparency, 7.5 MB | 94 MB | 56 MB |
| 4032×3024 WebP, 2.1 MB | 257 MB | refused (a WebP may be 3.13 million pixels) |
| 4032×3024 GIF, one frame | 201 MB | 25 MB |
| 12000×12000 PNG of one color, 450 KB | killed, at 512 MB and at 1 GB | refused, 1 MB |
| **At the bound, 4080×3072** | | |
| JPEG of noise, 7.2 MB in and 10.1 MB out (the worst found) | | 62 MB; 69 MB with the file |
| PNG, RGBA, RGB or gray with alpha, 7.6 MB | | 58 MB; 65 MB with the file |
| PNG of one color: RGBA, 16-bit, palette, 1-bit | | 49, 26, 13, 13 MB |
| Gray JPEG | | 22 MB |
| CMYK JPEG at its bound, 2884×2172 | | 50 MB |
| WebP at its bound, 2040×1536: noise, a photograph, with alpha, lossless | | 61, 57, 58, 60 MB |
| Animated GIF, the worst at its bound (see below) | | 62 MB; 67 MB with the file |
| APNG of 2 and of 8 frames, 12.5 million over its frames | | 26, 8 MB |
| **Over the bound, with the bound lifted** | | |
| 4096×4096 JPEG of noise, 5.5 MB | | 79 MB; 84 MB with the file |

The backend has 512 MB and runs at 340 to 425 MB warm, so 69 MB fits and
84 MB doesn't. Four things made the room, and all are in
`app/services/image_service.py`:

- **One decoded copy, not two.** Pillow copied a picture it had not loaded
  yet when asked to save it, and an RGB JPEG was "converted" to RGB, which is
  a copy. That halved every figure.
- **A WebP is stored as a JPEG, or as a PNG** if it has transparency or was
  stored without loss. Encoding a WebP took between 6 and 35 bytes a pixel
  depending on what was in the picture, on top of a decode that holds four
  copies; the JPEG and PNG encoders take nothing to speak of. A WebP still
  counts 4 times, for the decode, so the largest taken is 3.13 million
  pixels (2040×1536).
- **A GIF is saved straight from the file**, a frame at a time, not from a
  list of every frame held at once, and written to a temporary file on disk
  so that the output isn't held beside the frames. A CMYK JPEG counts
  twice: it is held as it came and as RGB.
- **One picture at a time in the container.** The backend runs two
  processes, and two decodes at once would be twice the figure. A lock file
  in the container's own `/tmp` (`qb-picture.lock`) holds the second until the
  first is done, and the memory is handed back to the system after each.

**A picture is turned the way up its EXIF says before it is stored (#1079).**
A phone stores a portrait photograph as landscape pixels and an EXIF
`Orientation` tag that says which way to turn them. The tag is stripped with
the rest of the metadata, so until #1079 such a photograph was stored on its
side. Now the turn (all eight orientations, the mirrored ones too) is made in
the pixels first, for a JPEG, a PNG and a WebP, on upload and on import, and
a map's stored width and height are the upright ones. A picture with no tag,
or one that says "upright", is stored byte for byte as before.

It costs no more memory than a picture that needs no turn, so a turned
picture counts once and nothing in the bounds above changed. That took two
things, both in `app/services/image_service.py`:

- **The turn never holds two copies.** Pillow's `Image.transpose`, and
  `ImageOps.exif_transpose` with `in_place` or without, build the turned
  picture beside the original: 50 MB more at the bound, which doesn't fit.
  So the picture is turned a strip at a time (about 1 MB) into a temporary
  file, the original is let go, and the turned picture is read back
  (`_upright`). The file is in the container's own `/tmp`, 3 bytes a
  pixel: up to 38 MB in the backend, and up to 151 MB in the worker for a
  map at its bound, for under a second. It shows in the container's memory
  as page cache, which the kernel takes back when it needs the room: the
  check passed in a container with 3 MB to spare, where `transpose` was
  killed.
- **What is stored is collected in pieces, not in a buffer that grows**
  (`_Pieces`), for every still picture, turned or not. A growing buffer is
  moved as it grows, and in a process that had freed a large picture before
  (as a turn always has) the old and the new were both held beside the
  picture: 10 MB more for the worst file. The pieces are joined after the
  picture is let go.

Measured as above (`docker run -m 512m`, the validator alone, peak resident
memory over what the process held before the call, with the file
already read), on the one decode thread the routes use:

| Picture, tagged `Orientation` 6 | Not turned (before #1079) | `transpose`, original dropped at once | `exif_transpose(in_place=True)` | Now |
|---------------------------------|--------------------------:|--------------------------------------:|--------------------------------:|----:|
| 4032×3024 JPEG, a photograph, 4.1 MB | 53 MB | 93 MB | 93 MB | 51 MB |
| 4080×3072 JPEG of noise, 7.5 MB in and 10.6 MB out (the worst found) | 63 to 67 MB | 96 MB | 96 MB | 58 MB |
| 4080×3072 PNG, RGBA, 4.3 MB | 53 MB | 96 MB | 96 MB | 52 MB |
| Progressive JPEG at its bound, 2884×2172, 5.4 MB | 60 MB | 60 MB | 60 MB | 60 MB |
| WebP at its bound, 2040×1536 | 55 MB | 55 MB | 55 MB | 55 MB |
| A map, 8192×6144 JPEG, 13.5 MB, in 1 GB | 210 MB | 384 MB | | 209 MB |

The same files with no tag now take 51, 58, 52, 60, 55 and 209 MB. The
progressive JPEG and the WebP are bounded at half and a quarter of the
pixels, so their decode is the peak and a second copy of the picture stays
under it; they are turned the same way all the same. "Not turned" for the
noise JPEG was 63 MB in a fresh process and 67 MB in one that had checked a
picture before; it is 58 MB in both now. In a container of 128 MB (122 MiB)
the noise JPEG was turned and stored with no kill; with `transpose` a
larger one, of 139 MB, was killed.

The tag is read by hand from the raw EXIF block, at most 512 entries of its
first directory, and nothing those entries point to. Pillow's own EXIF parser
(`Image.getexif`) isn't used for it: it reads the data of every entry, and a
7 MB PNG whose directory had 5,000 entries each claiming the same 6 MB ended
a 512 MB container when it was asked. A tag that isn't a plain 2 to 8 (0, 9,
65535, text, several values, a damaged block) is no tag: the picture is
stored as its pixels lie, and is never refused for it.

Pictures stored before #1079 aren't touched. Their EXIF was stripped when
they were stored, so nothing says which were on their side, and a map's
markers are placed on the picture as it is stored. One that is on its side
is put right by adding it again.

**An animated GIF is counted by what it costs, not by its pixels alone.**
Writing one again takes memory for 2 things, measured apart: 15 to 26 bytes
a pixel of *one frame*, while it is compared with the frame before (the most
where frames have transparency), and 1.25 bytes a pixel of *all the frames*,
which the writer keeps until the last is in. So many small frames are cheap
and two large ones aren't. The rule, in pixels and against the same 12.53
million a still picture has, is **6 × one frame + all frames ÷ 4**, with at
most **1,000 frames**. That allows 50 million pixels over all frames, which
is what bounds the time: the check runs one picture at a time, and every
other picture upload waits behind it. Measured as above, on a host at a load
of 5:

| Animated GIF | Frames in all | Memory | Time |
|--------------|--------------:|-------:|-----:|
| 480×270, 60 frames (an ordinary one) | 7.8 MP | 14 MB | 1.4 s |
| 480×270, 300 frames | 38.9 MP | 51 MB | 5.7 s |
| 480×270, 362 frames (the most at that size) | 46.9 MP | 60 MB | 5.2 to 6.3 s |
| 220×220, 1,000 frames | 48.4 MP | 62 MB (the worst found) | 5.8 to 7.1 s (the slowest found) |
| 100×100, 1,000 frames | 10 MP | 20 MB | 3.5 s |
| 1180×663, 40 frames | 31.3 MP | 52 MB | 4.1 s |
| 1619×910, 10 frames | 14.7 MP | 47 MB | 1.9 s |
| 1669×938, 8 frames, with transparency | 12.5 MP | 56 MB | 1.7 s |
| 1784×1003, 4 frames: plain, with transparency | 7.2 MP | 46, 57 MB | 1.1 s |
| 1817×1021, 3 frames: plain, with transparency | 5.6 MP | 47, 51 MB | 0.8 s |
| 1851×1041, 2 frames (the largest frame): plain, with transparency | 3.9 MP | 35, 44 MB | 0.5 s |
| **Refused, with the bound lifted** | | | |
| 800×600, 100 frames (80 are taken) | 48 MP | 69 MB | 5.1 s |
| 1280×720, 60 frames (30 are taken) | 55.3 MP | 86 MB | 5.9 s |
| 1920×1080, 30 frames (the frame is too large) | 62.2 MP | 116 MB | 6.7 s |

What is stored is the GIF written again from its decoded frames. Every file
above came out the size it went in, but a GIF made by a tool that squeezes
harder than Pillow comes out larger, so the output is counted as it is
written and refused past **twice the upload cap** (16 MB). An animated PNG
or WebP isn't kept as an animation: only its first frame is decoded and
stored (480×270 at 60 frames took 3 MB and a tenth of a second), so the GIF
rule isn't applied to them and their frames are counted plainly.

**A progressive JPEG counts for more** (#1078). It holds the whole image as
DCT coefficients and decodes it in several passes, about 2.4 times a baseline
JPEG: a 4080×3072 4:4:4 baseline took +54 MB and the same progressive +122 MB
in a 512 MB container, and at the map bound +196 and +483 MB. So a page
picture or an attachment may be 6.27 million pixels as a progressive JPEG
against 12.53 million as a baseline (the worst accepted progressive took
+62 MB, measured, the same envelope as the worst still). A map is decoded in
the worker (1 GB), where a progressive 4:4:4 at the map bound (+482 MB over a
207 MB baseline, 3.9 s) still fits, so a map progressive JPEG isn't weighted.
A JPEG with more than 32 scans is refused whatever its pixels: a normal
progressive has about ten, and the decode's time is linear in the scans (ten
scans of an 8K map took 1.3 s), so a crafted file with hundreds would be slow.

**A GIF's frames are checked against its screen** (#1078). A GIF carries a
logical screen and a size and position per frame, and a frame that reaches
past the screen makes Pillow grow its buffer and allocate at the frame's
size on decode: a 48 KB file whose screen is 1×1 and whose second frame is
8000×8000 peaked over 1 GB. The frame extents are now walked in the raw bytes
before anything is decoded, and such a GIF is refused.

**Metadata is stripped on every path.** The re-encode drops EXIF (a phone
photo's GPS above all), XMP, ICC profiles, JPEG and GIF comments and PNG text
chunks, keeping only what a format needs to render. A player's photograph does
not carry its location into the campaign.

**And it is stripped before the picture is opened, not only before it is
saved (#1087).** Opening a picture makes Pillow parse its metadata eagerly,
and how much work that is is the file's to choose, not the picture's: a JPEG's
EXIF is read in full to find the resolution, following every directory entry
to the bytes it points at, and an APP2 MPF directory is followed to decide
whether the file is an MPO. A 70 kB JPEG whose entries all point at the same
six megabytes took the open **alone** to +171 MB, a six-megabyte one to
+390 MB, and an MPF directory took a 70 kB file to **+1.6 GB**: before the
pixel check above, which only guards the decode, and outside the one-picture
lock. So before any open of upload or import bytes, every metadata segment is
removed from the bytes (`image_service._sanitise`, the one place that opens
them): APP1–APP15 (bar a 12-byte Adobe APP14) and COM in a JPEG, every chunk
but the image, palette, transparency, color-space, resolution and animation
chunks in a PNG, the EXIF/XMP/ICC chunks in a WebP, and the comment,
plain-text and application extensions in a GIF. What Pillow never sees it
can't parse, whatever the file claims: it is a strip, not a size bound,
because the MPF bomb is 70 kB and no size bound would stop it.

Two fixed, bounded JPEG segments are kept because the decoder, not the
metadata parser, needs them: the JFIF **APP0**, and an Adobe **APP14** whose
transform byte tells libjpeg YCCK from CMYK and RGB from YCbCr: drop it and a
Photoshop CMYK photo is stored with the wrong colors. The JPEG markers are
classified exactly as Pillow's `MARKER` table classifies them, so the walk,
`_jpeg_profile` and the open that follows can't disagree about where a
segment ends; a marker Pillow has no length for (a `JPG`/`JPG0–13`, which it
steps over, or anything not in its table, which it refuses) is refused here,
because Pillow resumes scanning inside it and an APP segment hidden behind
one would otherwise be parsed after all.

The EXIF orientation (#1079) is read from the **first** EXIF block as it is
dropped (the one every viewer honors) with the same bounded reader, so
turning a photo upright still works. A file built from more than a few
thousand metadata segments, chunks or extensions (a megabyte of four-byte
markers and nothing else) is refused as "built from far more pieces than any
ordinary one", in a `422`; a picture's own image data (a PNG's `IDAT`/`fdAT`,
a WebP's image chunks) is **not** counted towards that limit, so an honest
large picture written as thousands of small data chunks (as libpng and Java
ImageIO do) is taken.

Measured in `docker run -m 512m`, every bomb above now costs the header read
**+0 MB** and a few hundredths of a second; the worst still at the picture
bound costs **+61 MB** through the strip (the ~+58 MB envelope holds). The
strip builds no copy when it removes nothing (the common map export, which
carries only JFIF, is handed through untouched) and one copy, by a single
`join`, when it does; `_reencode` sanitizes once and opens twice on the one
clean copy, releasing the first image before the second. A 65 MB 8K JPEG map
at the bound peaks **+216 MB** in the 1 GB worker with no metadata to strip
(cgroup peak 336 MB) and **+278 MB** when it carries a large EXIF to strip
(cgroup peak 467 MB): both comfortably within the gigabyte. The longest walk
found is a JPEG whose scan is megabytes of stuffed `FF 00` (2.6 s for an 8 MB
picture, ~18 s for a 75 MB map in the 1 GB worker, no extra memory), which is
the pre-existing scan walk (#1078), bounded by the file size, and the worker
takes one map at a time.

**A JPEG over the bound is made smaller, not refused (#1096).** A phone's 24
or 48 MP photograph was refused by the bound above. The owner's decision of
5 October 2026 was to shrink a too-large picture on the way in and store
that. libjpeg can decode a JPEG at a half, a quarter or an eighth of its size
*while it reads it* (Pillow's `Image.draft`), so the picture is never held at
full size. A page's picture or an image attachment that is a JPEG over the
bound is decoded at the largest of those scales whose result is within the
bound, and that is stored: 5712×4284 as 2856×2142, 8064×6048 as 4032×3024. It
is turned upright after it is made smaller, so the turn costs what a picture
within the bound costs; its metadata is removed before it is opened, as for
every picture; and a picture within the bound is decoded exactly as before
and stored byte for byte the same. An import does the same, since it asks the
upload's own header check: such a picture is restored made smaller and isn't
left out. A map is never made smaller.

Measured as the tables above were (`docker run -m 512m`, the real validator
on the one decode thread the routes use, peak resident memory over what the
process held before the call, with the file already read; a host at a
load of 10 to 14, so the times are generous). Every file is at or near the
8 MB upload cap unless its size is given; "noise" is the worst entropy that
fits the cap. "Before" is what the same file cost decoded whole, with the
header check stepped over, where that was measured: every one of these was
refused before #1096.

| JPEG | Stored as | Before, decoded whole | Now | Time |
|------|-----------|----------------------:|----:|-----:|
| **For comparison: the worst pictures taken whole** | | | | |
| 4080×3072 baseline, noise, 4:4:4, `Orientation` 6 | 3072×4080 | | +66 MB | 1.3 s |
| 2890×2168 progressive 4:4:4, at its bound | 2890×2168 | | +60 to +61 MB | 0.5 to 0.9 s |
| **Baseline, 24 MP (5712×4284)** | | | | |
| a photograph, 4:2:0, 5.6 MB | 2856×2142 | +97 MB | +25 MB | 0.4 s |
| the same, `Orientation` 6 | 2142×2856 | | +32 MB | 1.4 s |
| noise, 4:4:4 | 2856×2142 | +108 MB | +27 MB | 0.6 s |
| the same, `Orientation` 6 | 2142×2856 | | +35 MB | 0.7 s |
| **Baseline, 48 MP (8064×6048)** | | | | |
| a photograph, 4:2:0 | 4032×3024 | | +49 MB | 0.5 s |
| the same, `Orientation` 6 | 3024×4032 | | +58 MB | 1.2 s |
| noise, 4:4:4 | 4032×3024 | | +54 MB | 1.0 s |
| the same, `Orientation` 6 (**the worst file taken**) | 3024×4032 | | **+62 MB** | 1.2 s |
| **Baseline, larger** | | | | |
| 8176×6132 (50.1 MP, past 4 times the bound), plain and turned | 2044×1533 | | +13, +23 MB | 0.4 to 0.9 s |
| 11548×8660 (100 MP), plain and turned | 2887×2165 | | +26, +36 MB | 0.5, 0.9 s |
| 12000×9000 (108 MP, **the ceiling**), plain and turned | 3000×2250 | | +28, +37 MB | 0.6, 0.8 s |
| 16384×10900 (178.6 MP, Pillow's own limit), ceiling lifted | 4096×2725 | | +46, +55 MB | 0.7, 1.3 s |
| **CMYK, baseline** | | | | |
| 4080×3072, plain and turned | 2040×1536 | +96 MB | +24, +31 MB | 0.4, 0.5 s |
| 5712×4284, plain and turned | 2856×2142 | | +46, +54 MB | 0.7, 1.0 s |
| 8064×6048, plain and turned | 2016×1512 | | +23, +31 MB | 0.6 s |
| 11548×8660, plain and turned | 2887×2165 | | +48, +55 MB | 1.1 s |
| **Progressive and multi-scan** | | | | |
| 3456×2590 progressive 4:4:4 (8.95 MP, **its ceiling**): a photograph, noise, turned | 1728×1295 | | +59, +60, +62 MB | 0.6 to 1.3 s |
| the same picture as a sequential JPEG with a scan for each component | 1728×1295 | | +60 MB | 0.3 s |
| the same, progressive 4:2:0 | 1728×1295 | | +34 MB | 0.3 s |
| 4080×3072 progressive 4:4:4, ceiling lifted | 2040×1536 | +119 MB | +83 MB | 0.9 s |
| 4080×3072 sequential, a scan for each component, ceiling lifted | 2040×1536 | +120 MB | +84 MB | 0.4 s |
| 4080×3072 progressive 4:2:0, ceiling lifted | 2040×1536 | | +48 MB | 0.6 s |
| 5712×4284 progressive 4:4:4 and 4:2:0, ceiling lifted | 2856×2142 | | +163, +93 MB | 1.3, 0.8 s |
| 8064×6048 progressive 4:4:4 and 4:2:0, ceiling lifted | 4032×3024 | | +326, +186 MB | 2.4, 1.4 s |
| 4080×3072 progressive CMYK, ceiling lifted | 2040×1536 | | +107 to +108 MB | 1.2 s |
| 2360×1770 progressive CMYK (4.18 MP, **its bound**, held whole): a photograph, noise, turned | 2360×1770 | | +48, +48, +56 MB | 0.4 to 0.8 s |
| 2890×2168 progressive CMYK (6.27 MP, its bound before #1096, then held whole at +71 to +72 MB) | 1445×1084 | | +53 to +54 MB, +62 turned | 0.4 to 0.9 s |
| 3212×2167 progressive CMYK (6.96 MP, **its ceiling**): a photograph, noise, turned | 1606×1084 | | +60, +59, +68 MB | 0.4 to 0.7 s |
| 2890×2168 and 3456×2590 progressive 4:4:4 of noise with EXIF, 8.2 MB (whole at its bound; half size at its ceiling) | 2168×2890, 1295×1728 | | +67, +67 MB | 0.7, 0.6 s |

What the table says, and what was set from it (all in
`app/services/image_service.py`):

- **A baseline JPEG costs what the picture it comes out as costs, whatever
  its own size.** libjpeg decodes it a few rows at a time. Nothing taken
  costs more than the worst picture already taken whole (+62 against
  +66 MB), and the slowest took 1.4 seconds under the one-picture lock. So
  the ceiling for a baseline JPEG isn't a memory ceiling: it is **108
  million pixels (12000×9000)**, a 108 MP camera's photograph, set where
  photographs stop. It measured the same at Pillow's own limit of 179
  million and could be raised to that; no file inside the 8 MB cap is a
  photograph of that size.
- **`draft` does not avoid a progressive JPEG's coefficient buffer.** libjpeg
  holds every coefficient of the *full* picture, 2 bytes a sample (six
  bytes a pixel at 4:4:4, three at 4:2:0, eight for CMYK), before it scales
  anything, and so does a sequential JPEG whose scans don't each carry
  every component. At half size a 12.5 MP progressive 4:4:4 still took
  +83 MB, and a 48 MP one +326 MB. So a progressive JPEG over its bound
  (6.27 million, held whole) is decoded at half size only while its
  coefficients and the half-size picture stay inside what the largest one
  held whole costs: 6 bytes and one a pixel against six and four over half
  the bound, which is **5/7 of the bound, 8.95 million pixels** (+59 to
  +62 MB there). For a progressive CMYK JPEG it is eight and one: **5/9 of
  the bound, 6.96 million**, and held whole it counts 3 times (below).
  The worst case (4:4:4) is assumed for every
  progressive JPEG; the sampling isn't read. Past its ceiling it is refused
  before anything is decoded, and told that a baseline JPEG may be 108
  million.
- **A CMYK JPEG is held twice**, as it came and as RGB, so it is decoded to
  at most half the bound (6.27 million), and has the baseline ceiling.
- **There is no resize step.** The three scales are powers of two, so what
  is stored has between a quarter of the bound and the bound, and is never
  larger than it came. Coming nearer the bound would mean decoding at the
  next scale up, over the bound, and resizing down; and it is the picture
  over the bound that doesn't fit, however it is then resized. Measured on
  a 24 MP intermediate (5712×4284 whole, or a 100 MP picture at half size):
  the decode alone **+94 to +96 MB**; then `resize` (LANCZOS, BICUBIC or
  BOX) or `thumbnail` to the bound **+208 to +211 MB**, since both hold the
  two pictures at once; `reduce(2)` **+117 to +119 MB**; and a resize in
  strips into a temporary file, the way the turn is made, **+97 to +99 MB**.
  The cost of this is a step at the bound: a 13 MP photograph of 4160×3120
  is stored as 2080×1560 (3.2 MP), where one of 4080×3072 is stored whole.
- **Only a frame libjpeg scales is asked to be scaled** (Huffman-coded
  baseline, extended sequential and progressive: `SOF0`, `SOF1`, `SOF2`).
  Pillow sizes its row buffer from the scaled size it expects and doesn't
  check the rows libjpeg hands it (`JpegDecode.c`), and libjpeg-turbo 3
  decodes a lossless JPEG (`SOF3`) without scaling it. So the frame type is
  read from the bytes; a file whose header the walk didn't read in full,
  to exactly one frame and then a scan, isn't made smaller; and after
  `draft` the size and the scale Pillow reports are checked before anything
  is loaded, and the picture is refused, not decoded whole, if they aren't
  what was asked. An arithmetic-coded or lossless JPEG over the bound is
  refused as before. **Not tested with a real lossless JPEG**: nothing here
  writes one (the `cjpeg` at hand is libjpeg-turbo 2.1), so that it is
  refused is held by a test on a header, and what Pillow would do with one
  that was scaled is read from its source, not observed.
- **PNG and WebP over the bound are still refused.** Pillow has no scaled
  decode for either. The one way left open for a PNG is to inflate it and
  undo its row filters by hand, reducing as the rows come: for a 24 MP PNG
  the inflate took 0.8 s and the filters, in Python, 30 ms a row, 130 s for
  the picture. That isn't bounded in time under a lock every other upload
  waits behind, so it wasn't built. The refusal now says that a JPEG of the
  same picture may be larger.

Through nginx on a seeded stack at the default limits (the backend at 512 MB,
warm at 367 to 400 MB of `anon`), each file sent as a page's picture and as
an attachment: a 24 MP JPEG tagged `Orientation` 6 was stored as 2142×2856,
the 48 MP noise JPEG as 3024×4032, a 108 MP one as 2250×3000, a progressive
one at its ceiling as 1295×1728 and a 100 MP CMYK one as 2165×2887 in RGB,
each in one to 3 seconds, upright, with no EXIF and nothing in the file
but the JFIF header. The 24 MP pair took the backend's `anon` from 367 MB to
a peak of 424 MB; the worst file from 389 to 450 MB, and from 429 to
**494 MB** when it was sent three more times straight after a run of refused
uploads had left the backend at 429. The worst picture that was taken whole
before #1096 (4080×3072 of noise, turned) did the same to it: 396 to 460 MB.
So the route costs about 65 MB for either, as it did, and the warning above
stands unchanged: a backend resting past 430 MB has no room for the worst
picture. The cgroup's own peak read 512 MB, of which the difference is page
cache (the upload on disk, the turn's temporary file); `oom_kill` stayed at 0
and nothing restarted. Past the ceilings each was refused in a quarter of a
second with the backend where it was.

**Three ways round the checks above, found while #1096 was built and
reviewed, and closed by it.** All three were in the code as it stood on
`main`, open to anyone who could upload a picture, and all three came from the
same thing: a walk over a JPEG's markers that *stopped* where it met
something it didn't expect, where Pillow and libjpeg read on.

- **The metadata strip of #1087 could be switched off with four bytes.**
  `_strip_jpeg` stopped at an end-of-image marker before the scan, at a
  segment whose length said 0 or 1, and at a marker with no room for its
  length, and handed back what it had: if it had removed nothing yet, that
  was the file exactly as it came. Pillow doesn't stop at any of them. It
  gives end-of-image and start-of-image no handler and reads on, and for a
  length under two it reads the two length bytes and reads on. So with
  `FF D8 FF D9` in front of it (or `FF DD 00 00`, or `FF DB 00 01`, after the
  first 2 bytes) a JPEG's EXIF and MPF segments reached Pillow whole. The
  66 kB MPF bomb of #1087 with that prefix didn't finish a header read in a
  4 GB container (1,650 MB of Python allocations when it was first found);
  the EXIF bomb, 6 MB with 20 entries, took the header read from 0.1 MB to
  144 MB. Both are now refused at 0.0 MB. **The strip now ends at a scan or
  it refuses the file**: there is no other way out of it. It steps through
  the header exactly as Pillow's `JpegImageFile._open` steps (the same bytes
  skipped, the same two-byte markers, the same segment lengths), refuses
  everything Pillow would refuse, and also refuses what Pillow would step
  past that no decodable JPEG has before its scan: an end-of-image, a second
  start-of-image, a `JPG` marker, a length under two. libjpeg refuses each
  of those itself, so no picture that decodes is turned away.
- **A progressive JPEG could pass as a baseline one**, 2 ways. The walk
  that counts a JPEG's scans and tells a progressive one (#1078) stopped at
  an escaped `FF 00` between segments, and at an end-of-image before the
  scan; Pillow and libjpeg step over the first, and Pillow over the second.
  Either in front of a 4080×3072 progressive JPEG had it read as a baseline
  JPEG of no scans: counted once and not twice, and never held to the 32
  scans. It was decoded whole at **+122 to +124 MB** in the 512 MB container,
  twice what the bound allows. The walk now takes its steps from the same
  function as the strip, so the two can't disagree about where a segment
  ends; it steps over both as the decoders do; and it reads the stripped
  bytes the decoder is handed, not the upload's. With the strip fixed, the
  file with an end-of-image in front is refused before the walk is asked.
- **The GIF strip had the same shape**, and was shielded: it stopped at a
  byte that is no block and handed the file back as it came, where Pillow
  steps over such a byte and reads the comment behind it. The frame walk of
  #1078 runs first on every path and refused that file, so nothing reached
  Pillow. The strip refuses it itself now.

Through nginx on the seeded stack, each as a page's picture and as an
attachment: the MPF bomb and the EXIF bomb with `FF D8 FF D9` in front, the
MPF bomb behind a `DRI` of length 0, and the 4080×3072 progressive JPEG with
the prefix were each refused with a `422` in 0.07 to 0.21 seconds, the
backend's `anon` at 389 to 406 MB throughout (396 to 403 MB for the
progressive one), `oom_kill` 0 and nothing restarted.

The PNG strip hands on the tail of a file whose last chunk runs past the end
(so that a cut-short upload fails in the decode with the sentence it always
had). It now does that only for a chunk it would have kept whole: a
cut-short text, profile or EXIF chunk is dropped like a whole one. Before,
this rested on Pillow reading a chunk's whole declared length before parsing
any of it, which it does, and which nothing here held it to. The WebP strip
walks every chunk to the end of the file and has no early way out; the one
correction there is that the `VP8X` chunk whose flags it clears is the
first, which is the one the decoder reads.

**A progressive CMYK JPEG counts three times** (#1096). Its coefficients are
8 bytes a pixel, not six, and until #1096 it counted twice like any
progressive JPEG: held whole at that bound (2890×2168) it took **+71 to
+72 MB**, more than any other picture taken. At a third of the bound
(4.18 million, 2360×1770) the worst took **+48 MB**, and +56 with EXIF to
strip. Over that it is decoded at half size, up to 6.96 million (+59 to
+60 MB there, +68 with an 8 MB file that has EXIF to strip). Some progressive
CMYK JPEGs between 4.18 and 6.27 million that were stored whole are now
stored at half size; they are print files, and rare.

The top of the envelope, measured again for this: the dearest file in every
kind is the one at the upload cap that also carries EXIF, because the strip
then holds a second copy of the file while it is decoded. A baseline JPEG of
noise at the bound, turned: +66 MB. A progressive one of noise at its bound,
turned (taken whole since #1078): +67 MB, and the same at its new ceiling,
decoded at half size.

A request that is over the size cap is now refused by the size it arrived at,
before it is read into memory: the proxy lets 110 MB through to every route
for a map's sake, and a route that read all of it to find it was over 8 MB
had held all of it.

Measured through nginx on a seeded stack at the default limits, the backend
warm at 329 to 347 MB of memory it can't give back (`anon` in its cgroup's
`memory.stat`): the 450 KB 12000×12000 PNG sent 3 times to each of the
three upload routes was refused 9 times and left the backend where it
was, with `oom_kill` at 0; a 4032×3024 JPEG, and the worst files at the
bound (the 7.2 MB JPEG of noise, the 7.7 MB PNG with transparency, a WebP at
2040×1536), each sent as a page's picture and as an attachment, took the
backend from 347 MB to a peak of 426 MB. So the worst picture costs the
route about 80 MB, and **a backend already past 430 MB has no room for it**:
if yours runs that high, raise the backend's `mem_limit`.

A map upload costs the backend almost nothing now. A 73.5 MB PNG of
5000×4900 was answered in 1.4 seconds with the backend at 388 MB (372 MB
before), and the worker peaked at 501 MB and had the map ready in 11
seconds. The largest map there is, 8192×6144 with transparency (60 MB), took
the worker to 626 MB; a 47 MB JPEG of 7000×7000 to 616 MB. The backend's
cgroup total did reach 511 MB of 512 while a 73 MB upload was written to
disk, all but 388 MB of it page cache, which the kernel takes back; nothing
was killed.

**`data.json` and the worker's memory.** `data.json` is the one part of an
archive that is read into memory, and since #1054 it is read in the worker,
which has 1 GB where the backend has 512 MB. Two fixed bounds apply to it: it
may unpack to at most **24 MB** and hold at most **1,200,000 values**
(every value and every key; text inside strings isn't counted). Until #1054
they were 8 MB and 400,000, set against a backend with about 120 MB to spare.
They are still far below the import limit because parsing costs many times
the file's size: text with one emoji in it is held at 4 bytes a character,
twice over, and every object is a few hundred bytes. An export keeps its own
`data.json` within the 24 MB by leaving out the oldest versions of transcripts,
then of summaries, and its README lists what it left out (#1652).

What a file at the bounds costs, measured in a container of 1 GB running the
worker's own code (the process starts at about 100 MB; "cost" is its peak
above that; each file is written to be the dearest of its shape):

| The file | `data.json` | Parsing it | The whole import | How it ends |
|---|---|---|---|---|
| 600,000 empty lists | 1.7 MB | 45 MB | 75 MB | refused: not an export |
| One string with an emoji in it | 24 MB | 192 MB | 222 MB | refused: not an export |
| 400,000 dicts, each under a key of its own, then one long string with an emoji | 24 MB | 264 MB | 293 MB | refused: not an export |
| 480,000 dicts, nested in pairs, each under a key of its own, then the string | 24 MB | 280 MB | 309 MB | refused: not an export |
| A genuine export: 92 sessions of transcript, with emoji | 24 MB | | 219 MB | imported, in 10 seconds |
| 171,000 members and nothing else | 9.4 MB | | 66 MB | refused by the count: "This file has 171,000 members; the most taken in one import is 500." Before #1105: stopped at 440 MB, "holds more than this server can read", after 27 seconds |
| 133,000 pages and nothing else | 8.7 MB | | 61 MB | refused by the count, the same way. Before #1105: stopped at 438 MB, after 28 seconds |
| 240,000 sessions of two fields and nothing else | 6.8 MB | | 62 MB | refused by the count. Before #1105 it wasn't run to its end: a session's number was allocated with a query of its own, so it was slow before it was large |

Five things keep that inside the worker's gigabyte:

- **The bounds**, which cap what the parse can cost. A real campaign's
  `data.json` is a few megabytes.
- **The lock.** A map's picture can take the worker to about 700 MB while it
  is checked. An import is never read beside one (they take the same lock),
  so the worker's peak is the larger of the two and not their sum.
- **A count of what the file holds, before anything is built** (#1105,
  D289). Neither cap bounds what an import then builds: every row it makes
  is an object of a few kilobytes while the import holds it, and a file of
  nothing but tiny rows inside both caps makes hundreds of megabytes of them
  (the last rows of the table). So every kind of row is counted first and a
  file over a bound is refused, naming the kind: see "How much one import
  takes", below.
- **A bound on the import itself**, the backstop. The process reading an
  import is watched, and when it has **grown by 400 MB** the import is
  stopped and undone, and the job ends with "This file holds more than this
  server can read in one import." Until #1105 this was the only thing
  between a file of tiny rows and the worker's limit: at the old caps 80,000
  two-field sessions, 2.2 MB of `data.json`, took a 1 GB container to
  946 MB. It is still there for what a count doesn't see, which is the size
  of the text inside the rows, and a file at the bounds doesn't reach it.
  The stop is sent again every second for as long as the process is still
  over the mark and the import hasn't ended, so one that doesn't take is
  not the end of the bound.
- **A fresh process afterwards.** Python gives little of a large task's
  memory back: after two imports stopped for their size an idle worker stood
  at 365 MB where it had started at 208 MB. A worker process whose peak has
  passed 300 MB is therefore replaced when its task ends
  (`worker_max_memory_per_child` in `tasks/celery_app.py`). This applies to
  every task, and a map's check is the other one it catches. You will see
  `ForkPoolWorker-N` count upwards in the worker's log: that is this, and it
  costs a fork. Nothing is lost or run twice by it: on a worker of one
  process, three quick tasks queued behind a 48-megapixel map's check, and
  three behind a 24 MB import, were each received once and run once, by
  `ForkPoolWorker-2`, as soon as the task before them ended (the first of
  them waited 0.4 to 2.8 seconds for the new process).

Through nginx on a seeded stack, with the worker idle at 166 to 208 MB: the
dearest files to parse took the worker to 499 MB at most, 24 MB of session
text to 448 MB (imported in 10 seconds), and the files of nothing but rows
were stopped with the worker at 655 MB at most, three in a row, with no
process killed and the worker back at 166 MB after each. The backend didn't
move (346 to 358 MB throughout).

A file that outgrows the bounds is refused in words. Raising the worker's
`mem_limit` doesn't raise them; they are constants (`archive_zip.py`,
`tasks/import_jobs.py`).
See `docs/API.md`, "Importing", for every refusal and its wording.

### How much one import takes (#1105, D289)

An import counts what a file holds before it builds anything. Once
`data.json` is parsed, and before the new campaign's own row exists or a
statement has been sent, every list the import would make rows from is
counted, and a file with more of any one kind than the table below is
refused with a `422` that names the kind, the count and the bound:

> This file has 80,000 sessions; the most taken in one import is 5,000.
> Nothing was imported.

The person importing reads that sentence on the import form. Nothing is
stored for a file refused this way and its upload is removed, as for any
refusal.

The first four are the owner's decision (D289). The rest are of the same
order: a round number far past real use (the largest campaign in production
has 21 sessions and 62 pages). They are constants, in
`app/services/import_bounds.py`, and not settings. Members are low on
purpose: each one is a placeholder for an account.

| What | The most in one import |
|---|---|
| Sessions | 5,000 |
| Wiki pages | 50,000 |
| Members | 500 |
| Transcript lines | 500,000 |
| Session notes | 50,000 |
| Attendance records | 250,000 |
| Prep sheets | 5,000 |
| Prep items | 100,000 |
| Shelf cards | 100,000 |
| Pinned cards | 10,000 |
| Handouts | 50,000 |
| Scenes | 5,000 |
| Summary versions | 100,000 |
| Lines of earlier transcripts | 2,500,000 |
| Wiki page aliases | 100,000 |
| Mentions of a session on wiki pages | 250,000 |
| Wiki page owners | 50,000 |
| Links and footnotes in wiki pages | 250,000 |
| Attached files | 20,000 |
| Quests | 10,000 |
| Quest objectives | 100,000 |
| Sheets | 5,000 |
| Relationships between wiki pages | 100,000 |
| Chosen link targets | 10,000 |
| Page templates | 100 |
| Milestones | 5,000 |
| NPCs | 10,000 |
| Mentions of a session on NPCs | 100,000 |
| Loot entries | 50,000 |
| XP awards | 50,000 |
| Gold entries | 50,000 |
| Lines and veils | 1,000 |
| Story arcs | 1,000 |
| Discussions | 10,000 |
| Discussion posts | 100,000 |
| Parties | 500 |
| Party members | 10,000 |
| Atlases | 100 |
| Maps | 2,000 |
| Map markers | 50,000 |
| Links between map markers | 50,000 |
| Stops on a party's trail | 50,000 |

What some of them count:

- **Wiki pages** are the live pages and the pages in the wiki's trash
  together.
- **Transcript lines** are the lines of every session's transcript, added
  up. A transcript is text on its session and makes no rows of its own, so
  this bounds how much there is to read.
- **Lines of earlier transcripts** are the lines of the transcript versions
  an import keeps: the last five of each session's, added up apart from the
  live transcripts.
- **Session notes** and **attendance records** are counted as the file lists
  them, though an import folds a session's notes into its two shared notes
  and its attendance into one placeholder.
- **Links and footnotes in wiki pages** are counted from the pages' text:
  each is a row once the page is saved.
- **Attached files** are the files the pages list. An import still brings at
  most 5,000 of them and leaves the rest out, listed; a map's picture
  likewise past 200.
- A row the import would skip (one that says it was deleted, one that names
  a session the file doesn't hold) is counted if it is in a list the import
  reads through. The count is of what is read, so it can never be less than
  what is built.

A quest keeps its own limit of 50 objectives and a sheet its 2,000 rows and
200 rolls; one over those was refused before #1105 and still is.

**What a file at the bounds costs.** Measured with the worker's own task
(`read_import`) in a container of 1 GB against PostgreSQL 16 (before 4.7.0 moved to 18), on a busy host.
"Growth" is the peak of the reading process above where it stood when the
import began, which is what the 400 MB stop watches; the process starts at
about 170 MB.

| The file | `data.json` | Growth | Time |
|---|---|---|---|
| **5,000 sessions** | 0.1 MB | 25 MB | 4 s |
| 5,000 sessions, each with a summary and a note | 0.5 MB | 53 MB | 9 s |
| **50,000 wiki pages** | 3.0 MB | 212 MB | 25 to 34 s |
| **500 members** | 0.02 MB | 2 MB | under 1 s |
| **500,000 transcript lines** of 40 characters, on one session | 20.0 MB | 64 MB | 3 s |
| The same lines, across 5,000 sessions | 20.2 MB | 57 MB | 7 s |
| **All four of the owner's bounds at once** | 23.2 MB | 230 MB | 34 s |
| 50,000 pages with 250,000 mentions of sessions | 5.6 MB | 232 MB | 102 s |
| 50,000 pages with 250,000 links in their text | 6.1 MB | 219 MB | 89 s |
| 50,000 pages with 100,000 aliases | 5.2 MB | 263 MB | 191 s |
| 50,000 pages with 100,000 relationships | 9.7 MB | 240 MB | 70 s |
| 50,000 pages with 50,000 owners | 5.8 MB | 244 MB | 43 s |
| 10,000 quests with 100,000 objectives | 2.9 MB | 105 MB | 48 s |
| 5,000 sheets | 1.3 MB | 59 MB | 47 s |
| 20,000 attached files listed, none of them in the archive | 0.4 MB | 18 MB | 1 s |
| 10,000 chosen link targets, 100 page templates, 1,000 story arcs | 0.5 MB | 32 MB | 3 s |
| 5,000 sessions with 250,000 attendance records and 50,000 notes | 7.3 MB | 106 MB | 8 s |
| 5,000 sessions with 100,000 shelf cards | 8.7 MB | 108 MB | 39 s |
| 5,000 sessions with 10,000 pinned cards, 50,000 handouts and 5,000 scenes | 6.4 MB | 75 MB | 53 s |
| 5,000 sessions with 5,000 prep sheets and 100,000 prep items | 6.9 MB | 90 MB | 34 s |
| 10,000 NPCs with 100,000 mentions of sessions | 1.1 MB | 14 MB | 29 s |
| 10,000 NPCs, 5,000 milestones, 1,000 lines and veils | 0.5 MB | 23 MB | 5 s |
| 50,000 loot entries, 50,000 XP awards and 50,000 gold entries | 2.2 MB | 43 MB | 40 s |
| 10,000 discussions with 100,000 posts | 1.9 MB | 26 MB | 63 s |
| 500 parties with 10,000 members | 0.5 MB | 52 MB | 4 s |
| 100 atlases, 2,000 maps, 50,000 links between markers, 50,000 trail stops | 5.2 MB | 56 MB | 34 s |
| 50,000 map markers | 4.1 MB | 47 MB | 24 s |
| 5,000 sessions with summaries and notes, 50,000 pages, 500 members, 300,000 transcript lines, 250,000 mentions and 250,000 links | 15.6 MB | 281 MB | 225 s |
| 50,000 pages, 100,000 relationships, 5,000 sessions with summaries and notes, 500 members (1,112,520 values) | 10.2 MB | 271 MB | 101 s |
| 50,000 pages with 100,000 aliases and 50,000 owners, 5,000 sessions with summaries and notes, 500,000 transcript lines of 20 characters (1,170,023 values) | 19.1 MB | 342 MB | 252 s |
| 80,000 sessions: one over a bound | 1.4 MB | 21 MB | refused in half a second |

Every kind at its bound alone, and the owner's four together, leave 135 MB
or more of the 400 MB an import may grow by, and the slowest takes a little
over 4 minutes of the 45 an import may read for.

**The bounds do not add up to a promise.** The last rows but one are files
made to sit at several bounds at once and to fill `data.json`'s value limit
as well, and the dearest of them reached 342 MB. What the parse costs is on
top of what the rows cost: 50,000 pages beside 165,000 nested objects that
nothing reads and 10 MB of emoji (23.3 MB, 1,175,024 values) reached
324 MB. No file made for these measurements reached 400 MB from inside every
bound, and nothing shows that none can. One that does is stopped there and
told that it "holds more than this server can read": that is what the stop
is kept for. An export of a real campaign is nowhere near either.

`data.json`'s own limits decide which bounds can be met together. A shelf
card is about eleven values, so 100,000 of them are 1.1 million and leave no
room for 50,000 pages beside them (350,000 values at least). And a file that
reaches 500,000 transcript lines has lines of under 50 bytes on average,
since 24 MB is all the text there is: a transcript as it is spoken, at 80
bytes a line, meets the 24 MB limit at about 300,000 lines.

Three changes are why a file at the bounds fits (#1105):

- **Rows are written as the import goes,** a few thousand at a time, and no
  longer all at once at the end of each section. A row waiting to be written
  costs its whole object and its place in one very large statement: 10,000
  pages grew the process by 89 MB that way, and 50,000 grow it by 212 MB
  this way. Pins, shelf cards and map markers are also remembered by their
  ids alone once written, and no longer as whole rows.
- **A page's links are not cleared before they are written.** The pages are
  new, so there were none; clearing them was two statements a page, each
  of which looked through every row the import held. 10,000 pages took 103
  seconds, and 30,000 had not finished after a quarter of an hour.
- **Sessions take their numbers in one statement,** not one each.

And one is why a file of more than 32,767 pages imports at all: reading a
campaign's page names (for the import, and for every save of a page) sent
one statement with every page's id in it, and PostgreSQL's protocol takes
32,767 arguments. About 44,000 pages was a 500. The names are read by
campaign now.

**In a real worker** (Celery with two processes, in a container of 1 GB,
idle at 212 MB): the owner's four bounds at once were imported in 40
seconds with the container at 507 MB at most, and the dearest file of the
table in 213 seconds with it at 599 MB at most. Nothing was killed.

**The worker's process is replaced after a large import, as before.** An
import at the bounds takes its process past the 300 MB of
`worker_max_memory_per_child`, so that process is replaced when the task
has ended: after the first of those two the container was back at 175 MB,
and the second ran in `ForkPoolWorker-3`. The task always finishes first:
the setting is looked at between tasks, and nothing stops an import for it.

### Files of campaigns that no longer exist (#1075)

A campaign's files live in a folder named by its id, under
`private/campaigns/` in the media volume (and `campaigns/`, the public one
from before #894). An import creates that folder before the campaign is
committed, so a backend killed mid-import leaves one with no campaign behind.
A daily task, `sweep_orphan_campaign_media`, removes such folders, together
with the map walk's state files (`private/.map-imports/<id>.json` and `.lock`)
for the same id. It removes a folder only when all of these hold:

- its name is a UUID and it is a real directory (a symlink is never followed);
- **no campaign has that id**. A campaign in the trash still does, so its files
  are **kept** until it is deleted for good (then they are removed at once);
- nothing anywhere inside has changed for **24 hours**, which is past every
  import, upload and map job still at work.

It logs one line per folder removed (bytes and files) and a total. It never
removes lock files or anything that isn't a campaign folder. To run it by
hand:

```bash
docker compose exec worker celery -A app.tasks.celery_app call \
  app.tasks.reminder_tasks.sweep_orphan_campaign_media
```

The result is in the worker's log (`docker compose logs worker | grep
sweep_orphan_campaign_media`).

**Restoring a database.** The sweep judges a folder by whether the database
has its campaign, so the two must agree:

- With **no campaigns at all** in the database, the sweep removes nothing and
  logs a warning. That is what a database being restored looks like.
- After restoring a database backup **older than the media volume**, campaigns
  made since that backup have files and no row. The sweep removes those files
  once they are 24 hours unchanged. If you mean to restore a newer backup
  afterwards, do it within the day, or stop `beat` until you have.

---

## Redis persistence (AOF)

`docker-compose.yml` runs redis with `--appendonly yes`. Redis holds user
sessions and OIDC/link state (DB 0) and the Celery broker (DB 1), with tasks
that can be scheduled up to 7 days out (see campaign
`reminder_offsets_minutes`): losing that data on a crash would silently
drop pending reminders and log everyone out.

**Trade-off:** the default RDB-only snapshotting can lose everything written
since the last snapshot. AOF logs every write and replays it on restart, at
the cost of extra disk I/O. This stack uses the AOF default,
`appendfsync everysec` (fsync at most once per second), which is the normal
middle ground: bounds data loss to roughly the last second of writes without
fsyncing on every command. If Redis' write volume ever becomes a measured
I/O bottleneck, `appendfsync no` (let the OS decide) or `always` (fsync
every write, safest/slowest) are the other options: change via the
`command:` on the `redis` service.

---

## Common make targets

```bash
make help
```

Useful targets:

- `make up`: start services detached
- `make down`: stop services
- `make logs`: tail all logs
- `make migrate`: run Alembic directly
- `make migrate-safe`: fetch the new release, then preflight, back up and migrate from it
- `make backup-now`: write a manual `pg_dump` snapshot
- `make set-admin EMAIL=user@example.com`: grant admin to a user
- `make pg-upgrade`: the one-time move of the database from PostgreSQL 16 to 18 (see "Upgrading PostgreSQL 16 → 18")
- `make check-versions`: verify the bot and backend version constants agree
  (same check CI runs; see "Cutting a Release")
- `make conformance`: run the provider conformance suite against deterministic
  fakes (what CI runs)
- `make conformance-live`: run the same suite against the endpoints named in
  `QB_CONFORMANCE_*`; useful after changing an AI provider, and before trusting
  a fallback you haven't used in months

---

## Troubleshooting

### I restored production onto dev and lost my admin access

You haven't lost it: it is on a different row.

Users are keyed on **`(oidc_sub, oidc_issuer)`**, not on email. Dev
authenticates against its own OIDC application, so your dev identity has a
different issuer from your production one and is a separate user record.
Restoring production onto dev brings production's rows across, admin flag
intact, while the identity you log in to dev with was never granted
admin.

Because both rows carry the same email, `make set-admin EMAIL=…` can't resolve
it. It will list the candidates and refuse rather than guess (#436):

```
ERROR: 2 users share the email 'you@example.com'. Email does not identify a
user — the unique key is (oidc_sub, oidc_issuer).

  Your Name — admin
    --oidc-sub    abc123
    --oidc-issuer https://auth.example.com/application/o/quest-board/
  Your Name — not admin
    --oidc-sub    abc123
    --oidc-issuer https://auth.example.com/application/o/quest-board-dev/
```

Pick the issuer matching the environment you are logging in to (the `-dev`
one, here) and re-run against it directly:

```bash
docker compose exec backend python -m app.cli set_admin \
  --oidc-sub abc123 \
  --oidc-issuer https://auth.example.com/application/o/quest-board-dev/
```

### The server's owner has vanished

One account on the instance may hold `is_server_owner` (D68, IS-397): narrower
than being an administrator. The owner can't be demoted, deleted, or delete
their own account without first handing the server on to another
administrator from Admin, and that hand-on needs the owner to still be around
to start it.

If the owner's account is genuinely gone (left the group, lost their OIDC
identity, the works), the only way to move ownership is this command, run on
the server itself: nothing in the app can take ownership on its own:

```bash
docker compose exec backend python -m app.cli set_owner \
  --email user@example.com
```

or, for the 2-rows-share-an-email case above, `--oidc-sub`/`--oidc-issuer`
the same way `set_admin` takes them. The target must already be an
administrator: `set_owner` refuses otherwise, rather than silently granting
both flags at once, since a server with no administrators needs `set_admin`
first.

A fresh instance backfills its owner automatically the first time this
migration runs: whoever finished first-run setup, if they are still an
administrator, otherwise the earliest-created administrator, otherwise nobody,
and nobody is a legitimate state. The next `set_owner` on such a server
makes its first one.

### Bot never comes online and the log names a privileged gateway intent

The bot logs `Discord bot disabled: this bot's application is missing a
privileged gateway intent` and stops connecting, but keeps serving `/health`
so the container stays up rather than restart-looping.

- enable **Server Members Intent** in the Discord Developer Portal under
  Applications → your app → Bot → Privileged Gateway Intents, then restart
  the bot container
- **Message Content Intent is not required** and should stay off: every
  command is a slash command and the bot never reads message text
- everything except Discord keeps working meanwhile; the web app is unaffected

### Bot is online but notifications don't appear

- confirm `Admin → Discord → The bot → Where it runs` points to `http://bot:8080`
- confirm the campaign has a guild ID and notification channel ID
- confirm `BOT_API_KEY` matches between `.env` and admin settings
- check `docker compose logs bot`

### Reactions aren't recorded as votes

- the user must complete Discord account linking first
- if mappings disappear after restarts, confirm Redis is configured correctly for your deployment

### Recording start fails because the GM isn't in voice

- join the voice channel first, then run `/record start`: the bot records the channel you're in

### A room recording fails, or never reaches a transcript

- "The transcription server can't separate voices": the server isn't at API
  version 3. `curl -s http://<your-asr-host>:8091/health` must show
  `"diarization": true` under `capabilities`. Update the server and give it its
  Hugging Face token (see "Recording a table in one room")
- the microphone is blocked: the browser needs an `https` page and a
  `Permissions-Policy` that allows `microphone=(self)`. Check any header your own
  reverse proxy adds
- the upload stops partway: the proxy is refusing request bodies. It must accept
  at least 8 MB on `/api/`
- `docker compose logs worker | grep process_room_audio` names the failed step
  and the session

### Whisper or transcript processing is slow or empty

- inspect service logs
- confirm the transcription backend is reachable
- reduce model size if local hardware is constrained

### Bot commands can't reach Wayside Table

- check backend logs
- confirm internal service URLs are correct
- confirm reverse proxy configuration isn't interfering with auth or API routes

---

## Verifying healthchecks and AOF persistence (manual checklist)

These can't be verified by `docker compose config` alone: run them after
deploying:

- [ ] `docker compose ps` shows `worker`, `beat`, `backend`, `bot`, and
      `frontend` all reaching `healthy` (not stuck `starting`) within a
      couple of minutes of `docker compose up -d`.
- [ ] Worker healthcheck detects a dead worker: stop its main process from
      the host with `docker kill --signal=SIGSTOP <worker container>`, wait
      about 90 s (three failed probes, 30 s apart), and confirm `docker compose
      ps` shows `worker` as `unhealthy`; then `docker kill --signal=SIGCONT
      <worker container>` and confirm it recovers on the next probe. Two ways
      that look right and aren't (#1326): `docker compose exec worker kill
      -STOP 1` fails, as the image has no `kill`, and `docker compose pause`
      proves nothing, because Docker marks a paused container unhealthy itself
      without running the probe.
- [ ] Beat healthcheck detects a hung Beat the same way (SIGSTOP from the
      host, expect `unhealthy` about 6 minutes later, then recovers after
      SIGCONT). Beat touches `/tmp/beat-heartbeat` each time it hands a job to
      Redis, every minute; the check fails once the file is 3 minutes old, and
      three failed checks make the container unhealthy.
- [ ] Redis AOF survives a restart: log in to create a session, then `docker
      compose restart redis`, confirm the session is still valid (no forced
      re-login) and any queued Celery tasks are still listed by `docker
      compose exec worker celery -A app.tasks.celery_app inspect
      scheduled`.
- [ ] Confirm `docker exec <redis-container> redis-cli CONFIG GET
      appendonly` reports `yes`, and that `/data/appendonlydir` (or
      `appendonly.aof` on older redis) exists in the `redis_data` volume.

---

## Related docs

- [README.md](../README.md)
- [DEVELOPMENT.md](DEVELOPMENT.md)
- [INTEGRATIONS.md](INTEGRATIONS.md)
- [API.md](API.md)
