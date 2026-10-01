- **[webapp] A paused or unreachable Redis no longer hangs the request that
  touches it, and `notify()` stops trying recipients once the broker is down.**
  Every async and sync Redis client the app builds now has a 2 s connect timeout and a 10 s
  reply timeout (the Celery side already had its own), built in one place,
  `app/redis_pool.py`; the one client that waits on pub/sub (the live
  recording-status stream) keeps no read timeout. A dead broker used to cost one
  publish timeout per recipient; the first connection failure now skips the
  rest of that batch (the in-app notifications are still written). (#841)
