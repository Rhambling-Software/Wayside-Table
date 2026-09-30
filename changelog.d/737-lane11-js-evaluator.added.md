- **[webapp] The sheet engine runs in the browser too.** The same sums the
  server works out for a character sheet or stat block can now be worked out
  in the page while someone types, so numbers will update as you edit; the
  server's answer still replaces them on every save. The browser's copy is
  held to the very same shared test cases as the server's, down to how it
  rounds, orders text and prints large numbers. It can also show dice the
  server rolled (which dice were kept and which dropped); the browser never
  rolls. Nothing on screen yet (#737).
