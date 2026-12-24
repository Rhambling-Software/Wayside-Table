- **[webapp] Importing a content pack has firmer limits.** A zip can unpack to at
  most 256 MiB and 25,000 files, and must use the usual compression. Very long or
  deeply nested text is cut down before it's cleaned. The address of a pack
  fetched from the web is checked again when connecting. Pictures stored on other
  sites become links. (#1738)
