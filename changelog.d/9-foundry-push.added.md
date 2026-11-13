- **[webapp] The backend for sending things to a paired Foundry world (#9, #146, #7, #148, #151).**
  A GM can queue a conjured NPC, a wiki page or a rules-library creature as an
  actor in the campaign's Foundry world. The queue is kept in Postgres and
  delivered across both workers to the one connected GM browser, each command
  applied once, retried when unanswered and failed with a reason after 5
  attempts or 14 days. A second send updates the same actor, an unchanged one
  queues nothing, and the Pathfinder 2e adapter maps level, AC, HP, Perception,
  abilities, size and speed, with everything else kept in the actor's notes.
  New routes: `POST /api/campaigns/{id}/foundry/push`, `GET .../foundry/commands`,
  `DELETE .../foundry/commands/{command_id}` and `GET .../foundry/push-status`.
