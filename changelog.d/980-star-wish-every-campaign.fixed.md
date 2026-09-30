- **[webapp] One star, one wish asks about every campaign that played, at
  once.** A player in two campaigns that both played last night was asked
  about one, and the other appeared only after answering and reloading,
  which read as the same question twice. Home now shows one card per
  campaign, each naming its campaign when there is more than one, and
  `GET /api/me/star-wish` returns `prompts` (with `prompt` kept as the
  first of them) (#980).
