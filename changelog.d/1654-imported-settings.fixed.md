- **[webapp] A campaign file's settings are checked when it is imported.** A time zone,
  reminder time or voting setting that the settings page would refuse is left at its
  default; before, it was stored as it was or the import failed with a server error. (#1654)
- **[webapp] One campaign whose reminders can't be sent no longer holds up reminders for
  the others,** and a reminder can be at most 30 days before a session. (#1654)
