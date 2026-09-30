- **[webapp] Rules content now carries the numbers a sheet reads.** Every
  reference entry has structured `fields` per kind — an item's Bulk or weight,
  a weapon's damage and traits, armour's AC and Dex cap, a class's hit die, a
  condition's modifiers — filled when a Foundry PF2e or Open5e pack is
  imported, or written directly in a Quest Board pack (checked per kind; ones
  that don't fit are kept as data with a warning). PF2e ancestries and
  heritages, and 5e species, import as their own kinds. The starter-pack
  scripts now build the Player Core's classes, ancestries, heritages,
  backgrounds, feats and equipment (ORC, setting prose stripped) and the
  SRD 5.2.1 only for 5e; publishing them is a release step
  (docs/OPERATIONS.md, "Building the starter packs"). A small mechanics-only
  character pack per system backs the tests, the journeys and the demo
  (#737).
