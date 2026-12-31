"""Single source of truth for the Wayside Table backend version.

``APP_VERSION`` is the human-facing semantic version of the backend, surfaced
in the OpenAPI schema and the ``/api/bot/meta`` handshake endpoint.

``BOT_CONTRACT_VERSION`` is an integer that identifies the wire contract between
the backend and the Discord bot (the ``/api/bot/*`` endpoints and the bot's
``api_client``).  Bump it — on BOTH sides, in the same commit — whenever the bot
API changes in a way that is not backwards compatible (a removed/renamed
endpoint, a changed request/response shape, or changed semantics an older bot
would mishandle).  Additive, backwards-compatible changes do NOT require a bump.
The bot compares this value against its own ``BOT_CONTRACT_VERSION`` at startup
and refuses to run on a mismatch.
"""

APP_VERSION = "6.0.0-rc5"
# 2 (D96): /api/bot/sessions/{id}/summary returns `summary: null` until a GM
#   approves it, with `summary_status` saying so, and never the accuracy tally.
#   A version-1 bot would read that null as "nothing was recorded".
BOT_CONTRACT_VERSION = 2
#: The version of the add-on seam (docs/design/add-on-seam.md). It goes up only
#: when an add-on written for the old one would break; a new question or event
#: doesn't raise it. A server refuses to start with an add-on made for another.
ADDON_API_VERSION = 1
