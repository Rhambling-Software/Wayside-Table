- [webapp] A player's wiki save can no longer rename an item that isn't
  identified yet (#912, IS-122). A player only ever reads the party's name
  for such an item, never its real title, so `PATCH .../lore/{id}` now keeps
  the real title silently if she sends back what she was shown, and refuses
  the save with a 403 if she sends anything else — a GM's rename still works.
