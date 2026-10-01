- **[webapp] A campaign's export now carries its prep sheets, story arcs and
  the shelf, and an import puts them back (#830).** A GM who exported a
  campaign to move it, or to keep a copy, lost their prep and their table
  setup. The file (schema 15) now holds each session's sheet, beats, plan and
  items (For later included), the arcs, and the shelf's scenes, pins, cards and
  reveals, each section marked as the GMs'. A pin rides the later sheets and
  shelves as it did, and a card taken off a shelf stays off it. A reveal comes
  back no wider than it was shown (one for named people becomes the GMs'), and
  one taken back comes back taken back. Discord message ids and Workbench runs
  do not travel: a generated or a rules card reads from what it kept. Older
  files import as before. See `docs/API.md`.
