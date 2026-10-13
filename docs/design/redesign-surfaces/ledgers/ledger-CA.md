# Ledger CA: campaign page and satellites

Scope read:
- `webapp/frontend/src/pages/CampaignDetail.jsx` (3781 lines) — full
- `webapp/frontend/src/pages/CampaignHighlights.jsx` (157 lines) — full
- `webapp/frontend/src/pages/CampaignAnalytics.jsx` (260 lines) — full
- `webapp/frontend/src/components/CampaignOwnership.jsx` (256 lines) — full
- `webapp/frontend/src/components/InvitePanel.jsx` (383 lines) — full
- `webapp/frontend/src/components/CampaignAiSettings.jsx` (480 lines) — full
- `webapp/frontend/src/components/FirstRunChecklist.jsx` (166 lines) — full
- `webapp/frontend/src/components/LootLedger.jsx` (792 lines) — full
- `webapp/frontend/src/components/QuestLog.jsx` (139 lines) — full
- `webapp/frontend/src/components/SeriesManager.jsx` (362 lines) — full
- `webapp/frontend/src/components/TitleSuggestions.jsx` (115 lines) — full
- `webapp/frontend/src/components/DateTimePicker.jsx` (95 lines) — full
- `webapp/frontend/src/components/GameSystemSelect.jsx` (74 lines) — full
- `webapp/frontend/src/components/VotingGrid.jsx` (320 lines) — full (actually rendered from `SessionDetail.jsx`; included per scope note "as used when proposing times for a new session")
- `webapp/frontend/src/components/ContentPacks.jsx` (859 lines) — full, campaign-scope rows only; admin/instance-scope rows belong to another sweep

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| CA-001 | "← Campaigns" breadcrumb link back to dashboard | member | `CampaignDetail.jsx:1539` | | SH-1 |
| CA-002 | Page title shows campaign name in header | member | `CampaignDetail.jsx:1543` | | SH-1 |
| CA-003 | Generic inline action-error banner at top of main content | member | `CampaignDetail.jsx:1548-1552` | reused by ~15 different handlers across the page; message is `e.message` verbatim | SH-7 + CAMP-8 |
| CA-004 | "Erasure queued — it runs in the background…" success banner | GM | `CampaignDetail.jsx:1554-1558` | clears only when a new erase-member flow is opened, not on a timer | CAMP-8 |
| CA-005 | "This campaign has no GM." banner, names the fix ("Make GM" beside a member) | owner | `CampaignOwnership.jsx:86-99` | shown only when `hasGm` is false | SH-8 + CAMP-11 |
| CA-006 | Ownership-offer-received banner: who offered, what ownership does/doesn't change, expiry date, Accept/Decline | member (offer recipient) | `CampaignOwnership.jsx:101-139` | busy state disables both buttons while the request is in flight | SH-8 + CAMP-11 |
| CA-007 | Ownership-offer-pending banner for the current owner: recipient name, expiry, "Cancel offer" | owner | `CampaignOwnership.jsx:141-163` | | SH-8 + CAMP-11 |
| CA-008 | "Discord notifications are failing" banner: message, last-attempt timestamp, channel ID, "Fix the channel ID" button (GM) | member (banner) / GM (button) | `CampaignDetail.jsx:1577-1611` | shown only when `discord_delivery_status.state === "failing"`; visible to every member, not just GM | SH-8 + CAMP-12 |
| CA-009 | "Archived campaign" banner: explains hidden-from-active-list + history retained + reminders stopped; names who can restore when the viewer can't; archived-at timestamp; "Restore Campaign" button | member (banner) / owner or admin (button) | `CampaignDetail.jsx:1613-1648` | busy "Restoring..." | SH-8 + CAMP-17 |
| CA-010 | "Getting this campaign going" first-run checklist card with remaining-item count | GM | `FirstRunChecklist.jsx:99-127` | hidden once dismissed or all 4 done; never rendered on an archived campaign; keyed per campaign so switching campaigns resets dismissal | CAMP-1 |
| CA-011 | Checklist item "Set the campaign's timezone" + "Set timezone" action (opens Edit form, scrolls/focuses the timezone select) | GM | `FirstRunChecklist.jsx:46-51`; `CampaignDetail.jsx:807-809` | done when `campaign.timezone` is set | CAMP-1 + CAMP-9 |
| CA-012 | Checklist item "Invite your players" + "Get the invite link" action (opens the invite panel, scrolls to it) | GM | `FirstRunChecklist.jsx:52-58`; `CampaignDetail.jsx:810-812` | done when member count > 1 | CAMP-1 + CAMP-8 + CAMP-10 |
| CA-013 | Checklist item "Connect Discord" + "Connect Discord" action (opens Edit form, scrolls/focuses the channel-ID field) | GM | `FirstRunChecklist.jsx:59-65`; `CampaignDetail.jsx:813-814` | done when either `guild_id` or `notification_channel_id` is set | CAMP-1 + CAMP-12 |
| CA-014 | Checklist item "Schedule your first session" + "New session" action (opens the new-session form, scrolls to it) | GM | `FirstRunChecklist.jsx:66-72`; `CampaignDetail.jsx:815-819` | done when session count > 0 | CAMP-1 + CAMP-2 + CAMP-3 |
| CA-015 | Dismiss the checklist, per campaign, per device (localStorage) | GM | `FirstRunChecklist.jsx:90-97` | silently fails to persist under private-browsing/quota — reappears next visit with no error shown | CAMP-1 |
| CA-016 | Campaign name heading | member | `CampaignDetail.jsx:1677` | | CAMP-9 |
| CA-017 | Game-system text with a "Linked" badge when tied to the registry | member | `CampaignDetail.jsx:1678-1687` | hidden entirely when `game_system` is blank | CAMP-9 |
| CA-018 | Game-system registry-match nudge: "This campaign's system looks like **X** — link it?" with Link it / Dismiss | GM | `CampaignDetail.jsx:1688-1712` | dismissal persists per campaign in localStorage; only shown while unlinked, non-blank, and matching a registry system/alias | CAMP-9 |
| CA-019 | Campaign description display | member | `CampaignDetail.jsx:1713-1715` | hidden when blank | CAMP-9 |
| CA-020 | "Analytics" link | member | `CampaignDetail.jsx:1717-1722` | | CAMP-7 |
| CA-021 | "Edit" button opens the campaign edit form | GM | `CampaignDetail.jsx:1723-1730` | | CAMP-9 |
| CA-022 | "Export" button downloads the campaign | GM | `CampaignDetail.jsx:1731-1737` | busy "Exporting…" | CAMP-17 |
| CA-023 | "Archive" button, `confirm('Archive "X"? It will move out of the default active dashboard list.')` | owner | `CampaignDetail.jsx:1744-1752,1065-1076` | busy "Archiving..."; hidden once already archived | CAMP-17 |
| CA-024 | "Delete" button opens the delete-campaign modal | owner | `CampaignDetail.jsx:1753-1758` | | CAMP-17 |
| CA-025 | "Members (N)" heading | member | `CampaignDetail.jsx:1766-1768` | | CAMP-8 |
| CA-026 | "Invite players" / "Hide invite" toggle | GM or owner | `CampaignDetail.jsx:1775-1783` | | CAMP-8 + CAMP-10 |
| CA-027 | "+ Add" member button toggles the inline search box (`aria-label="Add a member"`) | GM or owner | `CampaignDetail.jsx:1784-1794` | | CAMP-8 |
| CA-028 | "Leave" campaign, `confirm('Leave "X"? You will need a new invite code to rejoin.')` | member, not the owner | `CampaignDetail.jsx:1797-1804,1250-1258` | hidden for the owner — the owner must transfer first | CAMP-8 |
| CA-029 | "Transfer ownership…" control, collapsed to a button, expands to a form | owner | `CampaignOwnership.jsx:168-256` | hidden while an offer is already pending (cancel it at the top-of-page notice instead); disabled with tooltip "Add another member first" when there is no other member | CAMP-8 + CAMP-11 |
| CA-030 | Transfer-ownership form: choose a member, explanatory copy on what changes, "Offer ownership" submit | owner | `CampaignOwnership.jsx:209-253` | busy "Offering…" | CAMP-11 |
| CA-031 | Invite panel embedded in the member list header when expanded | GM or owner | `CampaignDetail.jsx:1820-1828`; `InvitePanel.jsx:337-383` | | CAMP-8 + CAMP-10 |
| CA-032 | "Waiting for approval (N)" list: display name, invite label used ("via X"), Approve / Decline | GM or owner | `CampaignDetail.jsx:1830-1867,1090-1107` | busy state disables both buttons per row; not counted among members until approved | CAMP-8 + CAMP-10 |
| CA-033 | Add-member-by-name search: query box, loading state, clickable result rows that add the person immediately (no invite/approval step) | GM or owner | `CampaignDetail.jsx:1869-1918,1181-1205` | "No account found" fallback message + an embedded compact invite-link panel when the search comes up empty | CAMP-8 |
| CA-034 | Member role pill (GM / Player) | member | `CampaignDetail.jsx:1930-1935` | | CAMP-8 |
| CA-035 | Owner badge (`data-testid="owner-badge"`) next to the owning member | member | `CampaignDetail.jsx:1936-1943` | | CAMP-8 + CAMP-11 |
| CA-036 | Member display name, "(you)" marker for the signed-in user | member | `CampaignDetail.jsx:1944-1947` | | CAMP-8 |
| CA-037 | Sole-character line: name (linked to its wiki article when resolvable, else plain text), pronouns, "also heard as" aliases, Sheet link | member | `CampaignDetail.jsx:1952-1984` | | CAMP-8 + WIKI-3 |
| CA-038 | Multiple-characters list per member (#330): Active badge, name (linked/plain), pronouns, heard-as, Sheet link, per-row "Make active" / "Edit" | GM or char-owner | `CampaignDetail.jsx:1986-2060` | inactive characters rendered dimmed | CAMP-8 |
| CA-039 | "Edit character" / "+ Add character" buttons for the sole-character case | GM or char-owner | `CampaignDetail.jsx:2064-2081` | | CAMP-8 |
| CA-040 | "Make GM" / "Remove GM" toggle, `confirm()` naming the member and the change | owner | `CampaignDetail.jsx:2083-2091,1111-1128` | busy state disables the button; role choice includes the owner's own row | CAMP-8 + CAMP-11 |
| CA-041 | "Erase recordings" per-member link, opens the erase modal | GM | `CampaignDetail.jsx:2092-2099` | hidden for the signed-in user's own row | CAMP-8 |
| CA-042 | "Remove" member, `confirm('Remove X from this campaign?')` | GM or owner, per rule below | `CampaignDetail.jsx:2100-2107,1133-1147` | nobody may remove themselves or the owner; a GM may not remove another GM (owner-only) | CAMP-8 |
| CA-043 | Inline character add/edit form: name, pronouns, "also heard as" comma list with explanatory helper text (#579) | member or GM | `CampaignDetail.jsx:2112-2139` | | CAMP-8 |
| CA-044 | Character sheet URL + notes fields, shown only when the acting user is the character's own player | char-owner | `CampaignDetail.jsx:2140-2160` | hidden entirely when a GM is editing someone else's character | CAMP-8 |
| CA-045 | GM-only wiki-link selector when editing someone else's *existing* character: "Create or auto-match from name" or pick a player-character entry; picking one pre-fills name/pronouns from that entry | GM | `CampaignDetail.jsx:2161-2175,909-919` | only rendered for an existing character belonging to another member | CAMP-8 + WIKI-3 |
| CA-046 | Save / Cancel / "Delete character" buttons on the inline form; delete has its own `confirm('Delete X? This also drops its wiki link.')` | member or GM | `CampaignDetail.jsx:2176-2206,1005-1033` | busy "Saving…" / deleting shows "…" | CAMP-8 |
| CA-047 | "Imported Member Stubs (N)" panel for members still needing account assignment after an import | GM | `CampaignDetail.jsx:2213-2323` | only rendered when unlinked stubs exist | CAMP-8 |
| CA-048 | Stub row: display name, role pill, linked character name/pronouns (wiki link if resolvable) | GM | `CampaignDetail.jsx:2226-2253` | | CAMP-8 |
| CA-049 | Stub row: "\<role\> owner of \<lore entry\>" badges for imported ownership assignments | GM | `CampaignDetail.jsx:2254-2265` | | CAMP-8 + WIKI-3 |
| CA-050 | "Assign to account" inline search + result list per stub, replaces the stub with a real member | GM | `CampaignDetail.jsx:2267-2317,1234-1248` | "No available users found." empty state; Cancel | CAMP-8 |
| CA-051 | Edit-campaign form: name field (required) | GM | `CampaignDetail.jsx:2330-2336` | | CAMP-9 |
| CA-052 | Game-system control: registry select + free-text fallback, with a "Linked" indicator | GM | `CampaignDetail.jsx:2337-2346`; `GameSystemSelect.jsx:21-73` | loading state; "No registry systems available — use free text." | CAMP-9 |
| CA-053 | Description textarea | GM | `CampaignDetail.jsx:2347-2353` | | CAMP-9 |
| CA-054 | Discord webhook URL field | GM | `CampaignDetail.jsx:2358-2373` | editing it clears any prior webhook test result | CAMP-12 |
| CA-055 | "Test webhook" button + verdict (sent / failed with reason) | GM | `CampaignDetail.jsx:2364-2372,254-280` | busy "Sending…" | CAMP-12 |
| CA-056 | Discord Server/Guild ID field, with "leave blank to use webhook only" helper | GM | `CampaignDetail.jsx:2374-2383` | | CAMP-12 |
| CA-057 | Bot notification channel-ID field with 17–20-digit format validation | GM | `CampaignDetail.jsx:2384-2417,745-748` | inline error "A channel ID is 17–20 digits and nothing else."; otherwise shows Discord dev-mode copy instructions | CAMP-12 |
| CA-058 | "Test channel" button + verdict; a passing/failing channel test also re-reads and updates the campaign's Discord delivery status | GM | `CampaignDetail.jsx:2408-2416,756-778` | busy "Sending…" | CAMP-12 |
| CA-059 | Campaign timezone select (full IANA list, or curated fallback on older runtimes) | GM | `CampaignDetail.jsx:2419-2436,80-93` | warns "No campaign timezone set…" while blank | CAMP-9 |
| CA-060 | Reminders list (up to 4): amount + unit (minutes/hours/days) + remove, "+ Add reminder" | GM | `CampaignDetail.jsx:2438-2464` | label changes to "+ Optional fourth reminder" at 3 already set | CAMP-9 + CAMP-12 |
| CA-061 | Vote-notification mode buttons: Disabled / On each vote / When all voted | GM | `CampaignDetail.jsx:2466-2478` | | CAMP-12 |
| CA-062 | Auto-close voting after N hours field, blank = never | GM | `CampaignDetail.jsx:2479-2487` | | CAMP-3 + CAMP-9 |
| CA-063 | Minimum players (quorum) field, with helper text on its purpose | GM | `CampaignDetail.jsx:2488-2499` | blank disables the at-risk warning | CAMP-3 + CAMP-9 |
| CA-064 | "Send post-session recap emails" toggle | GM | `CampaignDetail.jsx:2500-2511` | helper notes it also requires per-user opt-in | CAMP-13 |
| CA-065 | "Auto-generate session journal entries" toggle | GM | `CampaignDetail.jsx:2512-2523` | helper notes it needs bot + LLM configured | CAMP-13 |
| CA-066 | "Players can add loot/XP entries" toggle | GM | `CampaignDetail.jsx:2524-2535` | governs write access shown in the Loot & XP panel | CAMP-13 + WIKI-12 |
| CA-067 | Max quotes kept per session (0–20) field | GM | `CampaignDetail.jsx:2536-2547` | | CAMP-13 + CAMP-5 |
| CA-068 | "Include a quote in the Discord recap" toggle | GM | `CampaignDetail.jsx:2548-2559` | | CAMP-13 + CAMP-5 + CAMP-12 |
| CA-069 | "'Previously on…' recap in reminders" toggle | GM | `CampaignDetail.jsx:2560-2571` | note: skipped automatically until a session has been approved | CAMP-13 |
| CA-070 | Attendance auto-fill select: Propose for review / Apply automatically / Off | GM | `CampaignDetail.jsx:2572-2587` | "Apply automatically" never overwrites manually-set attendance | CAMP-13 |
| CA-071 | Spoken-language (transcription) select, "Detect automatically" default | GM | `CampaignDetail.jsx:2588-2604` | explains detection can be wrong for brief sessions | CAMP-13 |
| CA-072 | Campaign story narrative-style free-text field with a datalist of five presets | GM | `CampaignDetail.jsx:2605-2621` | presets: epic fantasy prose, neutral chronicle, in-world historian, bardic tale, newspaper report | CAMP-6 + CAMP-13 |
| CA-073 | Audio-retention override: mode select (instance default / trash after processing / retain N days / retain indefinitely) + days field | GM | `CampaignDetail.jsx:2622-2646` | | CAMP-13 |
| CA-074 | Transcript-retention override: mode select (instance default / retain indefinitely / retain N months) + months field | GM | `CampaignDetail.jsx:2647-2667` | | CAMP-13 |
| CA-075 | Edit-form Save / Cancel, inline error | GM | `CampaignDetail.jsx:2669-2676` | busy "Saving…" | CAMP-9 |
| CA-076 | "AI providers for this campaign" panel, rendered only when the instance allows per-campaign overrides (#128) | GM | `CampaignDetail.jsx:2680-2682`; `CampaignAiSettings.jsx:109-150,217-237` | not a disabled panel — absent entirely when the instance switch is off; loading state "Loading AI settings…" | CAMP-13 |
| CA-077 | LLM section "Using instance default" / "This campaign's own" status pill | GM | `CampaignAiSettings.jsx:73-83,245-248` | | CAMP-13 |
| CA-078 | LLM endpoint URL field, clearing reverts to the instance default | GM | `CampaignAiSettings.jsx:250-264` | | CAMP-13 |
| CA-079 | LLM API key field (password, never redisplayed; "a key is set" note) + "Remove the stored LLM key" | GM | `CampaignAiSettings.jsx:266-292` | | CAMP-13 |
| CA-080 | LLM provider select ("Detect from the URL" or an explicit choice) | GM | `CampaignAiSettings.jsx:294-315` | | CAMP-13 |
| CA-081 | LLM model field | GM | `CampaignAiSettings.jsx:317-328` | | CAMP-13 |
| CA-082 | LLM context-window (tokens) field, with llama.cpp `--ctx-size`/`--parallel` guidance | GM | `CampaignAiSettings.jsx:330-347` | | CAMP-13 |
| CA-083 | "Test LLM connection" button + verdict (reachable + ms, error, provider, capability-gap count) | GM | `CampaignAiSettings.jsx:348-360,85-107` | hidden while using the instance default | CAMP-13 |
| CA-084 | ASR section "Using instance default" / "own" status pill | GM | `CampaignAiSettings.jsx:364-368` | | CAMP-13 |
| CA-085 | ASR endpoint URL field, with a warning that audio is uploaded there | GM | `CampaignAiSettings.jsx:369-385` | | CAMP-13 |
| CA-086 | ASR API key field + "Remove the stored transcription key" | GM | `CampaignAiSettings.jsx:386-413` | | CAMP-13 |
| CA-087 | ASR provider select | GM | `CampaignAiSettings.jsx:414-431` | | CAMP-13 |
| CA-088 | ASR model field | GM | `CampaignAiSettings.jsx:432-444` | | CAMP-13 |
| CA-089 | "Test transcription connection" button + verdict | GM | `CampaignAiSettings.jsx:445-457` | | CAMP-13 |
| CA-090 | "Clear all and use instance defaults" (drops endpoints and keys for both sides) | GM | `CampaignAiSettings.jsx:460-468,182-198` | | CAMP-13 |
| CA-091 | "Save AI settings" submit, success/error banners | GM | `CampaignAiSettings.jsx:469-476,154-180` | busy "Saving…" | CAMP-13 |
| CA-092 | "Session Search" panel heading + "Clear" (once results are shown) | member | `CampaignDetail.jsx:2684-2703` | | CAMP-2 |
| CA-093 | Search input, minimum 2 characters, placeholder "Search summaries" | member | `CampaignDetail.jsx:2704-2712` | | CAMP-2 |
| CA-094 | "Include transcripts" checkbox (GM) vs. "Summaries only" label (player) | GM / player | `CampaignDetail.jsx:2713-2726` | | CAMP-2 |
| CA-095 | Search submit, disabled under 2 characters | member | `CampaignDetail.jsx:2727-2734` | busy "Searching..." | CAMP-2 |
| CA-096 | Result rows: session title, occurred date, highlighted match snippet, link to the session | member | `CampaignDetail.jsx:2739-2763,167-188` | | CAMP-2 + SESS-3 |
| CA-097 | "No matching sessions." empty state after a completed search | member | `CampaignDetail.jsx:2764-2766` | | CAMP-2 |
| CA-098 | Search error message | member | `CampaignDetail.jsx:2736-2738` | | CAMP-2 |
| CA-099 | "Stat conversion" panel: explains step 1 (link a system, done) and step 2 (convert an entry), rendered only once a system is linked | GM | `CampaignDetail.jsx:2769-2782` | | CAMP-9 + WIKI-6 |
| CA-100 | Convert-queue list: entry-type badge, title, "Convert" button per row | GM | `CampaignDetail.jsx:2789-2810` | loading "Loading…"; empty "No entries need conversion."; error message; per-row busy "Starting…" | CAMP-9 + WIKI-6 |
| CA-101 | "Convert" starts a `convert_stats` draft and navigates to its review page | GM | `CampaignDetail.jsx:859-869` | | CAMP-9 + WIKI-9 |
| CA-102 | Content packs panel — campaign scope heading + description ("this campaign only… GM-only by default") | GM | `CampaignDetail.jsx:2814-2827`; `ContentPacks.jsx:462-479` | | CAMP-15 (campaign scope) |
| CA-103 | Pack row: name, version, system/format/record counts, status badge (Active/Importing/Failed/Disabled) | GM | `ContentPacks.jsx:497-522` | loading; empty "No content packs yet." | CAMP-15 (campaign scope) |
| CA-104 | Pack status-detail text (failure or disable reason) | GM | `ContentPacks.jsx:524-530` | red for failed, amber otherwise | CAMP-15 (campaign scope) |
| CA-105 | Importing-pack elapsed timer, background import polled every 3s | GM | `ContentPacks.jsx:532-538,66-67,307-329` | | CAMP-15 (campaign scope) |
| CA-106 | Licence line: name + "terms" link + collapsible notice text; "No licence declared — nothing…can be exported" when absent | GM | `ContentPacks.jsx:134-167` | | CAMP-15 (campaign scope) |
| CA-107 | "Imported by \<name\>, \<date\>" line, using the campaign's own member-name map | GM | `ContentPacks.jsx:542-545`; `CampaignDetail.jsx:330-333` | | CAMP-15 (campaign scope) |
| CA-108 | "Export" pack (direct download link, not a fetch) | GM | `ContentPacks.jsx:571-577` | | CAMP-15 (campaign scope) |
| CA-109 | "Remove" pack, `confirm()` naming the record count | GM | `ContentPacks.jsx:578-585,442-452` | | CAMP-15 (campaign scope) |
| CA-110 | "Disable" / "Enable" pack — admin-gated even inside the campaign-scoped view; a GM without instance-admin never sees these | admin | `ContentPacks.jsx:548-570` | shared row — campaign scope; the disable/enable action itself is identical to the admin-scope one | CAMP-15 (campaign scope) + ADMIN-11 |
| CA-111 | Disable-pack inline reason form, required, "Recorded in the audit log" | admin | `ContentPacks.jsx:588-621` | | CAMP-15 (campaign scope) |
| CA-112 | Import form: source radio (From a file / From a URL) | GM | `ContentPacks.jsx:654-677` | | CAMP-15 (campaign scope) |
| CA-113 | File picker (source = file) | GM | `ContentPacks.jsx:682-699` | | CAMP-15 (campaign scope) |
| CA-114 | Pack URL field (source = url), with server-side fetch constraints noted (http(s), 50 MiB, JSON/zip) | GM | `ContentPacks.jsx:700-718` | | CAMP-15 (campaign scope) |
| CA-115 | "Game system for this pack" select | GM | `ContentPacks.jsx:720-741` | | CAMP-15 (campaign scope) |
| CA-116 | Format select ("Detect" or explicit) | GM | `ContentPacks.jsx:742-759` | | CAMP-15 (campaign scope) |
| CA-117 | "Records visible to" select — Default (GM only) / Everyone in the campaign / GM only | GM | `ContentPacks.jsx:760-774` | campaign-scope default text differs from instance-scope's "Default (members)" | CAMP-15 (campaign scope) |
| CA-118 | Affirmation box: server-fetched legal text (never hard-coded) + versioned "I affirm…" checkbox | GM | `ContentPacks.jsx:169-205,777-784` | "Loading the affirmation…" state; on a 422 (wording changed), re-arms with the fresh text and an amber "changed" note instead of asking for a reload | CAMP-15 (campaign scope) |
| CA-119 | Import submit + outcome banner (imported immediately, or "is importing in the background") + warnings list | GM | `ContentPacks.jsx:365-397,631-652,788-794` | busy "Importing…" | CAMP-15 (campaign scope) |
| CA-120 | Import error message, including the affirmation-changed case | GM | `ContentPacks.jsx:353-363,786` | | CAMP-15 (campaign scope) |
| CA-121 | Starter packs section is never rendered in campaign scope (instance-only) | GM | `ContentPacks.jsx:216,798` (`!isCampaign` guard) | absence noted so a mockup doesn't accidentally add it to the campaign page | ADMIN-11 (out of campaign scope) |
| CA-122 | Session tabs: Upcoming / Completed / Cancelled with live counts; Cancelled tab itself is GM-only | member (Cancelled: GM) | `CampaignDetail.jsx:2839-2850` | | CAMP-2 |
| CA-123 | "+ New Session" / "Cancel" toggle | GM | `CampaignDetail.jsx:2852-2859` | | CAMP-2 + CAMP-3 |
| CA-124 | "Recurring series created — sessions will appear automatically." success banner | GM | `CampaignDetail.jsx:2863-2867` | | CAMP-3 + CAMP-4 |
| CA-125 | New-session form: Title field ("Title template" label when recurring) | GM | `CampaignDetail.jsx:2876-2881` | | CAMP-3 |
| CA-126 | Title-suggestion chips, clickable to fill the title field, with a tooltip description | GM / member | `CampaignDetail.jsx:2883-2888`; `TitleSuggestions.jsx:70-82` | hidden entirely for a non-GM when there are no suggestions and no error | CAMP-3 |
| CA-127 | Title-suggestions load failure + retry (distinct from "no suggestions yet") | GM / member | `TitleSuggestions.jsx:29-48,83-88` | | CAMP-3 |
| CA-128 | "↻ Regenerate" title suggestions (GM) + "Generating… check back in a moment." hint + manual "Refresh" | GM | `TitleSuggestions.jsx:50-66,89-112` | busy "Requesting…"; a regenerate failure shows the error text in place of the hint | CAMP-3 |
| CA-129 | Description textarea, hidden while making a recurring series | GM | `CampaignDetail.jsx:2890-2897` | | CAMP-3 |
| CA-130 | Scheduling-mode buttons: Vote (2–5 slots) / Direct / Tentative | GM | `CampaignDetail.jsx:2899-2914` | switching away from Direct clears the recurring flag | CAMP-3 |
| CA-131 | "Make this a recurring series" checkbox, Direct mode only | GM | `CampaignDetail.jsx:2915-2925` | | CAMP-3 + CAMP-4 |
| CA-132 | Proposed-time picker(s), labelled with campaign timezone or "your device's timezone" fallback | GM | `CampaignDetail.jsx:2926-2949` | vote mode: 2–5 slots with add/remove; direct/tentative: exactly one | CAMP-3 |
| CA-133 | Per-slot standing-availability conflict hint ("⚠ N unavailable", tooltip names) while proposing times | GM | `CampaignDetail.jsx:2940-2947,656-689` | only in vote mode, not while making a series | CAMP-3 |
| CA-134 | "+ Add time slot" (up to 5) | GM | `CampaignDetail.jsx:2950-2952` | | CAMP-3 |
| CA-135 | Recurring-series cadence buttons: Weekly / Every other week / Monthly (same weekday) | GM | `CampaignDetail.jsx:2960-2973` | | CAMP-4 |
| CA-136 | Recurring-series weekday select | GM | `CampaignDetail.jsx:2976-2986` | | CAMP-4 |
| CA-137 | Recurring-series time-of-day field, campaign-zone wall clock, no conversion | GM | `CampaignDetail.jsx:2989-3001`; `SeriesManager.jsx:1-9` | | CAMP-4 |
| CA-138 | Recurring-series duration (minutes) field | GM | `CampaignDetail.jsx:3003-3012` | | CAMP-4 |
| CA-139 | Recurring-series start-date field | GM | `CampaignDetail.jsx:3014-3023` | | CAMP-4 |
| CA-140 | Recurring-series end condition: Open-ended / On a date / After N occurrences, with the matching date/count field | GM | `CampaignDetail.jsx:3024-3053` | | CAMP-4 |
| CA-141 | New-session/series form error message | GM | `CampaignDetail.jsx:3056` | | CAMP-3 |
| CA-142 | Form Cancel / Create (Session or Series) submit | GM | `CampaignDetail.jsx:3057-3063` | busy "Creating…" | CAMP-3 + CAMP-4 |
| CA-143 | Session-list empty state, wording differs by tab and by GM/player | member | `CampaignDetail.jsx:3071-3079` | | CAMP-2 |
| CA-144 | Session row: title, confirmed time (or scheduling-mode label if not yet confirmed), status badge | member | `CampaignDetail.jsx:3084-3099,95-107` | status styling per proposed/confirmed/in_progress/completed/cancelled | CAMP-2 + SESS-1/2/3/4/5 |
| CA-145 | Per-row "Prep" link (Upcoming tab, GM), carries the specific session into Prep | GM | `CampaignDetail.jsx:3104-3116` | named per row for a11y/tests, distinct from the campaign-wide Prep link | CAMP-2 + PREP-1 |
| CA-146 | Per-row "End session" for an in-progress session, `confirm('Mark this session as completed?')` | GM | `CampaignDetail.jsx:3117-3125,1405-1413` | | CAMP-2 + SESS-2 |
| CA-147 | Completed-row "Undo complete" (reopen), `confirm('Undo completion and reopen this session?')` | GM | `CampaignDetail.jsx:3126-3134,1417-1425` | | CAMP-2 + SESS-3 |
| CA-148 | Cancelled-row "Reuse" — pre-fills a new session's title/description from the cancelled one and opens the form | GM | `CampaignDetail.jsx:3137-3143,1393-1403` | scrolls to top | CAMP-2 + CAMP-3 |
| CA-149 | Cancelled-row "Merge notes" — opens the merge-notes modal | GM | `CampaignDetail.jsx:3144-3150,1460-1475` | | CAMP-2 + SESS-5 + SESS-7 |
| CA-150 | Cancelled-row "Reinstate", `confirm('Reinstate this cancelled session?')` | GM | `CampaignDetail.jsx:3151-3157,1427-1435` | | CAMP-2 + SESS-5 |
| CA-151 | "Load more (N of Total)" session-list pagination | member | `CampaignDetail.jsx:3165-3176,1510-1521` | busy "Loading…" | CAMP-2 |
| CA-152 | "Recurring Series" panel — GM-only, absent entirely for a player | GM | `CampaignDetail.jsx:3181`; `SeriesManager.jsx:71-101` | loading "Loading recurring series…"; empty state with a hint pointing at the new-session checkbox | CAMP-4 |
| CA-153 | Series summary line: cadence, weekday, time, duration, end condition, inactive badge, title template | GM | `SeriesManager.jsx:41-51,187-203` | | CAMP-4 |
| CA-154 | Series "Edit": time, duration, end mode (+ date/count), and an "Apply to" scope (future-unmaterialized vs. future-all-unmodified) with explanatory copy | GM | `SeriesManager.jsx:204-322` | busy "Saving…" | CAMP-4 |
| CA-155 | Series "Deactivate" with an "Also cancel upcoming sessions" checkbox, two-step confirm | GM | `SeriesManager.jsx:144-165,324-356` | busy "Deactivating…" | CAMP-4 |
| CA-156 | "Quests" panel, player-visible, rendered even at zero ("No quests yet.") | member | `CampaignDetail.jsx:3184`; `QuestLog.jsx:69-98` | silently renders nothing on a load error (no error banner) | WIKI-13 |
| CA-157 | Active-quests section: cards with title, status badge, player summary, links to introduced/resolved session and linked wiki entry | member | `QuestLog.jsx:29-67,109-116` | | WIKI-13 |
| CA-158 | Rumored-quests section | member | `QuestLog.jsx:118-125` | | WIKI-13 |
| CA-159 | "Resolved quests (N)" collapsible section | member | `QuestLog.jsx:127-136` | | WIKI-13 |
| CA-160 | Quest status colour-coding: Rumored/Active/Completed/Failed/Abandoned | member | `QuestLog.jsx:14-26` | | WIKI-13 |
| CA-161 | "Loot & XP" panel heading | member | `CampaignDetail.jsx:3187-3192`; `LootLedger.jsx:75-106` | loading "Loading loot & XP…" | WIKI-12 |
| CA-162 | Loot holder filter: All holders / Party pool / each member | member | `LootLedger.jsx:349-361` | | WIKI-12 |
| CA-163 | "+ Add loot" toggles an inline form | GM / player (if `players_can_add_loot`) | `LootLedger.jsx:362-370` | | WIKI-12 |
| CA-164 | Add-loot form: name, qty, est. value, currency, holder select, notes | GM / player | `LootLedger.jsx:375-421` | | WIKI-12 |
| CA-165 | Loot table: name / qty / value / holder / notes | member | `LootLedger.jsx:445-459,502-509` | empty "No loot recorded yet." | WIKI-12 |
| CA-166 | Per-row loot "Transfer" (to a member or the party pool) | GM / player (own entries) | `LootLedger.jsx:214-233,512-537,540-542` | server, not the UI, enforces whose entries a player may touch | WIKI-12 |
| CA-167 | Per-row loot "Edit" inline form | GM / player (own entries) | `LootLedger.jsx:169-200,459-500,543-545` | | WIKI-12 |
| CA-168 | Per-row loot "Delete" | GM / player (own entries) | `LootLedger.jsx:202-212,546-548` | native `confirm("Delete this loot entry?")` | WIKI-12 |
| CA-169 | "+ Award XP" toggles an inline form | GM / player (if allowed) | `LootLedger.jsx:566-570` | | WIKI-12 |
| CA-170 | Party XP pool total + note that splitting it is the GM's call | member | `LootLedger.jsx:573-578` | | WIKI-12 |
| CA-171 | Per-member XP totals list | member | `LootLedger.jsx:580-589` | only rendered if any member-scoped XP exists | WIKI-12 |
| CA-172 | Award-XP form: amount, scope (Party/Member) + member select, note | GM / player | `LootLedger.jsx:622-663` | validates whole-number amount; member required when scope = member | WIKI-12 |
| CA-173 | XP entries list, each with a named `confirm()` delete ("Delete 250 XP to Alice — for the dragon?") | GM / player | `LootLedger.jsx:591-619,272-284` | empty "No XP awarded yet." | WIKI-12 |
| CA-174 | "+ Add gold" toggles an inline form | GM / player (if allowed) | `LootLedger.jsx:688-692` | | WIKI-12 |
| CA-175 | Gold totals: Total + Party fund | member | `LootLedger.jsx:695-698` | | WIKI-12 |
| CA-176 | Per-member gold totals, signed and colour-coded (+green/-red) | member | `LootLedger.jsx:700-709,65-73` | | WIKI-12 |
| CA-177 | Add-gold form: signed amount, currency, member-or-party-fund select, description | GM / player | `LootLedger.jsx:711-746` | | WIKI-12 |
| CA-178 | Gold entries list, per-entry `confirm("Delete this gold entry?")` | GM / player | `LootLedger.jsx:766-788,316-326` | empty "No gold ledger entries yet." | WIKI-12 |
| CA-179 | Loot/XP/Gold generic load- or action-error message | member | `LootLedger.jsx:341-342` | | WIKI-12 |
| CA-180 | "Campaign Journal" tab — the only real tab in this bar; not a navigating link | member | `CampaignDetail.jsx:3198-3200` | | CAMP-6 |
| CA-181 | "Wiki" tab-styled link to the full wiki, with an unread-suggestions count badge | GM (badge) / member (link) | `CampaignDetail.jsx:3204-3211` | badge only rendered for a GM | CAMP-6 + WIKI-1 + WIKI-10 |
| CA-182 | "Highlights" link | member | `CampaignDetail.jsx:3214-3219` | | CAMP-5 |
| CA-183 | "Prep" link | GM | `CampaignDetail.jsx:3220-3227` | | PREP-1 |
| CA-184 | Journal entries: per-session title/link/date, "My Notes" section, "GM Notes" section with per-author attribution once there is more than one GM | member | `CampaignDetail.jsx:3233-3277` | empty "No notes written yet." | CAMP-6 + SESS-7 |
| CA-185 | Suggested-wiki-updates summary row: pending count, "No pending suggestions", or a load-error message, + "Review" link | GM | `CampaignDetail.jsx:3290-3308,527-549` | error text: "Couldn't load suggested wiki updates." | CAMP-6 + WIKI-10 |
| CA-186 | "Enter the full wiki workspace" CTA card with article count and "Open wiki" button | member | `CampaignDetail.jsx:3310-3331` | | CAMP-6 + WIKI-1 |
| CA-187 | "Milestones" heading + "+ Add" button | GM | `CampaignDetail.jsx:3340-3350` | | CAMP-6 |
| CA-188 | New-milestone form: title (required), description, linked-session select, date, icon picker (8 emoji + None) | GM | `CampaignDetail.jsx:3355-3427,127-137` | | CAMP-6 |
| CA-189 | Milestones empty state, GM vs. player copy | member | `CampaignDetail.jsx:3429-3433` | | CAMP-6 |
| CA-190 | Vertical timeline visual connecting milestone nodes | member | `CampaignDetail.jsx:3436-3441,3506-3510` | | CAMP-6 |
| CA-191 | Milestone card: title, description, date, linked-session link, "Generated from NPC appearance history" marker | member | `CampaignDetail.jsx:3506-3532` | generated milestones show no Edit/Delete | CAMP-6 |
| CA-192 | Milestone inline edit form (title/description/session/date/icon) | GM | `CampaignDetail.jsx:3443-3504` | busy "Saving…" | CAMP-6 |
| CA-193 | Milestone "Edit" / "Delete" hover actions, delete via `confirm("Delete this milestone?")` | GM | `CampaignDetail.jsx:3533-3552,1308-1316` | hidden for generated milestones | CAMP-6 |
| CA-194 | Merge-cancelled-session-notes modal: names the source session, auto-loads its existing public note | GM | `CampaignDetail.jsx:3566-3579,1460-1475` | loading "Loading note…" | CAMP-2 + SESS-5 + SESS-7 |
| CA-195 | Merge modal: target-session select (upcoming + completed, each labelled with status) | GM | `CampaignDetail.jsx:3581-3595` | required | CAMP-2 + SESS-7 |
| CA-196 | Merge modal: editable note-content textarea; explains it **replaces** the target's GM public note | GM | `CampaignDetail.jsx:3598-3610` | placeholder text when the source had no public note | SESS-7 |
| CA-197 | Merge modal Save/Cancel + inline error | GM | `CampaignDetail.jsx:3612-3632,1477-1490` | busy "Saving…"; submit disabled until a target is chosen and content is non-empty | CAMP-2 |
| CA-198 | Delete-campaign modal: explains the full cascade (every session, transcript, summary, wiki entry, note, ledger entry) | owner | `CampaignDetail.jsx:3639-3649` | | CAMP-17 |
| CA-199 | Delete modal: states the 30-day trash/restore grace period up front | owner | `CampaignDetail.jsx:3651-3656` | | CAMP-17 |
| CA-200 | Delete modal: "Take a copy first?" inline Export button | owner | `CampaignDetail.jsx:3658-3674` | busy "Exporting…" | CAMP-17 |
| CA-201 | Delete modal: typed campaign-name confirmation field, submit disabled until an exact match | owner | `CampaignDetail.jsx:3676-3688,3703` | | CAMP-17 |
| CA-202 | Delete modal: Delete/Cancel + inline error | owner | `CampaignDetail.jsx:3692-3708,1041-1052` | busy "Deleting…" | CAMP-17 |
| CA-203 | Erase-member-recordings modal: explains transcript redaction + voice/quote deletion, irreversible | GM | `CampaignDetail.jsx:3714-3724` | | CAMP-8 |
| CA-204 | Erase modal: typed member-name confirmation field, submit disabled until exact match | GM | `CampaignDetail.jsx:3726-3738,3769` | | CAMP-8 |
| CA-205 | Erase modal: "Regenerate session summaries" checkbox, warns it may change approved summaries | GM | `CampaignDetail.jsx:3740-3752` | | CAMP-8 |
| CA-206 | Erase modal: Confirm/Cancel + inline error | GM | `CampaignDetail.jsx:3758-3774,1164-1179` | busy "Erasing…" | CAMP-8 |
| CA-207 | Availability voting grid: rows = proposed times, columns = members who have voted | member | `VotingGrid.jsx:190-303` | rendered only once time slots exist; hosted on the session page, not this one — listed per scope note | SESS-1 + CAMP-3 |
| CA-208 | Current user's vote cell cycles Yes → Maybe → No → cleared on click | member | `VotingGrid.jsx:40-48,147-182` | per-slot busy state while a vote saves | SESS-1 |
| CA-209 | Per-slot score + best-slot ★ highlight | member | `VotingGrid.jsx:44-48,219,289-297` | scoring: yes=+2, maybe=+1, no=0 | SESS-1 |
| CA-210 | Per-slot standing-availability conflict indicator ("⚠ N unavailable", tooltip names) once votes exist | member | `VotingGrid.jsx:96-124,239-246` | | SESS-1 |
| CA-211 | Viewer's local time shown as a secondary line under a slot, when it differs from the campaign zone | member | `VotingGrid.jsx:74-81,234-238` | | SESS-1 |
| CA-212 | Vote-save failure message naming the slot, with "Try again" retry | member | `VotingGrid.jsx:90,153-182,304-312` | | SESS-1 |
| CA-213 | Grid legend: ✓ Yes (+2) · ~ Maybe (+1) · ✗ No · * you · ★ best slot | member | `VotingGrid.jsx:314-317` | | SESS-1 |
| CA-214 | `DateTimePicker`: date field + hour (1–12) + minute (:00/:15/:30/:45) + AM/PM selects, combined into one value | GM | `DateTimePicker.jsx:9-95` | an existing off-grid minute (e.g. :07) silently snaps to the nearest 15-minute mark on open | CAMP-3 + CAMP-4 |
| CA-215 | `DateTimePicker` optional hint line under the row | GM | `DateTimePicker.jsx:90-92` | | CAMP-3 |
| CA-216 | `GameSystemSelect`: registry dropdown defaulting to "Free text / Other", with a "Linked" indicator when a registry system is chosen | GM | `GameSystemSelect.jsx:21-62` | loading state; "No registry systems available — use free text." | CAMP-9 |
| CA-217 | `GameSystemSelect` free-text input, shown only while "Free text / Other" is selected | GM | `GameSystemSelect.jsx:63-71` | | CAMP-9 |
| CA-218 | "New members need my approval" toggle — governs whether an invite-link join lands in the waiting list or joins immediately | GM or owner | `InvitePanel.jsx:344-360,287-299` | | CAMP-10 |
| CA-219 | Invite row: label, live "expires in N days/hours/minutes" (or "never expires") vs. dead reason (Expired/Used up/No longer works) | GM or owner | `InvitePanel.jsx:58-83,121-159` | dead rows rendered dimmed | CAMP-10 |
| CA-220 | Invite row: use-count text ("N used · no limit" or "N of M used") | GM or owner | `InvitePanel.jsx:72-76,138` | | CAMP-10 |
| CA-221 | Invite row: full URL (monospace) + "Copy link" with 2-second "Copied!" feedback | GM or owner | `InvitePanel.jsx:85-114,140-147` | falls back silently to on-screen/selectable text if the clipboard API is refused | CAMP-10 |
| CA-222 | Invite row: "Revoke" (live, `confirm()`) vs. "Remove" (dead, no confirm) | GM or owner | `InvitePanel.jsx:148-159,265-285` | | CAMP-10 |
| CA-223 | "New invite link" form: optional label (100 chars), expiry (1/7/30 days), use limit (1/5/10/Unlimited) | GM or owner | `InvitePanel.jsx:161-222` | busy "Creating…" | CAMP-10 |
| CA-224 | "No invite links yet." empty state | GM or owner | `InvitePanel.jsx:369` | | CAMP-10 |
| CA-225 | Compact invite mode (single newest live link + Copy, or "Create an invite link") used inside the add-member "no account found" fallback | GM or owner | `InvitePanel.jsx:224-235,308-334` | | CAMP-8 + CAMP-10 |
| CA-226 | Invite-panel loading state and error message | GM or owner | `InvitePanel.jsx:230-246,302-304,332` | | CAMP-10 |
| CA-227 | Highlights page breadcrumb header (campaign name / "Highlights") | member | `CampaignHighlights.jsx:92-101` | | CAMP-5 |
| CA-228 | Speaker filter select, options built only from the unfiltered result set so choices never shrink | member | `CampaignHighlights.jsx:27-70,108-121` | | CAMP-5 |
| CA-229 | Approved-quotes list: quote text, speaker, session link, date | member | `CampaignHighlights.jsx:132-153` | | CAMP-5 |
| CA-230 | "No approved quotes yet." empty state, notes GMs add them from a session's Highlights panel | member | `CampaignHighlights.jsx:124-130` | | CAMP-5 + SESS-3 |
| CA-231 | Loading state and error state (with "Back to dashboard") | member | `CampaignHighlights.jsx:72-89` | | CAMP-5 |
| CA-232 | Analytics page breadcrumb header | member | `CampaignAnalytics.jsx:103-111` | | CAMP-7 |
| CA-233 | Public share-link panel: current link or "No link generated — anyone with the link can view these stats without logging in." | GM | `CampaignAnalytics.jsx:116-167` | | CAMP-7 |
| CA-234 | "Generate link" (first time) | GM | `CampaignAnalytics.jsx:156-163,54-62` | busy "Generating…" | CAMP-7 |
| CA-235 | "Copy" share link, "Copied!" for 2 seconds | GM | `CampaignAnalytics.jsx:132-138,75-81` | | CAMP-7 |
| CA-236 | "Rotate" — issues a new link; old one stops working (tooltip states this) | GM | `CampaignAnalytics.jsx:139-146` | | CAMP-7 |
| CA-237 | "Revoke" share link, `confirm("Revoke the share link? Anyone with the current link will immediately lose access.")` | GM | `CampaignAnalytics.jsx:147-153,64-73` | | CAMP-7 |
| CA-238 | Session overview stat cards: Total / Completed / Upcoming / Cancelled | member | `CampaignAnalytics.jsx:170-178` | | CAMP-7 |
| CA-239 | Frequency stat cards: average gap between sessions (sub-note when fewer than 2 completed), sessions completed in the last 30 days | member | `CampaignAnalytics.jsx:180-194` | | CAMP-7 |
| CA-240 | Member stats table: attendance rate + fraction, vote-participation rate + fraction, GM tag | member | `CampaignAnalytics.jsx:196-248` | colour-coded green ≥80% / yellow ≥50% / red below; "—" when nothing eligible | CAMP-7 |
| CA-241 | Footnote: attendance/vote participation only counts sessions created after each member joined | member | `CampaignAnalytics.jsx:245-247` | | CAMP-7 |
| CA-242 | The public, unauthenticated analytics page the share link opens | public | route `/analytics/share/:token` (separate page, out of this file) | this page only manages the link | PUB-4 |
| CA-243 | Two/three-column responsive layout: single column on phone; two columns ≥lg (info+members left rail, sessions+wiki main column); a third milestones/timeline rail appears ≥xl. Both side rails are `sticky` on desktop. | member | `CampaignDetail.jsx:1668,3340` | phone vs. desktop layout difference | CAMP-1 + CAMP-2 + CAMP-6 |
| CA-244 | "Nudge people who haven't answered": amount + unit (minutes/hours/days) + Turn off / "+ Turn on the nudge", beside the reminder times (D303) | GM | `CampaignSettingsGeneral.jsx` (`Nudge`) | on at 2 days by default; off sends null | CAMP-9 |

## Surfaces found

- Page header/breadcrumb — `CampaignDetail.jsx:1537`
- Action-error banner — `CampaignDetail.jsx:1548`
- Erase-success banner — `CampaignDetail.jsx:1554`
- Ownership notices: no-GM / offer-received / offer-pending banners — `CampaignOwnership.jsx:86,101,141`
- Discord-delivery-failing banner — `CampaignDetail.jsx:1577`
- Archived-campaign banner — `CampaignDetail.jsx:1613`
- First-run checklist card — `FirstRunChecklist.jsx:99`
- Campaign info panel (view mode) — `CampaignDetail.jsx:1676`
- Game-system nudge inline banner — `CampaignDetail.jsx:1688`
- Members panel — `CampaignDetail.jsx:1764`
- Transfer-ownership form — `CampaignOwnership.jsx:209`
- Invite panel, full — `InvitePanel.jsx:337`
- Invite panel, compact — `InvitePanel.jsx:308`
- Join-requests waiting list — `CampaignDetail.jsx:1833`
- Add-member search box — `CampaignDetail.jsx:1870`
- Imported-member-stubs panel — `CampaignDetail.jsx:2213`
- Character add/edit inline form — `CampaignDetail.jsx:2111`
- Edit-campaign form — `CampaignDetail.jsx:2328` (Discord test row `DiscordTestRow`, `CampaignDetail.jsx:254`)
- CampaignAiSettings panel — `CampaignAiSettings.jsx:225`
- Session Search panel — `CampaignDetail.jsx:2684`
- Stat-conversion wizard panel — `CampaignDetail.jsx:2769`
- Content packs panel (campaign scope) — `ContentPacks.jsx:470`
- Disable-pack reason form — `ContentPacks.jsx:588`
- Sessions panel (tab bar) — `CampaignDetail.jsx:2836`
- New-session form — `CampaignDetail.jsx:2869`
- Recurring-series sub-form (inside new-session form) — `CampaignDetail.jsx:2955`
- Session list — `CampaignDetail.jsx:3067`
- SeriesManager panel — `SeriesManager.jsx:175`
- Series edit inline form — `SeriesManager.jsx:216`
- Series deactivate confirm block — `SeriesManager.jsx:324`
- QuestLog panel — `QuestLog.jsx:105`
- LootLedger panel (loot / XP / gold sub-sections) — `LootLedger.jsx:336`
- Journal | Wiki tabbed panel — `CampaignDetail.jsx:3195`
- Suggested-wiki-updates summary row — `CampaignDetail.jsx:3290`
- Wiki-workspace CTA card — `CampaignDetail.jsx:3310`
- Milestones/timeline right rail — `CampaignDetail.jsx:3340`
- New-milestone form — `CampaignDetail.jsx:3355`
- Milestone inline edit form — `CampaignDetail.jsx:3443`
- Merge-cancelled-session-notes modal — `CampaignDetail.jsx:3567`
- Delete-campaign modal — `CampaignDetail.jsx:3639`
- Erase-member-recordings modal — `CampaignDetail.jsx:3714`
- VotingGrid (hosted on the session page; listed per scope note) — `VotingGrid.jsx:190`
- CampaignHighlights page — `CampaignHighlights.jsx:91`
- CampaignAnalytics page — `CampaignAnalytics.jsx:101`
- CampaignAnalytics public share-link panel — `CampaignAnalytics.jsx:116`
- TitleSuggestions chip bar — `TitleSuggestions.jsx:70`
- DateTimePicker control — `DateTimePicker.jsx:45`
- GameSystemSelect control — `GameSystemSelect.jsx:21`

## NO FIT

None. Every feature found in this sweep placed onto an existing `SKELETON.md` surface ID (most with a secondary `+` reference); the skeleton's `CAMP-1…CAMP-17`, `WIKI-12/13` and `SH-8` entries anticipate this page's contents closely. The one edge case, CA-121 (starter packs never rendering in campaign scope) and CA-110 (disable/enable admin-gated even in campaign scope), are noted as shared with `ADMIN-11` rather than as NO FIT, since they do have a home — just outside this sweep's page.

## Notes for the designer

- Ownership (#644) and the GM role are orthogonal: the owner may be a plain player, and every owner-only control (archive, delete, transfer, make/remove GM) must stay visible and usable even for an owner with no GM permissions.
- Three separate entry points converge on the same collapsed "Edit campaign" form and its channel-ID field: the first-run checklist's "Connect Discord" item, the Discord-failing banner's "Fix the channel ID" button, and manually clicking Edit. A redesign should keep (or improve on) that convergence rather than scattering Discord config across screens.
- The game-system "nudge" only ever writes `game_system_id`; it never touches the free-text `game_system` string, so a campaign can show a "Linked" badge next to its original free text indefinitely (CA-018).
- The "Discord notifications failing" banner and its "Fix" button are shown to every member, not just the GM — the payload holds no secrets and a player is owed the same answer (CA-008). Worth preserving deliberately, not defaulting to GM-only.
- The stat-conversion wizard is really three disjoint UI locations for one workflow: "step 1" (linking a registry system) lives in the campaign info/edit area, "step 2" (the convert queue) is its own panel further down the same page, and "review and approve" happens on an entirely different route (the wiki draft-review page).
- Loot/XP/Gold write access is gated client-side on "GM or `players_can_add_loot`", but the backend — not this UI — enforces that a player may only edit/delete their *own* entries; a refusal surfaces as a generic error string with no special-cased message (CA-166 through CA-178).
- `ContentPacks.jsx` serves two audiences from one component (`scope="campaign"` vs `"instance"`); Enable/Disable stay admin-gated even inside the campaign-scoped view, and Starter Packs never appear on the campaign page at all (CA-110, CA-121).
- Erasing a member's recordings is irreversible and campaign-wide in effect (every session's transcript, voice, and attributed quotes), guarded only by a typed-name confirm — the same tier of confirmation as deleting the whole campaign.
- "Merge notes" is the only way to carry a cancelled session's GM public note into a different session, and it **replaces** rather than appends to the target's existing note (CA-196).
- Session Search silently swaps between "summaries only" and "summaries + transcripts" purely by role (a GM-only checkbox); no other control offers transcript search.
- The first-run checklist and the "no GM" banner both derive "done" from data already on the page, not a server-tracked flag — nothing to migrate, but also nothing preventing a redesign that wants persisted onboarding state instead.
- The "offer pending" (owner's view) and "offer received" (recipient's view) ownership banners are two separate call sites with separate `data-testid`s in `CampaignOwnership.jsx` — worth keeping visually distinguishable rather than merging into one generic notice.
- In the Journal|Wiki tab bar, only "Campaign Journal" is a real tab (an in-page section); "Wiki" is styled identically but is a navigation link to a different route — a mockup should decide deliberately whether that visual sameness survives the redesign.
- `DateTimePicker` silently snaps any existing off-grid minute value (e.g. :07) to the nearest quarter-hour the moment it's opened, even if the user changes nothing else.
- The page's own "← Campaigns" breadcrumb header (CA-001/002) is separate, page-local markup, not the shared NavBar — the redesign's global breadcrumb (SH-1) should fully replace it rather than sit alongside it.
