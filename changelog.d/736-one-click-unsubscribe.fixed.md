- **[webapp] A mail app's own Unsubscribe button now stops the emails it is on.**
  The `List-Unsubscribe` header named the "Stop these emails" page, which answers
  the one-click POST (RFC 8058) with a 405, so pressing Unsubscribe in Gmail or
  Apple Mail stopped nothing. It now names `POST /api/email/stop/one-click`; opening
  that address instead shows the page, which asks first.
