# The add-on seam

Design for #1142, agreed by the owner on 2026-12-27 (D420). #1143 builds it.
Written against 5.5.0.

An **add-on** is one separately installed Python package that can answer
questions the app asks, hear about what happened, and bring its own pages,
routes, jobs and tables. The app knows nothing about what the add-on is for. A
server without one behaves exactly as 5.5.0 does.

## In short

1. The app **asks** before six kinds of action. With no add-on, every answer is yes.
2. The app **tells** the add-on about a short list of events, reliably and at least once.
3. The add-on is **installed and named** in the server's settings. If it is named and can't be loaded, the server doesn't start.
4. It keeps its data in **its own database schema**, with its own migrations.
5. Its pages are **served by the add-on** and shown inside the app's frame.

## 1. What the app asks

One function, `app/addons/policy.py`:

    await policy.require(Question(...))         # raises a refusal, in a route
    answer = await policy.ask(Question(...))    # None is yes, for a worker

| Question | Asked when | Where in 5.5.0 |
|---|---|---|
| `campaign.activate` | A campaign starts being active for its owner: created, imported, copied, un-archived, restored from the trash, or handed to a new owner | `campaign_service.create_campaign`, `import_service.import_campaign`, `campaign_service.restore_campaign`, the un-trash route, `ownership_service.accept_offer` |
| `campaign.join` | Someone redeems an invite, a GM approves a request or adds a member, or an imported member is linked to an account | `invite_service`, `campaign_service.add_member` and `assign_unlinked_member` |
| `recording.start` | Discord's `/record start`, the web page's Start, the room microphone, an uploaded recording, "Test the bot" | beside `session_service.recording_refusal` (its two callers), `room_recording.py`, `recording_tests.py` |
| `ai.run` | Before any call that uses a language or transcription model for a campaign | every campaign-scoped caller of `get_llm_config` and `get_whisper_config` |
| `file.store` | A file is about to be stored for a campaign (#1149): a picture, an attachment, a map, a portrait from Foundry, or all of an import's files together | the upload routes, `handout_service.add_attachment`, `foundry_members`, `import_service` |
| `account.create` | A new account is about to be made (#1148, #1149) | `routers/auth.py` |

A question carries ids and plain facts: the campaign, its owner, the person
acting, the feature's name for `ai.run`, the size for `file.store`, and whether
the campaign uses its own AI keys. It never carries content: no names, text or
audio.

**An admin's ownership recovery (`reassign_owner`) is told, not asked.** It is
the way out when an owner has disappeared, so nothing may block it.

**`ai.run` is asked twice** for queued work: when the person presses the button,
so they get an answer at once, and in the worker just before the model is called.
The feature names are in `app/services/ai_use.py` and are never renamed. A run of
several jobs is asked about once, in the first. A recording is asked about for
both its models before its audio is sent anywhere. An extra nobody pressed a
button for (a page's short summary, suggested facts) is left out on a no.

**About a recording,** `recording.start` and `ai.run` also carry its session, and
`ai.run` how long it is once that is known. `recording.start` also says
whether the campaign's own AI keys pay for all of it, and with `live` whether it
is recorded now or is an uploaded file. "Test the bot" has no
session. `begun` says that it was recorded
live, after `recording.start` was a yes, and has no summary yet. An add-on that
says no then breaks a promise (D420). A recording with an uploaded file in it, and
one processed again, aren't `begun`. `by_administrator` says that an administrator
started it from Admin, to help a campaign that needn't be theirs (#1396).

**Two at once.** `campaign.activate` holds a lock for the owner, and
`campaign.join` one for the campaign, until the change is saved. Otherwise two
at once would each be told there is room for one more. The second waits up to 2
seconds, then gets the 503 below. `file.store` holds no lock: several pictures
dropped at once would wait for each other and some would fail. So an allowance
can be passed by the files being uploaded at that moment, and no further.

**The add-on opens its own database session** (`app.addons.api.session`). It
isn't given the caller's, because stopping a slow answer part-way through a
query would break the save it was asked about.

### Refusing

A refusal is a 409 with the usual body, and two optional fields:

    {"detail": "Sentence for the person.", "code": "addon.refused",
     "action": {"label": "See options", "href": "/addon/..."}}

The frontend shows `detail` where that action's errors already go, with `action`
as a link. Only a path on the same
server is passed on. The app writes none of the words.

**The bot contract doesn't change.** `/record start` already treats a 409 from
`recording-started` as a refusal and shows its `detail`. `/ask` shows a 4xx
`detail` too. `BOT_CONTRACT_VERSION` stays 2.

### Never lose a recording

- `recording.start` is asked before capture. Once capture has begun, nothing the
  add-on says stops it, and the audio is always kept.
- If `ai.run` refuses a finished recording, the session shows that it wasn't
  processed and why, and **Try again** starts it later. The audio-retention clock doesn't start
  until the audio is first processed, as today.
- A job that was allowed to start finishes. The add-on settles the difference
  from the usage event.

### If the add-on fails to answer

A failure is an exception, or no answer within 2 seconds.

| Question | Then |
|---|---|
| `recording.start` | **Yes.** A lost session can't be played again |
| `ai.run` in the worker | Wait and try again, as when the speech server is down |
| Everything else | Refuse with 503: "Wayside Table couldn't check this. Try again in a few minutes." |

## 2. Read-only campaigns

Asking the add-on on every save would be slow and easy to miss somewhere: the
app has 418 routes that change something. Instead the app gets a neutral feature:

- `campaigns.read_only_since` and `read_only_reason` (a sentence for members),
  set through `campaign_access.set_read_only()` and `clear_read_only()`.
- One check refuses changes to a read-only campaign. A test lists every changing
  route and fails if a new one is neither covered nor on the short list of exceptions.
- **Still allowed:** reading everything, exporting, leaving, handing on
  ownership, archiving, deleting, a person's own privacy choices and data
  erasure, and safety messages to the GMs.
- **Paused:** edits, scheduling, new recordings, AI features, Foundry sync and
  the bot's reminders. A recording in progress finishes.
- **Retention:** while a campaign is read-only, no recording is deleted by the
  retention clock. The clock carries on when read-only ends. The trash of wiki
  pages and maps waits too, and each thing in it keeps the days it had left.
- Members see one line at the top of the campaign, from `read_only_reason`.

A refusal is a `403` with the same sentence, for members only: anyone else gets
the usual answer. The bot's question before a recording gets a `409`, which it
already stops for. A room recording goes on if sound had arrived within a day,
before the campaign became read-only. The routes that are still allowed
are named in `campaign_access.ALLOWED`. An open Foundry connection closes as
"try again later", not as unpaired, so the module reconnects by itself. When
read-only ends, a GM is warned again before a recording that was due is deleted.

## 3. What the app tells

| Event | When |
|---|---|
| `campaign.created`, `.archived`, `.unarchived`, `.trashed`, `.untrashed`, `.deleted`, `.owner_changed` | After each |
| `usage.recorded` | A `session_usage` row was written. `recording_seconds` is how long the session ran; its audio figures add up every speaker. `by_administrator` says that an administrator started a recording's run. `owner_id` is whose campaign it was when a recording's run began, so an owner who takes over during it doesn't pay for it. `transcript_saved` says that a run that failed kept its transcript |
| `account.created`, `account.deleted` | After each |

Events are written to an `addon_events` table in the same transaction as the
change, so none is lost and none is sent for a change that didn't happen. A
worker job hands them over in order and retries until the add-on accepts. An
event can arrive twice, so each has an id. Delivered events are deleted after 30
days. With no add-on, nothing is written.

Events carry ids and figures, never names or text (`app/addons/events.py`).
They are handed over every 30 seconds, one at a time. One the add-on doesn't
take within 30 seconds, or raises on, is given to it again, and those behind it
wait. The campaign and account events hang on the models, so no code that
changes a campaign has to remember them.

**Every AI feature records its use.** `session_usage` used to have rows for
recordings and "Test the bot" only. Every feature in `app/services/ai_use.py`
now leaves one, with its name in `purpose`, written by
`usage_service.recorded` even when the work around it fails. A row also says
whether the campaign's own AI keys paid. A run of several jobs leaves a row for
each. Self-hosters gain complete figures in Admin → AI usage & speed.

## 4. How an add-on is loaded

- It is a Python package with an entry point in the group `wayside_table.addon`.
- `QB_ADDON=<name>` turns it on. Empty means none, whatever is installed.
- **One add-on at a time.** Two could disagree, and nothing needs two.
- Named but missing, broken, or made for another version: **the server doesn't
  start**, and the log says why. It never runs without its checks by accident.
- The entry point returns one object:

| Part | What it is |
|---|---|
| `api_version` | The seam's version it was written for |
| `policy` | Answers the questions |
| `on_event` | Receives the events (section 3) |
| `routers` | Mounted under `/api/addon/` |
| `task_modules`, `beat_schedule` | Added to Celery; names must start `addon.` |
| `migrations` | Folder of its own Alembic history |
| `pages`, `notices`, `storage_limit` | See section 6 |

`QB_ENTITLEMENTS_PROVIDER` goes away with the code that reads it.

**Versions.** `ADDON_API_VERSION` lives in `app/version.py`. It goes up only
when an existing add-on would break. A new question or event doesn't raise it:
an add-on answers yes to a question it doesn't know.

## 5. Its data

- Its own PostgreSQL schema, `addon`, with its own `alembic_version` table. The
  app's migrations never mention it. The `migrate` step runs the app's first,
  then the add-on's.
- It stores the app's ids with **no foreign keys** to the app's tables, so it
  can't block a deletion. It clears its own rows on `campaign.deleted` and
  `account.deleted`.
- It reads the app only through a small set of functions in `app/addons/api.py`,
  never its tables. A list of what those are is part of the version. Besides the
  session and read-only campaigns (section 2), they are (`app/addons/facts.py`):
  - `accounts`, `find_accounts`: a name, an address and a timezone.
  - `campaign_owners`: the ids of everyone who owns a campaign.
  - `campaigns`: by owner or by id. Names, states, GMs and when one was last played.
  - `stored_bytes`: what a campaign's files take up, without recorded audio.
  - `being_recorded`: the sessions being recorded now in one owner's campaigns.
  - `trash_campaign`: moves one to the trash, as its owner would.
  - `address`: a page of this server in full, for another site to send people back to.
  - `send_email`: one plain email to one person, in the app's own template.
- Backups and restores already cover the whole database, so they include it.

## 6. Its pages

The add-on serves a ready-built script and stylesheet from `/api/addon/ui/`. The
app asks `GET /api/addon` what to show:

    {"pages": [{"slot": "account" | "admin", "path": "...", "label": "..."}],
     "script": "...", "style": "..."}

- Pages open at `/addon/*`, inside the app's frame, with a row in the account
  menu or in Admin's list.
- Admin pages are listed only for administrators. The add-on's own routes still
  check who is asking.
- The app calls the script's `mount(element, {path, api, navigate, theme})`. It can
  answer `{update, unmount}`: `update` gets the new values when the page or theme
  changes (without it the app mounts again), and `unmount` runs on the way out.
  The contract is written down in `app/addons/pages.py`. The add-on
  brings its own copy of React and uses the app's CSS classes and colors, so the
  pages match without sharing code.
- It comes from the same address, so the content security policy doesn't change.
- With no add-on, `GET /api/addon` answers `{"pages": []}` and nothing is drawn.
- **Notices.** An add-on can say a line on four of the app's own pages: Home, a
  campaign, New campaign, and the dialog that deletes an account
  (`app/addons/notices.py`). Each is written for the person looking. On a
  campaign it is shown in place of `read_only_reason`. One that fails or takes
  over 2 seconds is left out. On New campaign a notice can make the button wait;
  what refuses is still the add-on's `policy`.
- **AI features that can't be used now.** On the page `campaign-ai` an add-on says
  why a campaign can't use AI at the moment, with `blocks` (#1857). The app keeps the
  features on their pages, grayed out, and shows the notice beside them. It leaves out
  the parts a campaign does with its own models. A campaign that has turned AI features
  off is never asked about: `ai_use` refuses before the add-on (`AiOff`), and the
  features aren't drawn.
- **A storage limit.** `storage_limit` answers how many bytes of files a campaign can
  store (`app/addons/storage.py`). The campaign's Files shows it with a bar, and says
  so when less than a tenth is left. What refuses a file is still `policy`.
- If the script fails, that page says so. The rest of the app is unaffected.

The alternative was building a second frontend image with the pages compiled in.
That would mean rebuilding the frontend for each release, and running a
frontend that isn't the one that was tested.

## 7. What moves out, what stays

**Moved out:** `entitlement_service.py`, `routers/plan.py`, `schemas/plan.py`,
the plan prices in `settings_service`, Admin → Plans & entitlements, the
Plan & billing page, their tests, and `QB_ENTITLEMENTS_PROVIDER`. A migration
deletes the stored `plan_pricing` setting. The code is kept for the add-on
(#1144) and is in this repository's history.

**Stays:** archiving, read-only campaigns, usage records and prices for AI
models, each campaign's own AI keys, invites, and ownership. Self-hosters use them all.

## 8. Tests

- A small test add-on in `tests/`, loaded the same way as a real one. It refuses
  each question in turn, and a test checks every place in section 1.
- A test finds every campaign-scoped use of a model and fails if one doesn't ask.
- The add-on crashing, answering slowly, or having the wrong version.
- With no add-on: the existing suite passes unchanged, and `addon_events` stays empty.

## 9. Order of building (#1143)

1. Loading, versions, the test add-on.
2. The questions and refusals.
3. Missing usage records, then events.
4. Read-only campaigns.
5. Pages.
6. Moving the old code out.

Each is its own pull request into `develop/5.6`.

## 10. Decided by the owner (D420)

1. **If the add-on can't answer, recording starts anyway** (section 1). The
   cost is some unmetered use, against a lost session.
2. **What a read-only campaign still allows** (section 2), and that its
   recordings aren't deleted while it is read-only.
3. **Work that has started always finishes,** even if it uses more than was left.
