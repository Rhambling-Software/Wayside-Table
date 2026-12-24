- **[webapp] A zip archive of a content pack is held to its size limits while it
  is read.** Each file in it is unpacked no further than the size the archive
  gives for it, and a player is no longer sent the name of the file a pack was
  fetched from. (#1744)
