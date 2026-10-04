- **[webapp] A campaign's export carries its handout files and its map, and
  an import brings them back (export schema 18; #991 part 2).** An export
  used to carry a page's picture and no other file: a handout came back
  without its PDF, and no part of the map travelled at all. Now each page's
  attachments travel with the page (a binned page's only in the bin), and the
  map travels whole: atlases, maps, markers, the links between them and each
  party's trail, with each map's original image. Tiles are not carried; they
  are cut again on the server that imports the file. On import every file is
  checked as its upload was and stored privately under a new name, every
  reference points at the new campaign's own rows, and audiences only narrow:
  the table's and the party's are kept, anything else comes back as the GMs',
  and a marker narrowed to the GMs is no longer "revealed". **An export is
  made to fit the server's import limit** (Admin → Import a campaign): a file
  that would take it past the limit is left out and listed, with its page or
  its map, in the archive's `README.md`, and an import that would unpack to
  more than the limit leaves the file out the same way. The import's result
  screen lists every file that did not come and why (`files_left_out` in the
  response). A file larger than the server takes for one file of its kind is
  left out and listed in the same way, by the export and by the import: a
  stored file can be over the cap its own upload passed. An import brings a
  picture for at most 200 maps and at most 5,000 attachments, and a page's
  picture or an image attachment of more than 4000×3000 pixels is left out
  without being decoded (in a file of any version). A file that is not what
  it says it is, or an archive entry named as two files, still refuses the
  whole import. **A refused or failed import now removes the files it had
  written**; a page's picture used to be left behind in the media store.
  A map's picture is checked by the worker after the import commits, because
  decoding a large map does not fit in the backend's 512 MB (a 70 MB PNG
  peaked at 403 MB); until it has, the map shows no picture. A map picture of
  more than 8192×6144 pixels (an 8K export, about 50 million) is not brought
  over, and the result screen says so. The worker now handles one map's
  picture at a time, an upload's tiles included. Every older file imports as
  it did, and a file that says it is older than 18 has its map and its
  attachments left unread. No migration,
  and no change to the bot. **Self-hosters:** an import now needs room on
  the media volume for the archive's files, and the worker must be running
  for an imported map to get its picture: see `docs/OPERATIONS.md`,
  "Campaign exports and imports: size, time and disk".
