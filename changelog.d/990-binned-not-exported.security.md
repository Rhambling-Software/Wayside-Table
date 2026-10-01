- **[webapp] A wiki page in the bin is no longer in a campaign's export, so
  an import can no longer bring it back live (#990).** The export wrote a
  binned page like any other, and the import has no way to put a page in the
  bin, so it came back as a live page with the audience it last had: a player
  of the new campaign could read what the GM had taken away. A soft-deleted
  row now stays behind, with everything in the file that hangs off it — the
  page's Markdown file and picture, its aliases, owners, name targets and
  relationships, any reveal of it, and the wiki cards, pins and prep items
  that carry a copy of it. A row that pointed at it keeps its own words and
  loses the link. The import also skips any row a file marks as deleted
  rather than importing it live. Nothing that is only *ended* is left out: a
  cancelled session, a hidden post, a reveal taken back and a card taken off
  a shelf travel as before. **An archive made before this release may still
  contain binned pages, which import live — export the campaign again
  instead of importing an old file.** See `docs/API.md`.
