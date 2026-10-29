- **[webapp] The party's trail: "Add a stop…", stops in an order a GM can change, and a shorter list (#1275).**
  "Where the party ended…" is now "Add a stop…". A GM moves a stop earlier or
  later within its session. The list under the map is grouped by session,
  newest first, with only the latest open.
  `POST /api/campaigns/{id}/parties/{party_id}/trail/{stop_id}/move`.
