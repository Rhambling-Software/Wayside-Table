- **[webapp] A map has a thumbnail, at most 1024 px on its longest side (#1263).**
  The worker writes it when it cuts the map's tiles, and `GET /api/campaigns/{id}/maps/{map_id}/thumb` serves it with the same audience check as a tile. A daily task writes it for maps cut before this release.
