- **[webapp] The map** (lane 8 wave 3 PR 6, #734, §3.9; W9). Server only; the
  pages follow.
  - Atlases, maps, markers (place, quest, note, holding, portal, danger),
    travel links and a party's trail stops, each with lane 7's audience model.
    Migration `8b8c9d0e1f2a`, on top of lane 8's handouts.
  - **A map image and its tiles are private files (W7)**, stored and served
    exactly the way a handout's attachment is: under `media_root/private/...`,
    never reachable through nginx's public `/media/` alias, and handed out
    only through `GET /api/campaigns/{id}/maps/{id}/image` and
    `.../tiles/{z}/{x}/{y}`, which decide on every request whether the caller
    is inside the map's (and its atlas's) audience.
  - **Its own upload cap (W9, D195).** A map image may be up to 75 MB — an
    Inkarnate or Wonderdraft export routinely exceeds the 8 MB every other
    upload is capped at.
  - **The tiling task** cuts a 256px tile pyramid with Pillow, queued off the
    event loop through `await enqueue()` (#850) the moment an image is
    uploaded; `tiles_status` tracks "Cutting it into tiles" for the page to
    poll.
  - **Reveal with undo.** A GM-only marker can be widened to a wider audience
    ("Reveal it…"); the undo narrows it straight back to GM only.
