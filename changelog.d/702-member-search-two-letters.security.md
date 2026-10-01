- **[webapp] The add-member and attach-to-an-account search needs two letters
  before it finds anyone (#702).** One letter, or an empty query, used to list a
  slice of every account on the instance whichever scope was set; it now answers
  nothing, and the page does not ask until two letters are typed. `%` and `_`
  in a search are plain characters rather than wildcards.
