- **[webapp] A map marker can be edited: its label, line, kind, page, map, holding, position and who sees it (#1260).**
  `PATCH /api/campaigns/{id}/markers/{marker_id}`. A GM edits any marker; a player edits only her own, as a note, place or danger, with no links. A marker's page can no longer be one in the wiki's bin, on create or edit.
