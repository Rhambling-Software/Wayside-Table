- **[webapp] Quest Board can pair with a Foundry world.** A GM makes a pairing code
  for the campaign, types it into the Quest Board module in Foundry, and the world
  is connected over a WebSocket at `/api/foundry/ws`; only one GM's browser holds
  the link at a time and the others wait. The server serves its own module at
  `/api/foundry/module.json` and `/api/foundry/quest-board.zip`, the campaign's
  status (who holds the link, who is paired) is at `GET /api/campaigns/{id}/foundry`,
  and the owner can unpair the world or remove one GM. Tokens are stored only as a
  hash. Adds two tables (`foundry_worlds`, `foundry_tokens`) and an upgrade-header
  `location` in `nginx.conf` for the socket (#5, #6).
