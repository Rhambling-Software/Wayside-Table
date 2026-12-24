- **[webapp] Removing every reminder from a campaign turns reminders off.** It used
  to bring back the usual three (7 days, 24 hours and 1 hour), and a campaign that
  had never chosen showed none in its settings while three went out. (#1638)
- **[webapp] A reminder that came due while the server was away for up to an hour is
  sent when it is back,** saying how long is really left. If several were missed, only
  the nearest is sent. (#1638)
- **[webapp] Reminders posted through a Discord webhook say the right time left** for any
  reminder time, not only the usual three. (#1638)
