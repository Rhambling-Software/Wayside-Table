- **[webapp] Notification emails are sent again** (#865, #736). The delivery task
  read its SMTP settings on a second event loop inside its own, which cannot start,
  so every per-person notification email since #655 was logged as "Failed to load
  SMTP config" and dropped — including, once lane 10 moved them onto that path, a
  group without Discord's time votes and confirmations (D153). The task now reads
  the settings in its own session and sends off the loop.
