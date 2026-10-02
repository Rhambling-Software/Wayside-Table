- **[webapp] Admin → Campaigns lists the campaigns in the bin, dimmed, with the day
  each goes for good, as the drawing does.** The page never asked the server for
  them. `GET /api/admin/campaigns` gains `purge_at`. Its Hand it on… dialog also
  hands on to the member it shows selected, where it sent an empty choice unless
  the list was touched first. A server with no campaigns says so (#872).
