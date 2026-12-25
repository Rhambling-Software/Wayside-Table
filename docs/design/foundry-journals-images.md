# Wiki pages as Foundry journals, and pictures on pushed NPCs (v5.1, #13, #150)

Two additions to Send to Foundry (`foundry-push.md`), built together because
both put Wayside Table content into a world's documents.

- **D362 (Q270 (a), owner, 2026-11-13):** a wiki page that isn't an NPC or a
  creature goes to Foundry as **one journal with two pages**. "For the table" is
  viewable by players when the wiki page is visible to everyone; "GM notes" is
  for GMs only. Named-player blocks are never sent.
- **D363 (Q271 (a), owner, 2026-11-13):** a pushed picture is served to Foundry
  from a **long, unguessable link that serves only that one image**. Foundry
  uses it for the actor's portrait and its token. The picture stays on Wayside
  Table's server.

## Journals (#13)

**Which pages.** On a wiki page, Send to Foundry already sends an NPC or a
creature as an actor (D343). Every other page type now sends a journal. The
route and the component stay the same: the server chooses the document from the
page's type. A journal has no game-system adapter, because journals are
Foundry core, so the generic and named adapters both use the same builder.

**The journal**, built by the server (`app/services/foundry_journal.py`):
- `name`: the page's table title (`wiki_audience.table_title`), so an
  unidentified item keeps its party name.
- **Page "For the table":** the picture (signed link, below) when there is one,
  then the page's table text, rendered to HTML with `markup.py`, then its public
  facts as "Label: value". Its ownership is `{default: 2}` (observer) when the
  wiki page's audience is everyone, and `{default: 0}` when it isn't (a GM-only
  page, or one shared with some players only).
- **Page "GM notes":** the `:::gm` text and the GM-only facts, with ownership
  `{default: 0}`. It is left out when it would be empty.
- The journal's own ownership is `{default: 2}` if the table page is
  observable, otherwise `{default: 0}`.
- `:::for` and `:::party` blocks, and anything a single player owns, are never
  sent (the same rule as NPC notes).
- Everything is escaped and passed through nh3 (`clean_html`), with a 200 KiB
  cap per page.

**Commands.** These are new kinds `create_journal` and `update_journal`. One
migration adds them to the `foundry_commands.kind` CHECK and adds
`'JournalEntry'` to `foundry_links.document_type`. Links, the unchanged-skip
hash, "Send again" and the queue work exactly as for actors. An update rewrites
both pages' content and ownership by page name, adds or removes the GM page as
needed, and never touches pages that Wayside Table didn't make.

**Module.** The allowlist grows by these two kinds only. Journals go in the
"Wayside Table" folder (made once), carry `flags["quest-board"] = {link,
command}`, and are applied once by the command flag. A journal without our
link flag is never touched. Ownership comes only from the server's two values
(0 or 2), never anything else, so a payload can't make a player an owner (3).

**UI.** On every wiki page a GM can see, Send to Foundry shows for an NPC or a
creature (actor, unchanged) and for every other type (journal). The done line
for a journal reads "Added to Foundry as a journal", or "Updated in Foundry"
for a second send. The strings go to the Wording Review as part "ak".

## Pictures (#150)

**The link.** `GET /api/foundry/img/{token}.{ext}` takes no sign-in. Foundry
refuses an `img` with no file extension ("does not have a valid file
extension", also on `prototypeToken.texture.src`), so the link ends in the
stored file's real type: `webp`, `png`, `jpg`, `gif` or `avif`, read from the
file's bytes when the link is made (`jpeg` is accepted on the way in only).
The extension is **inside the HMAC**, so a link has exactly one spelling and
`.png` cannot be changed to `.webp` by hand. The token is
`base64url(campaign_id ‖ entry_id ‖ len ‖ version ‖ HMAC-SHA256(key,
"foundry-img:" ‖ campaign_id ‖ entry_id ‖ len ‖ version ‖ "." ‖ ext)[:16])`, where the key is
derived from `SECRET_KEY` with its own label, so it is useless for anything
else, and `version` is the `?v=` of the page's stored picture (empty when it
has none). After it, `version` carries a dot and the pairing's own random tag
(`foundry_worlds.picture_tag`, #1775), so links belong to one pairing. A world
paired before v5.5.0 has no tag, and the links it was sent keep working. A new picture is a new version, so it gets a new link, "Send again"
carries it, and the old link stops working. The route checks the token first
(length, alphabet, one HMAC with `hmac.compare_digest`) and touches the database
only after it passes. A name that is not `{token}.{ext}` with a known
extension is the same 404. It:
- answers 404, with the same body for every reason, when the HMAC is wrong, the
  page is gone or binned, **the page's current `image_url` is not a stored
  picture of this page** (removed, or replaced by an outside web address, even
  though the file is still on disk), **the token's version is not the current
  one**, the file is missing or isn't an image, **the link's extension is not the
  file's sniffed type**, or **the campaign has no paired
  Foundry world** (unpairing revokes every link);
- serves only that page's stored picture (never a GM-typed outside web address,
  which Foundry can load by itself), with its content type read from the file,
  `X-Content-Type-Options: nosniff`, `Cache-Control: private, max-age=300`
  (so unpairing and a changed picture take effect within minutes), and
  `Access-Control-Allow-Origin: *`. Foundry's canvas loads token textures
  cross-origin, and the link is already public by design;
- is rate-limited (120 a minute per address) like the other unauthenticated
  routes.

**Where it's used.** The push service turns a page's stored picture into
`{APP_URL}/api/foundry/img/{token}.{ext}`. It sets the actor's `img` and
`prototypeToken.texture.src` (pf2e and generic), and the journal table page's
picture. A GM-typed outside address is passed as it is. A reference creature
or a conjured NPC with no picture sends none.

**Module.** `imgAllowed` accepts URLs that start with the module's own Wayside
Table origin plus `/api/foundry/img/`, a token and one of the extensions
(`webp`, `png`, `jpe?g`, `gif`, `avif`) and nothing else (no query, path or
other extension), in addition to what it allows today.
`prototypeToken.texture.src` gets the same check, and is the only token field
the module ever sets.

## Tests

- Journal builder: the two pages and their ownership for an everyone page, a
  GM-only page and a some-players page; `:::gm` goes to the GM page and
  `:::for`/`:::party` are never present; the unidentified title; the caps.
- Routes: a wiki location queues `create_journal`, and an NPC still queues an
  actor; a second send queues `update_journal`; unchanged is skipped.
- Migration up and down, with one head.
- Image route: a valid token serves bytes with the headers; a tampered token,
  a binned page, no picture, an unpaired campaign and an outside URL all give
  the same 404; the rate limit.
- Push payloads carry the signed URL for a stored picture and the outside URL
  as it is.
- Module: journal create and update (pages by name, ownership only 0 or 2, the
  GM page added and removed), applied once, foreign journals untouched, the
  token texture set, the image allowlist.
