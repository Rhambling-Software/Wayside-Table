# Ledger SH: shell, public pages, Home and Profile

Scope read: `webapp/frontend/src/App.jsx` (214 lines), `src/main.jsx` (27), `src/components/NavBar.jsx` (157),
`src/components/AuthGuard.jsx` (23), `src/components/ErrorBoundary.jsx` (61), `src/components/LoadingScreen.jsx` (15),
`src/components/BlockedState.jsx` (51), `src/components/InlineError.jsx` (48), `src/components/CampaignContext.jsx` (68),
`src/components/NeedsYou.jsx` (111), `src/components/GameSystemSelect.jsx` (75), `src/hooks/useAuth.jsx` (64),
`src/hooks/useTheme.jsx` (75), `src/hooks/useUnsavedChangesWarning.jsx` (124), `src/pages/Dashboard.jsx` (586),
`src/pages/Login.jsx` (70), `src/pages/AuthError.jsx` (28), `src/pages/JoinCampaign.jsx` (251),
`src/pages/HelpPage.jsx` (155), `src/pages/PublicAnalytics.jsx` (170), `src/pages/Profile.jsx` (940),
`src/help/joining-a-campaign.md` (161), `src/help/running-your-first-campaign.md` (258), `src/vocabulary.js` (79, labels cited inline).

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| SH-001 | `/login` route | public | `webapp/frontend/src/App.jsx:146` | | PUB-1 |
| SH-002 | `/auth-error` route | public | `App.jsx:147` | | PUB-2 |
| SH-003 | `/analytics/share/:token` route | public | `App.jsx:148` | | PUB-4 |
| SH-004 | `/join/:code` route, deliberately outside the authenticated shell (no NavBar chrome) | public | `App.jsx:152` | | PUB-3 |
| SH-005 | `/help` and `/help/:guide` routes, public so an invite/login page can link to them pre-account | public | `App.jsx:156-157` | | PUB-5 |
| SH-006 | Legacy URL redirect: `/campaigns/:id/lore` and `/campaigns/:id/wiki/entries` silently forward to the wiki front page, no chrome painted first | user | `App.jsx:58-61,161-162` | invisible redirect | WIKI-1 |
| SH-007 | Legacy URL redirect: `/sessions/:id/recording` forwards to `/sessions/:id#recording` (kept because it's bookmarked/linked from Discord) | user | `App.jsx:68-71,163` | invisible redirect | SESS-2 + TABLE-4 |
| SH-008 | Single shared authenticated shell: one `AuthGuard` + one `NavBar`/`AppLayout` wraps every signed-in route (`/dashboard`, `/campaigns/:id`, `/sessions/:id`(+`/shelf`,`/table`), `/profile`, `/campaigns/:id/planning`, `/highlights`, `/analytics`, the wiki family, `/admin`) | user | `App.jsx:82-91,167-194` | | SH-1 |
| SH-009 | Catch-all route: any unmatched path redirects to `/dashboard` (which then re-gates through AuthGuard, so a signed-out visitor ends up bounced twice, first to `/dashboard` then to `/login`) | public + user | `App.jsx:197` | | PUB-7 |
| SH-010 | Root-level route error screen: any render error thrown by a matched route (not just component-tree errors) shows "Something went wrong.", optional message, "Try again" (reloads the page — re-rendering the same throwing route would just throw again) and "Go to dashboard" | user | `App.jsx:118-137,144`, `components/ErrorBoundary.jsx:13-36` | | PUB-7 |
| SH-011 | Lazy route-chunk loading fallback: full-viewport "Loading…" while a code-split page's JS downloads, shared by every lazily-loaded page in one Suspense boundary around the whole route table | user | `App.jsx:103-116`, `components/LoadingScreen.jsx` | | PUB-7 + SH-7 |
| SH-012 | Outer error boundary around the whole app (catches errors that happen before the router even mounts, e.g. in `AuthProvider`/`ThemeProvider`), same "Something went wrong." screen but "Try again" resets local state instead of reloading | user | `main.jsx:20-25`, `components/ErrorBoundary.jsx:42-60` | | PUB-7 |
| SH-013 | Stale-deploy recovery: a lazy chunk 404s after a redeploy (`vite:preloadError`) triggers one automatic full page reload to fetch fresh asset hashes, rate-limited to once per 10s so a genuinely missing chunk can't reload-loop | user | `main.jsx:7-18` | | PUB-7 + SH-7 |
| SH-014 | `Login` is the one page loaded eagerly (not code-split) so a cold, logged-out visit has no second chunk round-trip | public | `App.jsx:25-31` | | PUB-1 |
| SH-015 | Theme applies at the app root regardless of route, above the router | user | `App.jsx:207-212` | | SH-4 |
| SH-016 | Router created once at module scope (not in React state) so remounts/StrictMode double-invoke can't leave duplicate history listeners — invisible to the user but the reason navigation stays reliable | user | `App.jsx:201-205` | dev-only nuance | SH-7 |
| SH-017 | App bar brand link "Quest Board" → `/dashboard` | user | `components/NavBar.jsx:82-87` | | SH-1 |
| SH-018 | Campaign switcher dropdown — only rendered once the user belongs to more than one campaign; choosing one navigates to `/campaigns/:id` | user | `NavBar.jsx:89-105` | states: 0 campaigns → nothing shown; 1 campaign & not currently inside it → nothing shown either (dropdown needs >1, and the plain-text fallback needs an already-active campaign); ≥2 campaigns → dropdown | SH-2 |
| SH-019 | Active-campaign name shown as plain (non-clickable) text instead of the dropdown, when the user belongs to exactly one campaign and is inside it | user | `NavBar.jsx:106-112` | | SH-2 |
| SH-020 | In-campaign nav links: Sessions, Wiki, Highlights, only shown while inside a campaign | member | `NavBar.jsx:114-127`, labels from `vocabulary.js:24,28,34` | current page shown via bold/active text style | SH-3 |
| SH-021 | In-campaign nav link: Prep — GM only (a non-GM visiting the URL directly is bounced by the page itself, so the link isn't shown to avoid a link that exists only to reject you) | GM | `NavBar.jsx:119-121`, label `vocabulary.js:26` | | SH-3 |
| SH-022 | Contextual nav links stay visible on session pages whose URL carries no campaign id (`/sessions/:id`, `.../shelf`, `.../table`) because the page declares its campaign; the declaration is tied to the current path so it can't go stale, and doesn't flicker off/on when moving between two sessions of the same campaign | user | `components/CampaignContext.jsx:33-67` | | SH-3 |
| SH-023 | Signed-in display name shown in the app bar (hidden on narrow/phone widths) | user | `NavBar.jsx:73,130-134` | phone: hidden (`sm:inline`) | SH-1 |
| SH-024 | "Profile" link in the user cluster | user | `NavBar.jsx:135-137` | | SH-4 |
| SH-025 | "Admin" link in the user cluster, instance admins only | admin | `NavBar.jsx:138-142` | | SH-4 |
| SH-026 | Theme toggle button (☀/☾ icon, tooltip names the *other* mode) | user | `NavBar.jsx:143-149` | | SH-4 |
| SH-027 | "Sign out" link → `/auth/logout` (plain anchor, full page navigation) | user | `NavBar.jsx:150-152` | | SH-4 |
| SH-028 | Campaign list backing the switcher is fetched once per app-shell mount (not per navigation) and fails silently — no error shown anywhere if it can't load, the switcher/links simply don't appear | user | `NavBar.jsx:62-71` | error state = invisible | SH-1 |
| SH-029 | Narrow-screen layout: the whole bar wraps as one flex row (campaign links drop to a second line) rather than overflowing or hiding behind a menu; no breakpoint JS | user | `NavBar.jsx:21-23,78-80` | phone-only wrapping behaviour, no "Contents" sheet yet | SH-1 |
| SH-030 | Session-check loading screen while the initial `/api/me` probe is in flight, before any protected route renders | user | `components/AuthGuard.jsx:13-15` | | PUB-7 + SH-7 |
| SH-031 | Not signed in → redirected to `/login` from any protected route | public | `AuthGuard.jsx:17-19` | | PUB-1 |
| SH-032 | Mid-session expiry: any authenticated request that comes back 401 clears the API cache, drops the user, and force-redirects to `/login` — silently, with no "your session expired" message distinguishing it from a normal signed-out visit | user | `hooks/useAuth.jsx:24-36` | | PUB-1 + SH-7 |
| SH-033 | Reusable "not for you" full-page state: centered message, optional detail line, and a deepest-first list of links back out (used by GM-only surfaces like Prep and several wiki pages) | member | `components/BlockedState.jsx` | | SH-7 |
| SH-034 | Reusable inline failure pattern: short red text beside the control that failed, plus an optional "Try again" retry button; two looks — plain text inline, or boxed with a border when it owns the top of a panel/form | user | `components/InlineError.jsx` | renders nothing at all when there's no message (no empty error box) | SH-7 |
| SH-035 | Browser-level unsaved-changes guard: closing the tab, reloading, or typing a new URL while an edit is dirty shows the browser's own generic "Leave site?" dialog (text is not customizable) | user | `hooks/useUnsavedChangesWarning.jsx:37-52` | only armed once the page has been interacted with; never fires with nothing to lose | SH-7 |
| SH-036 | In-app unsaved-changes prompt: any SPA navigation to a different page (nav bar click, Back button, programmatic `navigate()`) while an edit is dirty shows a custom confirm: "You have unsaved changes on this page. They will be lost if you leave. Leave anyway?" | user | `hooks/useUnsavedChangesWarning.jsx:72-121` | only triggers on a change of pathname — an in-page `?tab=` switch or a `#recording` anchor jump does not prompt | SH-7 |
| SH-037 | Initial theme follows the OS's `prefers-color-scheme` when the user has never explicitly toggled it (no longer defaults to dark for everyone) | user | `hooks/useTheme.jsx:15-30` | private-browsing: falls back the same way each load since the choice can't persist | SH-4 |
| SH-038 | Theme toggle applies site-wide instantly and persists the explicit choice (localStorage) so it survives future visits on the same browser | user | `hooks/useTheme.jsx:36-67` | | SH-4 |
| SH-039 | Private-browsing edge case: if `localStorage` throws, the toggled theme still applies for the current session, just doesn't persist | user | `hooks/useTheme.jsx:55-59` | | SH-4 |
| SH-040 | "Needs you" section — absent entirely when nothing is pending (no empty-state box, no "all caught up" message) | user | `components/NeedsYou.jsx:73-79` | empty → renders null | HOME-1 |
| SH-041 | Needs-you item: "Session in progress" (red badge) | user | `NeedsYou.jsx:30` | | HOME-1 + TABLE-1/2 |
| SH-042 | Needs-you item: "Vote on a time" (indigo badge), for a session with an open time vote | user | `NeedsYou.jsx:31` | | HOME-1 + SESS-1 |
| SH-043 | Needs-you item: "RSVP" (amber badge), for a confirmed/tentative session with no answer yet | user | `NeedsYou.jsx:32` | | HOME-1 + SESS-2 |
| SH-044 | Needs-you item: "Transcript to review" (blue badge) | GM | `NeedsYou.jsx:33-36` | | HOME-1 + SESS-4 |
| SH-045 | Needs-you item: "Suggested wiki updates" (emerald badge), shows a count ("N waiting") instead of a date | GM | `NeedsYou.jsx:37-40,45-48`, label `vocabulary.js:45` | | HOME-1 + WIKI-10 |
| SH-046 | Each needs-you row shows the campaign name and, where relevant, a formatted date/time ("Sep 15, 6:00 PM") on the right | user | `NeedsYou.jsx:43-56,99-102` | | HOME-1 |
| SH-047 | Every needs-you row is a link straight to where the action is done | user | `NeedsYou.jsx:86-104` | | HOME-1 |
| SH-048 | An item of a kind this build doesn't recognise is silently dropped from the list rather than rendered wrong | user | `NeedsYou.jsx:82-84` | forward-compat state | HOME-1 |
| SH-049 | Needs-you list failing to load never takes the dashboard down with it — it just renders as empty, with no error shown | user | `NeedsYou.jsx:61-71` | error state = invisible | HOME-1 |
| SH-050 | Game-system picker: registry dropdown with "Free text / Other" as the first/default option, plus a free-text input that shows only in free-text mode | user | `components/GameSystemSelect.jsx` | loading: "Loading game systems…"; empty registry: "No registry systems available — use free text."; linked mode shows a "Linked" pill by the field label | HOME-2 |
| SH-051 | Game-system picker can be fully disabled by its caller (shared control; not currently exercised with `disabled` on the Dashboard create form) | user | `GameSystemSelect.jsx:31,49,67` | | HOME-2 |
| SH-052 | Dashboard: "Your Campaigns" heading and Import / Join / New Campaign action buttons, mutually exclusive (opening one closes the others) | user | `pages/Dashboard.jsx:305-332` | | HOME-1 |
| SH-053 | New Campaign form: name (required), game system (registry or free text via SH-050), description (optional) | user | `Dashboard.jsx:334-380` | inline error; "Creating..." busy/disabled submit | HOME-2 |
| SH-054 | New campaign is prepended to the list optimistically with a GM role badge, on successful create | user | `Dashboard.jsx:227-251` | | HOME-2 |
| SH-055 | Join form: single "Invite link or code" field, accepts either the bare code or a full pasted link | user | `Dashboard.jsx:383-420`, `api/invites.js` (`inviteCodeFrom`) | inline error; "Joining..." busy/disabled submit | HOME-3 |
| SH-056 | Join outcome "joined": campaign list is re-fetched (not spliced) and the form closes | user | `Dashboard.jsx:260-265` | | HOME-3 |
| SH-057 | Join outcome "requested" (the campaign's GM approves new members): no card is added; a notice explains the join is pending and names the campaign | user | `Dashboard.jsx:266-271` | | HOME-3 |
| SH-058 | Join outcome "already a member": notice says so by campaign name, no duplicate card | user | `Dashboard.jsx:272-274` | | HOME-3 |
| SH-059 | Import form: explains the new-campaign/ownership/unlinked-stub consequences, `.zip` file picker (required) | user | `Dashboard.jsx:422-477` | inline error; "Importing..." busy/disabled submit, disabled until a file is chosen | HOME-2 |
| SH-060 | Import success panel: "Import successful: <name>", plus a pluralized count of unlinked member stubs to assign afterward | user | `Dashboard.jsx:432-442` | | HOME-2 |
| SH-061 | Campaign list loading state: "Loading campaigns..." | user | `Dashboard.jsx:483` | | HOME-1 |
| SH-062 | Campaign list load error shown as plain red text of the raw error message | user | `Dashboard.jsx:484` | | HOME-1 |
| SH-063 | Empty state: "No campaigns yet. Create one or join with an invite code." | user | `Dashboard.jsx:485-489` | | HOME-1 |
| SH-064 | Active campaign card: name, "Linked" pill if the game system is a registry match, GM/Player role badge, whole card (minus the countdown) links to the campaign | user | `Dashboard.jsx:84-130` | | HOME-1 |
| SH-065 | Per-campaign "Next session in Xd Yh" countdown link, live-updating every 60s, hidden once there's no upcoming confirmed session or the countdown has lapsed | user | `Dashboard.jsx:30-82` | none/expired → nothing rendered | HOME-1 + SESS-2 |
| SH-066 | "No active campaigns. Archived campaigns are listed below." helper line | user | `Dashboard.jsx:499-503` | | HOME-1 + HOME-4 |
| SH-067 | Archived Campaigns section: heading, "Hidden from the default active list" note, cards visually dimmed with an "Archived" badge and no countdown | user | `Dashboard.jsx:100-104,505-523` | | HOME-4 |
| SH-068 | Deleted Campaigns (trash) section: red heading, "Restorable until they are purged" note, only shown when non-empty | user | `Dashboard.jsx:525-535` | | HOME-4 |
| SH-069 | Trash row: campaign name, and either "Permanently deleted in Xd Yh" or "Awaiting the next purge" once that countdown has lapsed | user | `Dashboard.jsx:543-554` | | HOME-4 |
| SH-070 | Restore button per trashed campaign; "Restoring…" busy label, disabled while in flight; list re-fetched (not spliced) on success | owner | `Dashboard.jsx:210-225,555-562` | | HOME-4 |
| SH-071 | Trash section error message | owner | `Dashboard.jsx:536` | | HOME-4 |
| SH-072 | Bottom-of-dashboard help footer linking to both guides | user | `Dashboard.jsx:569-581` | | HOME-1 + PUB-5 |
| SH-073 | Already-authenticated visitor landing on `/login` is auto-redirected to `/dashboard` | user | `pages/Login.jsx:23-28` | | PUB-1 |
| SH-074 | Login loading state ("Loading…") while the session check is in flight | public | `Login.jsx:30-36` | | PUB-1 |
| SH-075 | Login heading "Quest Board" and a tagline naming the product's actual scope (scheduling, recording/summaries, wiki) | public | `Login.jsx:41-47` | | PUB-1 |
| SH-076 | "Sign in" button → `/auth/login` (kicks off the OIDC flow) | public | `Login.jsx:49-54` | | PUB-1 |
| SH-077 | "New here?" footer links to both end-user guides | public | `Login.jsx:56-65` | | PUB-1 + PUB-5 |
| SH-078 | Sign-in failure message read from `?message=` query param, with a generic fallback when absent | public | `pages/AuthError.jsx:9-10` | | PUB-2 |
| SH-079 | Warning icon and "Sign-in failed" heading | public | `AuthError.jsx:15-16` | | PUB-2 |
| SH-080 | "Back to login" button → `/login` | public | `AuthError.jsx:18-23` | | PUB-2 |
| SH-081 | Invite-preview loading state ("Loading…") while the code's preview and/or the auth check are in flight | public | `pages/JoinCampaign.jsx:168-174` | | PUB-3 |
| SH-082 | Dead-invite state: single message for every failure (unknown, revoked, expired, used up, or an archived/deleted campaign) — "This invite link doesn't work" / "This invite link is no longer valid. Ask your GM for a new one.", with a link back to Quest Board | public | `JoinCampaign.jsx:43-44,180-193` | | PUB-3 |
| SH-083 | Valid invite preview: campaign name, member count, and "invited by <GM name>" when known | public | `JoinCampaign.jsx:195-205` | | PUB-3 |
| SH-084 | Already-a-member state, checked before offering to join: "You're already in this campaign." + "Open <name>" button | user | `JoinCampaign.jsx:132-146,207-218` | checked from the user's own campaign list, not exposed by the public invite preview itself | PUB-3 |
| SH-085 | "Join campaign" button for a signed-in, not-yet-a-member visitor; "Joining…" busy label, disabled while in flight | user | `JoinCampaign.jsx:148-166,219-232` | | PUB-3 |
| SH-086 | Join inline error | user | `JoinCampaign.jsx:221-223` | | PUB-3 |
| SH-087 | Signed-out visitor: "Sign in to join" link → `/auth/login?next=/join/:code`, with a note that they'll land straight back on the invite afterward | public | `JoinCampaign.jsx:233-244` | | PUB-3 + PUB-1 |
| SH-088 | "Request sent" state (the campaign's GM approves new members): reached either by pressing Join here, or by arriving back with `?requested=1` after a sign-up that auto-redeemed the invite; explains the wait and links to the dashboard | user | `JoinCampaign.jsx:68-92,113-114,176-178` | | PUB-3 |
| SH-089 | Race-condition outcome "already_member" returned by the join call itself (e.g. joined in another tab) flips the page to the already-a-member view | user | `JoinCampaign.jsx:155-158` | | PUB-3 |
| SH-090 | Default join outcome navigates straight into the new campaign | user | `JoinCampaign.jsx:159` | | PUB-3 + CAMP |
| SH-091 | "New to Quest Board?" footer link to the player guide, shown on every state of the join page | public | `JoinCampaign.jsx:56-66` | | PUB-3 + PUB-5 |
| SH-092 | Help index at `/help`: heading, list of the two guide links | public | `pages/HelpPage.jsx:135-150` | | PUB-5 |
| SH-093 | An unknown/missing `:guide` value falls back to the same index listing rather than an error page | public | `HelpPage.jsx:99-101,135-150` | | PUB-5 |
| SH-094 | Rendered guide body: markdown with app-styled headings, paragraphs, lists, bold/italic, rule, blockquote, inline code and code blocks | public | `HelpPage.jsx:35-97,119-121` | | PUB-5 |
| SH-095 | Internal links (starting with `/`) inside a guide stay in the SPA; everything else opens in a new tab with `rel=noopener` | public | `HelpPage.jsx:36-55` | | PUB-5 |
| SH-096 | "Quest Board / Help" breadcrumb header, brand links back to `/dashboard` | user | `HelpPage.jsx:104-116` | | PUB-5 |
| SH-097 | Cross-link at the bottom of each guide to the other guide | public | `HelpPage.jsx:122-132` | | PUB-5 |
| SH-098 | Guide content: "Joining a campaign" (full guide) | public | `src/help/joining-a-campaign.md:1` | | PUB-5 |
| SH-099 | Guide section: Getting in | public | `joining-a-campaign.md:11` | | PUB-5 |
| SH-100 | Guide section: Connect your Discord account | public | `joining-a-campaign.md:36` | | PUB-5 |
| SH-101 | Guide section: Say when you can play | public | `joining-a-campaign.md:56` | | PUB-5 |
| SH-102 | Guide section: The dashboard | public | `joining-a-campaign.md:76` | | PUB-5 |
| SH-103 | Guide section: Keeping the calendar honest | public | `joining-a-campaign.md:85` | | PUB-5 |
| SH-104 | Guide section: During a session | public | `joining-a-campaign.md:100` | | PUB-5 |
| SH-105 | Guide section: Being recorded | public | `joining-a-campaign.md:114` | | PUB-5 |
| SH-106 | Guide section: Finding out what happened | public | `joining-a-campaign.md:128` | | PUB-5 |
| SH-107 | Guide section: Your character | public | `joining-a-campaign.md:143` | | PUB-5 |
| SH-108 | Guide section: Leaving | public | `joining-a-campaign.md:152` | | PUB-5 |
| SH-109 | Guide content: "Running your first campaign" (full guide) | public | `src/help/running-your-first-campaign.md:1` | | PUB-5 |
| SH-110 | Guide section: 1. Make the campaign (incl. Owner vs GM sub-section) | public | `running-your-first-campaign.md:12` | | PUB-5 |
| SH-111 | Guide section: 2. Set the campaign's timezone | public | `running-your-first-campaign.md:62` | | PUB-5 |
| SH-112 | Guide section: 3. Invite your players | public | `running-your-first-campaign.md:71` | | PUB-5 |
| SH-113 | Guide section: 4. Connect Discord | public | `running-your-first-campaign.md:110` | | PUB-5 |
| SH-114 | Guide section: 5. Schedule the first session | public | `running-your-first-campaign.md:140` | | PUB-5 |
| SH-115 | Guide section: 6. Prep | public | `running-your-first-campaign.md:164` | | PUB-5 |
| SH-116 | Guide section: 7. Record a session | public | `running-your-first-campaign.md:186` | | PUB-5 |
| SH-117 | Guide section: 8. What comes out the other side | public | `running-your-first-campaign.md:214` | | PUB-5 |
| SH-118 | Guide section: 9. Housekeeping | public | `running-your-first-campaign.md:230` | | PUB-5 |
| SH-119 | Guide section: When something is not working | public | `running-your-first-campaign.md:247` | | PUB-5 |
| SH-120 | Public analytics loading state ("Loading analytics…") | public | `pages/PublicAnalytics.jsx:48-54` | | PUB-4 |
| SH-121 | Public analytics error state (plain red text, no retry) | public | `PublicAnalytics.jsx:56-62` | | PUB-4 |
| SH-122 | Header: "Campaign Analytics" eyebrow label, campaign name, and a "Quest Board" link | public | `PublicAnalytics.jsx:67-81` | the link points at `/`, which is not a defined route — see Notes | PUB-4 |
| SH-123 | Session overview stat cards: Total, Completed, Upcoming, Cancelled | public | `PublicAnalytics.jsx:86-94` | | PUB-4 |
| SH-124 | Frequency stats: average gap between sessions (with a "need at least 2 completed sessions" sub-note when under that threshold) and sessions completed in the last 30 days | public | `PublicAnalytics.jsx:97-110` | | PUB-4 |
| SH-125 | Members table: name, GM tag, attendance % + fraction, vote-participation % + fraction | public | `PublicAnalytics.jsx:112-160` | empty: "No members found." | PUB-4 |
| SH-126 | Rate colour-coding: ≥80% green, ≥50% yellow, below red; unknown/null shown as "—" in grey | public | `PublicAnalytics.jsx:12-22` | | PUB-4 |
| SH-127 | Footnote: attendance/vote participation only counts sessions created after each member joined | public | `PublicAnalytics.jsx:161-163` | | PUB-4 |
| SH-128 | Profile header: "Back to Dashboard" link + "Profile" breadcrumb, its own header separate from the shared NavBar above it | user | `pages/Profile.jsx:370-376` | see Notes — this duplicates the shared app bar | HOME-5 |
| SH-129 | Read-only display of the OIDC-provided display name | user | `Profile.jsx:383-385` | | HOME-5 |
| SH-130 | Field: Display name override, placeholder shows the current OIDC name, helper text explains blank = use OIDC name | user | `Profile.jsx:390-405` | | HOME-5 |
| SH-131 | Field: Timezone dropdown (~36 IANA zones), default "Use browser default" | user | `Profile.jsx:407-421` | | HOME-5 |
| SH-132 | Toggle: "Receive post-session recap emails", helper text notes it needs SMTP configured by an admin | user | `Profile.jsx:424-441` | | HOME-5 + HOME-6 |
| SH-133 | Toggle: "Email me calendar invites" (self-updating/self-cancelling .ics on confirm/reschedule), same SMTP caveat | user | `Profile.jsx:443-461` | | HOME-5 + HOME-6 + EXT-6 |
| SH-134 | "Save changes" button; "Saving..." busy/disabled state; inline error; "Saved!" confirmation auto-clearing after 3s | user | `Profile.jsx:463-475` | | HOME-5 |
| SH-135 | Availability panel intro: notes times are interpreted in the user's own timezone (shows the resolved zone, saved or browser-detected) | user | `Profile.jsx:478-483` | | HOME-5 |
| SH-136 | Weekly availability: loading state, empty state ("No recurring windows set. Add one below.") | user | `Profile.jsx:490-498` | | HOME-5 |
| SH-137 | Weekly availability window row: weekday select, start time, end time, remove (✕) button | user | `Profile.jsx:499-533` | | HOME-5 |
| SH-138 | "+ Add window" button, appends a default Monday 18:00–22:00 window | user | `Profile.jsx:208-209,535-541` | | HOME-5 |
| SH-139 | "Save availability" button; disabled while saving or still loading; inline error; "Saved!" confirmation (auto-clears after 3s) | user | `Profile.jsx:219-233,545-557` | | HOME-5 |
| SH-140 | Absences: loading state, empty state ("No absences recorded.") | user | `Profile.jsx:565-571` | | HOME-5 |
| SH-141 | Absence row: date range, optional note (truncated), Delete button | user | `Profile.jsx:572-593` | | HOME-5 |
| SH-142 | Add-absence form: start date (required), end date (required), optional note | user | `Profile.jsx:596-623` | inline error; "Adding..." busy/disabled submit | HOME-5 |
| SH-143 | Danger zone explanation: deleting removes the account and all campaign memberships; recorded contributions are anonymized to "Deleted user"; irreversible | user | `Profile.jsx:637-643` | | HOME-5 |
| SH-144 | "Download your data first" block: lists campaigns the user GMs, with a per-campaign Export button, shown only while that's true | GM | `Profile.jsx:645-665` | | HOME-5 + CAMP-17 |
| SH-145 | Note that deleting the Quest Board account does not delete the identity-provider login (re-signing in creates a new empty account) | user | `Profile.jsx:667-670` | | HOME-5 |
| SH-146 | "Delete account" button opens the delete-account dialog | user | `Profile.jsx:333-338,672-678` | | HOME-5 |
| SH-147 | Delete-account dialog: typed-name confirmation — must type the exact current display name to enable the delete button | user | `Profile.jsx:880-892,928` | | HOME-5 |
| SH-148 | Delete-account dialog, ownership-blocking state: lists campaigns the user owns (each a link to the campaign) with instructions to transfer ownership first, and a note that a trashed campaign needs restoring before it can be transferred | owner | `Profile.jsx:894-912` | 409 response from the backend | HOME-5 |
| SH-149 | Delete-account dialog: generic inline error when deletion fails for another reason | user | `Profile.jsx:913-915` | | HOME-5 |
| SH-150 | Delete-account dialog: Cancel button | user | `Profile.jsx:340-345,917-923` | | HOME-5 |
| SH-151 | Delete-account dialog: "Delete permanently" button, disabled until the typed name matches exactly; "Deleting…" busy label | user | `Profile.jsx:925-933` | | HOME-5 |
| SH-152 | Successful account deletion hard-navigates to `/auth/logout`, clearing the session server-side and landing on login | user | `Profile.jsx:347-357` | | HOME-5 + PUB-1 |
| SH-153 | Connected Accounts panel intro: linking lets the Discord bot identify you | user | `Profile.jsx:684-687` | | HOME-5 |
| SH-154 | Post-link success banner: "<Platform> account linked successfully!", driven by a `?linked=` query param on return from the bot's linking flow | user | `Profile.jsx:92-94,688-690` | | HOME-5 |
| SH-155 | Connected accounts loading state | user | `Profile.jsx:692-693` | | HOME-5 |
| SH-156 | Discord row: shows linked platform user id (monospace) and a "verified" tag once verified; "Unlink" button when linked | user | `Profile.jsx:696-717` | | HOME-5 |
| SH-157 | Discord status copy, three states: verified ("Linked and verified through the Discord bot."), linked-but-unverified ("...Bot features stay disabled until verification completes."), not linked (instructs to run `/link` in Discord, explains the bot DMs a link to finish, notes IDs can't be typed by hand) | user | `Profile.jsx:718-742` | | HOME-5 |
| SH-158 | Matrix (and other non-Discord) links list: empty state ("No manual account links yet."), else platform label, id (monospace), verified tag, Unlink button | user | `Profile.jsx:745-771` | | HOME-5 |
| SH-159 | Add-link form: text input ("Matrix user ID") + Link button; "Linking..." busy label, disabled while empty or saving; the platform is hard-coded to "matrix" with no UI to pick another, despite the code supporting multiple platforms | user | `Profile.jsx:89,775-799` | see Notes — dead capability | HOME-5 |
| SH-160 | Add-link helper text and inline error | user | `Profile.jsx:794-798` | | HOME-5 |
| SH-161 | Calendar subscription panel intro: read-only feed of confirmed sessions across every campaign, subscribe via "Add by URL"/webcal | user | `Profile.jsx:802-808` | | HOME-5 + EXT-6 |
| SH-162 | Calendar feed loading state | user | `Profile.jsx:810-811` | | HOME-5 |
| SH-163 | No feed yet: "Generate calendar feed" button; "Generating..." busy label | user | `Profile.jsx:850-859` | | HOME-5 |
| SH-164 | Feed exists: read-only URL field (monospace), "Copy" button with a transient "Copied!" (2s) confirmation | user | `Profile.jsx:812-829` | | HOME-5 |
| SH-165 | "Regenerate" button (tooltip: old URL stops working), gated by a confirm dialog warning that any subscribed calendar app immediately stops updating | user | `Profile.jsx:133-142,830-839` | | HOME-5 |
| SH-166 | "Revoke" button, gated by a confirm dialog warning the subscribed URL stops working immediately | user | `Profile.jsx:144-162,840-847` | | HOME-5 |
| SH-167 | Calendar feed inline error | user | `Profile.jsx:861` | | HOME-5 |

## Surfaces found

- App bar / NavBar — brand, campaign switcher, in-campaign links, user cluster (`components/NavBar.jsx`)
- AuthGuard's loading and redirect states (`components/AuthGuard.jsx`)
- Root-level route error screen, reached via the router's own `errorElement` (`App.jsx:118-137`)
- Outer `ErrorBoundary`/`ErrorFallback` around the whole app, reached only if something throws before the router mounts (`components/ErrorBoundary.jsx`, `main.jsx:20-25`)
- Full-viewport `LoadingScreen`, shared by the auth probe and the lazy-route Suspense boundary (`components/LoadingScreen.jsx`)
- `BlockedState` — shared "not for you" full-page pattern (`components/BlockedState.jsx`)
- `InlineError` — shared inline failure pattern, plain and boxed looks (`components/InlineError.jsx`)
- Dashboard: create-campaign form, join form, import form, NeedsYou section, active/archived/trash campaign lists, help footer (`pages/Dashboard.jsx`)
- "Needs you" section on the dashboard (`components/NeedsYou.jsx`)
- Game-system registry picker, used by the Dashboard create form (`components/GameSystemSelect.jsx`)
- Login page (`pages/Login.jsx`)
- Sign-in-failed page (`pages/AuthError.jsx`)
- Invite-landing page and its Requested/dead-link/already-a-member sub-states (`pages/JoinCampaign.jsx`)
- Help index and per-guide reader (`pages/HelpPage.jsx`)
- Public (token-shared) analytics page (`pages/PublicAnalytics.jsx`)
- Profile page: profile form, availability, absences, danger zone + delete-account dialog, connected accounts, calendar subscription (`pages/Profile.jsx`)
- The two help guides as content: `src/help/joining-a-campaign.md`, `src/help/running-your-first-campaign.md`

## NO FIT

None. Every feature found in this scope placed onto an existing skeleton surface (mostly PUB, SH, HOME, with secondary references into SESS/WIKI/TABLE/CAMP/EXT for where a shell control or dashboard link leads).

## Notes for the designer

- **Profile duplicates the app bar.** `/profile` renders inside the shared `AppLayout` (so the NavBar is already above it) *and* its own header with a "Back to Dashboard" breadcrumb (SH-128). No other page in scope does this — HelpPage and PublicAnalytics have their own header only because they're public routes outside the shell entirely.
- **The Matrix/Discord "Add link" form only ever links Matrix.** `linkForm.platform` is hard-coded to `"matrix"` (`Profile.jsx:89`) and there is no UI to choose a different platform value, even though the surrounding code (`PLATFORM_LABELS`, the removal/list code) is written to support more than one manually-linked platform. Worth deciding in the redesign whether "manual link" stays Matrix-only or gets a real selector.
- **The catch-all route silently double-redirects.** An unmatched URL always goes to `/dashboard` first (`App.jsx:197`), even for a signed-out visitor — who then gets redirected a second time to `/login` by `AuthGuard`. A "not found" page was never built; today "not found" and "you're not signed in" look identical and take an extra hop.
- **Session expiry has no explanation.** A 401 mid-session clears everything and silently lands the user on `/login` with no "your session expired, please sign in again" message (`hooks/useAuth.jsx:24-36`) — it's indistinguishable from having never been signed in.
- **PublicAnalytics's "Quest Board" link goes to `/`, which is not a route.** Since there is no `path="/"` in the route table, it falls to the catch-all and bounces an anonymous share-link visitor toward `/dashboard` → `/login` — probably not the intended "go home" behaviour for a public page.
- **The invite/nav campaign-switcher only appears with ≥2 campaigns, and the single-campaign name label only appears when already inside that campaign** (`NavBar.jsx:89-112`) — a user with exactly one campaign sees no switcher and no name at all while on the dashboard.
- **NeedsYou and the campaign-list fetch in NavBar both fail invisibly.** Neither shows an error state if their fetch fails — they just render as if there were nothing to show. Good for resilience, but a mockup of "the error state" for either literally doesn't exist today; the redesign should decide if that's still the right call.
- **"No consent gate" is a firm product rule** (repo `CLAUDE.md`) — the recap-email and calendar-invite opt-ins on Profile (SH-132/133) are notification preferences, not recording consent; don't conflate them with a per-session opt-in when redesigning notification settings (HOME-6/SH-5).
- **Legacy redirects are invisible on purpose** (`/campaigns/:id/lore`, `.../wiki/entries`, `/sessions/:id/recording`) — they exist purely for old bookmarks/Discord links and paint no chrome. A mockup doesn't need screens for them, just needs to know the destinations they land on still have to work.
- **The delete-account dialog's ownership-block is the only place account deletion is explained end-to-end** — the "why can't I delete" message, the transfer-first instruction, and the trash-needs-restoring caveat all live only in that one 409-triggered panel (SH-148). Easy to lose if the redesign moves account deletion into a differently-structured settings section.
- **The help guides are the single most detailed spec of intended UX in the whole app** — copy in both guides describes flows (e.g. "type the campaign's name to confirm" delete, "type Sam's link" join-by-code, the seven-day ownership-offer expiry) that a mockup should cross-check against, since some of it describes behavior in areas outside this ledger's scope (CAMP/SESS/WIKI) more precisely than the current UI copy does.
- **Dashboard's countdown link is the only found path from Home into a specific upcoming session** (SH-065) — losing it in the redesign would remove the one one-click hop from "your campaigns" to "the next thing happening."
- **`useUnsavedChangesPrompt` only fires on a pathname change**, so any editor that uses query params or a hash for internal tab state (as SessionDetail's `#recording` anchor does) needs to keep that distinction in mind if the redesign reworks in-page navigation.
