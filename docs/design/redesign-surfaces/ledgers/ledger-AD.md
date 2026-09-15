# Ledger AD: instance administration and content packs

Scope read:
- `webapp/frontend/src/pages/Admin.jsx` (2515 lines) — full
- `webapp/frontend/src/components/AdminAiUsage.jsx` (268 lines) — full
- `webapp/frontend/src/components/AdminHardwareProfile.jsx` (280 lines) — full
- `webapp/frontend/src/components/ContentPacks.jsx` (860 lines) — full
- `webapp/frontend/src/api/contentPacks.js` (197 lines) — full, for endpoint/route shape backing each control
- `webapp/frontend/src/components/InlineError.jsx` (48 lines) — full (imported shared component)
- `webapp/frontend/src/components/ElapsedTimer.jsx` (87 lines) — full (imported shared component)
- `webapp/frontend/src/pages/CampaignDetail.jsx` — targeted read, lines 2795–2829, for the campaign-scope `ContentPacks` mount point
- Grepped `src/` for `reference`, `licen`, `rightsholder`, `takedown`, `Reference`, `Notices` — no dedicated reference-entries, licences, or rightsholder-notices page exists anywhere in the frontend today (see Notes)

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| AD-001 | Admin page is only reachable to instance admins; a non-admin visiting it is silently redirected to Dashboard | admin | `webapp/frontend/src/pages/Admin.jsx:2201-2203` | no message shown on redirect | ADMIN-1 |
| AD-002 | Breadcrumb header "← Dashboard / Admin" | admin | `Admin.jsx:2266-2274` | | ADMIN-1 |
| AD-003 | Ten-tab bar: Users, Notification Settings, Bot Settings, Data retention, Recordings, Backup, Wiki pipeline, Content packs, Import Campaign, Audit log | admin | `Admin.jsx:2279-2291` | active tab underlined; tab state resets on page reload (not in URL) | ADMIN-1 (whole tab bar; see Surfaces found) |
| AD-004 | Users table: Name, Email, Last login, Joined, Role columns | admin | `Admin.jsx:2308-2318` | loading "Loading users…"; error shown in red | ADMIN-1 |
| AD-005 | Name cell shows the effective display name, plus the raw account name as a secondary line when a display-name override is set | admin | `Admin.jsx:2332-2337` | | ADMIN-1 |
| AD-006 | Role badge: amber "Admin" or grey "User" | admin | `Admin.jsx:2343-2349` | | ADMIN-1 |
| AD-007 | Click a user row to expand/collapse their detail panel (▸/▾) | admin | `Admin.jsx:2322-2331` | only one user expanded at a time | ADMIN-1 |
| AD-008 | Expanded user detail: per-campaign membership table — Campaign, Role, Joined, Attendance (attended/total sessions) | admin | `Admin.jsx:52-93` | loading "Loading…"; error in red; empty "No campaign memberships." | ADMIN-1 |
| AD-009 | "Make admin" / "Revoke admin" toggle per user, hidden on the signed-in admin's own row | admin | `Admin.jsx:2350-2362` | `confirm()`: "grant admin to X?" / "revoke admin from X?" | ADMIN-1 |
| AD-010 | Grant/revoke-admin failure surfaces in a page-level banner above the table | admin | `Admin.jsx:2212-2223, 2297-2301` | | ADMIN-1 |
| AD-011 | "Delete" action per user opens the delete-user modal, hidden on the signed-in admin's own row | admin | `Admin.jsx:2363-2368` | | ADMIN-1 |
| AD-012 | Delete-user modal explains the deletion is permanent and the user's contributions are anonymised to "Deleted user" | admin | `Admin.jsx:2458-2465` | | ADMIN-1 |
| AD-013 | Delete-user modal: typed-name confirmation — must exactly match the target's effective display name before the delete button enables | admin | `Admin.jsx:2468-2480, 2503` | | ADMIN-1 |
| AD-014 | Delete-user modal blocked state: target owns one or more campaigns — names them and explains ownership must transfer first (self-transfer or admin reassignment via the campaign-owner API) | admin | `Admin.jsx:2243-2262, 2482-2487` | triggered by a 409 response carrying `body.campaigns` | ADMIN-1 + ADMIN-2 |
| AD-015 | Delete-user modal: generic error message for any other failure | admin | `Admin.jsx:2488-2490` | | ADMIN-1 |
| AD-016 | Delete-user modal Cancel button | admin | `Admin.jsx:2492-2499` | | ADMIN-1 |
| AD-017 | Delete-user modal busy state "Deleting…" on the confirm button | admin | `Admin.jsx:2500-2507` | | ADMIN-1 |
| AD-018 | Notification Settings loading state "Loading settings…" | admin | `Admin.jsx:162` | | ADMIN-3 |
| AD-019 | Notification Settings error (red) / success (green) banners on save and test | admin | `Admin.jsx:166-175` | | ADMIN-3 |
| AD-020 | Global Discord Webhook URL field — fallback for campaigns without their own webhook | admin | `Admin.jsx:178-189` | | ADMIN-3 |
| AD-021 | SMTP "Configured" badge | admin | `Admin.jsx:193-199` | | ADMIN-3 |
| AD-022 | SMTP Host field | admin | `Admin.jsx:204-211` | | ADMIN-3 |
| AD-023 | SMTP Port field (default 587) | admin | `Admin.jsx:213-220` | | ADMIN-3 |
| AD-024 | SMTP Username field | admin | `Admin.jsx:222-230` | | ADMIN-3 |
| AD-025 | SMTP Password field, never pre-filled; "(leave blank to keep current)" hint once configured | admin | `Admin.jsx:106-127, 232-242` | | ADMIN-3 |
| AD-026 | SMTP From Address field | admin | `Admin.jsx:244-252` | | ADMIN-3 |
| AD-027 | "Use STARTTLS" checkbox | admin | `Admin.jsx:256-264` | | ADMIN-3 |
| AD-028 | "Send test email to my address" button, shown only once SMTP is configured | admin | `Admin.jsx:266-277` | busy "Sending…"; success "Test email queued — check your inbox." | ADMIN-3 |
| AD-029 | Notification Settings "Save Settings" submit | admin | `Admin.jsx:280-288` | busy "Saving…" | ADMIN-3 |
| AD-030 | AI capability panel — "What your AI configuration can and cannot do", shown first on the Bot Settings tab, before any field | admin | `Admin.jsx:367-413, 617-620` | loading "Reading provider capabilities…"; error "Could not read capabilities — X"; re-read after every save or provider test | ADMIN-4 |
| AD-031 | Capability panel: resolved Transcription and LLM lines — provider, model, context-window size | admin | `Admin.jsx:346-365` | "not configured" state per side; "(detected from the URL)" badge when the provider isn't explicitly pinned | ADMIN-4 |
| AD-032 | Capability panel: per-gap card — title, consequence text, severity badge (High impact / Worth knowing / Minor), colour-coded by severity | admin | `Admin.jsx:300-343, 394-399` | "No gaps — your providers support everything Quest Board asks of them." when the list is empty | ADMIN-4 |
| AD-033 | Hardware profile panel heading, explains it estimates a 3.5-hour, five-player session | admin | `AdminHardwareProfile.jsx:116-132` | | ADMIN-4 |
| AD-034 | "Run preflight" button — measures ASR and LLM throughput on demand | admin | `AdminHardwareProfile.jsx:90-100, 133-140` | busy "Measuring…" with a note that CPU deployments can take minutes; not a hang | ADMIN-4 |
| AD-035 | Preflight result: profile-class badge (e.g. cpu/gpu) + "as measured on <date>" | admin | `AdminHardwareProfile.jsx:166-176` | empty "Nothing measured yet." before any run | ADMIN-4 |
| AD-036 | Preflight figures: Generation (tok/s + model), Transcription (real-time factor + basis), Expected session duration (+ hours/speakers, or "partial" note), Endpoint health (status code + latency, or unreachable / no endpoint set) | admin | `AdminHardwareProfile.jsx:178-215` | each figure independently shows "not yet measured" or "probe failed" when missing | ADMIN-4 |
| AD-037 | Note shown when the LLM spent its whole output budget "thinking" before answering and had to be re-measured with a larger budget | admin | `AdminHardwareProfile.jsx:217-227` | | ADMIN-4 |
| AD-038 | Note shown when the measured rate came from a reasoning run that never produced a visible answer | admin | `AdminHardwareProfile.jsx:229-240` | | ADMIN-4 |
| AD-039 | Breakdown line: seconds transcribing vs seconds summarising, within the expected-session estimate | admin | `AdminHardwareProfile.jsx:242-248` | | ADMIN-4 |
| AD-040 | Hint banner when the deployment measured as CPU-class but is running under GPU timeouts, naming the `QB_AI_PROFILE=cpu` env fix | admin | `AdminHardwareProfile.jsx:250-259` | | ADMIN-4 |
| AD-041 | Preflight-specific capability gaps list (title + consequence, severity-coloured) | admin | `AdminHardwareProfile.jsx:261-274` | | ADMIN-4 |
| AD-042 | Preflight run failure shown inline as an alert | admin | `AdminHardwareProfile.jsx:143-147` | | ADMIN-4 |
| AD-043 | AI usage panel — "What the AI pipeline is consuming", states the 30-day window and that dollar figures are estimates from list rates as of a stated date | admin | `AdminAiUsage.jsx:108-126` | loading "Reading usage…"; error "Could not read usage — X"; empty "Nothing has been processed in this window yet." | ADMIN-4 |
| AD-044 | Usage "By month": month label, run count, cost (or compute time for self-hosted runs) | admin | `AdminAiUsage.jsx:137-148` | | ADMIN-4 |
| AD-045 | Usage "By campaign" table: Campaign, Runs, Audio hours submitted, % saved by VAD trimming, Tokens in/out (+ cached-token note), Cost | admin | `AdminAiUsage.jsx:150-197` | | ADMIN-4 |
| AD-046 | Usage "Recent runs" table (latest 25): Session/campaign, When, Result (status + retry count), Transcription (duration, hours submitted, % trimmed, model), LLM (call count, tokens, model), Cost | admin | `AdminAiUsage.jsx:199-264` | failed runs shown in red | ADMIN-4 |
| AD-047 | Cost figures always carry an "est." badge for hosted providers, or render as compute-seconds instead of "$0.00" for self-hosted runs, with a tooltip explaining why | admin | `AdminAiUsage.jsx:31-37, 64-90` | | ADMIN-4 |
| AD-048 | Bot API Key: "Configured" badge, explanation that the Discord bot sends this on every request via `X-Bot-Key` | admin | `Admin.jsx:632-644` | | ADMIN-4 |
| AD-049 | Newly generated bot key shown once, highlighted, with a "won't be shown again" warning | admin | `Admin.jsx:645-650` | | ADMIN-4 |
| AD-050 | "Generate Key" / "Regenerate Key" button | admin | `Admin.jsx:586-600, 651-658` | `confirm()`: "Regenerate the bot API key? The current key will stop working immediately."; busy "Generating…" | ADMIN-4 |
| AD-051 | Bot URL field, with inline explanation of bot-vs-webhook notification routing | admin | `Admin.jsx:662-677` | | ADMIN-4 |
| AD-052 | "Check connection" button, disabled with no URL entered | admin | `Admin.jsx:504-515, 679-706` | busy "Checking…"; "Connected" (green dot + latency ms) or "Unreachable" (red dot + error) | ADMIN-4 |
| AD-053 | Connection auto-checked on page load when a Bot URL is already configured | admin | `Admin.jsx:552-557` | | ADMIN-4 |
| AD-054 | "Send test notification": Discord Server ID + Channel ID fields, "Send test message" button | admin | `Admin.jsx:517-528, 707-738` | disabled until both ids and the Bot URL are set; busy "Sending…" | ADMIN-4 |
| AD-055 | Test-notification result: "Message sent successfully" or "Failed — <error>" | admin | `Admin.jsx:739-756` | | ADMIN-4 |
| AD-056 | Discord Bot Token field (password), "Configured" badge, placeholder differs once set | admin | `Admin.jsx:760-777` | | ADMIN-4 |
| AD-057 | Whisper section "Configured" badge | admin | `Admin.jsx:781-789` | | ADMIN-4 |
| AD-058 | Whisper Endpoint URL field | admin | `Admin.jsx:790-799` | | ADMIN-4 |
| AD-059 | Whisper API Key field, "(leave blank to keep)" hint once configured | admin | `Admin.jsx:801-812` | | ADMIN-4 |
| AD-060 | ASR Provider select: "Detect from the URL" (shows the currently-resolved provider) or an explicit provider from the backend's registry | admin | `Admin.jsx:813-847` | explains detection only recognises `api.openai.com`/`api.groq.com`, and that switching to a managed provider sends session audio off-server | ADMIN-4 |
| AD-061 | ASR Model field, with a placeholder inferred from the endpoint host (known OpenAI/Groq defaults) | admin | `Admin.jsx:430-448, 848-862` | | ADMIN-4 |
| AD-062 | Whisper "Test connection" button, shown only once Whisper is configured | admin | `Admin.jsx:864-881` | busy "Testing…"; refreshes the capability panel afterward | ADMIN-4 |
| AD-063 | Whisper test result: reachable (✓, elapsed ms, sample transcript) or failed (✗, error), plus the resolved provider and a capability-gap count linking back to the panel above | admin | `Admin.jsx:882-901` | | ADMIN-4 |
| AD-064 | "Trim silence before transcription (VAD)" checkbox, off by default | admin | `Admin.jsx:904-917` | | ADMIN-4 |
| AD-065 | VAD "Min silence (ms)" field, shown only when VAD trimming is enabled (default 2000) | admin | `Admin.jsx:918-931` | | ADMIN-4 |
| AD-066 | VAD "Noise floor (dB)" field, shown only when VAD trimming is enabled (default -30) | admin | `Admin.jsx:932-943` | | ADMIN-4 |
| AD-067 | LLM section "Configured" badge | admin | `Admin.jsx:950-957` | | ADMIN-4 |
| AD-068 | LLM Endpoint URL field | admin | `Admin.jsx:960-969` | | ADMIN-4 |
| AD-069 | LLM API Key field, "(leave blank to keep)" hint | admin | `Admin.jsx:970-981` | | ADMIN-4 |
| AD-070 | LLM Provider select: "Detect from the URL" (shows the resolved provider) or an explicit choice from the registry | admin | `Admin.jsx:982-1016` | explains the URL-matching heuristics and that a wrong guess degrades summaries quietly | ADMIN-4 |
| AD-071 | LLM Model field | admin | `Admin.jsx:1017-1026` | | ADMIN-4 |
| AD-072 | LLM "Context window (tokens)" field, 0 = infer from the model name | admin | `Admin.jsx:1027-1060` | detailed help on llama.cpp `--ctx-size`/`--parallel` math; shows the currently-effective value | ADMIN-4 |
| AD-073 | LLM "Test connection" button, shown only once the LLM is configured | admin | `Admin.jsx:1062-1079` | busy "Testing…"; refreshes the capability panel afterward | ADMIN-4 |
| AD-074 | LLM test result: reachable (✓, elapsed ms, sample reply) or failed (✗, error), plus resolved provider ("(detected)" note when unpinned) and a capability-gap count | admin | `Admin.jsx:1080-1104` | | ADMIN-4 |
| AD-075 | "Let campaigns bring their own AI providers" toggle — a single switch gating every campaign's per-campaign AI override at once | admin | `Admin.jsx:1107-1130` | long explanation that turning it off disables but does not delete campaign overrides | ADMIN-4 + CAMP-13 |
| AD-076 | Bot Settings "Save Settings" submit | admin | `Admin.jsx:1132-1140` | busy "Saving…"; clears the three secret input fields (bot token, whisper key, LLM key) after a successful save | ADMIN-4 |
| AD-077 | Data retention loading state "Loading settings…" | admin | `Admin.jsx:1213` | | ADMIN-5 |
| AD-078 | Audio Retention Mode select: "Move to trash after processing (recommended)" / "Keep for N days" / "Keep indefinitely" | admin | `Admin.jsx:1148-1152, 1236-1248` | | ADMIN-5 |
| AD-079 | Audio Retention "Days" field, shown only when mode = Keep for N days | admin | `Admin.jsx:1249-1261` | | ADMIN-5 |
| AD-080 | Info box explaining the trash-then-grace-period behaviour when mode = trash after processing | admin | `Admin.jsx:1262-1268` | | ADMIN-5 |
| AD-081 | Transcript Retention Mode select: "Keep indefinitely" / "Keep for N months" | admin | `Admin.jsx:1154-1157, 1279-1291` | | ADMIN-5 |
| AD-082 | Transcript Retention "Months" field, shown only when mode = Keep for N months | admin | `Admin.jsx:1292-1304` | | ADMIN-5 |
| AD-083 | Data retention "Save Settings" submit | admin | `Admin.jsx:1185-1211, 1307-1315` | busy "Saving…"; success "Retention policy saved." | ADMIN-5 |
| AD-084 | "Audio Trash Retention" days field + Save on the Recordings tab — a **second, separate** retention control from the Data retention tab's audio mode, governing only how long trashed audio stays restorable before permanent deletion | admin | `Admin.jsx:1394-1410, 1428-1453` | busy "Saving…"; success message names the new day count | ADMIN-6 (overlaps ADMIN-5 — see Notes) |
| AD-085 | Recordings table: Campaign/Session, Status badge (Processing/Ready/Failed/In trash/Approved), Trashed-by + timestamp, Deletes-at timestamp | admin | `Admin.jsx:1323-1329, 1456-1531` | empty "No recordings on disk."; loading "Loading recordings…" | ADMIN-6 |
| AD-086 | Recording row shows the processing error message inline under the session title when audio processing failed | admin | `Admin.jsx:1482-1484` | | ADMIN-6 |
| AD-087 | "Restore" action per trashed recording, returns it to "ready" | admin | `Admin.jsx:1364-1377, 1504-1512` | busy "…" | ADMIN-6 |
| AD-088 | "Retry" action per failed recording, re-queues processing | admin | `Admin.jsx:1379-1392, 1513-1521` | busy "…" | ADMIN-6 |
| AD-089 | Backup tab loading state "Loading backup settings…" | admin | `Admin.jsx:1618` | | ADMIN-7 |
| AD-090 | "Enable scheduled backups" checkbox | admin | `Admin.jsx:1644-1652` | | ADMIN-7 |
| AD-091 | Destination path field (inside the worker container) | admin | `Admin.jsx:1655-1666` | | ADMIN-7 |
| AD-092 | Retention count field — number of backups to keep | admin | `Admin.jsx:1667-1678` | | ADMIN-7 |
| AD-093 | Off-host remote (rclone destination) field, with an explanation that a local-only backup dies with its host | admin | `Admin.jsx:1681-1698` | | ADMIN-7 |
| AD-094 | Warning shown when a remote is set but rclone isn't installed in the image | admin | `Admin.jsx:1699-1704` | | ADMIN-7 |
| AD-095 | "Include audio recordings" checkbox, off by default; explains the DB dump excludes audio and that failed-transcription audio is a session's sole record | admin | `Admin.jsx:1707-1725` | | ADMIN-7 |
| AD-096 | "Run backup now" button | admin | `Admin.jsx:1600-1616, 1729-1736` | `confirm()`: "Run a backup now?"; busy "Queuing…"; success "Backup queued — check the log below in a moment." (auto-refreshes the log after 3s) | ADMIN-7 |
| AD-097 | Backup "Save Settings" submit | admin | `Admin.jsx:1578-1598, 1737-1744` | busy "Saving…" | ADMIN-7 |
| AD-098 | Recent Backup Runs table: Started, Status badge (Pending/Success/Failed + error message), Size, Destination | admin | `Admin.jsx:1539-1543, 1749-1789` | empty "No backup runs recorded yet." | ADMIN-7 |
| AD-099 | Wiki pipeline tab loading state "Loading…" | admin | `Admin.jsx:1826` | | ADMIN-8 |
| AD-100 | Explanation of multi-pass vs single-pass wiki-suggestion pipeline behaviour | admin | `Admin.jsx:1830-1837` | | ADMIN-8 |
| AD-101 | Two selectable mode cards — "Multi-pass (recommended)" and "Single-pass (fallback)" — each with its own description; current mode highlighted | admin | `Admin.jsx:1846-1866` | disabled while saving; error/success banners | ADMIN-8 |
| AD-102 | "Content packs" tab heading + description: rules/bestiary content every campaign on this instance can search | admin | `Admin.jsx:2433-2436`; `ContentPacks.jsx:462-479` | | ADMIN-11 |
| AD-103 | Pack list loading "Loading content packs…"; load error with an inline "Try again" retry; empty "No content packs yet. Import one below." | admin | `ContentPacks.jsx:250-264, 483-496` | | ADMIN-11 |
| AD-104 | Pack row: name + version, system key, format, and a counts summary ("N records · N creature, N spell · N warnings") | admin | `ContentPacks.jsx:101-116, 497-519` | | ADMIN-11 |
| AD-105 | Pack row status badge: Active / Importing / Failed / Disabled | admin | `ContentPacks.jsx:75-87, 521` | | ADMIN-11 |
| AD-106 | Pack row status-detail message (red for failed, amber otherwise) | admin | `ContentPacks.jsx:524-530` | | ADMIN-11 |
| AD-107 | Importing pack shows a live elapsed timer ("Importing for Xm · a large pack is read in the background"), auto-polled every 3s until active/failed | admin | `ContentPacks.jsx:301-329, 532-538` | | ADMIN-11 |
| AD-108 | Licence line: licence name, external "terms" link, collapsible "Notice" disclosure with the full attribution text a licence requires | admin | `ContentPacks.jsx:127-167, 540` | "No licence declared — nothing in this pack can be exported." when absent | ADMIN-11 + PUB-6 |
| AD-109 | "Imported by <name>, <date>" line (or just "Imported <date>" when the importer can't be resolved) | admin | `ContentPacks.jsx:542-545` | | ADMIN-11 |
| AD-110 | Admin: "Enable" action on a disabled pack | admin | `ContentPacks.jsx:548-557` | busy "Working…" | ADMIN-11 |
| AD-111 | Admin: "Disable" action opens an inline reason form; reason is required and explicitly noted as recorded in the audit log | admin | `ContentPacks.jsx:558-570, 588-621` | placeholder "Notice received from the rightsholder"; Disable pack / Cancel buttons | ADMIN-11 + PUB-6 |
| AD-112 | "Export" link — downloads the pack as a zip (server-named via `Content-Disposition`); available to anyone who can view this tab, not admin-gated | admin | `ContentPacks.jsx:571-577` | | ADMIN-11 |
| AD-113 | "Remove" action — deletes the pack and all its records | admin | `ContentPacks.jsx:442-452, 578-585` | `confirm()` names the record count and warns "This cannot be undone."; busy "Working…" | ADMIN-11 |
| AD-114 | Pack action failures shown in an inline error banner above the list | admin | `ContentPacks.jsx:429-440, 491` | | ADMIN-11 |
| AD-115 | "Import a pack" form: source choice radio — From a file / From a URL | admin | `ContentPacks.jsx:654-677` | switching source clears/remounts the other input | ADMIN-11 |
| AD-116 | File picker, shown when source = file | admin | `ContentPacks.jsx:682-699` | | ADMIN-11 |
| AD-117 | URL field, shown when source = URL, with a note on server-side fetch limits (http/https only, 50 MiB, JSON or zip) | admin | `ContentPacks.jsx:700-717` | | ADMIN-11 |
| AD-118 | "Game system for this pack" select — "From the pack" default, or an explicit system from the registry | admin | `ContentPacks.jsx:720-741` | | ADMIN-11 |
| AD-119 | "Format" select — "Detect" default, or an explicit format | admin | `ContentPacks.jsx:742-759` | | ADMIN-11 |
| AD-120 | "Records visible to" select — instance default is "members"; explicit "Everyone in the campaign" / "The GM only" options | admin | `ContentPacks.jsx:760-775` | | ADMIN-11 |
| AD-121 | Affirmation box: legal text fetched from the server (never hard-coded in the client), checkbox "I affirm the statement above (version N)", unchecked again after every successful import | admin | `ContentPacks.jsx:169-205, 339-346, 777-784` | loading "Loading the affirmation…" | ADMIN-11 |
| AD-122 | If the affirmation wording changed since the page loaded, a 422 on submit re-fetches and re-renders the new text with an amber "changed" notice and re-arms the checkbox unchecked | admin | `ContentPacks.jsx:351-363, 415-423` | | ADMIN-11 |
| AD-123 | Import outcome banner: "queued — importing in the background" (large pack) or "Imported <name>", plus a bulleted list of import warnings | admin | `ContentPacks.jsx:365-397, 631-652` | | ADMIN-11 |
| AD-124 | Import error shown inline on the form | admin | `ContentPacks.jsx:786` | | ADMIN-11 |
| AD-125 | "Import pack" submit, disabled until affirmed and a source is chosen | admin | `ContentPacks.jsx:348-349, 788-794` | busy "Importing…" | ADMIN-11 |
| AD-126 | "Starter packs" section (instance scope only): explains these ship separately from the image under a redistribution-permitting licence | admin | `ContentPacks.jsx:797-812` | empty "No starter packs are available yet."; load error | ADMIN-11 |
| AD-127 | Starter pack list: name, system key, licence name, description, "Add" button per starter | admin | `ContentPacks.jsx:824-852` | disabled until the (separate) starter affirmation is checked; busy "Adding…" | ADMIN-11 |
| AD-128 | Starter import shares the same affirmation-changed / outcome / error handling as the main import form, with its own affirmed-state and error state | admin | `ContentPacks.jsx:399-427, 813-823` | | ADMIN-11 |
| AD-129 | Import Campaign tab: explains uploading a Quest Board export zip restores it as a new campaign, the importing admin becomes GM, and existing members import as unlinked stubs | admin | `Admin.jsx:1901-1907` | | ADMIN-9 |
| AD-130 | Import success banner: campaign name, unlinked-member-stub count, pointer to campaign settings for assignment | admin | `Admin.jsx:1910-1921` | | ADMIN-9 |
| AD-131 | File picker (.zip required) | admin | `Admin.jsx:1923-1936` | | ADMIN-9 |
| AD-132 | Import error text | admin | `Admin.jsx:1937` | | ADMIN-9 |
| AD-133 | "Import Campaign" submit, disabled with no file chosen | admin | `Admin.jsx:1938-1944` | busy "Importing..." | ADMIN-9 |
| AD-134 | Audit log filter form: Event prefix, Actor ID, Campaign ID, Since / Until (datetime pickers) | admin | `Admin.jsx:1955, 2020-2069` | | ADMIN-10 |
| AD-135 | "Filter" submit — applies the draft filters and resets to page 1 | admin | `Admin.jsx:1999-2003, 2070-2076` | | ADMIN-10 |
| AD-136 | Audit log loading state "Loading audit log…" | admin | `Admin.jsx:2085-2086` | | ADMIN-10 |
| AD-137 | Audit log empty state "No audit log entries match these filters." | admin | `Admin.jsx:2087-2088` | | ADMIN-10 |
| AD-138 | Audit log load-error banner | admin | `Admin.jsx:1991-1995, 2079-2083` | | ADMIN-10 |
| AD-139 | Entries table: Time, Actor (id, or "system" for automated events), Event, Target (type:id), Campaign id, Description | admin | `Admin.jsx:2090-2141` | | ADMIN-10 |
| AD-140 | Click a row with structured context to expand a pretty-printed JSON panel beneath it; chevron (▸/▾) shown only when context exists | admin | `Admin.jsx:2103-2137` | | ADMIN-10 |
| AD-141 | Result-count readout ("X–Y of Z") and Previous/Next pager, disabled at each end | admin | `Admin.jsx:2005-2016, 2144-2166` | 50 rows per page | ADMIN-10 |
| AD-142 | Campaign Settings → Content packs section, visible only to the campaign's GM | GM | `CampaignDetail.jsx:2814-2827` | | CAMP-15 |
| AD-143 | Section heading/description: rules/bestiary content for this campaign only, loaded by the GM, GM-only visibility by default | GM | `ContentPacks.jsx:462-479` | | CAMP-15 |
| AD-144 | Same pack list, status badges, licence line, importer/date line as instance scope, scoped to this campaign's own packs | GM | `ContentPacks.jsx:252-264, 497-546` | same loading/empty/error states as AD-103–109 | CAMP-15 |
| AD-145 | "Enable"/"Disable" pack actions appear only when the viewing GM is also an instance admin | GM (admin only for these two) | `CampaignDetail.jsx:2820-2823`; `ContentPacks.jsx:548-570` | a non-admin GM sees no enable/disable controls at all | CAMP-15 |
| AD-146 | "Export" and "Remove" pack actions available to any GM viewing the section | GM | `ContentPacks.jsx:571-585` | same `confirm()`-gated remove as AD-113 | CAMP-15 |
| AD-147 | Import form (file/URL, game system, format, visibility, affirmation) is identical in shape to the instance form, but "Default" visibility reads "(GM only)" and posts to the campaign-scoped import endpoint | GM | `ContentPacks.jsx:122-123, 770`; `api/contentPacks.js:121-123` | same affirmation-changed and outcome/warning states as AD-121–125 | CAMP-15 |
| AD-148 | No starter-packs section at campaign scope | GM | `ContentPacks.jsx:798` (`!isCampaign` guard) | | CAMP-15 |
| AD-149 | Per-pack licence name + external "terms" link, shown wherever a pack is listed, at either scope | admin, GM | `ContentPacks.jsx:134-167` | | ADMIN-11 + CAMP-15 + PUB-6 |
| AD-150 | Required attribution notice text, shown behind a per-pack "Notice" disclosure | admin, GM | `ContentPacks.jsx:159-164` | | ADMIN-11 + CAMP-15 + PUB-6 |
| AD-151 | The only rightsholder-notice / takedown mechanism anywhere in the frontend is the admin's free-text "Disable" reason on one pack (AD-111); there is no notices inbox, no notice list or history view, and no dedicated public licences/notices page | admin | `ContentPacks.jsx:454-460`; `api/contentPacks.js:133-144` | | PUB-6 + ADMIN-11 (gap — see Notes) |

## Surfaces found

- Admin page shell: header, breadcrumb, ten-tab bar — `Admin.jsx:2174-2292`
- Users tab: table + row-expand detail panel — `Admin.jsx:2295-2387`, `Admin.jsx:52-94` (`UserDetailPanel`)
- Delete-user modal (typed-name confirm) — `Admin.jsx:2454-2511`
- Notification Settings panel — `Admin.jsx:98-291` (`NotificationSettings`)
- Bot Settings panel — `Admin.jsx:450-1143` (`BotSettings`)
- AI capability panel (nested in Bot Settings) — `Admin.jsx:367-413` (`AiCapabilityPanel`)
- Hardware profile panel (nested in Bot Settings) — `AdminHardwareProfile.jsx`
- AI usage panel (nested in Bot Settings) — `AdminAiUsage.jsx`
- Data retention panel — `Admin.jsx:1159-1318` (`RetentionSection`)
- Recordings panel + table — `Admin.jsx:1331-1534` (`RecordingsSection`)
- Backup panel + runs log — `Admin.jsx:1552-1792` (`BackupSection`)
- Wiki suggestion pipeline mode picker — `Admin.jsx:1797-1869` (`LorePipelineSection`)
- Import Campaign panel — `Admin.jsx:1874-1948` (`AdminImportSection`)
- Audit log panel: filter form, table, expandable context row, pager — `Admin.jsx:1957-2169` (`AuditLogSection`)
- ContentPacks component (mounted twice — instance scope on Admin's Content packs tab, campaign scope on Campaign Settings): pack list, per-pack licence disclosure, per-pack inline disable-reason form, import form, affirmation box, starters section — `ContentPacks.jsx`, mounted at `Admin.jsx:2433-2436` and `CampaignDetail.jsx:2814-2827`
- Shared `InlineError` banner component — `InlineError.jsx`
- Shared `ElapsedTimer` (used for an in-flight pack import) — `ElapsedTimer.jsx`

## NO FIT

None. Every capability found a placement under ADMIN-1–11, CAMP-15 or PUB-6, per the placement instructions given for this sweep. AD-151 is a genuine functional gap (no dedicated notices/licences surface exists) rather than an unplaceable row — it's recorded there and flagged again below.

## Notes for the designer

- **Two separate, oddly-named "retention" settings exist and could confuse a redesign.** The "Data retention" tab (ADMIN-5) sets whether audio is trashed/kept-for-N-days/kept-forever, plus a separate transcript-retention mode. The "Recordings" tab (ADMIN-6) has its *own* single "Audio Trash Retention (days)" field controlling only how long trashed audio survives before permanent deletion. They read/write different endpoints (`fetchRetentionPolicy`/`updateRetentionPolicy` vs `fetchAudioRetention`/`setAudioRetention`) and are easy to conflate — worth consolidating into one settings surface.
- **The bot API key, once regenerated, is shown exactly once** in a highlighted box with no way to view it again — losing that screen means starting over. Same pattern for the Discord bot token entry (write-only field).
- **Deleting a user is blocked, not merged/transferred, when they own a campaign.** The modal names the owned campaigns and tells the admin to use `PUT /api/admin/campaigns/{id}/owner` by hand — there's no button for it on this screen, so an admin has to leave the modal to unblock it.
- **The AI capability panel, hardware profile, and AI usage panel are stacked in that order at the very top of Bot Settings**, ahead of every configuration field — a self-hoster diagnosing a bad summary reads "what's wrong" and "what it costs" before they ever reach the endpoint fields that caused it.
- **Whisper and LLM "Test connection" buttons only appear once that provider is already saved as configured** — there's no way to test an endpoint before saving it.
- **Provider auto-detection is heuristic and can silently misfire**: LLM detection matches on hostname substrings (`anthropic.com`, `openai.com`, `:11434`) and falls back to llama.cpp for everything else; ASR detection only recognises `api.openai.com`/`api.groq.com`. Both selects default to "Detect" and show the currently-resolved guess as parenthetical text rather than a validated fact.
- **The content-pack affirmation text is never hard-coded** — it's fetched from the server on every mount, and a stale copy is caught and re-shown live if the server's wording changes between page-load and submit (a 422 mid-import). Any mockup of this screen needs a real affirmation string, not placeholder copy, or it will misrepresent how this actually behaves.
- **Enable/Disable on a content pack is admin-only even at campaign scope** — a GM who is not also an instance admin can Export and Remove their own campaign's pack, but cannot Enable or Disable it (there is no GM-facing disable at all; disabling is deliberately the host's action, done in response to a rightsholder notice).
- **There is no rightsholder-notices inbox, list, or public licences page anywhere in the frontend today.** The entire mechanism is: an admin types a free-text reason into a per-pack "Disable" box, and it's recorded to the audit log. `PUB-6` ("Rules content licences and notices") is explicitly marked "new"/"not drawn" in the skeleton and this confirms nothing backs it yet on the frontend — worth flagging to whoever owns the backend rightsholder-notices table (`rightsholder_notices`, per the webapp migration history) that its only current UI touchpoint is this one disable-reason field.
- **A large content-pack import (over 2 MiB) runs in a background worker** and the row polls itself every 3 seconds with a live elapsed timer, rather than blocking the "Import pack" button — easy to lose in a mockup that only shows the synchronous case.
- **Audit log rows only expand when they carry structured `context`** — the chevron itself is conditionally rendered, so a row with none looks visually different (no chevron) from one collapsed.
- **The Bot Settings tab is a single very long scrolling form** (capability panel, hardware panel, usage panel, API key, bot URL + test, bot token, Whisper block, LLM block, campaign-override toggle, one Save at the bottom) — a strong candidate for the redesign's "sections" treatment (skeleton item 3) rather than one flat tab.
- **The "Let campaigns bring their own AI providers" toggle is instance-wide and is the only gate** on a feature otherwise configured entirely on each campaign's own settings page (CAMP-13) — worth keeping visibly linked to CAMP-13 in any redesign since they're easy to place on unrelated screens.
- **Delete-user and Remove-pack are the only two `confirm()`-based destructive actions in this area that also carry a *typed* second confirmation** (typed name) or an explicit record count in the browser `confirm()` text — the rest of the destructive actions here (regenerate bot key, run backup now, disable a pack) use a plain `confirm()` or no confirmation beyond a reason field.
