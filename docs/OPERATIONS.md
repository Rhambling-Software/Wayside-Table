# Wayside Table Operations

This guide covers production deployment, updates, backups, migrations, and routine admin operations.

---

## Prerequisites

- Docker 24+
- Docker Compose v2
- A mail server, for signing in with emailed codes, or a configured OIDC provider
- A public domain and reverse proxy for TLS termination
- A Discord application and bot token if you want bot features

See [INTEGRATIONS.md](INTEGRATIONS.md) for sign-in and Discord setup.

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
| `SECRET_KEY` | App secret **and** the key that encrypts sensitive settings at rest. Back it up with the database: a dump without it can't recover those settings. See "Restoring from a backup". |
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
recordings. There are 3 options and the difference between them isn't
mainly about quality.

| Provider | What it is | Model field |
|---|---|---|
| **Bundled WhisperX (local)** | The transcription server you run yourself, on your own hardware. The default, and what every deployment before v4.2.0 used. | Ignored: the server loads one model at startup. |
| **OpenAI-compatible (OpenAI, Groq, …)** | Anything speaking `POST /v1/audio/transcriptions`: OpenAI, Groq, or a compatible server of your own (faster-whisper-server, speaches, LiteLLM, a gateway). | `whisper-1` on `api.openai.com`, `whisper-large-v3-turbo` on `api.groq.com`, **required** on any other host. |
| **AssemblyAI** | AssemblyAI's own service, at `https://api.assemblyai.com` or `https://api.eu.assemblyai.com`. See "AssemblyAI" below. | `assemblyai-stt-3-7`. |

The provider is detected from the endpoint's **host**, and only
`api.openai.com`, `api.groq.com` and AssemblyAI's addresses are recognized: everything else is treated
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
bundled server lists two gaps there, the other two list none.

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

### AssemblyAI

- **Address:** `https://api.assemblyai.com`, or `https://api.eu.assemblyai.com`
  to keep the audio in the EU. Paste the key from their dashboard.
- **Before the first real recording,** turn on **Opt Out of Data Sharing for
  Model Improvement Program** in their dashboard. Without it they may use what you
  send to improve their models, and Wayside Table can't set it for you.
- **What is left there:** nothing, in the normal case. Wayside Table deletes each
  transcript, and the audio uploaded for it, as soon as it has read the words or
  given up on them. If a deletion fails 3 times, the worker log says so with the
  transcript's id. A worker that is killed can't delete anything. For both cases
  their own time limit applies, so shorten it: a paid account can set an hour.
- **How it is sent:** with silence trimming on, each player's speech is put
  together into files of up to about 30 minutes with half a second between
  clips, and every word is then put back at its own time. With trimming off they
  are sent the silence as well, and charge for it.
- **Price:** $0.26 for an hour of speech with the campaign's names, on 2026-12-30.
- **Room recordings** are told apart by voice too, for $0.02 an hour more, which
  the usage page doesn't count. It can't warn a GM that one voice may be two
  people, as the bundled server does.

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
requirement, and Admin → AI models doesn't show it. AssemblyAI does it with
nothing to set up. Otherwise Wayside Table sends the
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
`docker compose logs recordings` names the cause with the session id.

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

**Set the context window.** `Admin → AI models → Context window` must match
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

Changing this needs a restart of `backend`, `worker` and `recordings`, like the other `QB_*`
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
`--parallel 2` means 65,536 is the figure to put in **Context window**. Neither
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
| Context window | `8192`: must match `--ctx-size`; see the overlay's comments for why over-declaring is the dangerous direction |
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
too, pin `QB_AI_PROFILE=cpu` and restart the backend and both workers. The panel says
so when it detects the case.

## AI features on or off, for each campaign

Each campaign has a switch, **Use AI features**, in Settings → Recording,
retention & AI. A GM or the campaign's owner can change it. New and imported
campaigns start with it off. Campaigns that existed before v6.0.0 keep it on.

While it is off, nothing from the campaign goes to any AI. Nobody can record,
and everything that needs a transcript or a language model is absent from its
pages. Discord shows `/ask` and `/record` to every campaign, so there the bot
answers that AI features are off. What the campaign already has stays.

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
`RESTART_POLICY`. Changing them needs a restart of `backend`, `worker` and
`recordings`.

### The two workers

