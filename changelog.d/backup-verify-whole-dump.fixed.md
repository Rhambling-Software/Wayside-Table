- **[webapp] Verifying a backup reads all of it.** Only the list at the front of
  the database dump was read, so one that was cut short passed. It is now
  unpacked from start to end, and a damaged recordings or pictures archive is
  reported instead of failing the check with an error. (#1632)
