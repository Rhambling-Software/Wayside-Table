- **[webapp] A campaign's export and import are handled on disk, an import
  is read within fixed bounds, and the largest import is a setting, 1 GB
  unless changed (#991 part 2, #1054).** An import used to hold the whole
  upload in memory, up to 100 MB, and read `data.json` out of it with no cap
  on what it unpacked to, so a small file could exhaust the backend's memory.
  That read is now bounded, and a file written to be expensive that is inside
  the bounds no longer exhausts a backend at its default 512 MB (the dearest
  found took about 117 MB while it was parsed). The bounds on `data.json` are
  low for that reason; parsing it in the worker, which would let them rise,
  remains (#1054).
  The upload is now received into a temporary file as it arrives and read
  from there one entry at a time: an entry's declared size is checked before
  it is read and its real size counted as it is, `data.json` may unpack to at
  most 8 MB and hold at most 400,000 values, and an archive with an encrypted
  entry, two entries of one name, more than 20,000 entries, or an entry
  compressed with anything but store or deflate (a bzip2 or LZMA bomb
  decompresses a whole block before the size is checked) is refused. Each
  refusal is a `422` that says what was wrong. Imports are also bounded while
  in flight: two at a time per worker process, one per user, and an upload
  that stalls for two minutes is dropped — so a slow or many-at-once upload
  cannot fill the server's disk or memory. An export is built in a
  temporary file and downloaded by the browser from a link, with its length,
  where the page used to hold the whole zip in memory first. **The largest
  file an import takes is now set on Admin → Import a campaign**: 1 GB by
  default, between 100 MB and 4 GB; a file over it is refused with a `413`
  that says so, before it has all arrived. Nothing about what an export
  holds has changed (export schema 17), and every older file imports as it
  did. **If you run a reverse proxy in front of Quest Board, raise its upload
  limit for `POST /api/campaigns/import`**: the bundled nginx sets none on
  that route, but yours has its own. Exports and imports now need disk
  rather than memory; `TRANSFER_SPOOL_DIR` says where. See
  `docs/OPERATIONS.md`, "Campaign imports and your proxy's upload limit" and
  "Campaign exports and imports: size, time and disk".
