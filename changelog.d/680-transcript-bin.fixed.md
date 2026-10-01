- **[webapp] Shortening how long transcripts are kept no longer destroys them
  on the next nightly run (#680).** A transcript past its campaign's window
  now goes to a bin first, as a recording does, and is deleted for good only
  once the bin's grace has passed — the same number of days the bin keeps
  audio, never fewer than seven. While it is in the bin nobody can read or
  search it, it is in no export and is sent to no model; the session's summary
  and highlights are untouched. The campaign's GMs are told three days before
  it is deleted (one notification when a session's recording and transcript
  are due together; nothing new is posted to Discord), and a GM can restore it
  from the session's Review tab. Lengthening the window again lets every
  transcript it no longer reaches back out of the bin on the next run, so a
  window shortened by mistake is undone by putting it back. Erasing a member
  still reaches a transcript in the bin. Settings → Recording, retention & AI
  now says where the transcripts go and for how long, instead of "There is no
  bin behind it". **Upgrading runs one migration**
  (`sessions.transcript_trashed_at`, `sessions.transcript_deletion_warned_at`);
  a transcript the old sweep already deleted is not brought back by it. See
  `docs/OPERATIONS.md` → "How retention removes recordings and transcripts".
