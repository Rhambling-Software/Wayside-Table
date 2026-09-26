# Ledger WK: today's wiki (CampaignStoryline, WikiArticle, WikiNewEntry, WikiDraftReview, WikiProposals, WikiSearch, StatBlockEditor, entryTypes)

Scope read: every line of the assigned files.

- `webapp/frontend/src/pages/CampaignStoryline.jsx` — 523 lines (full)
- `webapp/frontend/src/pages/WikiArticle.jsx` — 2330 lines (full, read/edit modes)
- `webapp/frontend/src/pages/WikiNewEntry.jsx` — 619 lines (full)
- `webapp/frontend/src/pages/WikiDraftReview.jsx` — 1153 lines (full)
- `webapp/frontend/src/pages/WikiProposals.jsx` — 508 lines (full)
- `webapp/frontend/src/components/WikiSearch.jsx` — 108 lines (full)
- `webapp/frontend/src/components/StatBlockEditor.jsx` — 452 lines (full)
- `webapp/frontend/src/entryTypes.js` — 77 lines (full)
- `webapp/frontend/src/components/BlockedState.jsx` — 50 lines (full; imported UI, followed)
- `webapp/frontend/src/components/AddToShelf.jsx` — 121 lines (full; imported UI, followed)
- `webapp/frontend/src/vocabulary.js` — 78 lines (full; referenced constants)
- `webapp/frontend/src/utils/wikiLinkSuggestions.js` — 162 lines (full; drives the link-suggestion feature in both WikiArticle edit mode and WikiNewEntry)

