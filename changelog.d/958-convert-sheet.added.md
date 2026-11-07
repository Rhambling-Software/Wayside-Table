- **[webapp] Convert a sheet saved for another game into the campaign's, as a draft (#958, IS-424, D5).**
  A sheet whose system is not the campaign's says so (to the GM and the
  character's player) and offers "Convert into <game>, as a draft" or "Keep it
  as it is"; with no AI set up the button says AI is needed. The campaign's own
  AI reads the old sheet and the new definition and proposes values and
  feats, spells and items, each with how sure it was and why, which the person
  reviews, edits or leaves out before one confirm. Every value is held to the
  new definition (type, range, choices); what does not fit, and what nothing
  took, is listed as not converted with the reason; entries are matched by name
  to the new system's rules or kept as text. Nothing is saved until the
  confirm, and the model is not asked again then. Converting moves the page's
  sheet to the new definition in place and keeps the old sheet in its history
  (versions now carry their game system, and one written for the old game can't
  be put back onto the new). A GM's locks hold: a player can't convert a sheet
  whose locks the new sheet can't keep, and a GM's original locks are recorded.
  Migration `d958c0a1b2c3` adds `character_sheet_versions.system_id`
  (backfilled). `BOT_CONTRACT_VERSION` is unchanged.
