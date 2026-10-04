- **[webapp] A small picture that declares a huge size can no longer end the
  backend (#1074).** Checking an uploaded picture means decoding it, and
  decoding takes memory by the picture's pixels, not by the size of its file.
  Nothing bounded the pixels: a 450 KB PNG of 12000×12000 in one flat colour,
  well inside the 8 MB cap, took the backend past its 512 MB, so anyone
  signed in who could add a picture to a page could stop the server for
  everyone. Every picture's pixels are now read from its header and one over
  the bound is refused, with a sentence that says its size and the largest
  taken, before anything is decoded: a page's picture, an image attachment
  and a picture fetched from a web address at **4080×3072 (about 12.5
  million pixels, over all its frames)**, which takes a phone's 12 MP
  photograph, and a map at 8192×6144. The same bound now applies to an
  import, which was at 4000×3000 and refused an iPhone's 4032×3024. The
  check also takes about half the memory it did (a 4032×3024 JPEG took 95 MB
  to check and now takes 53 MB), and the backend checks one picture at a
  time. **What changes for a picture that is within the bound:** a WebP is
  stored as a JPEG, or as a PNG if it has transparency or was stored without
  loss, because encoding a WebP took up to nine times the memory of the
  picture itself; and two kinds count for more than their pixels, because
  they cost more to check: a WebP four times (the largest taken is 3.13
  million pixels, 2040×1536), a CMYK JPEG twice, and a progressive JPEG twice
  (so a page picture may be 6.27 million pixels as a progressive JPEG against
  12.53 million as a baseline; a map, decoded in the roomier worker, is not
  weighted). An animated GIF is
  counted by what it costs to write again, six times one frame and a quarter
  of all its frames, so that an ordinary one of many small frames is taken
  (480×270 may have 362 frames) and one of a few very large frames is not;
  it may have 1,000 frames, and is refused if it would be stored at more
  than twice the size cap. A GIF whose later frames reach past its own screen
  (which made the image library allocate at the larger size), and a JPEG with
  more than 32 scans (slow however few its pixels), are refused before any
  decode. An upload over the size cap is now refused before it is read into
  memory, and the picture decode runs off the event loop so one upload's wait
  never freezes the process for every other request. **Every scrap of
  metadata is stripped on re-encode, on every path** — EXIF including a phone
  photo's GPS, XMP, ICC profiles, JPEG and GIF comments, PNG text — so a
  player's photograph does not carry its location into the campaign.
  **A map's picture is checked by the worker after the upload has
  answered**, as an imported map's already was: a legitimate 70 MB map took
  more memory to check than the backend has. The map's page waits and shows
  the picture when it has passed, or says why it could not be used; a map
  that already had a picture keeps it until the new one has passed. API:
  `POST /api/campaigns/{id}/maps/{map_id}/image` now answers with the map
  "cutting" and without its new picture; see `docs/API.md`, "Picture uploads:
  what is taken". No migration, and no change to the bot. **Self-hosters:**
  the worker must be running for an uploaded map to get its picture.
