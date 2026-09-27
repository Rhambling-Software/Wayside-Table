- **[webapp] Handouts, private files, and rules' "Make it ours"** (lane 8 wave 2
  PR 5, #734, §3.8, §3.10; W7, W8). Server and the bot's own side; the pages
  follow.
  - A handout is a `document` wiki page with a file (`lore_attachments`): PDFs
    are validated by magic bytes with their page count read, images re-encoded
    through the existing picture pipeline. Migration `8a7b8c9d0e1f`, on top of
    lane 8's quest pages.
  - **Private files stay private (W7).** A file narrower than the table no
    longer lives at a guessable, cached-forever address: `GET
    /api/campaigns/{id}/files/{attachment_id}` decides on every request whether
    the caller may have it — the page's own audience, or a live reveal's — and
    answers with `X-Accel-Redirect` to a new `internal` nginx location that
    refuses a direct request.
  - **Reveals carry an audience, a page and an optional session (W8).**
    `shelf_reveals` gains `lore_entry_id`, `piece_label` (for a torn letter
    shown in pieces), and lane 7's audience columns; `session_id` is now
    nullable, so a handout can be shown between sessions. A handout's own
    audience is the union of its live reveals.
  - **`handout_shown`**, a bell kind (`[wiki]` category) and a new, additive bot
    event: the bot fetches the file with `GET /api/bot/files/{id}` and posts it
    to the campaign's Discord channel, or DMs it to each named person instead of
    posting to the channel. `BOT_CONTRACT_VERSION` stays 2.
  - **"Make it ours"** (`POST /api/reference/{id}/make-ours`): a rules-pack
    entry becomes a GM-only campaign page that keeps a link back
    (`source_reference_entry_id`), so the rules chapter needs no endpoint of its
    own.
