- **[webapp] Admin's AI models, AI usage & speed, Discord, Email and
  Instance health are rebuilt on their own pages (lane 9 page 4c, #735).**
  The old 49-field Bot Settings tab splits into AI models (the capability
  panel, the transcriber and summariser, the summary and wiki modes, and
  who is using their own) and Discord (the bot's address and its key,
  with IS-394's identity check replacing the token field per D139).
  AI usage & speed gets an address of its own for the hardware preflight
  and the usage report. Email's test now sends what is typed, saved or
  not, and answers with the SMTP server's own reply instead of queuing.
  Instance health has a screen for the first time: the AI queue's
  free/busy/stuck verdict, polled every 10 seconds, and which secrets
  this server can read. Also fixes a date column (Joined, Last here,
  Started, When) wrapping mid-date on Users, Campaigns and Audit at 390px.
