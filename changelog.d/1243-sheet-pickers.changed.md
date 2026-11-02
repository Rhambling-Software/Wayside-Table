- **[webapp] The character sheet's pickers open on what fits the character.**
  `GET /api/campaigns/{cid}/sheets/{sid}/picker` and `.../options` now answer
  `fits` (the browse filters that match the character at that step, declared as
  `fits` rules in each system's `browse.json`), `fits_label`, `filters`, `sorts`
  and `total`, and take stage 3's `f_<key>`, `sort`, `page`, `per_page` and
  `all=1`; with any of those the "belongs to this character" narrowing is
  skipped. `.../options` now answers `{results, …}` instead of a bare list.
