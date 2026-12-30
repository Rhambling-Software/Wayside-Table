# Recording the room: one microphone, voices named by the GM (#1541)

v5.4.0 "In-Person Tables". Decisions D392–D396. Drawn in lane 4 (`?only=roommic`)
and lane 3 (`?only=voices`). This file is the contract between the backend and
the frontend; change it in the same commit as the code that changes it.

Wording follows `docs/design/wording/FRAMEWORK.md` (D391).

## What happens

1. The GM chooses where to record from on the session's Recording panel:
   **Discord** (today), **this device's microphone**, or **a recording you already
   have** (a file). Microphone recording needs a confirmed or in-progress session,
   as Discord does (D10). A file can also be added to a played session that has no
   transcript yet.
2. The browser sends the audio to Wayside Table **in pieces as it records** (mic),
   or in pieces as it uploads (file). The microphone recording belongs to
   the app, not to the session page (#1726): the GM can use Wayside Table's other
   pages, and every page says it is running. Closing Wayside Table or losing the
   connection loses only what was not yet sent. "Record the rest" starts a new part
   of the same recording. The session isn't completed by the clock while a
   microphone part is still being fed.
   One device records a session at a time (#1728, D407). Another device says the
   session is being recorded and offers only "Take over", which stops the first
   one; that one hears of it on its next piece, and says what it hadn't sent.
   `pages/session/recordingMark.js` tells this browser's own recording from
   another device's. A muted microphone (a phone call, another app) is said.
3. When the GM stops (or the upload completes), Wayside Table joins the parts into
   one 16 kHz mono WAV and sends it to the ASR server with `diarize=true`
   (iac-repo #1271, ASR API v3). The transcript is written with the labels
   **Voice 1, Voice 2, …** (Voice 1 talked most).
4. The GM names each voice on the session page from 2 short clips (D393: nothing is
   suggested; D395: GMs only). **The summary waits until they do** (D394).
5. "Write the summary" applies the names to the transcript and runs the same
   summary stage a Discord recording runs (summary, highlights, attendance,
   notifications). Approval, retention and trash are unchanged.

## Storage

- Parts: `{audio_temp}/{session_id}/room/part-{seq:03d}.{ext}` (`ext` from the
  part's content type: `webm`, `ogg`, `mp4`, `mp3`, `m4a`, `wav`, `opus`, `flac`).
- Joined: `{audio_temp}/{session_id}/room/room.wav` (16 kHz, mono, s16), written by
  the worker. It stays until retention removes the session directory, which is
  what the existing cleanup already does (the directory is named by the session
  id, so `reconcile_audio_directories` keeps it).
- `session.audio_file_path` is `{audio_temp}/{session_id}`, as for Discord.

## Data (one migration, revises `d1382a1b2c3d`)

- `sessions.recording_source` TEXT NULL, CHECK `discord`/`room`. NULL is a
  Discord-era row. The room pipeline sets `room`.
- `sessions.voices_named_at` TIMESTAMPTZ NULL. Set by "Write the summary".
- `room_recording_parts`: `id` UUID PK; `session_id` FK sessions ON DELETE
  CASCADE; `seq` INT (1, 2, …; unique with `session_id`); `kind` TEXT CHECK
  `mic`/`file`; `filename` TEXT NULL (a file's own name, shown back to the GM);
  `content_type` TEXT NOT NULL; `bytes_received` BIGINT NOT NULL DEFAULT 0;
  `seconds_received` DOUBLE PRECISION NULL (mic: what the browser says it has
  recorded and sent); `size` BIGINT NULL (a file's whole size, so the same file
  can be told from another when it is resumed; NULL on parts from before
  `f1727a1b2c3d`); `created_at`; `closed_at` NULL; `created_by_id` FK users
  ON DELETE SET NULL.
- `session_voices`: `id` UUID PK; `session_id` FK sessions ON DELETE CASCADE;
  `number` INT (Voice N; unique with `session_id`); `label` TEXT (the server's
  `SPEAKER_nn`); `seconds` DOUBLE PRECISION; `turns` INT; `spread` DOUBLE
  PRECISION NULL; `may_be_several` BOOLEAN NOT NULL DEFAULT false; `clips` JSONB
  NOT NULL (`[{"start": s, "end": s, "text": "..."}]`, 2 of them where the voice
  has them); `assignment` TEXT NULL CHECK `member`/`guest`/`several`/`noise`;
  `user_id` FK users ON DELETE SET NULL, NULL unless `assignment = member`
  (the GM is a member too).
- `NotificationKind.voices_to_name` (gm_only): "Name the voices for Session N".
  Notification kinds are TEXT, so no migration.
- Downgrade drops both tables and both columns.

## API (all GM-only: `get_session_for_gm`; errors are `{"detail": "..."}`)

### Recording and uploading

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/sessions/{id}/room-recording` | | `{parts: [Part], open_seq, live, total_bytes, total_seconds, max_bytes, chunk_bytes}` |
| `POST /api/sessions/{id}/room-recording/parts` | `{kind: "mic"\|"file", content_type, filename?, size?}` | 201 `Part` |
| `PUT /api/sessions/{id}/room-recording/parts/{seq}?offset=N[&seconds=S]` | raw bytes, `application/octet-stream`, at most `chunk_bytes` | 200 `Part` |
| `POST /api/sessions/{id}/room-recording/parts/{seq}/close` | | 200 `Part` |
| `POST /api/sessions/{id}/room-recording/finish` | `{end_session: bool}` | 202 `{status: "processing"}` |
| `DELETE /api/sessions/{id}/room-recording` | | 204 (before finish, or once processing has failed) |
| `DELETE /api/sessions/{id}/room-recording/parts/{seq}` | | 204 (only before finish); the other parts stay |

`Part` = `{seq, kind, filename, content_type, size, bytes_received, seconds_received, created_at, closed_at}`.

- `chunk_bytes` = 8 MiB; `max_bytes` (whole recording) = 2 GiB. Over either: 413.
- `PUT` appends only when `offset == bytes_received`; otherwise 409 with
  `detail` "Wayside Table has N bytes of this part. Send from N." and the part in
  the body under `part`, so a client resumes from the server's count. A repeated
  chunk (offset already passed) is therefore refused, never doubled.
- A `PUT` to a closed part is 409 with the part too; its `closed_at` tells the
  device that another one stopped it (#1728).
- `live` is true while an open microphone part's audio is within 2 minutes of
  the clock (`LIVE_WITHIN`).
- Only one open part at a time: `POST parts` while one is open is 409.
- A mic part needs a confirmed or in-progress session (D10). A file part needs a
  session that is confirmed, in progress or played. Either is 409 when the
  session already has a transcript, or Discord audio is processing.
- A file's extension (`.mp3`, `.m4a`, `.wav`, `.opus`, `.ogg`, `.flac`,
  `.webm`, `.mp4`, `.aac`) and content type are checked when its part is
  created, and its first chunk must look like audio (a known container, or
  libmagic naming one): 415 "Wayside Table can't use this file. Choose an .mp3,
  .m4a, .wav or .opus file."
- `finish` closes any open part, needs at least 1 part with bytes, sets
  `recording_source = room`, `audio_file_path`, `audio_processing_status =
  processing`, `audio_processing_started_at`, `audio_received_at` (write-once),
  and queues `process_room_audio`. `end_session: true` marks the session played,
  as "End the session when I stop" does for Discord today. Asked again for a
  recording already sent, it gives the same answer and queues nothing (#1728).

### Naming the voices

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/sessions/{id}/voices` | | `{voices: [Voice], named_at, can_write}` |
| `PUT /api/sessions/{id}/voices` | `{voices: [{number, assignment, user_id}]}` | 200 same as GET ("Save for later") |
| `POST /api/sessions/{id}/voices/write-summary` | same as PUT | 202 `{status: "summarising"}` |
| `GET /api/sessions/{id}/voices/{number}/clips/{i}` | | `audio/mpeg`, the clip cut from `room.wav` |
| `PATCH /api/sessions/{id}/transcript-segments/{seq}` | `{assignment, user_id}` | 200 the segment (a line of a "More than one person" voice) |

`Voice` = `{number, seconds, turns, may_be_several, clips: [{start, end, text}],
assignment, user_id}`.

- `assignment`: `member` (with a `user_id` of a member of the campaign, GM
  included), `guest`, `several`, `noise`, or null (not named yet).
- `may_be_several` = `spread >= settings.room_voice_spread_threshold`
  (default **0.30**, from the #1541 calibration: single voices 0.14–0.28, mixed
  0.32 and 0.47). An env setting until real rooms are measured (D392).
- Clips: 404 when the audio is gone (approved and deleted, or in the trash).
- "Save for later" keeps the names without applying them, with one exception: a
  voice newly marked `several` loses the name all its lines had, so they start
  again as "Voice N" and can be named one by one (#1610).
- `write-summary`: saves the names, applies them (below), sets
  `voices_named_at`, and queues `summarise_session`. 409 while a summary is
  being written. Allowed again after a summary exists ("Name the voices again"):
  the new summary is a new version, and the old one stays in Versions (D51).
  Refused (409) once the session is approved.
- `PATCH transcript-segments` is for lines of a `several` voice, and only before
  approval.

### Applying names

Each `TranscriptSegment` of Voice N gets the speaker its voice was named as:
- `member`: the same label and identity a Discord recording gives that member
  (character label for a player, the GM's label for the GM), using
  `speaker_service`, and the `track_owner_id` the rest of the code expects for that
  member (erasure and `person_rename` match on it; read them).
- `guest`: "Guest".
- `noise`: the segments are removed.
- `several`: each line keeps "Voice N" until it is named line by line.
- not named: keeps "Voice N"; the summariser's legend says it's an unnamed voice
  and the summary calls them "someone".

A line taken out one by one from a `several` voice stays out for as long as the
voice is `several`; it comes back when the voice is named as anything else.

Then `session.transcript` is rebuilt (`rebuild_transcript`) and recorded as a
transcript version (`SOURCE_GM_EDIT`). One naming after another replaces the last
one's version, so naming a voice line by line doesn't push the first transcript
out of the five that are kept.

A transcript the GM has edited by hand is not rebuilt from the segments, which
don't hold their corrections. `transcript_relabel.relabel` changes the speakers in
their text and leaves their words: a line goes only when its segment has gone, a
segment that came back is put in by its time, and a line whose speaker the GM
typed by hand stays as it is (#1610).

## The worker

- `process_room_audio(session_id)` (Celery, like `process_audio`, with its
  failure path and `transcript_failed` notice):
  1. Join the parts with ffmpeg into `room.wav` (16 kHz mono s16).
  2. The ASR provider must be the bundled server or AssemblyAI (#1150) and
     declare `diarization`
     (`/health` capabilities); otherwise fail with "The transcription server
     can't separate voices. An administrator can update it." A server that does
     not answer `/health` is not taken for an old one: the task tries again, and
     fails with "The transcription server didn't answer" only after that.
  3. Submit `room.wav` with `diarize=true` and the campaign's language and
     vocabulary. Split a segment where its words change speaker. A line the
     server gave no speaker is kept, never dropped (#1610).
  4. Number the server's speakers by talk time: Voice 1 talked most. Lines with
     no speaker are the last voice, and that one always "may be several".
  5. The same clean-up a Discord transcript gets: `drop_hallucinations`,
     `snap_names`, Foundry typed chat if any, `merge_attributed_transcript`,
     `TranscriptSegment` rows (`speaker_label` "Voice N").
  6. `session_voices` rows, with 2 clips each: the voice's 2 longest lines of at
     least 1.5 s, cut to 8 s at most, from different halves of the session where
     it has them, with their text.
  7. `transcript`, `transcript_updated_at`, `audio_processed_at` (write-once),
     status `ready`, a transcript version (`SOURCE_PIPELINE`). **No summary.**
  8. Notify GMs: `voices_to_name`.
- `summarise_session(session_id)`: the summary stage of `process_audio`
  (summary, run record, highlights, attendance, usage, the `transcript_ready` and
  `summary_ready` notices, `on_session_summary_available`, fact suggestions),
  moved into one function that both tasks call, so the two paths cannot drift.
  Identities for a room recording come from the named voices.

## What the frontend needs besides (added by the frontend, #1541)

- **`SessionResponse`** carries `recording_source` (`discord`/`room`/null) and
  `voices_named_at` (ISO time or null). The review shows the naming panel only
  for `recording_source = room`, and waits for the voices while the session has
  `audio_processing_status = ready`, no `voices_named_at` and no summary.
- **`GET /api/sessions/{id}/transcript-segments?voice=N`** (GM): the lines of
  Voice N, in order, answered as `{segments: [{seq, start, text, assignment,
  user_id}]}`, `start` in seconds on the recording's clock. The transcript's
  text has no segment numbers, so the frontend matches a line to a segment by
  its time (`floor(start)` against the line's `[H:MM:SS]`) and its words; the time
  alone counts only where one line has that second (#1733). It includes lines
  already named, so a line can be named again. Needed only for a voice assigned
  `several`.
- **`PATCH …/transcript-segments/{seq}`** with `assignment: null` puts a line back
  to "Voice N".
- Clips are numbered from 0 (`…/clips/0`, `…/clips/1`).
- Mic parts are sent with the content type's base (`audio/webm`, `audio/mp4`),
  and `seconds` on each `PUT` is the part's own elapsed time, from 0 (a "Record
  the rest" part starts again at 0; `total_seconds` is the sum).

## The session page

`transcriptState` gains **`naming`**: a GM sees "Waiting for {GM} to name the
voices" / "Transcribed {when}. Wayside Table writes the summary once the voices
are named." Players see the summary is on its way, as today. The checklist row
says the same. The naming panel sits in the recording section of the review, as
drawn. After a summary exists, "Name the voices again" reopens it, behind the
drawn confirmation.
