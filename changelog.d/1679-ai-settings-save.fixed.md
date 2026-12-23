- **[webapp] Clearing an AI address or model in Admin now clears it.** The page
  said "Saved" while the server kept the old one, so recordings went on being
  sent there. The form is now redrawn from what was stored. (#1679)
- **[webapp] Saving AI models or Email saves everything or nothing, and says
  why it was refused.** A refused value could leave half the form stored, and
  the page blamed the connection. An emptied number box is now an error on that
  box, and a context window nobody typed is no longer stored as if someone had.
  (#1622)
- **[webapp] A saved key or email password belongs to the server it was entered
  for.** Changing to a different server removes it, the page says so before you
  save, and a key can be removed on its own. (#1623)
