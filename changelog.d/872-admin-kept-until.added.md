- **[webapp] Admin's recordings table says when each recording goes.** "Kept 90
  days, as the campaign asks: until 23 November", or whose setting it is when
  that is the instance's or its cap. The date is the one the nightly clean-up
  acts on, taken from the same function; `GET /api/admin/recordings` gains
  `audio_expires_at`, `audio_retention_mode`, `audio_retention_days`,
  `audio_retention_source` and `content_approved` (#872).
