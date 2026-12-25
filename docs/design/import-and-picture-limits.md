# Import and picture limits: how they were set

What Wayside Table does with a campaign archive or a picture, why each limit is
where it is, and what was measured to set it. It is for people changing that
code. To run a server, read `docs/OPERATIONS.md`, "Campaign exports and
imports: size, time and disk".

The figures were taken when each change was made and aren't repeated for every
release. The table of row limits is in `docs/OPERATIONS.md` and
`webapp/backend/app/services/import_bounds.py`.

## Exports, imports and the disk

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
  directories with no campaign (#1075) is still the backstop.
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

- **The bounds**, which cap what the parse can cost. A long campaign's
  `data.json` can reach the 24 MB with its older transcript versions; the
  export then leaves the oldest out.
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

## How much one import takes (#1105, D289)

An import counts what a file holds before it builds anything. Once
`data.json` is parsed, and before the new campaign's own row exists or a
statement has been sent, every list the import would make rows from is
counted, and a file with more of any one kind than that table allows is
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

The table of all of them is in `docs/OPERATIONS.md`, "How much one import takes".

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
is kept for. A real campaign is nowhere near the row bounds; only
`data.json`'s size is within reach, through older versions, which an export
leaves out to fit.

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
