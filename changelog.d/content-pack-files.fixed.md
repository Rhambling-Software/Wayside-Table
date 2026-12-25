- **[webapp] A content pack that can't be read says why.** A damaged, locked or
  very deeply nested file, an address that isn't one, and two people adding the
  same pack at once each get a sentence instead of an error page, and characters
  that can't be stored are taken out of a pack's text. A large file is now named
  after itself when it doesn't say what pack it is, and an import that stopped
  part-way is ended after six hours so it can be tried again. (#1744)
- **[webapp] Content packs are read more completely.** A pack exported from Wayside
  Table keeps line separators in its text, an OrcPub or Dungeon Master's Vault
  export of every source at once is read source by source, and Pathfinder
  conditions such as Stupefied lower what they should. (#1744)
- **[webapp] "Make it ours" carries the rules entry's text.** The new page starts
  with the text and where it came from, is filed as the right kind of page, and
  must have a name. (#1744)
