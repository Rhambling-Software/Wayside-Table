- **[webapp] An imported character sheet's rows find their content pack
  again, and a sheet no longer stores ids taken from an import file (#1095,
  export schema 20).** A row of a sheet or a stat block that came from a pack
  (a feat, a dagger), a condition, and the choices creation and a level-up
  kept each held the pack's id and the record's. The export wrote those ids
  and the import stored them as given, so on another server every such row
  read as removed, and the ids in the database were whatever the file said.
  (A reader only followed one to a pack in use that was the instance's or
  the campaign's own, so this never reached another campaign's content.) The
  export now names each record the way the shelf's rules are named (the
  pack's key, game system, version and source hash; the record's kind and
  slug) and writes no id. An import links each one where this server has the
  pack in use and the record in it, under the same rule and in the same pass
  as the shelf's rules, and otherwise leaves the row with its own copy: the
  sheet works out either way, and with the same pack every number is the one
  it was. The import's result screen counts sheet rows with the other rules.
  **A file made before schema 20 has its sheets' ids dropped on import**, so
  its rows come in unlinked, including on the server it was exported from,
  where they used to be found by id: export the campaign again after
  updating to keep them linked. A Quest Board older than this one refuses a
  schema 20 file and says to update. See `docs/API.md`, "A sheet's rows and
  their content packs".
