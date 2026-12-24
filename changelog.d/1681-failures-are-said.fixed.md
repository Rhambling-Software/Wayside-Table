- **[webapp] When something can't be saved, the page says why.**
  The server's own reason is shown when it refused, and "didn't answer" only when it didn't. A refused field no longer reads `[object Object]`. (#1681)
- **[webapp] Failures that went unsaid are now shown.**
  Turning off a calendar link, replacing or turning off an analytics link, leaving a campaign, shortening how long recordings stay and deleting a test of the bot each say so in the dialog when they fail. (#1681)
- **[webapp] Weekly times that run past midnight are explained, and a channel ID can be typed when the bot can't list the channels.** (#1681)
