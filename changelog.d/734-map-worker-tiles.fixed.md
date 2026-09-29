- **[webapp] Maps are cut into tiles.** The worker mounted the media volume
  read-only, so every map's tiling failed on every install. It is writable
  now; a customised `docker-compose.override.yml` that redefines the worker's
  volumes must drop `:ro` from `media:/app/media`. A failed map now says why in
  words rather than showing the server's error and file paths.
- **[webapp] A party's trail stays in its own campaign.** Its routes did not
  check the party's campaign, so a member of one campaign could read another
  campaign's trail by its id, and a GM could add stops to it. A stop on a map a
  player can't see no longer tells her where it is.
- **[webapp] Creating an atlas, a map or a marker no longer fails** with a
  server error.
