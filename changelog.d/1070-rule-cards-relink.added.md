- **[webapp] An imported campaign's rules are linked to their content pack
  again (#1070, export schema 19).** A rule on the shelf, a pinned rule, a
  rule in a prep sheet and a wiki page made from a rule ("Based on …") each
  point at a record of a content pack. An export used to carry no part of
  that link, so after an import every one of them stood alone: it read from
  its own copy and could not open the record. The export now names each
  rule's pack and record (the pack's key, game system, version and source
  hash; the record's kind and slug; never a database id), and an import
  links the rule again where this server has that pack in use and a record
  of that name in it, whether the pack is the same version or another. A
  rule whose pack is not on this server, or whose record the pack here does
  not have, comes over as before, with its own copy and no link. A link is
  never made to a pack that is disabled, to one named by a rightsholder's
  notice that is received or being reviewed, or to a campaign's own pack; a
  reference that is not one is ignored rather than refusing the import. The
  import's result screen says how many rules were linked, how many were not
  and why, and how many found another version of their pack
  (`rule_links` in the answer). **Load a campaign's content packs on the new
  server before importing it**: loading one afterwards does not link the
  rules, and importing the file again does. A file made before schema 19
  imports exactly as it did; a Quest Board older than this one refuses a
  schema 19 file and says to update. A character sheet's own rows are
  unchanged. See `docs/API.md`, "Rules and their content packs", and
  `docs/OPERATIONS.md`, "Campaign exports and imports: size, time and disk".
