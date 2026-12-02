- **[webapp] Process again, and transcript versions (#1491).** A GM can run a
  recorded session's audio through transcription and summarising again from
  **Process again…** under The recording; it is offered only when it can run
  (not once the session is approved, while the audio is deleted or in the bin,
  or while it is already processing) and says how long it takes. The current
  transcript and summary are kept as versions you can put back: every write of
  a transcript is now a version, the last five are kept, and a member's erasure
  scrubs their lines from every one. Export and import carry every version of
  both summaries and transcripts. Administrators have the same action at
  `POST /api/admin/sessions/{id}/audio/reprocess`. One migration
  (`a1491b2c3d4e`, `session_transcript_versions`).
