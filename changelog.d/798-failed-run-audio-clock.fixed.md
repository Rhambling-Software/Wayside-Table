- **[webapp] A failed recording's retention clock no longer restarts when its
  session is written to (#798).** A session whose processing only ever failed
  counted its audio retention from `updated_at`, which moves on any write to
  the row, so erasing a member from it (the erasure note) or editing its title
  kept the audio for another full window. It now counts from the new
  write-once `sessions.audio_received_at`, stamped when the bot's audio is
  first accepted. Migration `a798c0d1e2f3` adds the column and backfills
  existing failed runs from `updated_at`, so nothing is caught earlier or
  later on upgrade day. The campaign export and import carry the new field.
