- **[webapp] The engine that will work out character sheets and stat blocks.**
  A sheet's definition (its fields, the sums behind them, the bonuses and
  penalties that apply) is now checked and evaluated on the server: every
  number comes with the named terms it was added up from, bonuses of the same
  kind stack the way the game says, conditions and equipped items apply
  themselves, and a definition that refers to a field that does not exist is
  refused with a "did you mean" suggestion. Ships with a generic sheet for any
  game without its own, and a shared set of test cases the browser will be
  held to as well. Nothing on screen yet (#737).
