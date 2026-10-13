- **[bot] Text a person wrote can no longer be read as a mention, a link or
  markdown in a post, by structure rather than by escaping.** The vote reminder
  names the session by number and counts the people who have not linked Discord
  instead of naming them. Names of people in a post (who is in, who added or
  cancelled, a quoted speaker) keep only letters, digits, spaces and `' - .`, up
  to 40 characters. The "Open in Quest Board" link is built only from a URL that
  passes the same check as the RSVP nudge's, and is left off otherwise. The
  GM's own prose (the approved summary, the recap, a cancel reason, reveal and
  handout text) is trusted and keeps its markdown; see `docs/INTEGRATIONS.md`.
