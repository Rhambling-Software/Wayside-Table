- **[webapp] Importing a campaign answers at once and finishes in the
  background: the worker reads the file, not the backend (#1054, D281).**
  An import's `data.json` was parsed inside the backend, which has 512 MB and
  runs at 340 to 425 MB once warm, so the file was held to 8 MB and 400,000
  values and a hostile file inside those bounds still took a backend to
  505 MB. The backend now only receives the upload, checks that it is a zip
  an export could have made, and stores it where the worker can read it
  (`media/private/.imports/`, which nothing serves and the media backup
  leaves out). `POST /api/campaigns/import` answers `202` with a job, and the
  import form says the file is waiting or being read, asks every two seconds
  while its tab is shown, and ends on the same result or refusal it always
  did. Leaving the page does not stop the import, and coming back finds it:
  one still under way, or the answer of one that ended meanwhile, once
  (`GET /api/campaigns/import/jobs/latest`). A job is read by the person who
  started it and an administrator; to anyone else it is a `404`
  (`GET /api/campaigns/import/jobs/{id}`). Measured through nginx with a
  7.8 MB `data.json`: the backend's memory rose by 60 MB under the old route
  and stayed there, and does not move now.
  **The import is still one transaction**: the campaign and the job's "done"
  are committed together, so an import that did not finish has made no
  campaign, and what it had stored is removed. **A worker that dies reading a
  file does not read it again**: the job says the server stopped, the upload
  and the files go, and the person can retry; a job the worker never gets
  to, or that reads for more than 45 minutes, ends in words as well, and the
  hourly task removes any upload left behind. The worker reads one import at
  a time and never while it is checking a map's picture.
  **The limits now hold across the whole server and for a file that is
  waiting**: two imports under way at once, one for a person, counted from
  when the upload begins until the job ends. They were counted in each
  backend process, of uploads only, so a server with two processes took
  four, and one person could queue as many as they could send. The `429` and
  `503` say what they said.
  **`data.json` may now unpack to 24 MB and hold 1,200,000 values**, three
  times what it could, set against the worker's 1 GB by measurement (the
  dearest file found inside both costs about 310 MB to parse). A file inside
  both that is nothing but a hundred thousand tiny rows is now stopped when
  the process reading it has grown by 400 MB, with "This file holds more than
  this server can read in one import"; such a file was in bounds before (at
  the old caps, 80,000 two-field sessions took a 1 GB container to 946 MB)
  and would have ended the backend. A worker process whose memory has peaked
  past 300 MB is now replaced when its task ends, for every task
  (`worker_max_memory_per_child`): Python gives little of a large task's
  memory back, and the next one is counted on top of it.
  **An upload now has to keep up**: one that, two minutes in, has averaged
  under 64 KiB a second is ended with a `408`, because a client sending a
  byte now and then was never silent for the two minutes the stall bound
  needs and could hold one of the two places indefinitely (1 GB at 5 Mbit/s
  takes 27 minutes and passes). **An account cannot be deleted while an
  import it started is waiting or being read** (`409`).
  **The worker has to be running for an import to
  finish, and an upload waits on the media volume**, which needs room for two
  files of the import limit beside its media; `TRANSFER_SPOOL_DIR` now
  applies to exports only. See `docs/OPERATIONS.md`, "Campaign exports and
  imports: size, time and disk", and `docs/API.md`, "Importing".
