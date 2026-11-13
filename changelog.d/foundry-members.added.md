- **[webapp] The backend and Foundry module for member sync (#7, #8).**
  The holder's Quest Board module now sends the world's player characters (name,
  Foundry owners and a few values the campaign's game system asks for: level,
  class, ancestry, HP, AC for Pathfinder 2e) when the world opens and when a GM
  asks for a refresh. Quest Board keeps the latest list per world and links each
  character to its actor by name (ignoring case, also by "heard as" names), or by
  the GM's choice. Members shows the linked line to the GMs and the character's
  own player only. Adds `GET /api/campaigns/{id}/foundry/actors`,
  `POST .../foundry/actors/refresh` and
  `PUT /api/campaigns/{id}/characters/{character_id}/foundry`; unpairing a world
  clears the links. One migration (`foundry_actors`, two columns on
  `campaign_characters`). The module needs the matching version: update it from
  the manifest.
