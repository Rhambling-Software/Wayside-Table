- **[webapp] A batch of imported maps no longer holds up everything else the
  worker does (#1077).** An import queued a task for each map. The worker has
  two slots and takes maps one at a time, so one slot worked on a map while
  the other held the next map's task, waiting: a recording handed off during
  an import was not transcribed, and no reminder went out, until the last map
  was done. An import now queues one task that takes its maps in turn, and no
  map task waits in a slot for another map: it steps aside and comes back.
  Each map still shows its picture as soon as it is done. A map uploaded
  during an import gets its turn between two of the import's maps.