## A — CampaignStoryline.jsx (the wiki front page)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-001 | Breadcrumb: campaign name links back to the campaign | member | `pages/CampaignStoryline.jsx:277-282` | shows "Campaign" if not yet loaded | WIKI-1 |
| WK-002 | Breadcrumb: "Wiki" label, current page | member | `pages/CampaignStoryline.jsx:284` | static text (vocabulary.js `WIKI`) | WIKI-1 |
| WK-003 | Left category rail: "Wiki" section label + "Wiki home" (current page, non-clickable, highlighted) | member | `pages/CampaignStoryline.jsx:291-297` | desktop/tablet only (`hidden md:flex`) — absent on phone | WIKI-1 + WIKI-2 |
| WK-004 | GM: "New article" link in rail | GM | `pages/CampaignStoryline.jsx:302-308` | desktop-only (rail hidden on phone) | WIKI-8 |
| WK-005 | GM: "Suggested wiki updates" link in rail, with unread-count badge | GM | `pages/CampaignStoryline.jsx:309-319` | badge only when `proposalCount > 0`; desktop-only | WIKI-10 |
| WK-006 | Category list: 13 entry-type sections, each collapsible with an entry count | member | `pages/CampaignStoryline.jsx:47-73,323-333` | only types with ≥1 entry render; open/closed state persisted per-tab in `sessionStorage["wikiSidebarOpen"]`, shared with WikiArticle's rail; empty campaign shows no categories at all | WIKI-2 |
| WK-007 | Click an entry title in a category to open its article | member | `pages/CampaignStoryline.jsx:59-68` | truncates long titles | WIKI-2 + WIKI-3 |
| WK-008 | "Load more" — paginate the category list past the first page | member | `pages/CampaignStoryline.jsx:334-343` | shows `(N of total)`; disabled + "Loading…" while in flight | WIKI-2 |
| WK-009 | Load-more failure shown inline under the rail, not as a page-level error | member | `pages/CampaignStoryline.jsx:89,199,344-346` | "Couldn't load more articles: {msg}" — scoped so a failed page-2 read doesn't blank the whole story (#395) | WIKI-2 |
| WK-010 | Page heading "Wiki" | member | `pages/CampaignStoryline.jsx:355` | | WIKI-1 |
| WK-011 | GM: "New article" button, main column (phone-reachable copy of WK-004) | GM | `pages/CampaignStoryline.jsx:362-367` | the only phone-reachable route to it, since the rail is desktop-only (#375) | WIKI-8 |
| WK-012 | GM: "Suggested wiki updates" button, main column, with badge (phone-reachable copy of WK-005) | GM | `pages/CampaignStoryline.jsx:368-383` | badge count = entry + relationship proposals combined | WIKI-10 |
| WK-013 | GM: "Edit" button — opens the narrative edit form | GM | `pages/CampaignStoryline.jsx:384-389` | hidden while already editing | WIKI-6 + CAMP-6 |
| WK-014 | GM: "Append chapter" — queue generating the next chapter from new session summaries | GM | `pages/CampaignStoryline.jsx:390-397` | disabled + tooltip "No completed sessions with summaries yet" when `!hasGeneratableSessions`; label becomes "Working…" while busy; no confirm (additive only) | WIKI-6 + CAMP-6 |
| WK-015 | GM: "Full regenerate" — rebuild the whole story from scratch | GM | `pages/CampaignStoryline.jsx:398-412` | destructive-styled (red border); native `confirm()`: "Regenerate the whole campaign story from scratch? The story as it stands now will be replaced."; same disabled/tooltip/busy rules as Append | WIKI-6 + CAMP-6 |
| WK-016 | Search the wiki by title (main column) | member | `pages/CampaignStoryline.jsx:423` (component below) | reachable on every screen size, one instance per page (#396) | WIKI-1 |
| WK-017 | Suggestions-count read failure shown beside the link it belongs to | GM | `pages/CampaignStoryline.jsx:43,115,427-429` | "Couldn't load suggested wiki updates." — distinct from "0 pending" (#375) | WIKI-10 |
| WK-018 | Action feedback banner after Append/Regenerate | GM | `pages/CampaignStoryline.jsx:238-249,431-436` | green "queued — refresh in a moment" on success, red with the error message on failure | WIKI-6 + CAMP-6 |
| WK-019 | Edit form: narrative body textarea (free text, chapters split on blank lines) | GM | `pages/CampaignStoryline.jsx:439-450` | 20-row monospace textarea, placeholder "The story begins…" | CAMP-6 + WIKI-7 |
| WK-020 | Edit form: Cancel / Save, with save-in-flight and save-error states | GM | `pages/CampaignStoryline.jsx:451-468` | "Saving…" disables Save; error rendered inline | CAMP-6 + WIKI-7 |
| WK-021 | Story body rendering: paragraphs split on blank lines, with `Chapter N — …` lines auto-styled as headings | member | `pages/CampaignStoryline.jsx:472-489` | regex `/^Chapter\s+\d+\s+[—–-]/i`; plain paragraphs otherwise, `whitespace-pre-wrap` | CAMP-6 |
| WK-022 | "No story yet" — GM, sessions exist to generate from | GM | `pages/CampaignStoryline.jsx:493-498` | prompts to use Append chapter / Full regenerate, or wait for auto-generation | CAMP-6 |
| WK-023 | "No story yet" — GM, no generatable sessions | GM | `pages/CampaignStoryline.jsx:499-503` | explains a completed+summarised session is required first | CAMP-6 |
| WK-024 | "No story yet" — non-GM | player | `pages/CampaignStoryline.jsx:504-506` | "Check back after the first session is completed." | CAMP-6 |
| WK-025 | "Last updated" timestamp footer | member | `pages/CampaignStoryline.jsx:513-517` | only when `storyline.generated_at` set and not editing | CAMP-6 |
| WK-026 | Page loading state | member | `pages/CampaignStoryline.jsx:253-259` | "Loading storyline…", full-page centred | WIKI-1 |
| WK-027 | Page-level error state | member | `pages/CampaignStoryline.jsx:261-267` | plain red line, no retry, no links (contrast with WikiArticle's `BlockedState`) | WIKI-1 |
| WK-028 | 404 on storyline fetch is treated as "no story yet", not an error | member | `pages/CampaignStoryline.jsx:142-146` | any other fetch failure still surfaces as the page error (WK-027) | CAMP-6 |

## B — WikiSearch.jsx (shared: wiki home + article rail)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-029 | Search box, "Search the wiki…" | member | `components/WikiSearch.jsx:74-81` | debounced 200ms, only searches at ≥2 characters | WIKI-1 + WIKI-2 |
| WK-030 | Searching-in-progress indicator | member | `components/WikiSearch.jsx:87` | "Searching…" while the request for the current term hasn't resolved | WIKI-1 |
| WK-031 | No-results state | member | `components/WikiSearch.jsx:89` | `No articles match "term".` | WIKI-1 |
| WK-032 | Search error state | member | `components/WikiSearch.jsx:57-64,85` | "Couldn't search the wiki: {msg}" | WIKI-1 |
| WK-033 | Results list, titles only, up to 20, click to open article | member | `components/WikiSearch.jsx:91-102` | no type badge/snippet by design (kept to a single source of truth for type labels) | WIKI-1 + WIKI-3 |
| WK-034 | Search is server-side across title, body, aliases and visible structured fields — not a client-side filter of the loaded page | member | `components/WikiSearch.jsx:9-14` | finds entries beyond what's paginated into the rail | WIKI-1 |
| WK-035 | On the article page, search lives only inside the desktop-only category rail — no phone route to it from within an article | member | `pages/WikiArticle.jsx:1867-1871` | phone users get search on the wiki home page (WK-016) but not from inside an article; see Notes for the designer | WIKI-2 + WIKI-3 |

## C — WikiArticle.jsx — shared category sidebar

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-036 | Left category rail: heading, search (WK-035), "Wiki home" link, GM "New article" link | member/GM | `pages/WikiArticle.jsx:1867-1886` | desktop-only (`hidden md:flex`) | WIKI-2 |
| WK-037 | Category sections list, current article highlighted in its section | member | `pages/WikiArticle.jsx:626-659,1888-1898` | active entry gets an indigo pill; same open/closed persistence as CampaignStoryline's rail | WIKI-2 |
| WK-038 | "Load more" entries + its own error, identical pattern to the wiki home | member | `pages/WikiArticle.jsx:1899-1911` | `(N of total)` | WIKI-2 |
| WK-039 | On a phone, there is no route into the category browser or into search at all from an article page (rail is the *only* nav surface and it's `hidden md:flex`) | member | `pages/WikiArticle.jsx:1867` | see Notes for the designer | WIKI-2 |

## D — WikiArticle.jsx — header actions (read mode)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-040 | Breadcrumb: campaign / Wiki / article title, plus "Edit" segment in edit mode | member | `pages/WikiArticle.jsx:1741-1764` | | WIKI-3 + WIKI-7 |
| WK-041 | Header: "New article" button | GM | `pages/WikiArticle.jsx:1766-1773` | | WIKI-8 |
| WK-042 | Header: "View article" / "Edit article" toggle, only when the viewer can edit | GM, char-owner (own PC article) | `pages/WikiArticle.jsx:1774-1790` | label depends on current mode | WIKI-6 + WIKI-7 |
| WK-043 | Header: "Add to shelf" control (session picker + button), read mode only | GM | `pages/WikiArticle.jsx:1791-1797` (`components/AddToShelf.jsx`) | disabled/replaced by "No upcoming session to add this to — schedule one first" when no upcoming session exists (`AddToShelf.jsx:54-73`); busy "Adding…"; success/error line after adding | WIKI-6 |
| WK-044 | Header: "History" / "Hide history" toggle | GM, char-owner (primary only) | `pages/WikiArticle.jsx:1798-1805` | note: primary character owners get history access even though they are not GM | WIKI-5 |
| WK-045 | Header: "Rephrase with LLM" | GM | `pages/WikiArticle.jsx:1806-1814` | hidden while a draft is already pending for this article | WIKI-6 |
| WK-046 | Header: "Generate backstory" | GM | `pages/WikiArticle.jsx:1815-1823` | only for npc/creature entries (`isFleshOutEligible`, line 1733); hidden while a draft is pending | WIKI-6 |
| WK-047 | Header: "Generate stat block" | GM | `pages/WikiArticle.jsx:1824-1832` | only for npc/creature entries; hidden while a draft is pending | WIKI-6 |
| WK-048 | Header: "Open draft review →" link, replaces the three draft-start buttons once a draft exists | GM | `pages/WikiArticle.jsx:1833-1840` | | WIKI-6 + WIKI-9 |
| WK-049 | Header: "Delete" article | GM | `pages/WikiArticle.jsx:1594-1602,1841-1848` | native `confirm()` ("Delete "{title}"? This cannot be undone."); **failure is a native `alert()`** — the one other `alert()` left in the product after WikiProposals moved to inline row errors (#385) | WIKI-6 |

## E — WikiArticle.jsx — draft-start modal

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-050 | Draft-start modal: heading + explanatory blurb, one variant per mode | GM | `pages/WikiArticle.jsx:1136-1209` | rephrase / expand_backstory / generate_statblock — each has distinct heading, description and placeholder text (must stay in sync with the review page's labels per #385) | WIKI-6 |
| WK-051 | Draft-start modal: optional "Directives" textarea | GM | `pages/WikiArticle.jsx:1175-1184` | placeholder varies per mode | WIKI-6 |
| WK-052 | Draft-start modal: Cancel / "Start draft", submitting state, inline error | GM | `pages/WikiArticle.jsx:1188-1206` | clicking the backdrop also cancels (`onClick={onCancel}` on the overlay, line 1166) | WIKI-6 |

## F — WikiArticle.jsx — read mode: body & infobox

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-053 | Pending-LLM-draft banner on the article itself | GM | `pages/WikiArticle.jsx:2113-2134` | text varies: "generating" (shows iteration number), "failed" (prompts to open/retry/discard), "ready" (shows feedback-round count) | WIKI-3 + WIKI-9 |
| WK-054 | Title block: entry-type colour badge, pronouns, title, "Also known as" aliases | member | `pages/WikiArticle.jsx:2135-2151` | pronouns/aliases only when present | WIKI-3 |
| WK-055 | Summary line (italic, quoted style) | member | `pages/WikiArticle.jsx:2153-2158` | only when `entry.summary` present | WIKI-3 |
| WK-056 | Article body rendered as Markdown with `[[Title]]` / `[[Title\|Display]]` wiki-link syntax resolved to coloured, typed links | member | `pages/WikiArticle.jsx:186-282,2160-2165` | link colour matches target's entry type; unresolved `[[...]]` renders as greyed-out text with tooltip "No matching wiki entry"; external `[text](url)` links open in a new tab | WIKI-3 |
| WK-057 | Markdown elements styled: headings h1–h4, bulleted/numbered lists, bold/italic/underline, blockquote, horizontal rule, tables | member | `pages/WikiArticle.jsx:246-274` | | WIKI-3 |
| WK-058 | Inline images in body render as a figure with caption from alt text | member | `pages/WikiArticle.jsx:259-263` | | WIKI-3 |
| WK-059 | Character Timeline section (read mode only) | member | `pages/WikiArticle.jsx:2181-2221` | title, details, visibility badge per event, link to related entry, source session/milestone reference; only place the timeline renders (used to also duplicate into the infobox — removed, #379) | WIKI-3 |
| WK-060 | Infobox: character/entry image, or GM-only "+ Add image" prompt when none | GM (edit), member (view) | `pages/WikiArticle.jsx:404-430` | hover reveals "Change image" for GM | WIKI-3 |
| WK-061 | Infobox image editor: Upload file / Import URL tabs | GM | `pages/WikiArticle.jsx:436-475` | upload accepts jpeg/png/webp/gif with live preview; URL tab is a plain text field | WIKI-3 |
| WK-062 | Infobox image editor: Cancel / Remove (existing image only) / Save, saving state, inline error | GM | `pages/WikiArticle.jsx:477-508` | Remove asks `confirm("Remove this image?")` | WIKI-3 |
| WK-063 | Infobox: entry-type label bar | member | `pages/WikiArticle.jsx:511-516` | | WIKI-3 |
| WK-064 | Infobox: pronouns row | member | `pages/WikiArticle.jsx:522` | only when set | WIKI-3 |
| WK-065 | Infobox: "Also known as" aliases row | member | `pages/WikiArticle.jsx:523-527` | | WIKI-3 |
| WK-066 | Infobox: structured sidebar fields, each with its own visibility badge (Public/GM only/Player private) | member (per row visibility) | `pages/WikiArticle.jsx:322-333,528-535` | value can link to a related entry; shows "From {session} through {session}" context line when start/end sessions are set | WIKI-3 |
| WK-067 | Infobox: typed stat-block projection | member (subject to `stats.visibility`) | `pages/WikiArticle.jsx:540-567` | server omits the whole envelope for viewers not permitted, so anything rendered here is already safe; visibility badge shown | WIKI-3 |
| WK-068 | Infobox: "Stat labels unavailable" notice when the game-system schema failed to load | GM (edit-adjacent) | `pages/WikiArticle.jsx:550-560` | keeps stat rows visible with raw field keys rather than hiding them silently (#377) | WIKI-3 |
| WK-069 | Infobox: outgoing relationships list (label → linked, coloured entry) | member | `pages/WikiArticle.jsx:569-582` | | WIKI-3 |
| WK-070 | Infobox: incoming relationships list (inverse label or "← label") | member | `pages/WikiArticle.jsx:584-598` | | WIKI-3 |
| WK-071 | Infobox: "Sessions" — list of session appearances, linking to each session | member | `pages/WikiArticle.jsx:600-616` | only when the entry appeared in ≥1 session | WIKI-3 |
| WK-072 | Article-load error → full-page `BlockedState` with message and three "back to…" links | member | `pages/WikiArticle.jsx:1719-1730` | this is also how "access denied" reads today — whatever text the backend returns (e.g. a private-article 403) renders through the same generic error path, not a dedicated denial screen | WIKI-3 |
| WK-073 | Article-load loading state | member | `pages/WikiArticle.jsx:1711-1717` | "Loading article…" | WIKI-3 |

## G — WikiArticle.jsx — GM notes, private notes, owner manager

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-074 | GM notes box: view / Add / Edit, only visible to GM | GM | `pages/WikiArticle.jsx:663-732,2223-2231` | "No GM notes yet." empty state; save error inline | WIKI-3 |
| WK-075 | Private character notes box, visible to GM and the character's primary owner | GM, char-owner (`can_view_private_notes`) | `pages/WikiArticle.jsx:734-803,2232-2239` | only for `player_character` entries; "No private notes yet." empty state | WIKI-3 |
| WK-076 | Owner Manager: list of a PC's owners with Primary/Secondary role | GM | `pages/WikiArticle.jsx:805-888,2299-2307` | "Primary owners can view private notes. Secondary owners cannot." explanatory line; "No explicit owners yet." empty state | WIKI-3 |
| WK-077 | Owner Manager: change an owner's role inline (select) | GM | `pages/WikiArticle.jsx:834-842` | disabled while saving | WIKI-3 |
| WK-078 | Owner Manager: remove an owner | GM | `pages/WikiArticle.jsx:843-849` | no confirm dialog (unlike delete elsewhere on this page) | WIKI-3 |
| WK-079 | Owner Manager: add a campaign member as owner (member picker + role picker + Add) | GM | `pages/WikiArticle.jsx:856-884` | member list excludes the GM and already-assigned owners; save error shown | WIKI-3 |

## H — WikiArticle.jsx — relationships

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-080 | Relationships panel heading + explanation ("Outgoing relationships belong to this page…") | member | `pages/WikiArticle.jsx:914-922` | panel only renders if there are relationships or the viewer can edit them | WIKI-3 |
| WK-081 | "+ Add relationship" | GM (`can_edit_relationships`) | `pages/WikiArticle.jsx:923-930` | | WIKI-3 |
| WK-082 | Add/Edit relationship form: target entry select, label, inverse label | GM | `pages/WikiArticle.jsx:940-1099` | target list excludes the current entry, sorted alphabetically, shows each candidate's type; save error inline | WIKI-3 |
| WK-083 | Outgoing relationships list with Edit / Delete per row | GM | `pages/WikiArticle.jsx:1000-1032` | Delete asks `confirm("Delete relationship "{label}"?")` | WIKI-3 |
| WK-084 | Outgoing relationships: empty state | member | `pages/WikiArticle.jsx:1037-1038` | "No outgoing relationships yet." | WIKI-3 |
| WK-085 | Incoming relationships list, read-only (owned by the other entry's page) | member | `pages/WikiArticle.jsx:1102-1125` | | WIKI-3 |

## I — WikiArticle.jsx — version history

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-086 | Edit History panel heading, opened via header toggle (WK-044) | GM, char-owner (primary) | `pages/WikiArticle.jsx:2259-2266` | subtitle notes private-notes restore is included when the viewer can see them | WIKI-5 |
| WK-087 | Version list read failure | GM/owner | `pages/WikiArticle.jsx:1516-1534,2267-2269` | "Couldn't load the edit history: {msg}" | WIKI-5 |
| WK-088 | Version list loading state | GM/owner | `pages/WikiArticle.jsx:2270-2271` | "Loading…" | WIKI-5 |
| WK-089 | Version list empty state | GM/owner | `pages/WikiArticle.jsx:2272-2275` | suppressed when there's an error instead, so the two never contradict each other | WIKI-5 |
| WK-090 | Each version row: timestamp, "Restore" action, truncated body preview (3 lines), private-notes preview if visible | GM/owner | `pages/WikiArticle.jsx:2277-2294` | | WIKI-5 |
| WK-091 | Restore a version | GM, char-owner (primary) | `pages/WikiArticle.jsx:1542-1564` | `confirm("Restore to version from {date}?")`; restores type/title/pronouns/body/sidebar fields/timeline, plus private notes when the restorer can view them; failure shown inline, doesn't touch the page-level error | WIKI-5 |

## J — WikiArticle.jsx — edit mode

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-092 | "You can read this article but not edit it" notice — edit denied | player (viewing `/edit` on someone else's article) | `pages/WikiArticle.jsx:1346,1920-1928` | still renders the read view underneath rather than a blank/blocked page; explains the GM-owns-wiki-except-your-own-character rule (#382) | WIKI-7 |
| WK-093 | Edit form header: "Editing article" label + title + description | GM/char-owner | `pages/WikiArticle.jsx:1931-1937` | | WIKI-7 |
| WK-094 | Edit: Entry type select (13 types) | GM/char-owner | `pages/WikiArticle.jsx:1939-1949` | | WIKI-7 |
| WK-095 | Edit: Name (title) input | GM/char-owner | `pages/WikiArticle.jsx:1951-1957` | required | WIKI-7 |
| WK-096 | Edit: Pronouns input | GM/char-owner | `pages/WikiArticle.jsx:1959-1969` | only for npc/player_character types | WIKI-7 |
| WK-097 | Edit: Body textarea with formatting toolbar | GM/char-owner | `pages/WikiArticle.jsx:1972-1989` | monospace, 24 rows | WIKI-7 |
| WK-098 | Format toolbar: Bold, Italic, Underline | GM/char-owner | `pages/WikiArticle.jsx:164-166` | wraps selection or inserts placeholder text | WIKI-7 |
| WK-099 | Format toolbar: Heading 1/2/3 | GM/char-owner | `pages/WikiArticle.jsx:169-171` | inserts `#`/`##`/`###` at line start | WIKI-7 |
| WK-100 | Format toolbar: Bullet list, Numbered list | GM/char-owner | `pages/WikiArticle.jsx:174-175` | | WIKI-7 |
| WK-101 | Format toolbar: External link | GM/char-owner | `pages/WikiArticle.jsx:124-140,178` | inserts `[text](https://)` with the URL placeholder pre-selected for typing over | WIKI-7 |
| WK-102 | Format toolbar: Inline image | GM/char-owner | `pages/WikiArticle.jsx:142-155,179` | inserts `![alt](https://)` | WIKI-7 |
| WK-103 | Format toolbar: Insert table | GM/char-owner | `pages/WikiArticle.jsx:157-159,180` | inserts a 3-column markdown table skeleton | WIKI-7 |
| WK-104 | Edit: GM notes textarea | GM | `pages/WikiArticle.jsx:1991-2004` | labelled "private — players never see this" | WIKI-7 |
| WK-105 | Edit: Private character notes textarea | GM, char-owner (`can_view_private_notes`) | `pages/WikiArticle.jsx:2006-2019` | only for player_character entries | WIKI-7 |
| WK-106 | Link-suggestion panel: detected `[[Title]]` candidates from plain-text mentions, "Apply all" / "Refresh" | GM/char-owner | `utils/wikiLinkSuggestions.js`, `pages/WikiArticle.jsx:2021-2073` | matches unlinked entry titles/aliases in the body text, skipping already-linked spans and ambiguous title/alias collisions | WIKI-7 |
| WK-107 | Per-suggestion Apply / Dismiss | GM/char-owner | `pages/WikiArticle.jsx:2045-2069` | dismissed suggestions are remembered for the session (`dismissedEditSuggestions`) so they don't reappear on Refresh | WIKI-7 |
| WK-108 | "Check for link suggestions" button + result note when the panel is empty | GM/char-owner | `pages/WikiArticle.jsx:1261-1266,2075-2090` | note distinguishes "no suggestions found" from "you dismissed the rest" (#377) — otherwise an empty result looks like a dead button | WIKI-7 |
| WK-109 | Edit: Cancel / Save article, saving state, save error | GM/char-owner | `pages/WikiArticle.jsx:2094-2109` | Cancel navigates back to the read view without saving | WIKI-7 |
| WK-110 | Typed stat block editor embedded in edit mode | GM | `pages/WikiArticle.jsx:2169-2179` (component: `components/StatBlockEditor.jsx`) | only for npc/creature entries — see section K below for its full states | WIKI-7 |

## K — StatBlockEditor.jsx (embedded in article edit mode and, via shared pieces, in draft review)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-111 | Stat block editable form: schema/version label, grouped fields per the campaign's linked game system | GM | `components/StatBlockEditor.jsx:220-243,374-409` | only rendered for npc/creature; hidden entirely if the entry type has no schema section and no existing stats | WIKI-7 |
| WK-112 | Field types rendered per schema field definition: int (number, min/max), text (textarea), enum (select with choices), bool (checkbox), list[str]/list[text] (repeatable rows with Add/Remove), plain str (text input) | GM | `components/StatBlockEditor.jsx:79-193` | shared `FieldInput`, also reused by the draft review's stat form (section N) | WIKI-7 |
| WK-113 | Stat block: Visibility select (GM only / Public / Player private) | GM | `components/StatBlockEditor.jsx:411-425` | | WIKI-7 |
| WK-114 | Stat block: Save, with server-side validation errors surfaced inline (client constraints are hints only, `noValidate`) | GM | `components/StatBlockEditor.jsx:255-277,369-373,427` | | WIKI-7 |
| WK-115 | Stat block: Delete (when one exists) | GM | `components/StatBlockEditor.jsx:279-282,429-441` | `confirm("Delete this stat block? This cannot be undone.")` | WIKI-7 |
| WK-116 | Stat block: system-mismatch state (stored for a different/unlinked game system) | GM | `components/StatBlockEditor.jsx:245-248,288-316` | read-only, "Not the campaign's current system" badge, Delete-only action | WIKI-7 |
| WK-117 | Stat block: version-mismatch state (schema has moved on since these stats were saved) | GM | `components/StatBlockEditor.jsx:250-253,320-342` | read-only with "Update to v{n}" to re-open the editor prefilled against the current schema | WIKI-7 |
| WK-118 | Stat block: schema has no section for this entry type but stats exist anyway | GM | `components/StatBlockEditor.jsx:344-366` | read-only projection + Delete, rather than a blank/broken form | WIKI-7 |

## L — entryTypes.js (the 13 entry types, each needing an article variant)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-119 | Entry type: Player Character — pronouns, sidebar fields, character timeline, private notes, owner manager, stat block all apply | member | `entryTypes.js:21,38,55` | the only type with the owner/private-notes/timeline machinery | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-120 | Entry type: NPC — pronouns and stat block apply; eligible for LLM backstory/stat-block generation | member | `entryTypes.js:22,39,56` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-121 | Entry type: Settlement | member | `entryTypes.js:23,40,57` | no pronouns, no stat block | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-122 | Entry type: Country | member | `entryTypes.js:24,41,58` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-123 | Entry type: Geography | member | `entryTypes.js:25,42,59` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-124 | Entry type: Organization | member | `entryTypes.js:26,43,60` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-125 | Entry type: Deity | member | `entryTypes.js:27,44,61` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-126 | Entry type: Business | member | `entryTypes.js:28,45,62` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-127 | Entry type: Historical Event | member | `entryTypes.js:29,46,63` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-128 | Entry type: Artifact | member | `entryTypes.js:30,47,64` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-129 | Entry type: Creature — stat block applies; eligible for LLM backstory/stat-block generation | member | `entryTypes.js:31,48,65` | no pronouns | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-130 | Entry type: Concept | member | `entryTypes.js:32,49,66` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-131 | Entry type: Document | member | `entryTypes.js:33,50,67` | | WIKI-3 + WIKI-7 + WIKI-8 |
| WK-132 | Each type has a distinct colour used for badges and cross-links throughout the wiki | member | `entryTypes.js:53-68` | 13 distinct Tailwind colour sets | WIKI-2 + WIKI-3 |

## M — WikiNewEntry.jsx (new article)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-133 | Page loading / page error states | GM | `pages/WikiNewEntry.jsx:170-184` | plain text, no retry | WIKI-8 |
| WK-134 | Access denied — non-GM | player | `pages/WikiNewEntry.jsx:186-198` | `BlockedState`: "Only the GM can add a new wiki article." + detail about reading/own-character editing, with back links | WIKI-8 |
| WK-135 | Breadcrumb: campaign / Wiki / New article | GM | `pages/WikiNewEntry.jsx:208-225` | | WIKI-8 |
| WK-136 | Page heading + explanatory copy | GM | `pages/WikiNewEntry.jsx:231-236` | | WIKI-8 |
| WK-137 | Entry type select (13 types) | GM | `pages/WikiNewEntry.jsx:242-251` | changing type clears any sidebar-field/timeline drafts already entered | WIKI-8 |
| WK-138 | Name input | GM | `pages/WikiNewEntry.jsx:253-260` | required | WIKI-8 |
| WK-139 | Pronouns input | GM | `pages/WikiNewEntry.jsx:262-272` | npc/player_character only | WIKI-8 |
| WK-140 | Body textarea | GM | `pages/WikiNewEntry.jsx:274-282` | required | WIKI-8 |
| WK-141 | Link-suggestion panel (Apply all / Refresh / per-row Apply / Dismiss) | GM | `pages/WikiNewEntry.jsx:286-338` | identical mechanism to WK-106/107 | WIKI-8 |
| WK-142 | "Check for link suggestions" + note when empty | GM | `pages/WikiNewEntry.jsx:340-355` | | WIKI-8 |
| WK-143 | GM notes textarea | GM | `pages/WikiNewEntry.jsx:358-371` | page already requires GM, so this is always shown in practice | WIKI-8 |
| WK-144 | Private character notes textarea | GM | `pages/WikiNewEntry.jsx:374-387` | only for player_character type | WIKI-8 |
| WK-145 | Structured Sidebar builder: "+ Field" | GM | `pages/WikiNewEntry.jsx:392-405` | player_character only; "No sidebar fields yet." empty state | WIKI-8 |
| WK-146 | Sidebar field row: Label, Value | GM | `pages/WikiNewEntry.jsx:411-427` | | WIKI-8 |
| WK-147 | Sidebar field row: related-entry link, visibility (Public/Player private/GM only), start session, end session, Remove | GM | `pages/WikiNewEntry.jsx:428-478` | GM-only visibility option only offered to GM (always true here) | WIKI-8 |
| WK-148 | Character Timeline builder: "+ Event" | GM | `pages/WikiNewEntry.jsx:484-497` | player_character only; "No timeline events yet." empty state | WIKI-8 |
| WK-149 | Timeline event row: title, related entry, details | GM | `pages/WikiNewEntry.jsx:504-529` | the in-world date column deferred to #126 (D169) | WIKI-8 |
| WK-150 | Timeline event row: source session, source milestone, visibility, effective-from/until sessions, Remove | GM | `pages/WikiNewEntry.jsx:530-590` | | WIKI-8 |
| WK-151 | Create error display | GM | `pages/WikiNewEntry.jsx:598` | | WIKI-8 |
| WK-152 | Cancel link / "Create article" submit, creating state | GM | `pages/WikiNewEntry.jsx:600-614` | on success, navigates straight to the new article | WIKI-8 |
| WK-153 | A `linked_session_id` field is tracked in form state and sent on create, but no control on this page ever sets it | GM | `pages/WikiNewEntry.jsx:57,159` | always submitted as `null`; see Notes for the designer | WIKI-8 |

## N — WikiDraftReview.jsx (draft review)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-154 | Loading / page-error states | GM | `pages/WikiDraftReview.jsx:570-575` | | WIKI-9 |
| WK-155 | Access denied — non-GM | player | `pages/WikiDraftReview.jsx:576-588` | `BlockedState`: "Only the GM can review a wiki draft." + detail, links back to article/wiki/dashboard | WIKI-9 |
| WK-156 | "No draft is in progress for this article" | GM | `pages/WikiDraftReview.jsx:589-602` | with a "← Back to article" link | WIKI-9 |
| WK-157 | "← Back to article" header link | GM | `pages/WikiDraftReview.jsx:627-634` | | WIKI-9 |
| WK-158 | Draft-kind label + heading + blurb, one variant per kind | GM | `pages/WikiDraftReview.jsx:64-122,636-651` | rephrase / merge / expand_backstory / generate_statblock / convert_stats / promote — each promises exactly what its own Approve button does (#385) | WIKI-9 |
| WK-159 | Status banner: generating, not yet stalled | GM | `pages/WikiDraftReview.jsx:1094-1101` | shows iteration number when re-running after feedback | WIKI-9 |
| WK-160 | Status banner: generating, stalled (>3 min with no update) | GM | `pages/WikiDraftReview.jsx:1086-1093,705-716` | "This page has stopped waiting."; offers Check again / reset | WIKI-9 |
| WK-161 | Poll failure shown inline while still retrying | GM | `pages/WikiDraftReview.jsx:372-381,724-728` | distinguishes "still trying, but the last check failed" from silence (#395) | WIKI-9 |
| WK-162 | "Check again" button (after timeout or poll failure) | GM | `pages/WikiDraftReview.jsx:389-403,730-736` | busy label "Checking…" | WIKI-9 |
| WK-163 | "This looks stuck — reset" button | GM | `pages/WikiDraftReview.jsx:555-567,737-747` | a 409 (draft is younger than the backend's 15-minute stale threshold) is shown inline rather than folded into the page error (#416) | WIKI-9 |
| WK-164 | Status banner: failed — generic | GM | `pages/WikiDraftReview.jsx:1127-1136` | shows the raw error, offers edit/retry/discard | WIKI-9 |
| WK-165 | Status banner: failed — "nothing to convert" (convert_stats found no stats in the text) | GM | `pages/WikiDraftReview.jsx:1103-1126` | reframed as an expected outcome, not an LLM failure; steers the GM to "generate from scratch" instead | WIKI-9 |
| WK-166 | Status banner: ready, after ≥1 feedback round | GM | `pages/WikiDraftReview.jsx:1138-1144` | "Draft is ready (iteration N)." | WIKI-9 |
| WK-167 | Action-error banner (approve/iterate/discard/autosave failures) | GM | `pages/WikiDraftReview.jsx:660-664` | | WIKI-9 |
| WK-168 | convert_stats: read-only "Article text (unchanged)" panel, rendered with `[[links]]` | GM | `pages/WikiDraftReview.jsx:666-679` | prose is never touched by this draft kind | WIKI-9 |
| WK-169 | Non-convert_stats: side-by-side "Current article" (read-only) vs "Proposed draft" (editable) | GM | `pages/WikiDraftReview.jsx:681-694` | | WIKI-9 |
| WK-170 | Proposed draft: Title, Pronouns, Body fields | GM | `pages/WikiDraftReview.jsx:751-787` | disabled while status is "failed"; body hint mentions Markdown + `[[Title]]` link syntax | WIKI-9 |
| WK-171 | Autosave indicator for body/title/pronouns/sidebar edits | GM | `pages/WikiDraftReview.jsx:1148-1153,421-462` | idle / dirty / saving / saved; debounced 1s | WIKI-9 |
| WK-172 | Proposed stat block (schema-typed form) — convert_stats or generate_statblock with a structured envelope | GM | `pages/WikiDraftReview.jsx:795-846,1022-1080` | per-field confidence + source annotation for convert_stats (e.g. "high · Defenses line"); own autosave indicator | WIKI-9 |
| WK-173 | convert_stats: "nothing to map" note when the LLM proposed zero stat rows | GM | `pages/WikiDraftReview.jsx:822-827` | invites filling fields manually or discarding | WIKI-9 |
| WK-174 | Read-only stat projection fallback when the schema hasn't loaded | GM | `pages/WikiDraftReview.jsx:847-878` | still shows per-field confidence/source notes | WIKI-9 |
| WK-175 | Proposed stat block — loose-row editor (generate_statblock without a structured envelope) | GM | `pages/WikiDraftReview.jsx:883-940` | per-row Label / Value / Visibility (Public/GM only/Player private); "No stat block rows were generated." empty state; stats default hidden from players | WIKI-9 |
| WK-176 | "Send back to the LLM" — comments textarea + "Send to LLM" | GM | `pages/WikiDraftReview.jsx:942-982` | disabled until non-empty; placeholder text differs for convert_stats vs other kinds; flushes any unsaved inline edits first | WIKI-9 |
| WK-177 | "Discard draft" | GM | `pages/WikiDraftReview.jsx:537-549,987-993` | `confirm("Discard this draft? Any unsaved edits will be lost.")` | WIKI-9 |
| WK-178 | Cancel link (back to article, draft left as-is) | GM | `pages/WikiDraftReview.jsx:994-1000` | | WIKI-9 |
| WK-179 | Approve action, label varies by draft kind | GM | `pages/WikiDraftReview.jsx:494-510,1001-1008` | "Approve and replace article" / "Approve merged article" / "Approve and add to article" / "Approve stat block"; disabled unless status is "ready"; flushes pending edits first | WIKI-9 |

## O — WikiProposals.jsx (suggested wiki updates queue)

| Ref | Feature | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| WK-180 | Loading / page-error states | GM | `pages/WikiProposals.jsx:267-281` | | WIKI-10 |
| WK-181 | Access denied — non-GM | player | `pages/WikiProposals.jsx:283-295` | `BlockedState`: "Suggested wiki updates are reviewed by the GM." + detail | WIKI-10 |
| WK-182 | Breadcrumb: campaign / Wiki / Suggested wiki updates | GM | `pages/WikiProposals.jsx:302-321` | | WIKI-10 |
| WK-183 | Page heading with total-count badge (articles + relationships) | GM | `pages/WikiProposals.jsx:325-332` | | WIKI-10 |
| WK-184 | Explanatory copy, incl. what the "Update" badge means | GM | `pages/WikiProposals.jsx:333-338` | | WIKI-10 |
| WK-185 | "Approved" receipt banner after a direct approve, with a "View article" link | GM | `pages/WikiProposals.jsx:342-352` | replaces the old "row just disappears" behaviour (#385) | WIKI-10 |
| WK-186 | Empty state: "Nothing suggested right now." | GM | `pages/WikiProposals.jsx:354-361` | explains suggestions appear automatically after a session summary | WIKI-10 |
| WK-187 | Suggested Articles section heading + count | GM | `pages/WikiProposals.jsx:364-371` | | WIKI-10 |
| WK-188 | Proposal card: type badge, "Update" badge (if it targets an existing article), title, pronouns | GM | `pages/WikiProposals.jsx:386-395` | | WIKI-10 |
| WK-189 | "Will be merged into {entry}, for you to review before it replaces the article" note | GM | `pages/WikiProposals.jsx:396-411` | only for update-type proposals whose target still exists | WIKI-10 |
| WK-190 | Proposal body preview text | GM | `pages/WikiProposals.jsx:412` | | WIKI-10 |
| WK-191 | "Approve" (new-article proposals) — writes the article directly | GM | `pages/WikiProposals.jsx:219-229,422-430` | | WIKI-10 |
| WK-192 | "Review merge…" (update-type proposals) — routes to the draft-review flow instead of writing directly | GM | `pages/WikiProposals.jsx:235-242,414-421` | distinct button from Approve so a GM isn't surprised the click navigates away | WIKI-9 + WIKI-10 |
| WK-193 | "Edit" a proposal inline before approving | GM | `pages/WikiProposals.jsx:170-195,431-437` | opens `ProposalEditForm`: entry type, name, pronouns, body, Cancel/Save, saving state, inline error | WIKI-10 |
| WK-194 | "Discard" a proposal | GM | `pages/WikiProposals.jsx:244-250,438-444` | `confirm("Discard this suggestion? This cannot be undone.")` | WIKI-10 |
| WK-195 | Per-row error message when an action fails | GM | `pages/WikiProposals.jsx:143-144,203-214,446-448` | shown beside the row that failed, not a global banner or `alert()` | WIKI-10 |
| WK-196 | Only one queue action can run at a time, campaign-wide; a second click while one is in flight is silently dropped | GM | `pages/WikiProposals.jsx:139,204,417,425,433,440` | every button also disables while any row is busy | WIKI-10 |
| WK-197 | Suggested Relationships section heading + count | GM | `pages/WikiProposals.jsx:458-465` | | WIKI-10 |
| WK-198 | Relationship row: from-entry, relation-label chip, to-entry, optional reverse-label note | GM | `pages/WikiProposals.jsx:467-479` | falls back to the raw entry id if the entry can't be found | WIKI-10 |
| WK-199 | Relationship row: Approve / Discard, with per-row error | GM | `pages/WikiProposals.jsx:252-265,480-498` | Discard asks "Discard this suggested relationship?" | WIKI-10 |

## Surfaces found

- CampaignStoryline page (wiki front page) — `pages/CampaignStoryline.jsx`
- CampaignStoryline left category rail (desktop only) — `pages/CampaignStoryline.jsx:291-347`
- CampaignStoryline narrative edit form — `pages/CampaignStoryline.jsx:439-469`
- WikiArticle page, read mode — `pages/WikiArticle.jsx`
- WikiArticle page, edit mode (same route + `/edit`) — `pages/WikiArticle.jsx:1929-2110`
- WikiArticle left category rail (desktop only, includes WikiSearch) — `pages/WikiArticle.jsx:1867-1912`
- WikiArticle header action bar — `pages/WikiArticle.jsx:1765-1849`
- DraftStartModal (rephrase / expand_backstory / generate_statblock) — `pages/WikiArticle.jsx:1162-1209`
- Infobox, including its image editor sub-panel — `pages/WikiArticle.jsx:335-622`
- GmNotesBox — `pages/WikiArticle.jsx:663-732`
- PrivateNotesBox — `pages/WikiArticle.jsx:734-803`
- OwnerManager — `pages/WikiArticle.jsx:805-888`
- RelationshipManager (list + inline add/edit forms) — `pages/WikiArticle.jsx:890-1128`
- Edit History panel — `pages/WikiArticle.jsx:2259-2298`
- Character Timeline section — `pages/WikiArticle.jsx:2181-2221`
- FormatToolbar (edit-mode toolbar) — `pages/WikiArticle.jsx:65-183`
- WikiNewEntry page — `pages/WikiNewEntry.jsx`
- WikiNewEntry Structured Sidebar builder — `pages/WikiNewEntry.jsx:392-482`
- WikiNewEntry Character Timeline builder — `pages/WikiNewEntry.jsx:484-595`
- WikiDraftReview page — `pages/WikiDraftReview.jsx`
- WikiDraftReview status banner — `pages/WikiDraftReview.jsx:1082-1146`
- WikiDraftReview schema-typed stat form (`StatFieldsForm`) — `pages/WikiDraftReview.jsx:1022-1080`
- WikiDraftReview loose stat-row editor — `pages/WikiDraftReview.jsx:883-940`
- WikiDraftReview iteration ("Send back to the LLM") form — `pages/WikiDraftReview.jsx:942-983`
- WikiProposals page — `pages/WikiProposals.jsx`
- WikiProposals inline proposal-edit form (`ProposalEditForm`) — `pages/WikiProposals.jsx:45-113`
- WikiSearch component (input + results dropdown) — `components/WikiSearch.jsx`
- StatBlockEditor component and its four edge-state cards (editable / system-mismatch / version-mismatch / no-section) — `components/StatBlockEditor.jsx`
- BlockedState (shared access-denied/blocked pattern used by WikiNewEntry, WikiDraftReview, WikiProposals, and WikiArticle's generic error path) — `components/BlockedState.jsx`
- AddToShelf control (session picker + add button), as embedded in WikiArticle's header — `components/AddToShelf.jsx`

## NO FIT

None. Every feature found in scope placed under an existing WIKI-*, CAMP-6, or shared (SH-7-style) pattern; nothing required a new surface ID.

## Notes for the designer

- **Search disappears on phone once you're inside an article.** The wiki home page deliberately moved `WikiSearch` into the main column so phones could reach it (`CampaignStoryline.jsx:419-423`, explicit #396 comment); the article page never got the same fix — its only `WikiSearch` instance lives inside the `hidden md:flex` category rail (`WikiArticle.jsx:1867-1871`). A phone user reading an article has no way to search from there; they'd have to go back to the wiki home first.
- **The one `alert()` left in the product** is WikiArticle's article-delete failure path (`WikiArticle.jsx:1594-1602`) — every other action's error (including WikiProposals' own delete/approve/merge, which explicitly moved off `alert()` per its #385 comment) surfaces inline instead. Worth deciding whether the redesign standardises this too.
- **Deletes here use a plain `confirm()`, never a typed-name confirmation** — article delete, relationship delete, image remove, discard draft, discard proposal all use the same one-click browser confirm, unlike the typed-name pattern used elsewhere in the app for destructive actions (SH-7). Some of these are effectively irreversible (article delete has no history-based undo once gone).
- **Primary character owners, not just the GM, can open History and Restore a version** (`WikiArticle.jsx:1798,2259`) — but the same owners are explicitly locked out of Draft Review, which is GM-only (`WikiDraftReview.jsx:576-588`). Worth deciding if that split access should carry into the redesign's History/More-menu tabs.
- **`linked_session_id` is dead on WikiNewEntry.** It's tracked in form state and included in the create payload (`WikiNewEntry.jsx:57,159`) but no control on the page ever sets it — always submitted `null`. Either a removed feature or a missing input.
- **WikiNewEntry's "related entry" pickers can silently exclude an unrelated existing entry.** `playerCharacterOptions` filters by `e.title !== form.title` (`WikiNewEntry.jsx:200-202`) rather than by id (there is no id yet, since the entry doesn't exist) — if the new article's working title happens to match an existing entry's title, that existing entry vanishes from every related-entry/session-link dropdown on the page until the title is changed.
- **The sidebar's open/closed category state is shared via `sessionStorage["wikiSidebarOpen"]` between the wiki home and every article page** — collapsing "NPCs" on one carries to the other, which is probably intended but easy to lose track of when mocking the two as separate screens.
- **"Append chapter" and "Full regenerate" are both gated on the exact same condition** (`hasGeneratableSessions`) but only "Full regenerate" asks for confirmation, since only it is destructive — Append is purely additive (`CampaignStoryline.jsx:390-412`, explicit #395 comment). Keep the asymmetry; don't let a redesign add a confirm to Append "for consistency."
- **Draft-review polling gives up after 3 minutes** and requires an explicit "Check again" click afterward, plus a separate "This looks stuck — reset" action that the backend itself refuses (409) for the first 15 minutes of a draft's life (#416). Both timeouts should be represented distinctly in any mockup of the generating state.
- **A GM sees three separate LLM entry points from one article's header** — Rephrase, Generate backstory, Generate stat block — each opening the same modal shell with different copy, and each is hidden the moment any one draft exists for that article (only one draft in flight per article at a time).
- **`convert_stats` reuses the whole draft-review UI but suppresses half of it**: the side-by-side body diff is replaced by a single read-only "unchanged" panel, and its failure state has a bespoke "nothing to convert" framing matched against a hardcoded backend error string (`WikiDraftReview.jsx:1109-1111`) rather than a status code — fragile, but also a real UX case (empty mapping is not an LLM failure) worth preserving in the redesign.
- **Every "type" concept in the wiki (labels, plural labels, colours, iteration order) now comes from one file, `entryTypes.js`** — a 14th entry type is genuinely a one-file change today; keep that property if the redesign still enumerates all 13 as `<option>`/chip lists per screen.
- **The suggestions "approve" experience differs by whether the target already exists**: a brand-new suggested article approves immediately and drops a receipt; a suggested update to an existing article instead opens the full draft-review flow, navigating the GM away from the queue entirely. Both are one click from the same list — a redesign should make that branch obvious before the click, not just after (the button text is the only signal today: "Approve" vs. "Review merge…").
- **Stat-block field rendering (`FieldInput`) is shared verbatim between the persisted article editor (`StatBlockEditor.jsx`) and the in-progress draft reviewer (`WikiDraftReview.jsx`'s `StatFieldsForm`)** — same six input types, same visibility selector — so a mockup of one's field-level behaviour should hold for the other.
- **The wiki's only two "busy/locked" patterns are inconsistent**: WikiProposals locks the *entire page* to one action at a time (any button disables while any row is busy), while WikiArticle/WikiDraftReview lock only the specific control in flight. Worth a deliberate choice rather than inheriting both.
