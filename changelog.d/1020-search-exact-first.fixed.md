- **[webapp] A search puts the thing you named first.** Searching the wiki for
  "Odile" listed Bastian Crowe, whose page mentions her, above Odile Marsh:
  a wiki search had no ranking at all and answered in the wiki's browsing
  order (kind, then title), where a character comes before an NPC. Every
  search now follows one rule, written once on the server
  (`app/services/search_rank.py`): the name that is the query, then a name
  that starts with it, then a name with a word that starts with it, then the
  same for its aliases, then everything that only mentions it — each of those
  in the order the search had before. Case, accents and extra spaces don't
  count. It applies to the app bar's search, the wiki's own, Table mode's
  Find, the prep sheet's Rules & bestiary and Wiki drawers and its article
  pickers, and the rules search, and it is applied before any limit, so the
  exact match is never the row a cap drops. A player's results are ranked by
  the names a player knows: an unidentified item by what the party calls it,
  and a page they can't see is not there to be ranked. A rules record is also
  now found by the start of any word in its name ("stalk" finds Reed Stalker).
- **[webapp] The wiki front page's results open under its search box.** They
  hung from the far right of the page's main column, away from what was
  typed: the box is the app bar's search component, whose results hang from
  the right edge of a box that, on this page, was as wide as the column. The
  box is now up to 32rem wide and the results start at its left edge at the
  same width, on a phone too.
- **[webapp] The last results in a prep-sheet drawer are no longer cut off by
  the footer.** The tool margin beside the sheet was sized from the window
  (`100dvh - 6rem`), but it sticks inside the page's scroller, which is the
  window less the app bar, any banner and the footer — so its last 36px or
  more sat behind the footer, where neither its own scroll nor the page's
  could reach. It is now sized from the scroller itself, measured, so it holds
  whatever the bar and the footer do.
