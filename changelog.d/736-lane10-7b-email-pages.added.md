- **[webapp] Two public pages for an email's links, the notification grid's
  Discord DM column, and the installed app's update and offline notices
  (lane 10 PR 7b, #736).** `/email/stop` and `/email/answer` work signed out
  (D154, D155): stopping a kind of email needs one click and never reveals
  more than the token names, and answering "Are you in?" records the RSVP
  through the same writer the session page uses. The grid's DM column shows
  "Discord can't reach you" when the bot's last message failed, without
  hiding the switch (HOME-6), and the star-and-wish ask is its own indented
  line under Sessions (D232). The installed app now offers a quiet "Quest
  Board has been updated" notice instead of reloading silently (D13), says
  so while offline, and no longer locks to portrait orientation.
