- **[webapp] The map no longer goes blank when you press "Add a marker"
  (#1251).** Starting to place a marker wiped Leaflet's own classes off the
  map, and without them every tile shrank to nothing; the picture stayed gone
  until a reload. The map now stays visible while you pick the spot.
