- **[bot] Recording recovers better when something goes wrong.** The bot leaves
  the voice channel if a recording can't start, two people can stop at once, and
  a recording that was sent is no longer reported as unsent. After a crash,
  someone whose microphone was silent all session is listed as not recorded, and
  the bot keeps answering while it saves a long recording. (#1629)
