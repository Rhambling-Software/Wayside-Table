- **[webapp] Character sheets and Foundry: fixes from testing (#1440).**
  - **Update from Foundry** now brings in only what changed in Foundry since the last sync. It used to copy Foundry's whole sheet, which could overwrite ability scores and proficiencies Foundry never had.
  - **Send to Foundry** finds feats, spells, gear, class and ancestry in Foundry's own compendium by name when the campaign's rules don't cover them. The sheet lists anything Foundry didn't have.
  - The first-time "which version" preview no longer promises what won't change, and says what stays as it is in Foundry.
  - A character not built yet in Foundry no longer empties the sheet's hit points.
  - The list of changes reads in words ("Athletics: Trained → Expert").

  Needs the Quest Board module from this release.
