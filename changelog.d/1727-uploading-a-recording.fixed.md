- **[webapp] Canceling an uploaded recording removes that file only (#1727)** —
  it no longer deletes what the microphone recorded for the same session. A
  canceled upload stops even while it is starting, and Wayside Table says when it
  couldn't cancel. Resuming an upload with a different file is refused, so 2
  files can't be joined into one. A session marked played before its microphone
  recording was finished now shows that recording, with a button to end it.