`recordings` processes recordings and what the AI writes by itself after one.
`worker` does everything else, so a reminder never waits for a recording. Each
does two jobs at a time. `RECORDINGS_AT_ONCE` in `.env` changes that for
`recordings`, and `docker compose up -d recordings` applies it.

What one RTX 3090 did with recordings of 2 hours and 5 speakers, with WhisperX and
a 26B model in llama.cpp started with `--parallel 3` (#1150):

| `RECORDINGS_AT_ONCE` | `QB_LLM_CONCURRENCY_LIMIT` | Sent together | The last was ready after |
|---|---|---|---|
| 2 | 2 | 1 | 33 minutes |
| 2 | 2 | 5 | 2 hours 16 minutes |
| 2 | 2 | 10 | 3 hours 35 minutes |
| 3 | 3 | 6 | 1 hour 30 minutes |

Transcribing took 8 to 10 minutes of each, and the summary 25 to 35. If your server runs only `worker`, start it without `-Q`
and it does both; that is how it was before v6.0.0. A worker started with
`-Q celery` and no `recordings` beside it leaves every recording waiting.
Admin → Instance health shows whether both are running, and the result of
"Test the bot" says when `recordings` isn't.

### How many games are recorded at once

One bot process captures every recording, over all Discord servers.
`MAX_RECORDINGS_AT_ONCE` in `.env` limits how many run at the same time, and
`docker compose up -d bot` applies it. That restarts the bot, which ends any
recording under way, so do it when nobody is playing. A test of the bot counts
as one. A GM who starts one more is asked to try again in a few minutes, and the
bot's log says `Refused a recording`. The default, `0`, is no limit.

On two cores of a Xeon E5-2697 v2 (2013), one bot kept up with 15 to 20 made-up
games with two people talking at the same time in each (#1152). Those were runs of
8 seconds, and measured decryption, decoding and saving but not Discord's own
connection, so start lower: 10.

### What "queued" means

- **Transcription**: the whole ASR phase holds one slot. With none free the
  Celery worker hands itself straight back to the pool and tries again in
  20-40 s. The wait never grows. One that finds the slot free lets a recording
  that was handed in earlier go first, for up to 2 minutes. The session stays in `processing`; nothing has
  failed. After 24 hours it is marked failed, with a message saying so. A
  recording waits as long for a transcription server that is off, and asks again
  every 2 minutes. This needs a server with a `/health` address, which the
  bundled one has.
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

## Add-ons

An add-on is one Python package that brings its own routes, jobs and tables to
the server. Wayside Table comes with none and needs none. How to write one is in
[the design](design/add-on-seam.md).

To use one, build an image from the backend image with the package installed in
it, use that image for `migrate`, `backend`, `worker`, `recordings` and `beat`, and name the
add-on in `.env`:

```
QB_ADDON=its-name
```

- **One at a time.** An installed add-on that isn't named is ignored.
- **If the one named can't be loaded, the server doesn't start,** and the log
  says why: it isn't installed, it failed, or it was made for another version of
  Wayside Table. To start without it, empty `QB_ADDON`.
- **It can refuse some actions, with its own reason:** making a campaign active,
  joining, recording, using AI, storing a file and making an account. If it fails
  or takes longer than 2 seconds, recording starts anyway and the rest say to try
  again in a few minutes. The log says which question it couldn't answer.
- **Its tables are in their own database schema, `addon`.** The `migrate` service
  brings them up to date after the app's own. Backups include them. Turning the
  add-on off keeps them.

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

1. **Update the version numbers.**

   | file | constant | rule |
   |---|---|---|
   | `webapp/backend/app/version.py` | `APP_VERSION` | the new semantic version |
   | `bot/questboard_bot/api_client.py` | `BOT_EXPECTED_APP_VERSION` | set equal to `APP_VERSION` |
   | `docker-compose.images.yml` | the seven `image:` tags | set equal to `APP_VERSION` (`make check-versions` fails if any differs, or if the count isn't seven) |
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

6. **Check the GitHub copy.** `.forgejo/workflows/github.yml` sends `main` and
   every `v*` tag to https://github.com/Rhambling-Software/Wayside-Table, and
   makes the final release there with the same notes (#1880). After you attach
   the starter packs to the release here, start that workflow by hand with the
   tag, and it sends them too. It needs the Actions secrets
   `GH_COPY_DEPLOY_KEY` and `GH_COPY_TOKEN`; without them it does nothing. The
   token expires, so a release that is missing on GitHub most likely needs a new
   one.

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

### Upgrading when you build the images yourself

The same backup and checkout as above, then:

```bash
docker compose up -d --build
docker compose ps -a
```

- **Don't name services in the `up` command.** A release can add one, as v6 did
  with `recordings`, and a service that isn't started does nothing.
- **Every service should be "Up"**, except `migrate` and `pg-upgrade-guard`,
  which finish and show "Exited (0)".

### Upgrading in a new folder

Docker names a server's storage after its project name, and without one in
`.env` that is the folder's name. So a new folder, such as an unpacked download
of a release, starts with new, empty storage. Your old data is still there. You
know it happened when Wayside Table shows its setup pages and none of your
campaigns.

To upgrade in a new folder from the start, begin at step 3.

1. In the **new** folder, stop it. Never add `-v` to this command: it deletes
   the storage.

   ```bash
   docker compose down
   ```

2. Find the old name. It is the part before `_postgres18_data`, for example
   `quest-board`:

   ```bash
   docker volume ls --filter name=postgres18_data
   ```

   If you find only `_postgres_data`, without the 18, the old server still uses
   PostgreSQL 16. Upgrade it in its old folder first: see "Upgrading PostgreSQL
   16 → 18".

3. In the **old** folder, start the old version, check that your campaigns are
   there, and make a backup. Then stop it:

   ```bash
   docker compose up -d
   docker compose exec backend python -m app.cli backup_now
   docker compose down
   ```

   The backup is in the old folder's `backups` folder. Keep a copy somewhere
   else.

4. Copy `.env` from the old folder to the new one. It has the passwords and the
   key your data needs. Set the old name in it:

   ```bash
   COMPOSE_PROJECT_NAME=quest-board
   ```

5. In the new folder, start the new version:

   ```bash
   docker compose up -d --build
   ```

Keep that line in `.env` for good. The next upgrade then works in any folder.

#### Changing the project name

Nobody sees the name in the app, so there is no need to change it. If you want
to, Docker can't rename storage, but you can copy it. It takes as much free
space again as your data does.

Follow steps 1 to 4 above, with the new name in step 4. Then, before step 5, copy
the storage. Put the old name in place of `OLDNAME` in all 4 places, and the new
one in place of `wayside-table` if you chose another:

```bash
docker run --rm \
  -v OLDNAME_postgres18_data:/old/db:ro -v wayside-table_postgres18_data:/new/db \
  -v OLDNAME_redis_data:/old/redis:ro -v wayside-table_redis_data:/new/redis \
  -v OLDNAME_media:/old/media:ro -v wayside-table_media:/new/media \
  -v OLDNAME_audio_temp:/old/audio:ro -v wayside-table_audio_temp:/new/audio \
  postgres:18-alpine sh -c "test -f /old/db/18/docker/PG_VERSION && cp -a /old/. /new/ && echo COPIED || echo STOP: nothing was copied, check the old name"
```

Go on only if it says `COPIED`. If it says `STOP`, correct the old name and run it
again. In step 5 Docker warns that the volumes "already
exist but were not created by Docker Compose". That is fine.

#### Clearing out what is left

Deleted storage can't be brought back, so use the new version for a few days
first. **Keep Wayside Table running while you do this**: Docker doesn't delete
storage or an image that is in use, which protects your data.

1. Make a backup in the new folder, and copy it and `.env` somewhere else.
2. See what is in use, and keep all of it:

   ```bash
   docker volume ls --filter dangling=false
   ```

3. See what isn't:

   ```bash
   docker volume ls --filter dangling=true
   ```

   Look for the set with your other Wayside Table name. If you kept the old
   name, that is the new, empty one. If you changed the name, it is the old one.
   Anything else may belong to another app.

4. Delete that set by its name. Stop if Docker says that one is in use:

   ```bash
   docker volume rm UNUSED_postgres18_data UNUSED_redis_data UNUSED_media UNUSED_audio_temp
   ```

   There may also be a `_postgres_data`, which is safe to delete with the rest,
   and a `_backups`, which holds old backups.

5. Delete the old images by name with `docker image rm`; `docker image ls` lists
   them. Then clear what building left behind. These two cover every app on the
   machine, and delete only images without a name and saved build steps:

   ```bash
   docker image prune
   docker builder prune
   ```

Don't use `docker volume prune`, `docker system prune --volumes` or
`docker compose down -v`. Before you delete the old folder, move its `backups`
folder somewhere safe.

### Is my recording being processed?

The session page says what a recording is waiting for. Admin → Instance health
says when recordings aren't being processed at all. To watch the work:

```bash
docker compose logs -f --tail 50 recordings
```

If that shows nothing, there is no `recordings` container: Docker doesn't say so
itself. Start every service with `docker compose up -d`.

### Release notes for operators

#### Upgrading to 5.5.0

Quest Board is called **Wayside Table** from this release (#1798). An existing
install updates as usual, and four things need care:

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
- **The repository moved** to `rbrooks/Wayside-Table`. Web links and `https://`
  checkouts follow the old address, but a checkout that uses SSH stops with
  "Cannot find repository". To update a checkout: `git remote set-url origin
  https://git.rhoving.com/rbrooks/Wayside-Table.git`, or the same change to
  your SSH address.
- **An install from before the database roles were split** may have two tables,
  `npcs` and `npc_appearances`, that the administrative role still owns. The
  update then says "Left out the index ix_npc_appearances_session_id" and goes
  on. Everything works without it. To hand the tables over and add the index,
  at any time after the update:

  ```bash
  docker compose exec -T db psql -v ON_ERROR_STOP=1 \
    -U questboard_admin -d questboard <<'SQL'
  ALTER TABLE npcs OWNER TO questboard_migrate;
  ALTER TABLE npc_appearances OWNER TO questboard_migrate;
  CREATE INDEX IF NOT EXISTS ix_npc_appearances_session_id
    ON npc_appearances (session_id);
  SQL
  ```

  Do this before a later release, whose migrations may need to change them.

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

   - stops `backend`, `worker`, `recordings`, `beat` and `bot`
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

3. **Delete again what people had asked to delete.** The backup still has every
   account that was deleted, and every member's recordings that were erased, after
   it was made. Wayside Table writes each of those to a file of its own in
   `backups/deletions/`, with ids and no names, and sends it off-site at once if
   off-site copies are on. On a **new host**, first copy the `deleted_*.json` files
   from your off-site backups into `backups/deletions/`.

   ```bash
   docker compose up -d db redis migrate
   docker compose run --rm worker python -m app.cli delete_again --since YYYYMMDDTHHMMSSZ
   ```

   The time is the one in the backup's name; `make restore` prints the whole
   command. It says what it couldn't delete, such as an account that owns a
   campaign in the backup, and can be run again. If you also restore the
   recordings or the uploaded files, do that before this step.

   It covers accounts and members' recordings. Campaigns and pages that someone
   moved to the trash after the backup are back, and have to be deleted again by hand.

4. **Start back up:**

   ```bash
   docker compose up -d          # db → redis → migrate → backend/worker/beat → bot
   ```

   The one-shot `migrate` service runs `alembic upgrade head` before the app
   services start, so an older backup is brought up to this release.

5. **Verify:**

   ```bash
   # Alembic revision matches the code's head (no pending/necessary migration):
   docker compose exec backend alembic current
   docker compose exec backend alembic heads
   # App is serving:
   curl -fsS http://localhost:${FRONTEND_HTTP_PORT:-80}/ >/dev/null && echo OK
   # Spot-check data is present:
   docker compose exec db sh -c 'PGPASSWORD="$POSTGRES_MIGRATE_PASSWORD" \
     psql -U questboard_migrate -d questboard -c "select count(*) from users;"'
   ```

> **Don't run `pg_restore --clean` into a database that is in use.** This page
> used to say to. After an upgrade the backup knows nothing of the tables added
> since, their foreign keys stop the older tables being dropped, and the result
> is a mixture of both that the next `alembic upgrade head` fails on (#1671).

### Moving to another server

For a bigger server, or a new one. Practiced on 2026-12-31 with made-up data: the
site was down for about a minute and a half, most of it the app starting. Large
uploads and recordings add the time it takes to copy them.

If your provider can make the server you have bigger, do that instead: stop the
stack, resize it, and start it again.

Do it when nobody is playing: a recording that is under way ends with the bot.
Below, `quest-board` is the compose project's name, as `docker compose ls` shows it.

1. **Get the new server ready** while the old one is still running. Clone the
   repository, check out the **same release**, and copy `.env` across, with the
   same `SECRET_KEY`. Then make the volumes and start the database:

   ```bash
   docker compose up --no-start && docker compose up -d db
   ```

2. **Stop the old server**, except its database, and take what it holds:

   ```bash
   docker compose stop frontend bot beat backend worker recordings redis
   docker compose run --rm --no-deps -T worker python -m app.cli backup_now
   mkdir -p carry
   for v in media audio_temp redis_data; do
     docker run --rm -v quest-board_$v:/v:ro -v "$PWD/carry":/out alpine tar cf /out/$v.tar -C /v .
   done
   ```

   `redis_data` is the sign-ins and the jobs that are waiting. Without it,
   everyone signs in again and waiting recordings have to be processed again.

3. **Copy to the new server**: the newest `backups/questboard_manual_*.dump` into
   its `backups/`, and the folder `carry/`.

4. **On the new server**, put it all in place and start:

   ```bash
   make restore FILE=backups/questboard_manual_YYYYMMDDTHHMMSSZ.dump
   docker compose stop redis
   for v in media audio_temp redis_data; do
     docker run --rm -v quest-board_$v:/v -v "$PWD/carry":/in:ro alpine sh -c "rm -rf /v/* && tar xf /in/$v.tar -C /v"
   done
   docker compose up -d
   ```

5. **Check it before anyone uses it**: `curl -s http://localhost:<port>/api/meta`
   answers with the release, `docker compose logs backend | grep "settings audit"`
   says `0 undecryptable`, and a page with a picture shows the picture.

6. **Point the address at the new server.** Lower the DNS record's time to live
   to 5 minutes the day before, so that everyone follows quickly. Keep the old
   server stopped, not deleted, for a few days. Never run both bots at once.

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
# On a separate backup host, hourly cron. Adjust the SSH target and the path
# to the ./backups directory beside docker-compose.yml:
rsync -az --delete \
  quest-board-host:/path/to/quest-board/backups/ \
  /srv/quest-board-backups/db/
```

`rclone` to an object store (S3/B2/etc.) works equally well: swap the `rsync`
line for an `rclone sync`. Keep at least one copy in a different failure domain.

### Backing up the `media` volume by hand

The scheduled backup already includes the uploaded files: each run writes a
`questboard_media_<timestamp>.tar.gz` beside the dump and ships both. This is for
`make backup-now`, which writes the database only, and for a server where you
turned that off. A dependency-free
`tar` via a throwaway container (find the exact volume name with
`docker volume ls`: Compose prefixes it with the project name, e.g.
`quest-board_media`):

```bash
docker run --rm \
  -v quest-board_media:/media:ro \
  -v "$(pwd)":/backup alpine \
  tar czf /backup/media_$(date -u +%Y%m%dT%H%M%SZ).tar.gz -C /media .
```

Restore it by extracting back into the volume (with the app stopped):

```bash
docker run --rm \
  -v quest-board_media:/media \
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
  -v quest-board_audio_temp:/audio \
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

`docker-compose.images.yml` is committed at the repo root. It gives the seven app
services (`migrate`, `backend`, `worker`, `recordings`, `beat`, `frontend`, `bot`) an `image:`
at the release's version and sets `build: !reset null`, which removes the base
file's `build:` so an image host can't build from source by mistake. The
release commit sets the tags, and `make check-versions` fails if any differs
from `APP_VERSION`. A host checks out the release tag, so the file it has names
that release's images. It never names `:latest`.

**Enable it on a host** with one line in the host's `.env`:

```
COMPOSE_FILE=docker-compose.yml:docker-compose.images.yml
```

Editing `.env` recreates the app's own services (`backend`, `worker`, `recordings`, `beat`)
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
docker compose stop backend worker recordings beat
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
docker compose up -d backend worker recordings beat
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

A failed scheduled backup notifies every administrator in Wayside Table. So does a
server that is filling up, if you set `ALERT_AT_PERCENT` (below). For the rest, and to be told somewhere else, `/metrics` exposes Prometheus metrics for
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

### When the server is filling up

Admin → Instance health shows how full each part of the server is: the disk, the
memory, the processor, the database's connections, how many games the bot is
recording out of `MAX_RECORDINGS_AT_ONCE`, and how long the oldest recording has
waited to be transcribed (an hour counts as 100%).

Set `ALERT_AT_PERCENT` in `.env` and `docker compose up -d` to be told about them:

```bash
ALERT_AT_PERCENT=70
```

The `worker` measures every 5 minutes. It notifies every administrator once when
a part reaches that share and once more at 90%, and again only after it has
dropped 10 points below. The default, `0`, tells nobody.

The notification is in the bell, and goes by email or Discord to whoever turned
that on for GM tasks under Profile → Notifications. Email is off until you do.

This runs on the server it watches, so it can't tell you that the server is down.
For that, have a service somewhere else ask for `https://<your host>/api/meta`
every few minutes.

### Pausing new accounts

**Admin → Users → Pause new accounts** takes effect at once, with no restart. Only
someone who opens a campaign's invite link can then make an account, and everyone
who has one can still sign in. A new person who tries is told that new accounts
are paused. Use it when more people arrive than the server can carry.

### Prometheus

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
docker compose exec db psql -U questboard -d questboard \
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
| recordings | `1g` |
| backend | `512m` (`WEB_MEMORY_LIMIT` in `.env`) |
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
service. The backend's is `WEB_MEMORY_LIMIT` in `.env`. To add a CPU limit, set `cpus: "1.5"` (or similar) alongside
`mem_limit` on the same service.

### How many groups can play at once

While a game is on, each open page asks the server for news every few seconds.
Two processes answer by default. `WEB_PROCESSES` in `.env` changes that, and
`docker compose up -d backend` applies it. Allow about 220 MB of
`WEB_MEMORY_LIMIT` for each process, plus some to spare, and a processor core
for each: more processes than cores gain nothing.

Together the processes open at most 60 database connections, however many they
are. Postgres allows 100.

Measured on four cores of a Xeon E5-2697 v2 (2013) that other programs were
also using, with made-up groups of a GM and five players (#1152):

| `WEB_PROCESSES` | Groups playing at once | Typical wait | 19 of 20 answered within |
|---|---|---|---|
| 2 | 10 | 0.1 to 0.2 s | 0.7 to 1.7 s |
| 2 | 20 | 2.1 s | 3.4 s |
| 4 | 20 | 0.4 to 0.5 s | 2.8 to 7.6 s |
| 4 | 50 | too many: some requests got no answer in 30 s | |

A newer machine should do better. Recording and AI work are counted separately:
see "AI Concurrency Caps".

---

## Campaign exports and imports: size, time and disk

Exports and imports need **disk**, not memory: neither holds the archive or
its pictures in memory. The worker reads imports and checks map pictures, so
**the worker must be running** for either to finish.

This section is what you need to run a server. Why each limit is where it is,
and what was measured to set it, is in
[`docs/design/import-and-picture-limits.md`](design/import-and-picture-limits.md).

### Disk space

| What | Where it goes | Room it needs |
|---|---|---|
| An export being built | The backend container's `/tmp`, or `TRANSFER_SPOOL_DIR` | Up to the import limit for each export under way |
| An import waiting to be read | `private/.imports/` on the media volume | Up to 2 × the import limit |
| What an import brings in | `private/campaigns/<campaign id>/` on the media volume | The archive's files, and about as much again as its map images for the tiles |

- The import limit is 1 GB unless you change it (Admin → Import a campaign),
  and at most 4 GB.
- To build exports somewhere else, set `TRANSFER_SPOOL_DIR` in `.env` to a
  directory inside the backend container that it can write to, and mount a
  volume there. It has no effect on imports.
- Two imports can be under way on a server, and one for each person. A third
  gets a `503` and a person's second a `429`, before anything is stored.
- An upload is removed when its import ends, however it ends. The hourly task
  `unstick_lost_tasks` removes any that were missed. You can delete a file in
  `private/.imports/` by hand once it is an hour old and no import is under
  way. Waiting uploads are left out of the media backup.
- If the disk fills up, the import fails and says the server ran out of room.
  Nothing is imported.

### How long an import may take

| Step | Limit |
|---|---|
| Uploading | Ended after 2 minutes of silence, or if it averages under 64 KiB a second |
| Waiting for the worker | Ended as failed after 8 hours. Queued again every hour, in case the message was lost |
| Waiting for another import or a map picture to finish | About an hour |
| Reading | 45 minutes |

The proxy only waits for the upload. The frontend's nginx allows 30 minutes;
if you have another proxy in front, give it a body size and a timeout to
match.

An import that fails makes no campaign, removes the files it had stored and
tells the person why. If the worker dies while reading a file, that file isn't
tried again by itself, and the person can start it again. An account can't be
deleted while it has an import under way.

### Before you move a campaign to another server

- **Load the content packs first.** An export carries the names of the packs a
  campaign used, not their content. An import links a rule or a sheet's row to
  its pack only if this server has that pack as an instance pack (Admin →
  Content packs), enabled, with the same key and for the same game system. A
  pack without a manifest takes its key from the file's name, so keep the
  name. Anything that finds no pack keeps its own copy, unlinked. Loading the
  pack later doesn't link it: import the file again.
- **Export again after updating.** Exports made before export schema 20 bring
  their sheets' rows in unlinked.
- **Check what was left out.** An export leaves out files that would take it
  past the import limit and lists them in its `README.md`. An import lists
  what it left out on its result screen. Raise the limit and export again to
  bring them.
- **Workbench runs stay behind.** An export holds what the GM kept from a run,
  not the run's prompts, provider, model or cost.

### Pictures and maps

| Picture | Largest taken |
|---|---|
| A page's picture or an attachment | 4080×3072 (about 12.5 million pixels) and 8 MB |
| The same, as a baseline JPEG | 108 million pixels: over the bound it is stored smaller |
| The same, as a progressive JPEG | 8.95 million pixels: over 6.27 million it is stored smaller |
| The same, as a WebP | 3.13 million pixels |
| The same, as an animated GIF | 1,000 frames, and 6 × one frame + a quarter of all frames within the 12.5 million |
| A map | 8192×6144 (about 50 million pixels) and 75 MB |

- The sizes in bytes are `MEDIA_MAX_UPLOAD_BYTES` and `MAP_MAX_UPLOAD_BYTES`.
  The pixel limits aren't settings: they are what fits in the containers'
  memory. CMYK JPEGs are held to lower limits.
- An import brings at most 200 map pictures and 5,000 attachments. The pages
  and maps past that still come, without their files.
- The location and other metadata in a photograph are always removed.
- **Memory.** The largest page picture costs the backend about 80 MB for a
  moment. If your backend rests above 430 MB, raise its `mem_limit`. The
  worker needs its 1 GB: with less, a large map can fail its check, and the
  map says so. The GM can then add the picture again.
- The worker checks one map picture at a time and never beside an import,
  using a lock file on the media volume. The volume must support `flock`.
  `Retry in …s` in the worker's log is a map waiting its turn, not an error.
- A map still waiting after 8 hours is marked as failed, and the GM adds its
  picture again.
- `ForkPoolWorker-N` counting up in the worker's log is normal: a worker
  process is replaced after a task that used a lot of memory.

### How much one import takes

`data.json`, the text part of an archive, may unpack to 24 MB and hold
1,200,000 values. An export keeps itself within the 24 MB by leaving out the
oldest versions of transcripts, then of summaries. An import is also refused if
it holds more of any one thing than this table, and the message names what
there was too much of. If reading a file makes the worker grow by 400 MB, the
import is stopped and undone.

These aren't settings, and raising the worker's `mem_limit` doesn't change
them. They are far past real use.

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
| Random tables | 200 |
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
or `--sign-in-email` (an account that signs in with emailed codes) the same way `set_admin` takes them. The target must already be an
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

- "Waiting for the transcription server": it is off, or `recordings` can't reach
  its `/health`. The recording is tried again every 2 minutes for 24 hours, so
  after maintenance there is nothing to do
- "The transcription server can't separate voices": the server isn't at API
  version 3. AssemblyAI can do it too. `curl -s http://<your-asr-host>:8091/health` must show
  `"diarization": true` under `capabilities`. Update the server and give it its
  Hugging Face token (see "Recording a table in one room")
- the microphone is blocked: the browser needs an `https` page and a
  `Permissions-Policy` that allows `microphone=(self)`. Check any header your own
  reverse proxy adds
- the upload stops partway: the proxy is refusing request bodies. It must accept
  at least 8 MB on `/api/`
- `docker compose logs recordings | grep process_room_audio` names the failed step
  and the session

### A session stays on processing

- an hourly task marks a recording failed once its run has shown no sign of life
  for 8 hours (the worker was lost, or the job never reached it). One that waits
  in the queue is not counted while `recordings` works on another. Nothing is deleted,
  and the GM can then try again from the session page
- before that, see whether it is only queued ("Seeing the queue")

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
