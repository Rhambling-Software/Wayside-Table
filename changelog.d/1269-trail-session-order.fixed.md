- **[webapp] The party's trail runs in session order (#1269).** Stops were
  ordered by when they were entered, so filling in earlier sessions after the
  latest one moved "The party is here" back to the last one entered. A stop
  made between sessions comes after the last session played when it was
  entered. Migration `a1269b0c1d2e` places the stops already recorded.
