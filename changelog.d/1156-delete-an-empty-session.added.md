- **[webapp] A GM can delete a session nothing has happened on.** Manage shows
  "Delete the session…" beside Cancel while the session is empty: no answers,
  votes, notes, shelf cards, prep, recording or summary, never started, and
  nobody told about it. Deleting tells nobody, and the session's number is not
  given again. A session with anything on it can only be cancelled, as before.
  A series does not make a deleted occurrence again. New
  `POST /api/sessions/{id}/delete`; `DELETE /api/sessions/{id}` still cancels.
  One migration (`session_series_skips`); no bot contract change. Decision D298,
  #1156.
