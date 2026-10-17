- **[webapp] Start a new campaign from an existing one, and save a campaign's
  setup as a file (#125).** A GM of the source campaign (an archived one is
  fine) can copy its settings, game system, calendar, wiki page templates and
  reputation levels, and the wiki pages and maps they tick, into a new campaign
  they own, as a background job like an import. The world starts ticked
  (places, organisations, deities, creatures, artifacts, concepts, historical
  events, documents, NPCs); player characters, quests and pages made from a
  session start unticked. GM-only text stays GM-only, personal notes are never
  copied, links to pages left behind become plain words, everything that points
  at a session is dropped (timeline events keep their in-world dates) and quests
  come back not started. The campaign's own content packs are copied only with
  the current affirmation, and the table's lines and veils only with "Invite the
  same people", which sends each other member an ordinary single-use invitation
  (a GM of the old campaign is invited as a GM); nobody is added directly. A
  setup file is a campaign file with `"setup_only": true`: "Start from a file"
  is the ordinary import. New routes: `GET /api/campaigns/{id}/setup`,
  `POST /api/campaigns/{id}/setup-file`, `POST /api/campaigns/{id}/clone`.
  One audit entry is written on each campaign.
- **[webapp] "A one-shot" accepts `one_shot: true`, and is stripped back
  further (#125).** Its single reminder is now the day before (it was two
  hours), the "who hasn't answered" nudge is off, and once its session has been
  played the GM gets one "Needs you" suggestion to archive it
  (`archive_one_shot`), answered with
  `POST /api/campaigns/{id}/archive-suggestion/dismiss` and never repeated.
