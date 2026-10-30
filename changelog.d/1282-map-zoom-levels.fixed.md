- **[webapp] A large map opens in moments, not 10–15 seconds (#1282).** The
  worker now cuts each map at half size, a quarter and so on, until the whole
  map fits in one tile, and the page reads the level that fits the screen: an
  8192 × 6144 map opened zoomed out needs a few dozen tiles, not all 768. Its
  thumbnail shows at once underneath and sharpens as the tiles arrive. Maps
  already uploaded get their levels from the same backfill as the thumbnails
  (`celery -A app.tasks.celery_app call app.tasks.map_tiles.backfill_map_thumbs`),
  and daily after that.
