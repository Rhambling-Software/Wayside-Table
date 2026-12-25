- **[webapp] An uploaded recording no longer guesses when it started (#1611).**
  Wayside Table used the time of the upload, which put Foundry's rolls and chat in
  the wrong place in the transcript. It now uses the time the session started.
  Deleting a room recording also clears its start time, so the next one gets its
  own.
