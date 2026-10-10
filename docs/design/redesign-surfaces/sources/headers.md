### PUB-1
- **Who:** signed-out visitors; an already-authenticated visitor is auto-redirected away to Home.
- **Devices:** phone and desktop, not distinguished in the rows.
- **Reached from:** any protected route when not signed in; a 401 mid-session (silent, no message); footer links from PUB-3/PUB-5.
- **In Design A:** not drawn.
- **States to mock:** loading ("Loading…") while the session check runs; normal signed-out state (heading, tagline, Sign in button); already-authenticated pass-through (no visible state, just a redirect).
- **Opens:** "Sign in" leaves the app for the OIDC provider; footer link opens PUB-5 (help guides).
- **Watch for:** a 401 mid-session lands here with no "your session expired" message — indistinguishable from a fresh signed-out visit (see SH-7 notes).
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** a session that ran out says so here, where today it lands on the same page as a first visit with nothing said (`SH-032`). Deleting your own account lands here too, and says it is done.
- **Decided (D62, 2026-09-20):** sign in is a page behind the front door (PUB-11), reached from it and from any page of your own. It keeps the two states that need a page of their own — a session that ran out, and the goodbye after deleting an account (`IS-386`).

### PUB-2
- **Who:** anyone whose sign-in attempt failed; public, not yet authenticated.
- **Devices:** not distinguished in the rows.
- **Reached from:** redirected here when the OIDC sign-in flow fails.
- **In Design A:** not drawn.
- **States to mock:** specific failure message (from `?message=`); generic fallback message when none is given.
- **Opens:** "Back to login" returns to PUB-1.
- **Decided (D65, 2026-09-20):** it opens in the world's voice — *The gate stayed shut* — and then gives the provider's words, plainly (`IS-393`).

### PUB-3
- **Who:** a visitor with an invite link/code — signed out, signed in but not a member, or already a member; the campaign's GM approves new members in some campaigns.
- **Devices:** not distinguished in the rows.
- **Reached from:** an invite link or code (shared by a GM/Discord); returns here via `?next=` after signing in; footer link from PUB-5.
- **In Design A:** not drawn.
- **States to mock:** loading; dead invite (one message covers unknown/revoked/expired/used-up/archived); valid preview (name, member count, invited-by); already-a-member; join busy ("Joining…") and inline error; request-sent/pending-approval (reached two ways); signed-out "Sign in to join".
- **Opens:** on success, navigates straight into the campaign; "Open <name>" for an existing member; sign-in link leaves to PUB-1.
- **Watch for:** the dead-invite message deliberately collapses five different failure reasons into one line; a join can race to "already a member" if the visitor joined in another tab; a standing-consent statement at this step is still an open question (IS-196).
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** where the campaign records its sessions, the invitation says so before anyone joins, rather than after (`IS-196`). The dead-invite message stays one line for all five reasons, and says why it says no more.
- **Decided (D65, 2026-09-20):** a dead invitation says *This invitation has run its course*, then the plain line for all five reasons (`IS-393`).

### PUB-4
- **Who:** public, unauthenticated — anyone holding the share token/URL.
- **Devices:** not distinguished in the rows.
- **Reached from:** a generated share-link token (the link itself is managed elsewhere, not on this page).
- **In Design A:** not drawn.
- **States to mock:** loading ("Loading analytics…"); error (plain red text, no retry); populated (stat cards, frequency stats with a "need 2+ completed sessions" sub-note, members table or its "No members found" empty state); rate colour bands (≥80% green, ≥50% yellow, below red, unknown "—").
- **Opens:** nothing.
- **Watch for:** the header's "Quest Board" link points at `/`, which isn't a defined route — it falls through the catch-all and bounces an anonymous visitor toward `/dashboard` → `/login` instead of "home" (see SH-7 notes).
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** the header's Quest Board link goes somewhere a stranger can use. Today it points at `/`, which bounces them to a sign-in page they have no account for. Every rate carries its number and a word, not only a colour.

### PUB-5
- **Who:** public (deliberately reachable pre-account) and signed-in users following the same links from inside the app.
- **Devices:** not distinguished in the rows.
- **Reached from:** footer links on PUB-1 (Login), PUB-3 (Join), and HOME-1 (Dashboard).
- **In Design A:** not drawn.
- **States to mock:** index listing; an unknown `:guide` value (falls back to the index, not an error); a rendered guide body (headings, lists, code, blockquotes); cross-link to the other guide at the bottom.
- **Opens:** internal links stay in the SPA; external links open in a new tab.
- **Watch for:** these two guides are the most detailed existing spec of intended UX in the app — cross-check their copy (e.g. typed-name delete confirms, the 7-day ownership-offer expiry) against whatever the redesign draws elsewhere, since it may be more accurate than the current UI copy.
- **Decided (D63, 2026-09-20):** the two guides stay public and are linked from the front door. There is no administrator's guide in the app: it lives in the project's docs and wiki, and the index says so in one line (`IS-390`).

### PUB-6
- **Who:** intended for the public/any reader wanting rules-content licence info; nothing is built for that audience yet.
- **Devices:** not specified — no page exists to check.
- **Reached from:** nothing links here today; conceptually a footer/help link once built.
- **In Design A:** not drawn; new page proposed by #553 (IS-186), not yet decided.
- **States to mock:** none — no feature exists yet on this surface.
- **Opens:** nothing.
- **Watch for:** the only real mechanism anywhere is the admin's free-text "Disable" reason on one content pack (ADMIN-11, AD-151) plus a backend-only notice-contact endpoint (ADMIN-13, API-016) — there is no notices inbox, history view, or public licences page to build from.
- **Decided (D64, 2026-09-20), reversing lane 1c's proposal:** the page lists **nothing** this server has loaded — what a table plays with is its own business, and could give a campaign away. It says that Quest Board carries no rules content of its own, that each server loads packs under their publishers' licences and shows each pack's notice to the members who use it, and where to write if something here is yours (`API-016`, `IS-391`). The attribution a licence requires appears where the content is read (WIKI-15, CAMP-15), to members only (`IS-392`).
- **Owner's second look (2026-09-21):** the wording is simpler and less defensive — Quest Board does not package game rules; groups may add properly licensed content to their games; a rightsholder who finds content used without a proper licence can ask for it to be removed. The home for each pack's attribution (members only) is confirmed.

### PUB-7
- **Who:** anyone — public or signed-in; these are fallback/failure states, not role-gated.
- **Devices:** not distinguished in the rows.
- **Reached from:** an unmatched URL; a thrown render error (route-level or pre-router); a lazy chunk still downloading; a stale deploy; loss of network.
- **In Design A:** not drawn.
- **States to mock:** catch-all "not found" (redirects to Home, which then bounces a signed-out visitor again to PUB-1); route-level crash ("Something went wrong.", optional detail); pre-router boot crash (same message, resets state instead of reloading); lazy-chunk loading fallback; stale-deploy auto-reload; session-check loading screen; offline with the cached app shell still rendering (not the browser's native offline page); offline authenticated calls failing visibly instead of showing stale data.
- **Opens:** "Try again" (reload or reset) and "Go to dashboard" on the crash screens; nothing on the others.
- **Watch for:** there is no real 404 page — an unmatched URL and a signed-out visit look identical, both bouncing through Home to Login (see SH-7 notes).
- **Decided (D13, 2026-09-15):** a quiet "Updated — reload" notice when a new version is ready; installation stays with the browser.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** an address that does not exist gets a page saying so, instead of bouncing through Home to the sign-in page, where a mistyped link and being signed out look identical (`SH-009`). The crash screens keep their detail behind a fold.
- **Decided (D65, 2026-09-20):** the full-page stops open in the world's voice — *There is no such place on the map*, *The page tripped over its own feet*, *Quest Board did not make it through the door* — and then say plainly what happened, what is kept and the way out (`IS-393`). Loading and waiting stay plain.

### PUB-8
- **Who:** the instance admin, on a fresh install only.
- **Devices:** not specified — nothing is built yet.
- **Reached from:** first boot of a new instance (inferred; no code exists).
- **In Design A:** not drawn; entirely new, proposed by #439.
- **States to mock:** every step is speculative — confirm admin account; backups (destination, schedule, retention, off-host, verify-restore); `SECRET_KEY` custody notice; retention posture with consequences; AI endpoints with a live connectivity test; Discord setup (token, guild, channel, bot API key); completion summary listing anything skipped.
- **Opens:** nothing confirmed — this is itself a multi-step wizard.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** seven steps, each skippable, with every skip remembered and listed in Admin afterwards rather than nagging (`IS-258`, drawn on ADMIN-1, D142). Taking a backup is not enough: the step reads it back. The connection tests are Instance health's (ADMIN-14), not a second set (#439).
- **Decided (D68, 2026-09-21):** the first administrator becomes the server's owner, who cannot be removed or deleted while they own it and hands the server on deliberately (`IS-397`, drawn on ADMIN-1).
- **Decided (D70, 2026-09-21):** an unfinished setup **reminds, and never blocks** — the skipped steps wait as a list in Admin (`IS-258`).
- **Decided (D142, 2026-09-26):** what was skipped is not a banner here at all — it is a quiet box at the top of Admin's index (ADMIN-1), one line per skipped step, linking to its section.

### PUB-9
- **Who:** anyone opening a Discord-link URL — typically not mid-session in the SPA, often from a stale bot DM.
- **Devices:** browser, phone or desktop, wherever the Discord DM link was opened.
- **Reached from:** the `/auth/link?token=` URL the bot DMs during `/link` (EXT-1, EXT-4), once it's expired or already used by another account.
- **In Design A:** not drawn; these are the only pages outside the React app.
- **States to mock:** expired/used link (HTTP 400, "run `/link` again", reassures nothing changed); already linked to a different account (HTTP 409, names the fix: sign in as the other account, `/unlink`, then `/link` again).
- **Opens:** nothing — standalone terminal pages.
- **Watch for:** these are backend-rendered standalone HTML, deliberately not sharing any SPA component (CSP/asset reasons) — matching the app's look means a second, parallel implementation, not a shared component (see ledger-EX notes).

### PUB-10
- **Who:** public — anyone wanting to know the app's accessibility target or report a barrier.
- **Devices:** not specified — nothing is built yet.
- **Reached from:** the account menu (SH-4) and the Help pages (PUB-5); nothing links here today.
- **In Design A:** not drawn; added by decision D4.
- **States to mock:** none exist — the page states the WCAG 2.2 AA target, lists known gaps, and explains how to report a barrier.
- **Opens:** nothing.
- **Watch for:** #367 sets the WCAG 2.2 AA target but doesn't name this page; its known-gaps list has to stay honest as the rebuild lands.
- **Decided (D4, 2026-09-15):** add an accessibility statement page: the WCAG 2.2 AA target, known gaps, and how to report a barrier.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** the known-gaps list names the things this prototype already knows are hard — the board at the table, the map, and long transcripts — because a statement claiming nothing is wrong is worth nothing.

### PUB-11
- **Who:** anyone signed out who reaches `/`; a signed-in visitor goes to Home instead.
- **Devices:** phone and desktop; a first visit is as likely on a phone, from a Discord link.
- **Reached from:** the address itself; the brand on every public page (sign in, an invitation, Help, the shared analytics page).
- **In Design A:** not drawn; decided by the owner on 2026-09-20 (D62).
- **States to mock:** desktop; phone; the numbers turned off in About this server; a server too new to have numbers; a signed-in visitor (a redirect, nothing to draw).
- **Opens:** Sign in (PUB-1); the two guides (PUB-5); Accessibility (PUB-10); Privacy (PUB-12); Licences & notices (PUB-6); the project.
- **Watch for:** the numbers are the server's, not the visitor's — nothing here names a campaign or a person. A hosted service's front door would add its plans (D49); a self-hosted one says who runs it and no more.
- **Decided (D62, 2026-09-20):** signed out, the front page is a public site about Quest Board — what it is, how a night runs, a few live numbers from this server, and the way in — rather than a sign-in button.
- **Confirmed (owner, 2026-09-21):** all three numbers — campaigns running, sessions played, running since.

### PUB-12
- **Who:** anyone, signed out or in; written by the server's administrator (ADMIN-15).
- **Devices:** phone and desktop, one column.
- **Reached from:** the footer of every page, the front door, and the licences page.
- **In Design A:** not drawn; decided by the owner on 2026-09-20 (D63).
- **States to mock:** the standard text alone; with the administrator's own words above it; the contact set and not set; the retention lines following this server's settings (ADMIN-5).
- **Opens:** nothing; the contact address is a link.
- **Watch for:** the retention lines must be read from the server's settings, not typed, or the page lies the day the settings change. Recording is standing consent by joining a campaign (repo `CLAUDE.md`): the page says so and adds no gate.
- **Decided (D63, 2026-09-20):** a privacy policy and how to contact whoever runs the server are public pages, with the administrator's guide kept in the project's docs rather than in the app.

### SH-1
- **Who:** every signed-in user; the bar wraps every route in the shell (dashboard, campaign, session, profile, admin, wiki).
- **Devices:** desktop and phone, with different contents (brand/breadcrumb/bell/identity disc on desktop; brand/page title/Contents button on phone).
- **Reached from:** always present — it's the outer shell, not navigated to.
- **In Design A:** rebuilt on every screen — desktop adds a bell (#655) and an identity disc opening the account menu (#656); phone drops to brand + title + a "Contents" button opening a sheet.
- **States to mock:** desktop vs phone; inside a campaign (breadcrumb + campaign name) vs Home (brand only); today's narrow-screen wrap-to-second-line vs Design A's Contents sheet; campaign-switcher silently absent if its fetch fails.
- **Opens:** bell → notifications panel (SH-5); identity disc/account cluster → account menu (SH-4); phone "Contents" → SH-2/SH-3.
- **Watch for:** the campaign-switcher fetch fails invisibly today — no error state exists to redesign, so a mockup of "the error state" would be new (see SH-7 notes).
- **Amended (D63, 2026-09-20):** the footer gains **Privacy** — six things: the version, the project, Help, Accessibility, Privacy, Licences & notices.

### SH-2
- **Who:** any signed-in user; this is the campaign switcher, not role-gated.
- **Devices:** today a NavBar dropdown; Design A turns it into a left rail on desktop, a bottom sheet on phone.
- **Reached from:** phone "Contents" button (SH-1) or the desktop rail; opened from Home.
- **In Design A:** Home Contents = Home, Needs you, the campaigns list (the switcher), You (Profile, Help).
- **States to mock:** 0 campaigns (nothing shown); exactly 1 campaign while not inside it (nothing shown either — a real gap); exactly 1 campaign while inside it (plain non-clickable name); ≥2 campaigns (full switcher/list).
- **Opens:** choosing a campaign navigates into it (SH-3's variant).
- **Watch for:** a user with exactly one campaign sees no switcher and no name label at all on the dashboard today — worth deciding whether Design A still allows that gap (see SH-7 notes).

### SH-3
- **Who:** campaign members; the GM sees an extra Prep link that a player never does.
- **Devices:** today NavBar links; Design A: left rail on desktop, bottom sheet on phone.
- **Reached from:** phone "Contents" / desktop rail while inside a campaign, or on a session page (the page declares its campaign so nav stays put even without a campaign id in the URL).
- **In Design A:** This week, Sessions, Highlights, Storyline, Analytics, Settings; "The wiki" group; GM-only "Running it" group; plus the #656 additions Members & characters, Discussions, Table rules & safety; "← All campaigns".
- **States to mock:** player vs GM variant; current page shown active/bold; a session-detail page (no campaign id in the URL) still showing the right campaign's nav, without flicker when moving between two sessions of the same campaign.
- **Opens:** each entry navigates to its surface (Sessions, wiki front page, Highlights, Prep, etc.).
- **Watch for:** Discussions is only planned as its own entry (#654/IS-157) — not built today.

### SH-4
- **Who:** every signed-in user; the Admin entry is admin-only, Plan & billing (planned) is owner-only.
- **Devices:** desktop identity disc opens it directly; Design A's phone "You" entry (in Home Contents) only names Profile and Help, so where Admin/Theme/Sign out live on phone isn't settled.
- **Reached from:** the identity disc in the desktop app bar (SH-1).
- **In Design A:** accepted (#656) as: Profile (with pronouns and notification settings), Help, Accessibility (#367), Admin (admins only), Theme, Sign out, later Plan & billing.
- **States to mock:** admin vs non-admin (Admin entry shown/hidden); theme toggle in light/dark, with its OS-derived initial state; private-browsing (toggle works but doesn't persist); with vs without the later Plan & billing entry.
- **Opens:** Profile (HOME-5), Help (PUB-5), Admin (ADMIN-1 etc.), theme toggle (in place), Sign out (full-page logout to PUB-1), later Plan & billing (HOME-7).
- **Watch for:** Sign out today is a plain anchor causing a full page reload, not an SPA transition; the phone home for these items beyond Profile/Help isn't yet decided in Design A.
- **Decided (D49, 2026-09-18, provisional):** Plan & billing appears in the account menu **on a hosted instance only**. `IS-362`.

### SH-5
- **Who:** every signed-in user.
- **Devices:** desktop bell in the app bar; the phone app bar makes room for it too, placement still to be drawn (IS-198).
- **Reached from:** the bell icon in the app bar (SH-1), sitting before the identity disc on desktop.
- **In Design A:** new (#655); the shell's acceptance of a bell is a settled decision (#656).
- **States to mock:** unread vs. all-read badge; empty vs. populated list, newest first; a notification whose subject the reader can no longer see ("no longer available") instead of its normal text.
- **Opens:** nothing beyond the list itself — mark-one/mark-all-read are inline actions.
- **Watch for:** notification text is generated fresh each time it's opened, from the subject and the reader's *current* permissions — so the same notification can read differently for two people, or differently over time as permissions change.

### SH-6
- **Who:** campaign members; appears to everyone on a campaign page while that campaign has a session in progress.
- **Devices:** phone and desktop; on a phone it is sticky and competes with the app bar for the only row of chrome the screen has.
- **Reached from:** shown automatically on campaign pages during a live session; not itself navigated to. It is the one-tap way back into the table.
- **In Design A:** new — the Design A shell facts state a live-session bar appears on campaign pages while a session is in progress, and that the table is entered automatically with a one-tap way back.
- **States to mock:** in progress but **not** being recorded; in progress and recording, with the elapsed time running; a recording whose connection has been lost (IS-001's honesty rule applies here too); phone vs. desktop; absent entirely inside Table mode; and the open question — what a live session looks like from Home or from the other campaign you are in.
- **Opens:** nothing; the bar is a single way into Table mode (TABLE-1/TABLE-2).
- **Watch for:** a session's status and whether the bot is recording are independent, so a bar that says "recording" whenever a session is in progress will lie — this is the same honesty problem #542 raised for the recording panel. The state must be carried in **words**, not by the bar's colour: on a phone the second line is dropped, and a bar whose meaning lives there would distinguish "you are being recorded" from "you are not" by a tint alone (IS-295). Six rows were added here on 2026-09-16 (#659, lane 2); before that the surface had none at all.
- **Decided (D19, 2026-09-16):** the bar stays inside the campaign it belongs to and does not follow the reader to Home or to their other campaign (`IS-308` resolved). A bar on every page is an interruption by the fourth Tuesday, and anyone who needs telling a session started is reached on Discord.

### SH-7
- **Who:** every user; some patterns (typed-name destructive confirm) are really owner/GM-facing.
- **Devices:** applies across phone and desktop; not a single screen of its own.
- **Reached from:** not navigated to directly — these are patterns reused across dozens of other surfaces app-wide.
- **In Design A:** not one of the drawn screens itself, but every drawn screen relies on these patterns; the accessibility items (skip-link, async announcements, colour-never-alone, focus management) are new asks from #367.
- **States to mock:** confirm-dialog tiers (plain vs typed-name); browser-native and in-app unsaved-changes prompts; inline error with retry (plain and boxed); the "not for you" blocked full-page state; empty states; busy states (elapsed timer, queue position); toasts; a stale-connection indicator.
- **Opens:** confirmation dialogs, the BlockedState full-page view, inline error/retry controls — whichever the calling surface needs.
- **Watch for:** today's generic error banner shows the raw exception message verbatim, reused by ~15 different handlers on one page alone; the in-app unsaved-changes prompt only fires on a pathname change, so any editor using query-param or hash-based tabs (e.g. a `#recording` anchor) won't trigger it.
- **Decided (D12, 2026-09-15):** typed-name confirmation for irreversible deletes that reach a whole campaign, account or member; a confirmation stating the consequence for other irreversible actions; an undo for reversible ones, such as removing a shelf card or "Copy from".
- **Also settled (2026-09-18):** drawn as a **patterns sheet**. No toasts — confirmations and undo appear where the action happened (`IS-369`); errors in plain words with Try again, never the raw exception (`IS-370`); the unsaved-changes prompt also fires on tab and hash changes (`IS-371`).
- **Also settled (owner’s review, 2026-09-18):** the not-for-you page speaks in the game’s voice — **“You have strayed from the path”** — with a plain line beneath saying whose page it is. `IS-377`.
- **Decided (D65, 2026-09-20):** *errors wear the world's colours*. A full-page stop opens with one line in the game's voice, then says plainly what happened, what is kept and the way out; a banner beside the thing you were doing stays plain, and so does every field error. Drawn on this sheet both ways so the line can be moved (`IS-393`).
- **Decided (D66, 2026-09-20):** *how Quest Board talks*: plain, semi-professional, a little dry humour, never corporate and never a machine's voice — the fact first, short sentences, ordinary words, no "seamless", no exclamation marks. A rule for the brief (#361) and the build; the examples are on this sheet.
- **Confirmed (owner, 2026-09-21):** D65 is **stops only** — banners stay plain. **D66 amended:** concise — a label is a word or two (*Message*, not *More, if it helps*); explanation goes in a hint, and only where it is needed.

### SH-8
- **Who:** every campaign member sees the banners; the paired action is gated (owner: Make GM, Accept/Decline/Cancel offer; GM: Fix the channel ID; owner/admin: Restore).
- **Devices:** not distinguished in the rows; sits atop the campaign page on both.
- **Reached from:** shown automatically at the top of campaign pages whenever the underlying condition applies — not navigated to.
- **In Design A:** not confirmed among the drawn screens; still implied campaign-page chrome pending a mockup.
- **States to mock:** no GM ("Make GM" fix); ownership offer received (busy state disables both buttons) and pending (for the current owner, "Cancel offer"); Discord notifications failing (visible to all, fix button GM-only); archived campaign (viewer without restore rights told who can restore; owner/admin gets "Restore Campaign", busy "Restoring…"); planned: lapsed-campaign (active/lapsed).
- **Opens:** no dialogs — each is a direct inline action (Make GM, Accept/Decline, Cancel offer, Fix the channel ID, Restore Campaign).
- **Watch for:** up to five of these can independently apply to the same campaign at once; the rows don't say how multiple banners stack or prioritise.
- **Decided (lane 2, 2026-09-16):** they stack **worst-first, one at a time**, with the rest folded into a line that names them rather than counts them ("Also: nobody is GM; Discord is not receiving notices"). Ranked by what it costs to miss: campaign read-only (archived, lapsed) → a decision addressed to you (an ownership offer) → something silently broken (no GM, then Discord) → something merely pending (an offer you made).
- **Decided (D18, 2026-09-16):** the **"no GM" banner is shown to every member**, not only the owner, and names who can put it right. A player whose campaign has quietly stopped working is owed the reason and the right person to ask; only the action stays owner-gated. Same shape as the Discord-delivery banner, which already works this way.

### SH-9
- **Who:** every campaign member. A GM's results include GM-only material; a player's do not, filtered on the server.
- **Devices:** desktop keeps an input in the app bar; the phone bar has no room for one, so a search icon opens a full-screen sheet (to settle when drawn).
- **Reached from:** the app bar (SH-1) while inside a campaign; absent on Home and on every public page. The wiki front page (WIKI-1) keeps its own prominent box, feeding the same results.
- **In Design A:** not drawn. New scope, decided by the owner on 2026-09-15 (#667), found while scoping lane 1.
- **States to mock:** empty query (nothing yet typed); no results; loading; error with retry; many results across all four kinds; the same query as a player and as a GM, side by side.
- **Opens:** nothing; results render in place or on their own page, which the mockup decides.
- **Watch for:** it must not become a second search box — #593's rule is one box with results tagged by kind, and this widens that one rather than adding to it. Two campaigns never share a result list.

### HOME-1
- **Who:** every signed-in user; two needs-you kinds (transcript to review, suggested wiki updates) are GM-only.
- **Devices:** not distinguished in the rows; this is Design A screen 1.
- **Reached from:** `/dashboard`, the landing page after sign-in.
- **In Design A:** screen 1 — Needs you, plus campaign cards with This week / Last time and a recap line.
- **States to mock:** needs-you empty (section renders nothing, no "all caught up" message) vs. populated with a mix of badges (session in progress, vote, RSVP, transcript-to-review, suggested wiki updates); an unrecognised item type silently dropped; campaign list loading, error (raw red text), and empty ("No campaigns yet…"); an active-campaign card with/without the "Linked" pill, GM vs player role badge, with/without a live countdown; the "no active campaigns" helper line; planned post-session star+wish prompt (one-shot, no nagging).
- **Opens:** each needs-you row links straight to its action (session/Table mode, vote, RSVP, transcript review, wiki suggestions); a campaign card opens that campaign; New/Import/Join open their own forms (HOME-2/HOME-3), mutually exclusive with each other.
- **Watch for:** both the needs-you list and the campaign-list fetch fail invisibly today (no error shown, just nothing rendered) — the per-campaign countdown link is the only one-click path from Home to a specific upcoming session, worth not losing.
- **Decided (D46, 2026-09-18):** New campaign is a page of its own; Join stays a small form here. Archived and binned campaigns fold at the foot of Home and are absent when there are none (`IS-367`).

### HOME-2
- **Who:** any signed-in user; creating or importing a campaign makes that user its GM.
- **Devices:** not specified in the rows.
- **Reached from:** Dashboard's "New Campaign" / "Import" buttons (HOME-1), mutually exclusive with Join (HOME-3).
- **In Design A:** not drawn.
- **States to mock:** game-system picker (loading, empty registry, registry pick with a "Linked" pill, free-text mode); new-campaign form inline error and "Creating…" busy state; import form busy "Importing…" (disabled until a file is chosen); import success panel with a pluralized unlinked-member-stub count; planned "start from a template" and a built-in "one-shot mode" preset (#125).
- **Opens:** nothing — an inline form panel on Home, not a separate dialog.
- **Watch for:** the game-system picker supports being fully disabled by its caller, but nothing on this form exercises that today — a dead capability worth deciding whether to keep.
- **Decided (D46, 2026-09-18):** a **New campaign page that opens on a choice** — blank, from a template, a one-shot, or import a file. `IS-356`.

### HOME-3
- **Who:** any signed-in user.
- **Devices:** not specified in the rows.
- **Reached from:** Dashboard's "Join" button (HOME-1), mutually exclusive with New/Import (HOME-2).
- **In Design A:** not drawn.
- **States to mock:** inline error; "Joining…" busy/disabled submit; outcome "joined" (campaign list re-fetched, form closes); outcome "requested" (GM-approval pending, notice names the campaign, no card added); outcome "already a member" (notice by name, no duplicate card).
- **Opens:** nothing — inline form on Home.
- **Watch for:** the field now accepts a full pasted invite link as well as a bare code, overlapping with the dedicated invite-landing flow (PUB-3) — the two entry points aren't unified.
- **Decided (D46, 2026-09-18):** Join stays a small form on Home; **a pasted invite link takes the invite landing’s path** (PUB-3), so joined, requested and already-a-member read the same both ways. `IS-357`.

### HOME-4
- **Who:** any signed-in user can see archived/trashed campaigns they belong to; only the owner can restore a trashed one.
- **Devices:** not specified in the rows.
- **Reached from:** a section further down the Dashboard, below the active-campaigns list (HOME-1).
- **In Design A:** not drawn.
- **States to mock:** Archived Campaigns (dimmed cards, "Archived" badge, no countdown); Deleted Campaigns/trash section shown only when non-empty; a trash row with a live "Permanently deleted in Xd Yh" countdown vs. "Awaiting the next purge" once lapsed; Restore busy "Restoring…"; trash-section error message.
- **Opens:** nothing — Restore is a direct inline action.
- **Also settled (2026-09-18):** archived and binned campaigns **fold at the foot of Home** — “2 archived · 1 in the bin” — and the fold is absent when there are none. `IS-367`.

### HOME-5
- **Who:** every signed-in user; the "download your data" export block only shows for a GM, and the delete-account ownership-block only triggers for an owner.
- **Devices:** not distinguished in the rows.
- **Reached from:** "Profile" in the account menu (SH-4); also the landing page after a Discord account-link completes (`?linked=discord`).
- **In Design A:** explicitly not drawn.
- **States to mock:** loading and empty states across the panels (no recurring availability, no absences, no manual account links, no calendar feed yet); the recap-email and calendar-invite toggles (both SMTP-gated, see HOME-6); save busy/success/error on each of the three independent save actions (profile fields, availability, absence); the delete-account dialog's three states (typed-name gate, ownership-blocked listing owned campaigns, generic error); Discord's three link states (verified / linked-but-unverified / not linked) plus the Matrix/manual-links list, empty or populated; the calendar feed's no-feed / generated (with copy confirmation) / regenerate-and-revoke confirm dialogs; the post-Discord-link success banner.
- **Opens:** the delete-account dialog (typed-name confirm); regenerate/revoke confirm dialogs for the calendar feed.
- **Watch for:** this page duplicates the shared app bar with its own "Back to Dashboard" header — no other in-scope page does that; the manual "Add link" form is hard-coded to Matrix only despite the underlying code supporting other platforms; the ownership-block panel is the only place account deletion's consequences are explained end-to-end.
- **Also settled (2026-09-18):** **one page in sections** with D21’s sub-list — you, when you can play, notifications, connected accounts, calendar, your data and leaving — and its own duplicate header goes. `IS-366`.
- **Decided (D48, 2026-09-18):** the two notification toggles here move into the notification grid (HOME-6).

### HOME-6
- **Who:** every signed-in user.
- **Devices:** not specified — nothing dedicated is built yet.
- **Reached from:** the account menu → Profile → Notifications (#655 puts delivery settings with the person, not the campaign); a campaign's own mute can also be reached from that campaign. Today only two toggles exist, on Profile (HOME-5).
- **In Design A:** new (#655); not drawn.
- **States to mock:** none built as a distinct surface today; planned: a per-category (Sessions, Discussions, Wiki, GM tasks) × per-channel (email, Discord DM, in-app) matrix; per-campaign mute; the existing recap-email opt-in carried over unchanged; weekly digest as a delivery option within a category, not its own toggle.
- **Opens:** nothing yet.
- **Watch for:** the old weekly-digest opt-in (#11) is explicitly absorbed as a delivery option inside this settings model — don't design it as a separate standalone toggle on Profile.
- **Decided (D48, 2026-09-18):** **a grid** of category against channel; a channel appears only when it can work; in-app is always on; the digest is an email option; per-campaign mutes below. `IS-361`.

### HOME-7
- **Who:** the campaign owner (GM-account plan holder).
- **Devices:** not specified — nothing is built yet.
- **Reached from:** planned entry in the account menu (SH-4, IS-190), later.
- **In Design A:** new (#642), explicitly a "later" phase, not part of this design pass.
- **States to mock:** none exist today; planned: plan page showing campaign slots; AI usage/allowance against the plan (hours or credits, pricing still unset); a downgrade dialog.
- **Opens:** the downgrade dialog, when reducing slots.
- **Watch for:** #642 is currently a design record, not a build — only these user-facing surfaces are catalogued; the entitlement/enforcement plumbing behind it has no UI of its own.
- **Decided (D49, 2026-09-18, provisional):** drawn now with placeholder prices — **$4/month per campaign slot**, AI credits **$1 for 60**, **60 credits per hour** of transcription and summary, other AI features fewer. `IS-362`–`IS-365`.
- **Also settled (owner’s review, 2026-09-18):** **no card details in Quest Board.** Paying happens on a hosted provider’s page (Stripe or similar), which keeps PCI out of scope: buying credits goes there and back, and the plan waits for the provider to confirm; payment details, invoices and a failed payment are all dealt with on the provider’s page; adding a slot to a plan that already pays only asks. Patreon for extra perks is an idea, not decided. `IS-372`–`IS-376`.
- **Decided (D71, 2026-09-21):** D49 stands as drawn; the prices shown here are read from Admin → Plans & entitlements (`IS-398`), never typed twice.

### ADMIN-1
- **Who:** instance admins only; non-admins are silently redirected away.
- **Devices:** not specified in the rows.
- **Reached from:** the account menu's Admin link (SH-4), then the Users tab among ten tabs (ADMIN-2 through ADMIN-11).
- **In Design A:** explicitly not drawn.
- **States to mock:** table loading/error; a row collapsed vs. expanded (only one open at a time) with its per-campaign membership sub-table (loading/error/"No campaign memberships."); role badge (Admin/User); the signed-in admin's own row (toggle and delete both hidden); make/revoke-admin `confirm()`; delete-user modal's three states — normal typed-name-gated flow, ownership-blocked (lists owned campaigns), and generic error — plus its "Deleting…" busy state.
- **Opens:** the delete-user modal.
- **Watch for:** deleting a user who owns a campaign is blocked outright — the modal just tells the admin to run `PUT /api/admin/campaigns/{id}/owner` by hand; there's no button for it here (see ledger-AD notes).
- **Decided (D56, 2026-09-18):** this surface gains the instance setting for **who a GM’s name search can find** — anyone on this server, or only people they have played with. `IS-382`.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** Admin is a place in Home's Contents that opens into its sections (D21's shape), with an index saying how each stands; the ten tabs go. A non-administrator who opens it is told so (`IS-377`) rather than sent away. Making someone an administrator asks and says what they will be able to do; taking it away is undone (D12). Deleting an account that owns a campaign sends the administrator to hand each campaign on, from Campaigns, instead of to the API.
- **Decided (D142, 2026-09-26):** the index gains a quiet box, above the section list, naming each setup step that was skipped, with a link to its section ("Set up backups"); the section's own line also reads "Skipped in setup." It isn't a warning colour, doesn't nag, and disappears once each step is done there (D70). `IS-258`, re-homed here from SH-8/PUB-8, where it was drawn as a persistent campaign-page or first-run banner.
- **Reviewed (2026-09-20):** the table's padding was too tight — cells had no left padding, rows too little height, and the narrow stills wrapped the expander away from the name; fixed.
- **Decided (D68, 2026-09-21):** one account **owns the server**: the first administrator from setup. Nobody can remove it as an administrator or delete it while it owns the server, itself included, and only it can hand the server on, to another administrator, by an offer they accept (`IS-397`). Why: a server can never be left with no administrator, and rightsholder notices, the contact address and, on the hosted service, billing need one accountable account.

### ADMIN-2
- **Who:** instance admins.
- **Devices:** not specified — no screen exists yet.
- **Reached from:** nothing today besides a sentence of plain text inside ADMIN-1's delete-user dialog; planned as its own Admin tab.
- **In Design A:** not drawn; new UI planned (#437) over an already-shipped backend.
- **States to mock:** none exist as a real screen yet; planned: every campaign's owner, GMs, member/session counts, Discord wiring, retention overrides, archived/deleted state; campaigns with more than one GM visibly distinguished; a Discord delivery-failing indicator per campaign (currently untested, so it always reads false).
- **Opens:** nothing today; presumably an owner-reassignment action once built.
- **Watch for:** this is the sweep's own worked example of a fully-shipped backend (`GET /api/admin/campaigns`) with zero UI — reassigning a disappeared owner today means an admin manually calling `PUT /api/admin/campaigns/{id}/owner`.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** a Campaigns section: every campaign's owner, GMs, size, Discord and anything it keeps longer than the instance, metadata only. An owner who has gone is replaced from here without an offer (`API-015`), by choosing another member.
- **Decided (D67, 2026-09-20):** a campaign with no channel of its own is listed as **None**, and nothing is posted for it anywhere — there is no instance-wide fallback (`IS-395`).

### ADMIN-3
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Notification Settings tab.
- **In Design A:** not drawn.
- **States to mock:** loading; error (red) and success (green) banners on save/test; SMTP unconfigured vs. configured (password field never pre-filled, "leave blank to keep current" hint); "Send test email" hidden until SMTP is configured, busy "Sending…"; save busy "Saving…".
- **Opens:** nothing — a single inline settings form.
- **Watch for:** the global webhook URL here is only a fallback for campaigns that haven't set their own Discord webhook — it's easy to mistake for the primary path.
- **Decided (D67, 2026-09-20):** Notification Settings becomes **Email**. The fallback Discord webhook (`AD-020`) goes altogether rather than moving beside the bot: an instance-wide setting never posts to any channel, and a campaign with no channel of its own gets nothing on Discord (`IS-395`). The test sends with what is typed, saved or not.

### ADMIN-4
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Bot Settings tab (embeds the hardware-profile and AI-usage panels).
- **In Design A:** not drawn.
- **States to mock:** the capability panel (loading, error, populated with per-gap severity colours, or "no gaps"); hardware preflight unmeasured vs. measured (profile class, per-figure "not yet measured"/"probe failed", thinking-budget re-measure notes, CPU-under-GPU-timeout hint); usage panel loading/error/empty/populated (by month, by campaign, recent runs with failures in red); the bot key never-generated vs. just-generated (shown once) vs. regenerate confirm; bot-URL connection check (connected/unreachable, auto-checked on load) and test-notification send success/fail; Whisper/LLM unconfigured vs. configured (secret fields never pre-filled), auto-detected vs. explicit provider, and their test-connection results (only available once already configured); VAD fields shown only when trimming is enabled.
- **Opens:** nothing — one very long scrolling form; a `confirm()` on regenerating the bot key.
- **Watch for:** provider auto-detection is a heuristic hostname match that can silently misfire; test-connection only appears once a provider is already saved, so there's no way to test before committing; the "campaigns bring their own AI" toggle here is the sole instance-wide gate on a feature otherwise configured per-campaign (CAMP-13) — keep the two visibly linked. This whole tab is flagged as a strong candidate for the redesign's sectioned-Settings treatment rather than one flat form.
- **Decided (D67, 2026-09-20), amending lane 7's proposal:** Bot Settings splits in three — **AI models**, **AI usage & speed**, and **Discord** — but the Discord section holds only the bot: where it runs, its token, its key, and a check that reads who the bot signs in to Discord as and how many servers it is in, without posting anywhere (`IS-394`). The test message to a typed channel (`AD-054`, `AD-055`) and the fallback webhook go: instance-wide Discord never posts, and each campaign's test lives with its own channel (CAMP-12). Every other Test works on what is typed, saved or not. Instance health stays its own section.

### ADMIN-5
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Data retention tab.
- **In Design A:** not drawn.
- **States to mock:** loading; Audio Retention Mode = trash-after-processing (shows an explanatory info box) / keep-for-N-days (days field appears) / keep-indefinitely; Transcript Retention Mode = keep-indefinitely / keep-for-N-months (months field appears); save busy "Saving…" and success "Retention policy saved."
- **Opens:** nothing — a single settings form.
- **Watch for:** this tab's audio-retention mode is a separate setting from the similarly-named "Audio Trash Retention (days)" field on the Recordings tab (ADMIN-6), which controls something different (how long already-trashed audio survives) — the two are easy to conflate and flagged as worth consolidating (see ledger-AD notes).
- **Decided (D8, 2026-09-15):** one "Recording & retention" admin section replaces the two retention settings.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** the default audio mode is **bin it once the summary is approved**, which is when audio stops being needed today, not once transcribed.
- **Decided (D179, 2026-09-26):** the server didn't match that promise — it bins on transcription, before any GM has approved, and every mode bins early once a summary is approved. **Each choice now means what it says:** the default bins only at approval; "Keep for N days" keeps it N days after transcription regardless of approval; "Keep it" keeps it until removed; a failed run keeps its audio for the usual number of days so it can be retried.

### ADMIN-6
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Recordings tab.
- **In Design A:** not drawn.
- **States to mock:** table loading and empty ("No recordings on disk."); status badge variants (Processing / Ready / Failed / In trash / Approved); a failed row's inline processing-error message; a trashed row's trashed-by + deletes-at timestamps; Restore and Retry busy states; the separate "Audio Trash Retention" days field save busy/success.
- **Opens:** nothing — row actions are inline (Restore, Retry).
- **Watch for:** this tab's "Audio Trash Retention" days field is a second, differently-scoped retention control from ADMIN-5's Data retention tab — easy to conflate, flagged as worth consolidating (see ledger-AD notes).
- **Decided (D8, 2026-09-15):** one "Recording & retention" admin section replaces the two retention settings.

### ADMIN-7
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Backup tab.
- **In Design A:** not drawn.
- **States to mock:** loading; scheduled backups enabled/disabled; an off-host remote set without rclone installed (warning); "include audio" checked/unchecked (off by default); "Run backup now" confirm, busy "Queuing…", success (auto-refreshes the log after 3s); save busy; Recent Backup Runs populated (Pending/Success/Failed + error, size, destination) vs. empty ("No backup runs recorded yet.").
- **Opens:** a `confirm()` dialog on "Run backup now."
- **Watch for:** whether map images are actually included in backups is an open, unverified item (#593/IS-081) — don't let a mockup imply it's already covered.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** Back up now does not ask: a backup loses nothing (D12).
- **Checked (2026-09-20):** `IS-081` is answered. The scheduled backup is the database and, when switched on, the audio volume; uploaded images (`media_root` — maps, portraits, handouts) are not in it, and OPERATIONS.md documents a manual tar of the media volume. The page says so plainly; including the media volume in the backup is proposed (`IS-396`).

### ADMIN-8
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Wiki pipeline tab.
- **In Design A:** not drawn.
- **States to mock:** loading; the two mode cards (Multi-pass recommended / Single-pass fallback) with the current mode highlighted; disabled while saving; error/success banners.
- **Opens:** nothing.
- **Watch for:** don't confuse this wiki-suggestion pipeline mode with the summarisation mode (verified events vs. legacy prose), which is the rollback lever for summaries and has server support but no screen (API-012/013, placed on ADMIN-4).
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** the wiki pipeline's mode moves into AI models, under "How the work is done", beside the summary mode.

### ADMIN-9
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Import Campaign tab.
- **In Design A:** not drawn.
- **States to mock:** no file chosen (submit disabled); busy "Importing…"; inline error; success banner naming the campaign and a pluralized unlinked-member-stub count, pointing at campaign settings for assignment.
- **Opens:** nothing directly on this tab; the success banner points onward to campaign settings.
- **Watch for:** this duplicates the Dashboard-level import (HOME-2) — same unlinked-stub/importer-becomes-GM behaviour — worth keeping the two consistent in a redesign.

### ADMIN-10
- **Who:** instance admins.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Audit log tab.
- **In Design A:** not drawn.
- **States to mock:** filter form (event prefix, actor id, campaign id, since/until); loading; empty ("No audit log entries match these filters."); error banner; populated table with rows that do vs. don't expand to a pretty-printed JSON context panel; pager disabled at each end (50 rows/page).
- **Opens:** an inline pretty-printed JSON panel beneath a row — not a separate dialog.
- **Watch for:** the expand chevron only appears when a row carries structured context, so "no chevron" is a visual state in its own right, not a bug.
- **Decided (owner's review, 2026-09-21; proposed 2026-09-19):** filters take names and dates rather than ids, and a row's detail reads as labelled lines with the stored record one click further.

### ADMIN-11
- **Who:** instance admins get full control (import, enable/disable, export, remove); a campaign GM (CAMP-15) only gets Export/Remove on their own campaign's packs, never Enable/Disable.
- **Devices:** not specified in the rows.
- **Reached from:** the Admin tab bar's Content packs tab; a parallel, more limited view exists at campaign scope (CAMP-15).
- **In Design A:** not drawn.
- **States to mock:** pack list loading/error-with-retry/empty; a pack row's status (Active, Importing with a live elapsed timer, Failed with a status-detail message, Disabled); the licence line present vs. "No licence declared — nothing can be exported"; import form with source = file vs. URL; the server-fetched affirmation checkbox, including its "wording changed since you loaded this" re-arm on a 422; import outcome as an immediate result with warnings vs. a queued background import; the Starter Packs list (instance-only) empty/error/populated, gated by its own separate affirmation; a Remove confirm naming the record count.
- **Opens:** an inline "Disable" reason form; the import form itself (inline, not modal); `confirm()` on Remove.
- **Watch for:** Enable/Disable stays admin-only even at campaign scope, deliberately, because disabling is the host's response to a rightsholder notice; there is no notices inbox, history view, or public licences page anywhere — this free-text Disable reason is the entire mechanism (see PUB-6, ADMIN-13); a large import runs in the background and self-polls, easy to lose if a mockup only shows the synchronous case.
- **Decided (D64, 2026-09-20):** what a server has loaded is never listed publicly. Each pack's licence and required notice stay here and in the campaign's Content packs (CAMP-15), and the notice appears at the foot of the rules chapter (WIKI-15), to members only (`IS-392`).
- **Decided (D76, D83, 2026-09-21):** a pack ships its system's sheet definitions as data; Content packs lists them with versions and which sheets are on which, and the upload report shows the validator's result before anything is activated (`IS-430`, `IS-431`).

### ADMIN-12
- **Who:** instance admins, for managing hosted-billing entitlements; nothing is built yet.
- **Devices:** not specified — no rows exist to check.
- **Reached from:** presumably a future Admin tab; nothing links here today.
- **In Design A:** new (#642), explicitly a "later" phase — no feature exists yet.
- **States to mock:** none — nothing is placed on this surface yet.
- **Opens:** nothing.
- **Watch for:** #642 is currently a design record, not a build; the entitlement-service/enforcement plumbing this admin screen would manage has no UI of its own anywhere yet (see ledger-IS notes).
- **Drawn as a placeholder (lane 7, 2026-09-19):** it appears only on the hosted service; a self-hosted server has no billing and no section. Nothing is catalogued for it yet.
- **Decided (D71, 2026-09-21):** D49's prices stand, and on the hosted service **every price is set here** — the slot price per month, the credit price, and the credit cost of each AI feature — with Plan & billing (HOME-7) reading them (`IS-398`). Drawn in lane 7. A self-hosted server still has no section.

### ADMIN-13
- **Who:** instance admins; entirely backend-only today, no UI at all.
- **Devices:** not specified — nothing is built yet.
- **Reached from:** nothing — no screen exists.
- **In Design A:** not drawn; a new surface this sweep identified (content notices and takedowns).
- **States to mock:** none exist; would need a filterable notice list, a notice detail-and-history view, a file-new-notice form, a status/counter-notice update form, and an act-on-notice action (disable a pack, remove a pack, or remove specific records — all-or-nothing, audited).
- **Opens:** nothing today.
- **Watch for:** don't mistake ContentPacks.jsx's already-wired "Disable pack" reason field (ADMIN-11) for this — it's a smaller, different action that happens to overlap in purpose; the real rightsholder-notice workflow (filing, tracking, counter-notices, audited actions) has no UI at all yet (see ledger-API notes).

### ADMIN-14
- **Who:** instance admins; entirely backend-only today, no UI.
- **Devices:** not specified — nothing is built yet.
- **Reached from:** nothing — no screen exists; conceptually adjacent to Bot Settings (ADMIN-4).
- **In Design A:** not drawn; a new surface this sweep identified (instance health).
- **States to mock:** none exist; would need an AI-queue snapshot (per-provider in-use/waiting slots and estimated wait, to tell "stuck" from "just busy") and a secrets-health list (which encrypted settings are readable vs. undecryptable, catching a restore onto a host with a different `SECRET_KEY`).
- **Opens:** nothing.
- **Watch for:** it is split out of Bot Settings (ADMIN-4) so that "is something broken?" isn't buried at the end of a long configuration form; #439 warns that a first-run setup and an instance-health view should not be built twice (PUB-8).

### ADMIN-15
- **Who:** instance admins; the server-owner controls only its owner (proposed, IS-397).
- **Devices:** desktop mostly; phone reachable.
- **Reached from:** Admin's index, first group; the front door's numbers switch and the privacy page's words point here.
- **In Design A:** not drawn; decided by the owner on 2026-09-20 (D63).
- **States to mock:** a fresh server's defaults (name from setup, no contact, the standard privacy text, numbers on); saved; not saved; the privacy policy with the administrator's words; the owner's row (proposed).
- **Opens:** Hand the server on… (proposed); the administrator's guide, in the project's wiki, in a new tab.
- **Watch for:** the contact address is shown on public pages, so a blank one must show as "not set" rather than as an empty link. The privacy policy's retention lines are not edited here; they follow Recording & retention (ADMIN-5).
- **Decided (D63, 2026-09-20):** the server's name, who runs it and how to reach them, the privacy policy's own words, whether the front door shows the numbers, and where the administrator's guide lives.

### EXT-1
- **Who:** Discord server members; `/note` requires a linked account, `/record start`/`stop` require GM or Manage Server.
- **Devices:** the Discord client (phone or desktop) — not part of the web app.
- **Reached from:** typed as slash commands in a linked Discord server; `/record start`'s session picker is the only way to get a session ID into a command (autocomplete).
- **In Design A:** not a Quest Board screen; listed here only for completeness.
- **States to mock:** per-command reply variants — not-in-server / not-linked / invalid-id / API-error text, ephemeral vs. public embed replies, `/link`'s DM-then-poll flow (linked / conflict / expired / DMs-closed), `/record`'s denied-vs-unreachable-backend split and its "bot restarted, audio is safe" recovery message.
- **Opens:** nothing in-app; `/link` DMs a URL that lands on PUB-9 if it's expired or already linked elsewhere.
- **Watch for:** the `/record start` autocomplete is the only way a GM gets a session ID into the command — losing it re-breaks #393; `/record stop`'s ephemeral GM reply is not a duplicate confirmation, just Discord's required interaction ack — the real announcement is the public post (EXT-2).
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** a reply only the asker needs stays private; anything the table should see is posted. Every refusal says what to do next in words, and the three ways a command can fail — not a campaign server, no such session, Quest Board unreachable — read differently, because they are different.

### EXT-2
- **Who:** campaign members in the linked Discord channel (public); several messages are GM-facing content but still posted publicly.
- **Devices:** the Discord client — not part of the web app.
- **Reached from:** posted automatically by session-lifecycle, recording, and wiki-reveal events; a couple are triggered manually (GM's connectivity test).
- **In Design A:** not a Quest Board screen; listed for completeness.
- **States to mock:** the session-lifecycle sequence (proposed poll, slate changed, confirmed, reminder, vote reminder, cancelled, completed, at-risk); the recording outcome set (no audio captured, nobody spoke, already has a transcript, backend unreachable, unhandled error, success) plus the three-way restart-interruption notice; recording-about-to-be-deleted; a shelf card reveal (player-safe text only); summary ready (with feedback reactions) vs. summarisation failed vs. summary approved; the connectivity test; vote-tally update (rich embed vs. its plain-text webhook fallback).
- **Opens:** nothing — no interactive controls beyond the reactions covered in EXT-3.
- **Watch for:** the "Open in Quest Board" link is entirely absent (not shown broken) on any instance without a public URL configured; the webhook/plain-text fallback path only appears for campaigns with no bot connected at all — don't mix the two paths into one mockup; deletion warnings reach Discord only if the campaign has bot routing configured, otherwise the sole warning is the in-app countdown.
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** one shape for every post: a coloured edge for its kind, the kind first in the title, the facts as fields, one link back, and the link left out entirely where the server has no public address. A post meant for the GM (at risk, a failed summary, audio about to go) arrives by direct message where the GM has linked Discord, and in the channel only where they have not.

### EXT-3
- **Who:** Discord server members with a linked Quest Board account.
- **Devices:** the Discord client — not part of the web app.
- **Reached from:** reacting to bot-posted embeds (the proposal poll, the confirmed-session post, the summary-ready post — all EXT-2).
- **In Design A:** not a Quest Board screen; listed for completeness.
- **States to mock:** adding a reaction (self-deleting confirmation mention); removing a reaction meaning **no**, not "withdraw," on a slot vote; a closed poll (409 — the reaction is stripped back off and a message explains why); an expired/lost poll mapping (30-day TTL or bot restart); not-linked prompt; failure fallback (self-deleting error text, or a ❗ reaction as a last resort).
- **Opens:** nothing — no menus, just reactions and self-deleting text replies.
- **Watch for:** removing a reaction means "no," not "undo" — easy to invert in a redesign; these acknowledgements are real, briefly-visible channel messages that self-delete on a timer, not private ephemeral replies — mock them as a transient channel banner, not a toast; "maybe" has no Discord representation at all today.
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** a ❔ reaction for "maybe" on a confirmed session, which Discord has no way to say today, and a footer on every post saying what its reactions mean — since taking a reaction off a time means "no", not "undo".

### EXT-4
- **Who:** Discord users the bot DMs — today, someone running `/link`; planned, any user choosing DM as a notification channel or filing a concern.
- **Devices:** the Discord client — not part of the web app.
- **Reached from:** `/link` (EXT-1) triggers the linking DM today; planned: notification-settings delivery choice (#655) and an optional `/concern` command (#121).
- **In Design A:** not a Quest Board screen; today's only real DM content is the linking flow, whose failure states surface as backend HTML pages (PUB-9).
- **States to mock:** the link DM (URL, "expires in 10 minutes") and its resolution (linked / conflict / expired), including the self-deleting @mention fallback when DMs are closed; planned: DM as a delivery option in notification settings, and a `/concern` DM flow.
- **Opens:** nothing in-app; a stale or already-used link DM opens PUB-9's browser pages.
- **Watch for:** when a user's DMs are closed, `/link`'s resolution falls back to a visible, self-deleting @mention in the channel rather than failing silently — worth keeping in any mockup of the linking flow.
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** the planned uses are drawn as direct messages in the same voice as the channel posts: a notification for whoever chose Discord (`IS-167`), a private concern to the GM (`IS-211`), and the star-and-wish after a session (`IS-213`).

### EXT-5
- **Who:** opted-in campaign members with an email on file (recap, calendar invite); every member of a campaign with no Discord bot connected (confirm/reminder fallback); the admin testing SMTP.
- **Devices:** an email client, outside the web app.
- **Reached from:** session-lifecycle events (confirmed, reminder, cancelled) and the two opt-in toggles on Profile (HOME-5); an admin-triggered test send (ADMIN-3).
- **In Design A:** not a Quest Board screen; listed for completeness.
- **States to mock:** recap email sent vs. silently skipped (campaign has it off, is archived, SMTP unset, or nobody opted in), with partial-failure tolerance; the no-bot confirm/reminder fallback emails; the calendar-invite email (REQUEST on confirm/reschedule, CANCEL on cancel) with an inline iMIP part plus an `.ics` attachment; test email success vs. raising outright when SMTP isn't configured at all.
- **Opens:** nothing in-app; a calendar-invite email renders Accept/Decline UI inside the recipient's own mail client.
- **Watch for:** recap and calendar-invite are two independent opt-ins, both unsubscribed only via a footer sentence in the email itself — no one-click unsubscribe link exists today, worth flagging if that's wanted; this whole path is a fallback most active (bot-connected) campaigns never see.
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** every email ends with why it arrived and a one-click way to stop it, where today there is only a sentence naming a setting. Times are the reader's own, from their profile (D17).

### EXT-6
- **Who:** any campaign member (per-session .ics download); the feed-token's own owner (personal subscribable feed — the URL itself is the credential, no login).
- **Devices:** whatever calendar app consumes webcal/.ics — outside the web app.
- **Reached from:** a per-session download somewhere on the session page; the personal feed is generated/copied/regenerated/revoked from Profile (HOME-5).
- **In Design A:** not a Quest Board screen; listed for completeness.
- **States to mock:** per-session .ics available once a time is scheduled (any status, including a cancelled session carrying `STATUS:CANCELLED`) vs. a 400 with no scheduled time yet; the personal feed covering confirmed/in-progress/completed/cancelled sessions from the last 90 days forward across every campaign (proposed sessions excluded); an unknown/revoked token.
- **Opens:** nothing — the calendar client itself renders the feed/file.
- **Watch for:** an unknown or revoked token deliberately returns a bare 404, not 403, so it can't be used to fingerprint which tokens are valid — preserve that if this endpoint changes.
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** a cancelled session stays in the calendar marked cancelled rather than vanishing, and a revoked feed's address keeps answering a bare "not found".

### EXT-7
- **Who:** anyone installing or already using the installed app; the theme/offline behaviour applies to every visitor, not a specific role.
- **Devices:** phone and desktop, wherever the PWA is installed.
- **Reached from:** the browser's own native "install" affordance — there is no in-app install prompt.
- **In Design A:** not a Quest Board screen; listed for completeness.
- **States to mock:** installed identity (icons, splash/theme colour, light-vs-dark browser chrome); theme applied before first paint, including the private-browsing fallback when localStorage throws; offline with the cached app shell still rendering real UI (not a native offline page) while any `/api/`/`/auth/` call fails visibly instead of serving stale data; a silent auto-update after a new deploy.
- **Opens:** nothing.
- **Watch for:** there is no "update available" prompt today — a new version activates and reloads with zero user-visible choice, so a redesign wanting one is new work, not a re-skin; likewise there's no custom install-prompt UI to redesign, only the browser's native one.
- **Decided (D13, 2026-09-15):** a quiet "Updated — reload" notice when a new version is ready; installation stays with the browser.
- **Decided (lane 8 review, 2026-09-20; proposed 2026-09-19):** offline, the app opens and says so, and anything it would have fetched says it cannot be shown rather than showing something old; D13's quiet "updated — reload" notice waits rather than reloading.

### EXT-8
- **Who:** none today — a future GM/player-facing integration.
- **Devices:** the Foundry VTT client, not the web app.
- **Reached from:** nothing — no code exists yet.
- **In Design A:** not drawn; tracked across several future issues (#9, #13, #152, #154, #156, #157), not a current design target.
- **States to mock:** none — nothing is placed on this surface yet.
- **Opens:** nothing.
- **Watch for:** if this is ever built, #656 already assigns Foundry's later phase a landing spot on Table mode's GM bar rather than a standalone screen — worth remembering so it isn't designed twice.

### DEV-1
- **Who:** the people building Quest Board — not seen by players, GMs, or admins.
- **Devices:** not specified in the rows.
- **Reached from:** not part of the app's own navigation — a standalone reference page.
- **In Design A:** new, requested by #364; #535 phase 5a describes it shipping as a component library plus this documentation page.
- **States to mock:** none exist yet; the page itself would show components, design tokens, interaction rules, and the touch-target minimum.
- **Opens:** nothing.
- **Watch for:** this is a wholly new surface created because #364 asks for one — there's nothing existing to redesign here.

### CAMP-1
- **Who:** every member sees the page; the first-run checklist and its four action items (timezone, invite, Discord, first session) are GM-only.
- **Devices:** phone and desktop; the parent campaign page runs single column on phone, two columns ≥lg, a third sticky rail ≥xl.
- **Reached from:** Campaign Contents → This week (Design A screen 2); Home's campaign cards link in via their "This week" recap line.
- **In Design A:** drawn — screen 2: next session, "Are you in?" with roster and count, time, Add to calendar, Still needed, GM prep card, "Open the table", Last time.
- **States to mock:** checklist visible with a remaining-item count vs. hidden (dismissed, or all 4 done, or an archived campaign); each item done/not-done (timezone set, member count > 1, guild/channel set, session count > 0); dismiss silently failing to persist under private-browsing/quota, reappearing next visit with no error; a brand-new campaign (one member, nothing scheduled) vs. an established one.
- **Opens:** "Set timezone" and "Connect Discord" open the Edit form scrolled/focused to that field (CAMP-9, CAMP-12); "Get the invite link" opens the invite panel (CAMP-10); "New session" opens the new-session form (CAMP-3).
- **Watch for:** checklist "done" state is derived from data already on the page, not a server flag — nothing to migrate, but nothing stopping a redesign from wanting persisted onboarding state instead; the checklist is keyed per campaign, so switching campaigns resets dismissal.
- **Decided (D2, 2026-09-15):** safety tools get a "Table rules & safety" Contents entry for the lines and veils registry, plus a flag-a-concern button in Table mode and on This week.
- **Decided (D17, 2026-09-16):** the session time is shown **once**, in the reader's own timezone, always with its abbreviation — not the campaign's zone and the reader's side by side. This supersedes `IS-003`, which is still listed below as the design record wrote it. A reconciling line ("the table calls this Monday's session") appears only when the reader's *day* differs from the campaign's.
- **Decided (D20, 2026-09-16):** no explanatory callouts here. This is one of the most-opened pages in the app, so "shown in your timezone — change it in your profile", the `.ics` compatibility note (`SE-149`) and "change it any time before Monday" are all gone: each is read once and is clutter on every visit after. A statement that changes whether someone acts — "anything you raise here is anonymous" on the safety card — stays.
- **Also from lane 2 (#659):** nine rows drawn on this page sat on SESS-2 alone until 2026-09-16 — the RSVP control, its counter, its roster and the whole Add-to-Calendar panel — and now sit here too, so This week can be drawn from its own rows. A brand-new campaign's empty state must not name a day: nothing is scheduled, so "what needs doing before Monday" names a Monday that does not exist.
- **Decided (D45, 2026-09-18):** every member reads the campaign’s **name, system and description here**, rather than in Settings. `IS-355`.
- **Decided (D121, 2026-09-25):** "Open it early to check your notes" and "opens by itself when recording starts" are **not true of Table mode as drawn** (TABLE-2 has no notes, and nothing auto-opens); both sentences are corrected to "It is here while the session is being played," and for players, "Open it to see what the GM shows."

### CAMP-2
- **Who:** every member reads the list and searches; New Session, End session, Undo complete, Reuse, Merge notes and Reinstate are GM-only, and the Cancelled tab itself is GM-only.
- **Devices:** phone and desktop; no split called out beyond the parent page's responsive columns.
- **Reached from:** Campaign Contents → Sessions; CAMP-1's "Last time" line and Home's campaign cards also point at specific rows here.
- **In Design A:** coded in the mockup but not drawn.
- **States to mock:** Upcoming/Completed/Cancelled tabs with live counts, empty-state wording differing by tab and by GM/player; search disabled under 2 characters, busy "Searching...", "No matching sessions.", search error; a row per status (proposed/confirmed/in_progress/completed/cancelled); "Load more (N of Total)" pagination busy "Loading…"; merge-notes modal loading its source note, target-session select, busy "Saving…".
- **Opens:** the new-session form (CAMP-3); the merge-cancelled-session-notes modal.
- **Watch for:** the transcript-search checkbox is the only place transcript search exists, and it swaps in purely by role (GM sees "Include transcripts", a player sees "Summaries only"); "Merge notes" **replaces**, not appends, the target session's existing GM public note (also SESS-7).
- **Decided (D16, 2026-09-16):** this panel and lane 1's app-bar search (SH-9, #667) were two search boxes inside one campaign, which #593's one-box rule forbids. The page keeps a **filter** — narrowing the list already on screen — and searching the campaign belongs to the app bar. `CA-094`'s GM-only transcript search moves to SH-9 as a switch rather than being lost with the panel; it exists nowhere else in the product. `CA-092`–`CA-098` are therefore re-homed on SH-9 in the rebuild, with only the filter remaining here.

### CAMP-3
- **Who:** GM builds and edits the form; title-suggestion chips are also shown (read-only) to a non-GM member once suggestions exist.
- **Devices:** phone and desktop; no device-specific behaviour called out in the rows.
- **Reached from:** CAMP-2's "+ New Session" toggle and Cancelled-row "Reuse"; CAMP-1's "Schedule your first session" checklist item; CAMP-3's own edit form is also reached from SESS-2's GM "Edit" button.
- **In Design A:** not drawn.
- **States to mock:** Vote (2–5 slots) / Direct / Tentative scheduling modes; "Make this a recurring series" checkbox (Direct only, hides the description field); title suggestions: none-and-no-error (hidden for a non-GM), load failure + retry, "↻ Regenerate" → busy "Requesting…" → hint "Generating… check back in a moment." → error text; per-slot standing-availability conflict hint (vote mode only, not while building a series); DateTimePicker's date+hour+minute+AM/PM fields; form error; busy "Creating…"/"Saving…".
- **Opens:** nothing itself; switching on "recurring series" reveals CAMP-4's cadence fields inline.
- **Watch for:** `DateTimePicker` silently snaps an existing off-grid minute (e.g. :07) to the nearest 15-minute mark the moment it opens; switching the scheduling mode away from Direct silently clears the recurring-series flag; the edit form has no unsaved-changes guard.

### CAMP-4
- **Who:** GM only — the panel is absent entirely for a player.
- **Devices:** phone and desktop; no device-specific behaviour called out.
- **Reached from:** created via CAMP-3's "recurring series" checkbox; the series panel itself sits on the Sessions list (Campaign Contents → Sessions); SESS-2's GM "Detach from series" acts on a session that belongs to one.
- **In Design A:** not drawn.
- **States to mock:** loading "Loading recurring series…"; empty state with a hint pointing at the new-session checkbox; a series summary (cadence, weekday, time, duration, end condition, inactive badge, title template); edit form busy "Saving…"; deactivate with an "Also cancel upcoming sessions" checkbox and a two-step confirm, busy "Deactivating…"; Detach only offered when a session actually has a `series_id`.
- **Opens:** the series Edit form (time/duration/end mode/date-or-count/"Apply to" scope); the Deactivate confirm.
- **Watch for:** the edit form's "Apply to" scope (future-unmaterialized vs. future-all-unmodified) carries real, easy-to-lose semantic weight; Detach's confirm text is explicit that the session "stays on the calendar but the series will no longer follow or update it" — worth keeping that clarity.
- **Also settled (2026-09-18):** a series is managed **from the Sessions list and from any session in it** (“every other Monday · Manage the series”); Detach stays on the session. `IS-368`.

### CAMP-5
- **Who:** every member reads it; there are no edit controls here at all (GMs add/approve quotes from a session's Highlights panel, SESS-3/SESS-4).
- **Devices:** phone and desktop; no split called out.
- **Reached from:** Campaign Contents → Highlights.
- **In Design A:** coded in the mockup but not drawn.
- **States to mock:** loading, error (with "Back to dashboard"); empty "No approved quotes yet." noting GMs add them from a session's Highlights panel; a populated list with a speaker filter whose options are built only from the unfiltered result set.
- **Opens:** nothing; each row links out to its session (SESS-3).
- **Watch for:** the speaker-filter's option list is deliberately built from the unfiltered results so choices never shrink as the filter is applied — easy to break by accident in a redesign.

### CAMP-6
- **Who:** every member reads the journal, story and milestones; the GM edits the story narrative, adds/edits milestones, and sees the suggested-updates summary and its pending count.
- **Devices:** phone and desktop; the milestones/timeline block sits in the campaign page's third rail, which only appears ≥xl (sticky), folding into the main column below that.
- **Reached from:** Campaign Contents → Storyline; also embedded on the main campaign page as the Journal|Wiki tab bar and the Milestones panel.
- **In Design A:** not drawn.
- **States to mock:** "No story yet" with three distinct wordings (GM + generatable sessions exist → prompts Append chapter/Full regenerate/wait; GM + nothing generatable → needs a completed+summarised session first; non-GM → "check back after the first session is completed"); editing the narrative (20-row textarea, save in-flight, save-error); rendered story with `Chapter N —` lines auto-styled as headings; "Last updated" footer only when generated and not editing; Journal empty "No notes written yet." vs. GM Notes with per-author attribution once there's more than one GM; suggested-updates row (pending count / "No pending suggestions" / load-error); milestones empty state (GM vs. player copy differs); a milestone card generated from NPC-appearance history (no Edit/Delete); milestone inline edit busy "Saving…"; delete confirm.
- **Opens:** the new-milestone form; milestone inline edit; delete confirm ("Delete this milestone?"); "Review" leads to WIKI-10, "Open wiki" to WIKI-1.
- **Watch for:** in the tab bar only "Campaign Journal" is a real (in-page) tab — "Wiki" is styled identically but is actually a navigation link to a different route; a 404 on the storyline fetch is deliberately treated as "no story yet," while any other fetch failure is a real page error — don't collapse that distinction.
- **Decided (D1, 2026-09-15):** fold the NPC tracker into People articles, which already record appearances, and retire the separate tracker.
- **Decided (D47, 2026-09-18):** **the story and the timeline.** Milestones become timeline entries; the journal goes (notes live on each session, D30); the Wiki tab and suggested-updates row go to the wiki. `IS-358`–`IS-360`.

### CAMP-7
- **Who:** every member reads the stat cards and member table; only the GM manages the public share link.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** Campaign Contents → Analytics.
- **In Design A:** coded in the mockup but not drawn.
- **States to mock:** no share link yet ("anyone with the link can view these stats without logging in") vs. a live link with Copy ("Copied!" for 2s), Rotate (old link stops working), and Revoke (confirm, "Anyone with the current link will immediately lose access."); frequency card's sub-note when fewer than 2 completed sessions exist; member table rows colour-coded green ≥80% / yellow ≥50% / red below / "—" when nothing is eligible.
- **Opens:** nothing; all actions are inline with their own confirm() where destructive.
- **Watch for:** the public share link is genuinely anonymous, unauthenticated access to campaign stats — a mock should make that state visually distinct, not an afterthought; the attendance/vote-participation footnote only counts sessions created after each member joined, which is easy to get wrong when redesigning the table.
- **Decided (D14, 2026-09-16):** the page stays open to every member, but a player sees the campaign-wide numbers and their own row only; the full member table is the GM's. Note this makes the public share link's contents differ from what a player sees in the app, which the share panel should say plainly.

### CAMP-8
- **Who:** every member reads it; GM and owner get inline controls (add, remove, make GM, transfer).
- **Devices:** phone and desktop; players mostly check it on a phone.
- **Reached from:** Contents → Members & characters; a name in "Are you in?"; Settings → Ownership.
- **In Design A:** not drawn (A reduces members to one row in Settings; #656 gap 4 makes this its own surface).
- **States to mock:** one member (new campaign); many members with several characters each; pending approval requests; an unlinked member without an account; a player viewing (no controls).
- **Opens:** remove member (confirm), erase member recordings (typed name), transfer ownership (offer and accept), character form.
- **Watch for:** heard-as aliases and pronouns sit on the character form today; the owner badge is separate from GM.
- **Decided (D56, 2026-09-18):** who **Add someone** and **Attach to an account** can find is the **instance’s** choice — anyone on the server, or only people the GM has played with — and the line under the box says which. `IS-382`.
- **Decided (D57, 2026-09-18):** the owner can **step down as GM** and keep the campaign, but only while another member is GM; with no other GM the control is absent. `IS-383`.
- **Decided (D78, 2026-09-21):** Start a character runs from here in the system's own steps (`IS-416`); Sheet ↗ opens WIKI-19.
- **Decided (D290, 2026-10-05):** each member's email address shows on their row, as a link that starts an email, to the campaign's GMs and its owner only; a player sees none, their own included. `#1116`.

### CAMP-9
- **Who:** every member reads the campaign name/system/description; the GM edits everything here, including the stat-conversion queue.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** Campaign Contents → Settings (General); CAMP-1's "Set the campaign's timezone" checklist item scrolls straight to the timezone field here.
- **In Design A:** Settings is coded in the mockup only as a placeholder, not drawn as a real screen.
- **States to mock:** game-system text hidden when blank vs. shown with a "Linked" badge; the registry-match nudge, shown only while unlinked/non-blank/matching, dismissible (persists per campaign); description hidden when blank; "No campaign timezone set…" warning while blank; reminders 0–4, label switching to "+ Optional fourth reminder" at 3 already set; the stat-conversion panel appearing only once a system is linked, with its own loading/empty/error/per-row-busy states.
- **Opens:** the Edit-campaign form (inline); "Convert" navigates onward to the wiki draft-review page (WIKI-9).
- **Watch for:** the registry-match "Link it" nudge only ever writes `game_system_id` and never touches the free-text `game_system` string, so a "Linked" badge can sit next to stale free text indefinitely; stat conversion is really three disjoint UI locations for one workflow (link here, queue further down this same page, review on an entirely different route).
- **Decided (D5, 2026-09-15):** link the game system in Settings → General; convert stats from an article's More menu, or in bulk from a Prep tool; approve in draft review.
- **Decided (D22, 2026-09-17):** leaving a settings section with unsaved edits **asks first**. This applies to all nine sections. `SH-036`'s in-app prompt already does exactly this, but only on a change of *pathname* — so it is the reason `IS-310` matters: nine sections built as tabs of one page would silently lose an edit, and the guard that exists would never fire.
- **Decided (D21, 2026-09-17):** the **Contents opens into the nine**, the shape a wiki article’s headings already use — it says where you are without your having to read the page. Each section keeps its own address (`IS-310`), which is what makes D22 possible at all. On a phone the same sub-list arrives inside the Contents sheet, and a section also carries a “‹ Settings” back bar, because there is no rail on screen to go back through.
- **Decided (D45, 2026-09-18):** the name, system and description are **read on This week**; Settings stays GM-only in the Contents. `IS-355`.

### CAMP-10
- **Who:** GM or owner manage invite links and the approval toggle; there is no player-facing view of this surface.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** CAMP-8's "Invite players" toggle embeds this panel; CAMP-1's "Get the invite link" checklist action; a compact version is embedded in CAMP-8's add-member "no account found" fallback.
- **In Design A:** not drawn.
- **States to mock:** "No invite links yet."; a live row (label, "expires in N days/hours/minutes" or "never expires", use-count "N used · no limit" or "N of M used") vs. a dimmed dead row (Expired/Used up/No longer works); Copy → "Copied!" for 2s, with a silent fallback to selectable text if the clipboard API is refused; new-link form busy "Creating…"; loading and error states.
- **Opens:** nothing new-window; Revoke asks `confirm()`, Remove (of an already-dead link) does not.
- **Watch for:** the clipboard-refused fallback is silent — the link just becomes selectable text rather than surfacing an error; Revoke and Remove use different confirmation tiers even though both permanently take away a link.
- **Decided (D23, 2026-09-17):** the invite panel **splits in two**. Getting a link — the common act, done to paste into Discord — stays on CAMP-8 as the compact single-link-and-Copy mode `CA-225` already describes, reached by the "Invite players" button that is already drawn there. Managing the set of links — creating, setting expiry and use limits, revoking — lives here. Moving the whole panel into Settings would have put the one-tap act behind a page a player cannot even open.
- **Watch for (2026-09-17):** the "New members need my approval" toggle is here and the waiting list it fills (`CA-032`) is on CAMP-8, so turning it on with people already queued shows no sign of them. The drawing carries a pending count beside the toggle, linking to the list.

### CAMP-11
- **Who:** the owner only — the form is hidden for anyone else, and it also disables itself with a tooltip when there is no other member to offer to.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** CAMP-8's "Transfer ownership…" control, which collapses/expands this same form; Campaign Contents → Settings → Ownership.
- **In Design A:** not drawn.
- **States to mock:** collapsed button vs. expanded form; disabled with tooltip "Add another member first" when there is no other member; busy "Offering…"; hidden entirely while an offer is already pending, replaced by a top-of-page pending-offer notice; on a hosted instance, accepting requires the recipient to have a free slot (planned, IS-195).
- **Opens:** nothing (inline form); the result is a pending-offer banner shown up on CAMP-8/the ownership panel, not a dialog here.
- **Watch for:** ownership and the GM role are orthogonal — the owner may be a plain player, so this control and CAMP-8's make/remove-GM control must both stay usable for a non-GM owner; the "offer pending" (owner's view) and "offer received" (recipient's view) banners are two separate call sites with their own test IDs — keep them visually distinguishable, not merged.
- **Decided (D26, 2026-09-17):** the section is **Ownership**, not "Ownership & GMs". It was named for two things and held one: every GM control — Make GM / Remove GM (`CA-040`), the owner badge (`CA-035`), even the "Transfer ownership…" entry point (`CA-029`) — lives on CAMP-8, where it sits on the row of the person it affects, and it stays there. What belongs here is the transfer form and a plain statement of who owns the campaign and who runs it.
- **Decided (D57, 2026-09-18):** the owner can step down as GM while another member is GM, from their own row on Members; ownership itself is unchanged. `IS-383`.

### CAMP-12
- **Who:** GM only manages these fields; the failing-notifications banner itself (EX-038) is shown to every member.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** CAMP-1's "Connect Discord" checklist item; Campaign Contents → Settings → Discord.
- **In Design A:** not drawn.
- **States to mock:** webhook untested vs. sent vs. failed-with-reason, busy "Sending…" (editing the URL clears any prior test result); channel-ID inline error "A channel ID is 17–20 digits and nothing else." vs. valid (shows Discord dev-mode copy instructions); channel test sent/failed, which also refreshes the campaign's stored delivery status; vote-notification mode Disabled/On each vote/When all voted; the EX-038 delivery-failure banner naming why (invalid format/not found/forbidden/not a text channel/can't post there), clearing itself on the next successful post.
- **Opens:** nothing — all tests are inline.
- **Watch for:** three separate entry points converge on this same channel-ID field (the first-run checklist, the failing-notifications banner's "Fix" button, and manual Edit) — a redesign should keep that convergence, not scatter Discord config across screens; the failing-notifications banner is deliberately shown to every member, not GM-only, since the payload holds no secrets and a player is owed the same answer.
- **Decided (D67, 2026-09-20):** there is no instance-wide fallback webhook. A campaign with neither the bot nor a webhook of its own gets nothing on Discord, and this section says so rather than implying a default (`IS-395`).

### CAMP-13
- **Who:** GM only.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** Campaign Contents → Settings → Recording, retention & AI.
- **In Design A:** not drawn.
- **States to mock:** the "AI providers for this campaign" panel absent entirely when the instance doesn't allow per-campaign overrides (#128) vs. present with loading "Loading AI settings…"; LLM/ASR sections each showing "Using instance default" or "This campaign's own"; API keys as password fields that are never redisplayed ("a key is set" note) with a remove action; "Test connection" verdicts (reachable + ms / error / provider / capability-gap count), hidden while using the instance default; "Clear all and use instance defaults"; save busy "Saving…" with success/error banners; the "'Previously on…' in reminders" toggle explicitly skipped until a session has been approved.
- **Opens:** nothing — all inline forms and toggles.
- **Watch for:** the "players can add loot/XP" toggle is client-side only for display — the backend, not this UI, actually enforces that a player may edit/delete only their own entries, and a refusal shows a generic error with no special-cased message; the ASR endpoint field carries an explicit warning that audio is uploaded there, a real disclosure worth preserving.
- **Decided (D24, 2026-09-17):** instance retention becomes **two** settings — a default every campaign starts from, and an absolute cap no campaign may exceed — and a campaign may set anything between them (`IS-311`, `IS-312`). Today a campaign override is unbounded above: `settings_service.get_effective_retention` lets any non-null campaign value win, clamped only by `max(1, …)`. The form names both numbers, so a GM can see the room they have before they use it.
- **Decided (D25, 2026-09-17):** when an admin turns per-campaign AI overrides off instance-wide, the panel **says the campaign's endpoints and keys are kept and inert** rather than vanishing (`IS-314`). `CA-076` removes it entirely today, while the model keeps every override and restores it if the switch goes back on — so a GM who configured their own Whisper sees no panel, no explanation, and reasonably concludes their configuration was lost.
- **Also (#680, D12):** shortening a retention window destroys data with no confirmation today, and the two sides are not alike — audio goes to a trash with a grace period and a three-day warning, a transcript is nulled on the next nightly sweep and is gone. `IS-313` puts a confirmation in front of the change, naming how much it would take and whether it is recoverable.
- **Decided (D123, 2026-09-26):** a new field, **how early recording may start**, in minutes before the confirmed time — **default 30**, ranging 0–1440. Before lane 5 nothing checked this at all, and D116 (starting the recording starts the session) made an early "test" attach real session machinery — audio, a transcript, a draft summary — to a game not yet played. An in-progress session is never blocked. `IS-440`.

### CAMP-14
- **Who:** GM/owner set the edit-permission level; it governs what every member can do across the whole wiki.
- **Devices:** no rows exist yet to show a device split.
- **Reached from:** Campaign Contents → Settings → Wiki (a new section, #593/#126).
- **In Design A:** not drawn; nothing is placed on it yet — introduced by #593/#126 and not yet built, so there is no "today" screen to draw from.
- **States to mock:** the planned four-option setting (GM only / players edit own pages [today's default] / players edit everything / players suggest edits for GM approval); optionally the speculative full calendar-definition fields (months, weekdays, year-epoch label).
- **Opens:** nothing defined yet.
- **Watch for:** the calendar-definition item is flagged speculative — most of what it would cover is already handled by #593's `world_date` field, so don't over-build it.

### CAMP-15
- **Who:** any GM can import/export/remove a pack; Enable/Disable stay admin-gated even inside this campaign-scoped view, so a non-admin GM never sees those two controls at all.
- **Devices:** phone and desktop; includes a native file picker for uploads.
- **Reached from:** Campaign Contents → Settings → Content packs.
- **In Design A:** not drawn.
- **States to mock:** "No content packs yet."; a pack's status badge (Active/Importing with an elapsed timer polled every 3s/Failed/Disabled), with status-detail text in red for failed and amber otherwise; "No licence declared — nothing…can be exported"; import-form source radio (file vs. URL, with URL constraints: http(s), 50 MiB, JSON/zip); the affirmation box loading, and its 422 "wording changed" re-arm state; import busy "Importing…", then an outcome banner (imported immediately vs. "importing in the background") plus a warnings list.
- **Opens:** the file picker; the admin-only disable-pack reason form ("Recorded in the audit log"); the remove confirm naming the record count.
- **Watch for:** this component serves both instance and campaign scope from one codebase — campaign scope's "Default" visibility reads "(GM only)" (vs. instance's "(members)"), and campaign scope has no Starter Packs section at all.
- **Decided (2026-09-17, lane 2b review):** a pack that declared no licence can be **given** one (`IS-315`). Today “No licence declared — nothing…can be exported” is a dead end, and it lands hardest on the pack a group wrote itself: house rules and homebrew arrive with no licence and are locked out of export, which is backwards, since it is the one pack they certainly hold the rights to. A licence the GM sets is marked as theirs rather than the file’s; a licence the file declared stays read-only.
- **Decided (D64, 2026-09-20):** the licence line and notice on each pack are for members; nothing about the packs a campaign uses appears on a public page (`IS-392`).

### CAMP-16
- **Who:** GM only.
- **Devices:** no rows exist yet to show a device split.
- **Reached from:** Campaign Contents → Settings → Foundry (new, #5/#6).
- **In Design A:** not drawn; nothing is placed on it yet — introduced by #5/#6, no feature exists today.
- **States to mock:** connection fields unset vs. set (server URL, API key, system selector); the stored API key is write-only and never returned by the API once set; "Test connection" pass vs. fail with an actionable error message.
- **Opens:** nothing defined yet.
- **Decided (D33, 2026-09-17):** a scene can be **paired with a Foundry map**, in both directions (#689): switching the map in Foundry brings up that scene’s cards, and opening the scene in Quest Board loads the map. This is the argument that made scenes an entity rather than a string, and it is what #16’s speculative Phase 4 hooks attach to. `IS-321`.
- **Decided (D113, 2026-09-25):** lane 5 builds scenes as entities (D33) but adds **no `foundry_map_ref` column yet**; v5.0.0's Foundry connection (#5, #6) adds it alongside the connection itself, once there is a use for it. `IS-321`'s map mark is deferred until then.

### CAMP-17
- **Who:** GM can Export; Archive and Delete are owner-only.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** Campaign Contents → Settings → Archive, export, clone & delete.
- **In Design A:** not drawn.
- **States to mock:** Export busy "Exporting…"; Archive confirm (hidden once already archived), busy "Archiving..."; the Delete modal's full cascade explanation (every session, transcript, summary, wiki entry, note, ledger entry), its 30-day trash/restore grace period stated up front, a "Take a copy first?" Export CTA, and a typed campaign-name field with Delete disabled until it matches exactly; the planned Clone flow's checkbox tree for which wiki entries to include.
- **Opens:** the Delete modal (which itself offers Export inline); the planned Clone dialog.
- **Watch for:** owner-only controls here (archive, delete) must stay visible and usable even for an owner who holds no GM permissions; the typed-name delete confirmation matches the same confirmation tier as erasing a member's recordings (CAMP-8) — keep that parity deliberate.

### CAMP-18
- **Who:** any member can submit an anonymous suggestion; the GM edits the registry and reviews suggestions.
- **Devices:** no rows exist yet to show a device split.
- **Reached from:** Campaign Contents → Table rules & safety; the flag-a-concern button in Table mode and on This week (CAMP-1, TABLE-1, TABLE-2).
- **In Design A:** not drawn; decision D2 gives it its own Contents entry.
- **States to mock:** nothing is built today — mock the registry list (line/veil entries, GM-editable, visible to all); an anonymous suggestion submission; the GM's review queue (accept → registry entry / dismiss → deleted) with a pending-count badge.
- **Opens:** the GM's accept/dismiss review action; no dialogs specified yet.
- **Watch for:** suggestions are anonymous by design — no author is ever stored, so don't add an attribution affordance.
- **Decided (D2, 2026-09-15):** safety tools get a "Table rules & safety" Contents entry for the lines and veils registry, plus a flag-a-concern button in Table mode and on This week.
- **Also settled (lane 6a, 2026-09-19):** anonymous suggestions and concerns flagged from a session share **one queue** for the GM, with one count on the Contents. Accepting makes a registry entry, in wording the GM can adjust first; dismissing deletes it.

### CAMP-19
- **Who:** any member or GM starts a thread; the GM can also target chosen players.
- **Devices:** no rows exist yet to show a device split.
- **Reached from:** Campaign Contents → Discussions (an accepted #656 addition).
- **In Design A:** not drawn; a new surface (#654) accepted into Contents but not yet mocked.
- **States to mock:** nothing is built today — mock a Question thread (open/answered) vs. a Discussion thread (no answer to track); an empty board; audience choice at creation ("just me and the GM" default vs. "the whole group"); a GM question addressed to the whole group vs. to chosen players.
- **Opens:** the new-thread form (type + audience); a thread row opens CAMP-20.
- **Watch for:** the default audience is narrow ("just me and the GM"), not the whole group — easy to invert by accident in a mock.
- **Decided (D59, 2026-09-19):** threads are **forum style** — an opening post, the replies beneath it oldest first, then a box to add one. A Question can have one reply marked as its answer; a Rumour gets the GM’s confirm or deny.
- **Confirmed (owner, 2026-09-21):** a GM sees every thread, including a player's "just you and the GM" (#593's model). The new-thread form's free-text field is labelled **Message** (D66: a label is a word or two).

### CAMP-20
- **Who:** any member replies within a thread's audience; the GM adds narrower-visibility notes, moderates, and marks answers canon.
- **Devices:** no rows exist yet to show a device split.
- **Reached from:** a thread row on CAMP-19.
- **In Design A:** not drawn; a new surface.
- **States to mock:** nothing is built today — mock a flat reply list; a GM note restricted to GM-only or chosen players/characters, with the audience picked explicitly; a refused post (its audience would reach outside the thread's own audience — error state); a "mark canon" dialog choosing a new pre-filled article vs. a section of an existing one; follow/unfollow; GM moderation (edit/hide/delete a post, lock the thread).
- **Opens:** the audience-change control; the "mark canon" dialog; per-post GM moderation actions.
- **Watch for:** build the "who can see this" audience picker once and reuse it everywhere — GM blocks, visibility blocks, map-marker visibility, reveals, handouts, and Discussions all need the same widget; #654's rumour-confirmation flow explicitly replaces #593's older "players post a rumour for the GM to confirm" — don't draw both, draw the Rumour thread type instead.
- **Decided (D59, 2026-09-19):** forum style, as CAMP-19. Whoever asked a Question, or a GM, marks the reply that settles it — never the question itself.
- **Also settled (lane 6a, 2026-09-19):** the picker has **five choices**, from #593’s model — everyone at the table, the party, just you and the GM, chosen people, and (for a GM) GMs only — and says the GM is always included. Anything narrower than the table wears the GM colour wherever it appears. A reply reaches exactly the thread’s audience; only a GM can make a post narrower (a note), and nobody can make one wider (`IS-145`).

### SESS-1
- **Who:** every member votes and reads the grid; the GM confirms a slot, removes or adds slots, and confirms/cancels the session.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** CAMP-2's Upcoming tab (Proposed status); CAMP-1's "This week" for the next session while it's still proposed; created straight out of CAMP-3's Vote-mode form.
- **In Design A:** not drawn.
- **States to mock:** Vote mode (2–5 slots, grid) vs. Tentative (single slot, needs GM confirm) vs. Direct; own-vote cell cycling Yes → Maybe → No → cleared, per-slot busy; a "⚠ N unavailable" conflict tooltip; a ★ best-slot highlight only once the top score is above zero; a vote-save failure with "Try again"; the grid rendering nothing at all with zero slots; GM slot-removal only offered above 2 remaining slots, its confirm text naming the vote count; GM add-slot up to 5 total.
- **Opens:** GM "Reopen for voting" and "add another time" (DateTimePicker rows); the Cancel Session confirm.
- **Watch for:** `STATUS_CLASSES` has no `in_progress` entry, so an in-progress session's status badge silently loses its colour; "Reopen for voting" (replaces the whole slate, deletes every existing vote) and "add one more option" (#371, keeps existing votes) sit side by side and solve overlapping problems very differently — easy to reach for the more destructive one out of habit.
- **Decided (D11, 2026-09-15):** "add an option" is the primary action; "Reopen for voting" is secondary, with a confirmation saying every vote will be lost.
- **Decided (D17, 2026-09-16):** one time, always the reader’s own, always carrying its timezone abbreviation; a line reconciles the table’s day only when it differs. Supersedes `IS-003`.
- **Decided (D29, 2026-09-17):** on a phone the voting grid **transposes** — one slot per row, the reader’s own answer inline, everyone else’s summarised. Five slots across a 390px screen is not a grid.
- **Decided (D50, 2026-09-18):** a pencilled-in session asks **softly** — Yes, Maybe or No on “could you make it?”, with no reminder and nothing in anyone’s calendar; the answers carry over when the GM confirms. `IS-378`.
- **Decided (D52, 2026-09-18):** the GM’s rarer actions sit in a **Manage** menu, destructive ones last and set apart; the everyday ones stay buttons.
- **Also settled (2026-09-18, lane 3 backfill):** the status chip names the mode — “Finding a time”, “Pencilled in”, “Confirmed” — so `SE-014`’s separate mode badge goes; and who usually can’t make a time is **written out**, not left in a tooltip, because a phone has no hover.

### SESS-2
- **Who:** every member RSVPs and reads; the GM reschedules, reopens for voting, edits, and completes the session.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** CAMP-2's Upcoming tab; CAMP-1's "This week" card for the next session; SE-004/SE-005 quick links lead onward into TABLE-1 and TABLE-2.
- **In Design A:** overlaps CAMP-1's screen 2 (drawn) for the next session's RSVP and Add-to-Calendar; the session page's own controls (reschedule, reopen, edit, complete) have no separate drawn screen.
- **States to mock:** RSVP selected/saving/error, with distinct saved-confirmation text per choice, an "N of M answered" counter, and a "No answer" pill per non-responder; an at-risk warning shown only on confirmed sessions below quorum; the cold-open recap collapsed/expanded (persisted per session) and its load-error-with-retry-no-dismiss state; a secondary viewer-timezone line shown only when it actually differs; the audio section entirely absent until audio data exists or a GM is viewing a confirmed/in-progress/completed session; the Add-to-Calendar panel appearing whenever `confirmed_time` is set, with no status check at all (also SESS-5).
- **Opens:** the reschedule DateTimePicker; the reopen-for-voting form (2–5 slot rows, "at least 2" validation); the title/description Edit form; the Complete Session confirm.
- **Watch for:** RSVP is deliberately absent for a vote-mode proposed session — choosing time-slot availability there already counts as "are you in"; ten separate native `confirm()` dialogs gate destructive actions on this page and none use a typed-name confirmation, unlike CAMP-8/17's erase/delete flows.
- **Decided (D10, 2026-09-15):** recording controls appear only while a session is confirmed or in progress.
- **Decided (D17, 2026-09-16):** one time, always the reader’s own, always carrying its timezone abbreviation; a line reconciles the table’s day only when it differs. Supersedes `IS-003`.
- **Decided (D20, 2026-09-16):** no explanatory callouts and no “change it in Settings” pointers here — this is a surface people open constantly. Settings forms, one-off flows and destructive confirmations are exempt.
- **Decided (D50, 2026-09-18):** answers given while a session was pencilled in carry over when it is confirmed. `IS-378`.
- **Decided (D52, 2026-09-18):** **Move it** and **Add to your calendar** stay buttons; edit, mark as played, detach from the series, back to voting and cancel go in a **Manage** menu, destructive ones last and set apart.
- **Also settled (2026-09-18, lane 3 backfill):** a session being played asks nobody whether they are in; its page leads with the way to the table.

### SESS-3
- **Who:** every member reads this view.
- **Devices:** phone and desktop; Design A draws this as one screen for all viewers.
- **Reached from:** CAMP-2's Completed tab; CAMP-1's "Last time" line.
- **In Design A:** drawn — screen 4: recap, "What happened" event log with filters, quotes, attendance, loot & XP, recording facts, GM wiki card, next.
- **States to mock:** transcript status Processing…/Ready for review/Processing failed/Approved (in trash)/Approved, each with its own badge and timestamp; an elapsed timer with a duration hint while processing; a queue-position note with a vague ETA; an audio-in-trash deletion countdown, with an extra clause when transcription also failed (recording is the only copy); "recorded before a timeline fix" (audio gone, cannot reprocess); "summarised under a limited configuration" listing capability gaps; the event log collapsed by default, showing a verified count, with struck-event strikethrough; the post-session checklist hidden until at least one of six tasks has any record, each row showing No record/Queued/Running…/Done/Skipped/Failed ("Sent" for the recap-email row); Highlights loading, and a non-GM seeing no panel at all when nothing is approved yet.
- **Opens:** nothing on this reading view — event corrections and highlight edit/add live on SESS-4.
- **Watch for:** the recordings-erased and pre-timeline-fix notices both describe permanently lost audio and should read as final states, not as something to retry.
- **Decided (D10, 2026-09-15):** recording controls appear only while a session is confirmed or in progress.
- **Decided (D20, 2026-09-16):** no explanatory callouts and no “change it in Settings” pointers here — this is a surface people open constantly. Settings forms, one-off flows and destructive confirmations are exempt.
- **Decided (D27, 2026-09-17):** the GM’s review is a **tab**, not a layer over the reading view. `SESS-3` stays a reading view; `SESS-4`’s 68 rows of machinery sit behind a Review tab, the shape #656 accepted for an article’s Read/Talk/History.
- **Decided (D28, 2026-09-17):** the post-session checklist is **GM-only**. `SE-095`–`SE-102` are catalogued `member` today, so a player reads the GM’s housekeeping; the transcript status badge is what a player actually needs.
- **Also settled (2026-09-18, lane 3 backfill):** **Add to your calendar is for sessions still to come** (`SE-150`’s gate, tightened as D9 did for cancelled sessions), so a played session does not offer it.

### SESS-4
- **Who:** GM only.
- **Devices:** mostly desktop, at a desk after the session; it must still work on a phone, because the session page is where a GM lands the next morning (#542).
- **Reached from:** the same page as SESS-3, with GM-only controls layered on top.
- **In Design A:** not drawn at all; character pin (#422) and speaker naming (#542) have no screen anywhere yet.
- **States to mock:** the lore-generation badge cycling Looking for updates…/Reading transcript…/Matching against wiki…/ready/failed; Approve wording differing by target (transcript approval mentions moving audio to trash, summary approval mentions the Discord post and quote publication); Withdraw approval unpublishing quotes; event corrections — strike/undo, rewrite (500-char cap)/undo, relabel to table-note or one of six hardcoded story kinds/undo, emphasise/un-emphasise/undo — all held only in local state until Regenerate is clicked; Regenerate running with an elapsed timer, a 30-minutes-stale notice, and a failed notice; Restore-prior-summary offered only when a prior version differs from the current one; the full-transcript disclosure, editable only pre-content-approval; the attendance auto-fill banner with per-proposal source badges and an unmatched-speaker list; a highlight's draft badge and "N still drafts" notice, with delete as the only way to un-publish one (no per-item reject).
- **Opens:** the event-rewrite editor; the story-kind picker; the Regenerate confirm (wording differs once already approved); the Restore confirm; highlight add/edit forms and the delete-highlight confirm.
- **Watch for:** event corrections have no autosave and no server round-trip until Regenerate — a reload silently discards pending strikes/rewrites/relabels, with only the leave-page confirm as a safety net; the full transcript is GM-only because the server withholds it from everyone else (`session_service.py:277`), not because the page hides it — keep it that way; the character pin (#422) and the summarisation run history and per-speaker transcript stats (API-023–025) have server support but no screen, so draw them fresh.
- **Decided (D27, 2026-09-17):** the GM’s review is a **tab**, not a layer over the reading view. `SESS-3` stays a reading view; `SESS-4`’s 68 rows of machinery sit behind a Review tab, the shape #656 accepted for an article’s Read/Talk/History.
- **Decided (D28, 2026-09-17):** the post-session checklist is **GM-only**. `SE-095`–`SE-102` are catalogued `member` today, so a player reads the GM’s housekeeping; the transcript status badge is what a player actually needs.
- **Decided (D31, 2026-09-17):** pending event corrections are **persisted server-side**. The batch model stays (regenerate once, not eight times), but a reload must not silently discard a GM’s strikes and rewrites.
- **Decided (D51, 2026-09-18):** a **Versions** list under the summary; any version can be put back, and the GM’s own edits count as versions. Needs a server change. `IS-379`.
- **Also settled (2026-09-18, lane 3 backfill):** on the Review tab the events stay **open** — they are the work there — with the verified count above them; and the checklist loses its journal row, because D47 removed the journal.

### SESS-5
- **Who:** every member reads whatever still happens to render on a cancelled session; the GM's Reinstate and Merge-notes actions (taken from CAMP-2) act on it.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** CAMP-2's Cancelled tab (Reuse/Merge notes/Reinstate act on a row here); SESS-2's GM "Cancel Session" action lands here.
- **In Design A:** not drawn.
- **States to mock:** nothing is placed on this surface as rows of its own — its content today is only what other surfaces leave running on a cancelled session: Loot & XP, both note panels (SESS-7), the time-slots list (SESS-1), the recording panel (TABLE-4, which has no lifecycle gate at all and still offers Start/Stop), and the Add-to-Calendar panel (SESS-2, if `confirmed_time` survives cancellation) can all still render; a mock should decide deliberately what a cancelled session actually shows. Also mock the GM Reinstate confirm and the Merge-notes modal (moves this session's public note into another, replacing its content).
- **Opens:** the merge-notes modal (CAMP-2); the Reinstate confirm.
- **Watch for:** this surface has no dedicated feature rows in the catalogue at all — everything above is inferred from cross-references on CAMP-2, SESS-2, SESS-7 and TABLE-4, and the ledgers flag "cancelled" as barely designed for as its own state today; decision D9 settles what it shows, so don't copy today's incidental leakage.
- **Decided (D9, 2026-09-15):** a cancelled session shows its title, when it was, why it was cancelled, and "merge notes into another session"; nothing else is actionable.

### SESS-6
- **Who:** every member.
- **Devices:** no rows exist yet to show a device split.
- **Reached from:** a session page's new Talk tab (an accepted #656 decision).
- **In Design A:** not drawn; a new tab, nothing built yet.
- **States to mock:** nothing is built today — mock it like CAMP-19/20's discussion thread, scoped to one session: a Question or Discussion thread, replies, and an empty state.
- **Opens:** the same thread interactions as CAMP-20 (reply, audience, canon-marking) once attached to a session.
- **Watch for:** this reuses CAMP-19/20's thread model rather than being its own design — keep them visually and behaviourally consistent.
- **Decided (D32, 2026-09-17):** deferred to lane 6, which owns CAMP-19/20’s thread model. Nothing is drawn here until that exists.
- **Decided (D59, 2026-09-19):** forum-style threads, the same as CAMP-20. The Talk tab sits beside Read (and Review, for the GM), lists the board’s threads about this session, and counts the open ones.

### SESS-7
- **Who:** every member reads session notes and their own private note; the GM also owns the public GM notes.
- **Devices:** phone and desktop; no split called out.
- **Reached from:** the session page (SESS-2/SESS-3), listed separately here so nothing gets lost in a redesign; CAMP-2's Merge-notes modal writes into this session's GM public note.
- **In Design A:** not drawn; may fold back into SESS-2/3 in a redesign.
- **States to mock:** each of the three note types (session, private "My Notes", public "GM Notes") empty vs. populated, with their own "Private"/"Public — shared with players" badges; an edit textarea with Save/Cancel and no unsaved-changes guard on any of the three; a 409 save-conflict banner offering "Reload from server (replaces what you've typed here)," where the typed draft is never auto-discarded.
- **Opens:** nothing here directly; the merge-notes modal (opened from CAMP-2) edits this session's GM public note.
- **Watch for:** none of these three editors has an unsaved-changes guard, unlike SESS-4's summary/transcript editor; "Merge notes" replaces rather than appends the target's existing public note.
- **Decided (D30, 2026-09-17):** the three note panels become **one panel with an audience switch**, using #593’s single audience model. Drawn in lane 3 and settled on review the same day.
- **Decided (D54, 2026-09-18):** the quick note from Table mode lands in the GM’s “just me” note for the session, each line stamped with the recording time. `IS-381`.

### TABLE-1
- **Who:** GM only.
- **Devices:** desktop-primary; six header controls (session switcher, Copy from, Find, Table view, Recording, End-of-session sweep) are hidden below the `sm` breakpoint with no phone-specific replacement — only the back link and title remain on phone.
- **Reached from:** SE-004 "Shelf →" from the session page; TB-007 "Table view" leads onward to TABLE-2, TB-008 "Recording" leads to TABLE-4.
- **In Design A:** drawn — screen 3 GM desktop face: recording bar, spotlight card, shelf card grid, look-up box with a peek card, quick note, who's here (though "who's here" actually lives on TABLE-4/RecordingPanel today, reached only via the Recording link).
- **States to mock:** empty shelf (with a "Copy from…" fallback when other sessions exist) vs. a populated card grid; the scene bar hidden until at least one card is scene-tagged, with "Unfiled" appearing only if any card is untagged; a card's glance face vs. its expanded body ("Show more"/"Show less"); pin/unpin with a "· carried" tag; the reveal modal pre-filled from the last reveal, disabled at zero targets, a 422 staying in the modal vs. other errors closing it; the "Shown to the table" strip hidden when nothing is live, but still listing an orphan reveal whose source card was deleted; a card mid-drag/resize vs. saved vs. a failed-save banner naming the card with retry; the Ctrl-K palette open/typing/grouped results/no-matches; the reduced phone-only header.
- **Opens:** the per-card scene picker (including an inline "+ New scene…" text input); the reveal modal; the Ctrl-K quick-switcher; the end-of-session sweep panel (TABLE-5); onward links to Recording (TABLE-4) and Table view (TABLE-2).
- **Watch for:** the Shelf's own top-level load error has no retry button, unlike the position-save and reveals-list errors on the very same page; the reveal modal's target list (Players/Discord) is a fixed hardcoded pair, not derived from whether Discord is actually connected; scenes have no rename/delete control of their own — a scene is purely a free-text tag shared by its cards, so renaming means retyping it on every card.
- **Decided (D2, 2026-09-15):** safety tools get a "Table rules & safety" Contents entry for the lines and veils registry, plus a flag-a-concern button in Table mode and on This week.
- **Decided (D12, 2026-09-15):** typed-name confirmation for irreversible deletes that reach a whole campaign, account or member; a confirmation stating the consequence for other irreversible actions; an undo for reversible ones, such as removing a shelf card or "Copy from".
- **Decided (D20, 2026-09-16):** no explanatory callouts and no “change it in Settings” pointers here — this is a surface people open constantly. Settings forms, one-off flows and destructive confirmations are exempt.
- **Decided (D33, 2026-09-17):** scenes become **first-class, campaign-scoped and reusable across sessions** (#689). Today a scene is the free-text `shelf_cards.scene` tag and has no rename, no delete and no existence without a card; `IS-318`–`IS-321` are what it becomes. The bar here is where a scene is *switched*; `PREP-1` is where it is *built*. #235’s guardrails hold regardless — filtering hides and never moves, and a swap restores the exact layout.
- **Decided (D34, 2026-09-18):** desktop-first, with a reduced phone surface carrying **spotlight, reveal, recording and the sweep** — not the freeform board. `TB-070`’s six hidden controls get a designed replacement rather than nothing. `IS-322`.
- **Decided (D35, 2026-09-18):** recording can be started and stopped **from inside Table mode**, not only via the link to the session page. `IS-323`.
- **Decided (D36, 2026-09-18):** a reveal target appears **only when it can work** — no Discord configured, no Discord option. `IS-324`.
- **Decided (D37, 2026-09-18):** the shelf stays **freeform**, and the board is a **canvas that may be wider than the screen**: sideways scrolling is a supported way to get more room, the board scrolls within itself so the bar and spotlight stay put, a card dragged past the edge grows the board, and cards off to either side are marked at the edge. “See the whole board” is an optional overview, not the default — 1:1 stays the default so nothing shrinks and nothing moves. Positions are already screen-independent pixels, so this is a layout change, not a data one. `IS-325`–`IS-327`.
- **Decided (D39, 2026-09-18):** a card’s pin and its prep-sheet item’s pin are **one pin** — pinning either carries both forward. `IS-333`.
- **Decided (D43, 2026-09-18):** scenes are built in the prep sheet’s Shelf section; this board is where their cards are arranged. `IS-339`.
- **Decided (D53, 2026-09-18):** **one search** — Find and Ctrl-K cover tonight’s cards, the wiki and the rules; a result opens as a **preview card in the side panel** (article or stat block) with Spotlight, Show the table and Add to the shelf. `IS-380`.
- **Decided (D54, 2026-09-18):** **both kinds of note** — per-card “Tonight’s notes” on the card and the stage, and a **quick note** stamped with the recording time that saves into the GM’s “just me” notes for the session. `IS-381`. **Amended by D112 (2026-09-25):** a GM has no “just me” note under D97, so the quick note appends to the session's **GMs-only** note instead, and reads "Kept in the GMs' notes for Session 14."
- **Decided (D55, 2026-09-18):** the **session switcher goes** from Table mode; **Copy from another session…** stays, in the shelf’s menu and the empty-shelf state.
- **Also settled (2026-09-18, lane 4 backfill):** a card’s controls — spotlight, show the table, **Pin** (a word: the icon set has no pin) and a menu — are **always visible, on a row of their own**, because a tablet has no hover; the menu holds the card’s scene and **Take it off the shelf**, which is immediate **with an undo** (D12) rather than today’s unconfirmed ×. **“Leave” is the way back** to the session page (no separate ← Session link, no “Session Shelf” title), and the bar gains **Players’ view** and a **?** for the keys, whose sheet names each key’s phone equivalent.
- **Decided (D84, D85, 2026-09-21):** the block is the card's face; HP and conditions change from the card as hot writes, and the player side carries what Show the table ticked (`IS-414`, `IS-420`, `IS-422`). The card has no roll buttons: rolling during play is Foundry's, not Quest Board's (D85).
- **Decided (D111, 2026-09-25):** `/sessions/:id/table` is Table mode for **everyone** — a GM gets this face, any other member gets TABLE-2. `/sessions/:id/shelf` stays as an address and redirects here; the GM's "Players' view" opens `/table?view=players` in a new tab.
- **Decided (D113, 2026-09-25):** scenes are built as entities now (D33 stands), but no map mark and no "Pair a Foundry map" are drawn until v5.0.0's Foundry connection exists — a link to nowhere breaks D36's "never a dead button." `IS-321` is deferred to v5.0.0.
- **Decided (D114, 2026-09-25):** identical scene names are merged automatically, case- and space-insensitive, within a campaign, at the scenes migration — lossless, since a card keeps its position and session and only the filing is shared.
- **Decided (D115, 2026-09-25):** `IS-205` ("Flag something quietly") and `IS-321` (the Foundry map mark, D113) are deferred, to lane 7 (#733) and v5.0.0 respectively; nothing is drawn in their place.
- **Decided (D116, 2026-09-25):** a successful Start on a confirmed session makes it **in progress**, stamped `started_at`; the server itself now enforces D10's gate on `/record/start`, retiring the proposed-session test recording. **Amended by D123 (2026-09-26):** Start is refused more than N minutes before the confirmed time (per-campaign, default 30, CAMP-13); an in-progress session can always record.
- **Decided (D123, 2026-09-26):** the recording start window, above, applies here and to Discord's `/record start` alike; earlier than N minutes before the confirmed start, the refusal names the time it opens.
- **Decided (D117, 2026-09-25):** each card's menu gains **Move** and **Resize**, for placing a card by keyboard or pointer without dragging (WCAG 2.5.7 Dragging Movements). The number-key shortcuts fire only while focus is on the board or the stage (2.1.4 Character Key Shortcuts); Ctrl K stays global.
- **Decided (D118, 2026-09-25):** the board **scales as a whole** with D110's fluid type, at `scale = rootFontSize / 16`, so card positions and sizes stay unchanged (D37) and text never overflows a card on a larger screen.
- **Decided (D119, 2026-09-25):** **"Add a card"** opens a small menu: "Find something…" opens Find; "Write a note" takes a title and text and creates a note card, filed into the current scene. `IS-439`.
- **Decided (D120, 2026-09-25):** **"N of M here"** is players present in the campaign's Discord voice channel, mapped through linked accounts, computed on the server; shown only while recording, absent — not "0 of M" — otherwise.
- **Decided (D122, 2026-09-25):** the phone face (D34) carries no quick note; the phone leg of J4 takes its note on the session page's Notes panel instead.

### TABLE-2
- **Who:** any campaign member — the backend enforces membership, not a "player" role.
- **Devices:** phone-primary; Design A calls this the model for the rest of the phone layout.
- **Reached from:** SE-005 "At the table →", the players' only way in from the session page (#245).
- **In Design A:** drawn — screen 3 player phone face: revealed cards, look-up, my notes, who's here.
- **States to mock:** loading "Loading…"; an initial-load error banner, distinct from the stale one; empty "Nothing has been shown to the table yet…"; a populated reveal list, newest first, with the revealed-at time; a "Connection lost, retrying…" banner that keeps the last-known list on screen rather than blanking it; the deliberate absences — no scenes, no un-reveal control, no keyboard shortcuts, a flat read-only list.
- **Opens:** nothing — there are no controls beyond reading.
- **Watch for:** the stale-poll banner is a deliberate design choice so a connection stall isn't mistaken for "the GM hasn't revealed anything"; this page is open to any member, not gated to a "player" role the way its name might suggest.
- **Decided (D2, 2026-09-15):** safety tools get a "Table rules & safety" Contents entry for the lines and veils registry, plus a flag-a-concern button in Table mode and on This week.
- **Decided (D111, 2026-09-25):** this is Table mode's player face, at the same `/sessions/:id/table` address as the GM's (TABLE-1); a GM reaches it separately through "Players' view."
- **Decided (D121, 2026-09-25):** built **as drawn, with no notes** — no look-up and no who's-here beyond what's shown and the recap. This week's promises are corrected to match (CAMP-1); the table does not open by itself.

### TABLE-3
- **Who:** player/GM — a shared display driven from the GM's own device.
- **Devices:** a TV or tablet meant to be readable at 2–3m, with no controls of its own; paired to the GM's device via a short code typed there.
- **Reached from:** not yet placed; a new surface.
- **In Design A:** not drawn at all.
- **States to mock:** pairing / paired / disconnected are the only states defined (IS-016); nothing else is built. The related native voice/video/text chat idea (#127) is explicitly research-only with no committed code path — its only deliverable is a written go/no-go report, so don't design UI for it.
- **Opens:** nothing — no controls of its own by design.
- **Watch for:** #127 has no committed build even if greenlit next — treat it as fully out of scope for this mock, not a smaller version of a real feature.
- **Decided (D7, 2026-09-15):** no voice, video or text chat surface unless #127's research says go; if it does, it gets its own.
- **Decided (D36, 2026-09-18):** once paired, the shared screen is a reveal target; unpaired, it is absent from the reveal modal rather than offered and refused. Drawn in lane 4 as its three states only — pairing, paired, disconnected.
- **Decided (D115, 2026-09-25):** `IS-016` and `IS-324`'s shared-screen target stay **deferred to #542** — drawn, not built, by lane 5's own scope. Nothing is drawn in their place (D36).

### TABLE-4
- **Who:** GM only, via the web dashboard — not visible in Discord itself.
- **Devices:** phone and desktop; this lives on the session detail page, not inside Table mode.
- **Reached from:** TABLE-1's "Recording" link; a `#recording` deep link (also the legacy `/sessions/:id/recording` redirect) scrolls it into view.
- **In Design A:** partly drawn — screen 3's GM face includes a recording bar, but the dedicated recording page and the planned recording-source selector are both explicitly listed among what's not drawn at all.
- **States to mock:** the status badge Live/Idle/Unknown (Unknown until the server answers even once); a connection-lost banner showing "last reading from X ago" vs. "nothing heard yet," never overwriting the last known live state; another session's recording already live in the same Discord server, named; an elapsed clock past an hour; a "timeline falling behind" warning naming the lagging speaker(s); a per-speaker captured list vs. a "present, not captured yet" list vs. the "waiting for speakers" empty state; Start disabled with its reason shown both as a tooltip and as on-page text; a "no confirmed time yet" hint that still allows a test recording on a proposed session.
- **Opens:** nothing — all controls are inline, no dialogs.
- **Watch for:** this panel has no lifecycle gate at all — Start/Stop stay live even on a completed or cancelled session (SESS-5), with only the copy changing; its SSE stream opens on every GM session-page view regardless of status, flagged as worth revisiting only if a deployment grows, not urgent today.
- **Decided (D10, 2026-09-15):** recording controls appear only while a session is confirmed or in progress.
- **Decided (D35, 2026-09-18):** **both places.** Start and stop in Table mode, where the GM is; the full panel stays on the session page. D10’s gate (confirmed or in progress only) applies to both.
- **Also settled (2026-09-18, lane 4 backfill):** Start is off **for both** reasons — no Discord server, or the bot recording another session; the panel chooses **where to record from** (`IS-015`: Discord, this device’s microphone, a file), and without Discord the other two still work; a panel that has lost its connection says so and does not vouch for the recording.
- **Decided (D115, 2026-09-25):** `IS-015` (a recording source other than Discord) and `IS-365` ("Out of AI credits") are **deferred**, to #542 and #642. A campaign with only Discord shows no "Record from" choice — a choice of one is not a choice.
- **Decided (D116, 2026-09-25):** a successful Start on a confirmed session makes it **in progress**, stamped `started_at` (TABLE-1); the "no confirmed time yet" hint on a proposed session goes, since the server itself now enforces D10. **Amended by D123 (2026-09-26):** Start is refused more than N minutes before the confirmed time (per-campaign, default 30, CAMP-13), naming the time it opens; an in-progress session can always record.
- **Decided (D123, 2026-09-26):** the recording start window applies to Discord's `/record start` too, not only the web panel.
- **Decided (D124, 2026-09-26):** **"Test the bot"** is proposed for this panel (#824, lane 10/#736): a full-pipeline check — record a short sample, transcribe it, summarise it, show each stage — with the results kept as an unattached test run or deleted when done. The recording announcement still fires and says it's a test; nothing a test produces reaches players. Not drawn yet; no IS rows until it is.

### TABLE-5
- **Who:** GM only.
- **Devices:** desktop only — its own launch button is one of the header controls hidden on phone (TABLE-1).
- **Reached from:** TABLE-1's "End-of-session sweep" header button.
- **In Design A:** not drawn.
- **States to mock:** empty "Nothing on the shelf."; each row offering Promote to wiki (success "✓ Draft created — Review →", an inline 422, or other errors bubbling to the page level), Carry forward ("Carried ✓", stays on the live board), and Discard ("Discarded ✓", removed from the live board immediately); a per-row busy/disabled state while an action is in flight.
- **Opens:** the "Review →" link out to the wiki draft-review page after a promote.
- **Watch for:** the row list is a snapshot taken when the panel opens — a row keeps showing its outcome even as the live board changes underneath it; "Promote to wiki" hands off to a separate draft-review flow rather than completing inline, so its own success state is just a link out, not a finished action.
- **Decided (D34, 2026-09-18):** the sweep **comes to the phone.** It was desktop-only purely because its button was one of `TB-070`’s six hidden header controls — and packing up after a session is plausibly exactly when a GM is holding a phone.

### PREP-1
- **Who:** GM only; a non-GM who reaches the URL gets a dedicated blocked state (PR-007).
- **Devices:** desktop-first — the "Session Shelf" header link and the prefetch-status text both hide below phone/tablet breakpoints (PR-004, PR-003).
- **Reached from:** Campaign Contents → GM group "Running it" → "Prep · Session n"; today via campaign detail's "Prep" link (CA-183) and session detail's "Prep this session" quick link (SE-003); also a shared/deep link carrying `?session=` or `?tool=`.
- **In Design A:** screen 5 (GM prep, desktop-only) — where we left it, what I want, beats, generated, rules & bestiary, shelf, generation history, plus the margin of 7 tool drawers (PREP-2).
- **States to mock:** page loading; page error (no retry); GM-only blocked state, deliberately friendlier than a bare "GM access only" since this page is often reached via a shared link; silent name-prefetch in progress; prefetch-failed banner; confirm-discard when switching session with unsaved beat notes.
- **Opens:** confirm dialog (discard unsaved prep notes); links out to the Session Shelf (TABLE-1) and to whichever session was just prepped/shelved; the tool palette (PREP-2) and Generation History (PREP-3).
- **Watch for:** Design A's brief folds the separate Beat Planner into this screen's "Beats" section, but today Beat Planner is still a fully independent palette entry with its own duplicate unsaved-notes guard (see PREP-2); the blocked-state wording is intentionally soft, not a bare denial.
- **Decided (D33, 2026-09-17):** a scene is **built here** and switched in Table mode (#689). #235’s premise was bundling cards into named scenes *during prep*, and that half was never built — today a scene cannot exist before it has cards, so there is nothing to fill. `IS-318`, `IS-319`.
- **Decided (D38, 2026-09-18):** the session-prep generator becomes **“The plan”**, the sheet’s own section under Beats: drafted from everything above it, redrafted only on request, marked when the beats change after drafting, and each part can go to the shelf alone. `IS-328`–`IS-330`.
- **Decided (D39, 2026-09-18):** the sheet **keeps everything in it, for good** — What I want, the plan, every inserted result. **Pin means carry forward:** a pinned item rides onto each later sheet until unpinned, and the sheets it covered keep it, using the shelf’s `ShelfPin` interval (#254) with one pin shared by an item and its card. `IS-331`–`IS-335`.
- **Decided (D40, 2026-09-18):** the sheet **saves itself**, keeping `PR-066`’s conflict protection, with saved / saving / could not save / changed elsewhere in its header. Replaces Save (`PR-063`, `PR-064`). `IS-337`.
- **Decided (D41, 2026-09-18):** a **campaign-wide planning page** (`PREP-4`) holds what is not one session’s. With no session scheduled, “Plan without a date” goes there (`IS-354`).
- **Decided (D42, 2026-09-18):** on a phone, **the same sheet in one column**, tools behind a Tools button. No reduced surface: nothing here is a desk activity. `IS-338`.
- **Decided (D43, 2026-09-18):** scenes are built in the sheet’s **Shelf section**, which groups the session’s cards by scene; arranging them stays in Table mode. `IS-339`.
- **Also settled in lane 5 (2026-09-18):** Beat Planner folds into Beats — one editor, one unsaved guard (`IS-259`, #534); “Suggest a title” replaces the Series Titles tool on a recurring session’s sheet (`IS-342`).

### PREP-2
- **Who:** GM only.
- **Devices:** desktop left-rail palette with sub-tabs for multi-tool groups; phone replaces the whole rail with one grouped `<select>` (rail and sub-tabs both hidden below `md`).
- **Reached from:** PREP-1's tool palette; a deep link naming a tool (`?tool=`); Generation History's "Re-open" (PREP-3).
- **In Design A:** the margin's 7 tool drawers (Story arcs, Quests, NPCs, Names, At the table, Rules & bestiary, Wiki) — today only 5 exist as groups (Story Arcs, Quests, NPCs, Names, At the Table); a Rules & bestiary or Wiki drawer isn't built yet.
- **States to mock:** per-tool empty states (no arcs/threads yet, no upcoming sessions, no NPC available, no suggestions yet); busy state with elapsed timer and per-tool hint text; async-run timeout pointing at Generation History; result states per tool (Arc Board list, Quest Tracker with open/closed toggle, Rumor Mill's true/distorted/false tags, Instant NPC card, Names' 13 categories and "served from cache" badge, Description/Random Table/Loot Parcel results); inline error banners.
- **Opens:** confirm-delete dialogs (an arc, a plot thread); the wiki-article picker and result actions (save as article / append to entry, opening draft review, WIKI-9); the generic "Add to shelf" session picker (TABLE-1); a new wiki article (WIKI-8).
- **Watch for:** "At the Table" here is a false cognate with the live in-session TABLE-* surfaces — these three tools are pre-session generators whose only route onto the table is "Add to shelf"; the Names tool skips the shared run pipeline entirely (no async mode, no shelf action, and its Generation History "Re-open" opens a blank sheet instead of the clicked run); the Arc Board can only reorder by moving an item up, never down.
- **Decided (D5, 2026-09-15):** link the game system in Settings → General; convert stats from an article's More menu, or in bulk from a Prep tool; approve in draft review.
- **Decided (D42, 2026-09-18):** on a phone the tools open as a sheet over the page, from a Tools button. `IS-338`.
- **Decided (D44, 2026-09-18):** “At the table” is renamed **“Improv”**, and the rumour mill moves into it, keeping Add as plot thread. `IS-340`.
- **Also settled in lane 5 (2026-09-18):** every result can be inserted into the sheet; Add to shelf targets this sheet’s session, with no picker (`IS-341`); Names joins the shared pipeline (`IS-343`, #693); the arc and quest drawers show what is open, and full editing lives with the arcs and the quest log (`IS-345`).
- **Decided (D75, 2026-09-21):** Instant NPC can save its result as a page with a drafted block for the campaign's system (`IS-432`).

### PREP-3
- **Who:** GM only.
- **Devices:** same page as PREP-1/PREP-2 (desktop-oriented GM tool); no phone-specific behaviour called out in the rows.
- **Reached from:** the Prep page itself — it is the third panel alongside PREP-1/PREP-2.
- **In Design A:** screen 5 lists "generation history" explicitly as one of the GM prep panels.
- **States to mock:** empty ("No generations yet."); the tool filter only once ≥1 tool has produced a run; per-row status badges (Pending/Ready/Failed) and pin marker; inline error on any fetch/pin/unpin/delete failure; live refetch when a run starts or finishes anywhere on the page.
- **Opens:** "Re-open" hands a row back to the page, switching tools and reseeding that tool's inputs (PREP-2); nothing else — Pin/Delete/Filter all act in place.
- **Watch for:** "Delete" has no confirm dialog, unlike most destructive actions elsewhere in Prep; unpinned runs are cleared after 30 days, so pinning is the only way to keep one past that window.
- **Decided (D39, 2026-09-18):** the retention-only **Pin is retired** — “pin” means carry forward everywhere. A run that reached a sheet is kept by it; any other clears after 30 days and says when. `IS-336`.
- **Also settled in lane 5 (2026-09-18):** Delete can be undone for a few seconds (`IS-344`); Re-open works for Names (`IS-343`, #693).

### PREP-4
- **Who:** GM only.
- **Devices:** desktop-first like the sheet; on a phone the same page in one column with the tools behind a Tools button (D42).
- **Reached from:** Campaign Contents → “Running it” → Planning; a sheet’s “Carried forward” and Shelf sections; the no-session state’s “Plan without a date”.
- **In Design A:** not drawn — proposed in lane 5 (D41) and adopted on review.
- **States to mock:** sessions ahead with prep under way and not started; nothing scheduled; everything pinned, with ended pins and their spans; the scene library with a paired map, an unpaired scene, an empty scene and a map deleted in Foundry; the arcs — none yet, a list, one being edited, one deleted with an undo, suggestions waiting to be accepted; For later empty and with items.
- **Opens:** a session’s sheet (PREP-1); the tools (PREP-2), whose output lands in For later; nothing else — arcs are edited in place.
- **Watch for:** the arcs used to be the palette’s Arc Board, which could only move an arc up (`PR-053`); the Arc Suggester lives both here and in a sheet’s Story arcs drawer, where Suggest the next beat writes into Beats.
- **Decided (D41, 2026-09-18):** adopted on review. The five parts stay — sessions ahead, everything pinned, the scene library with Foundry pairing, the story arcs, and For later — and it has its own place in the Contents. `IS-346`–`IS-354`.
- **Confirmed (owner, 2026-09-21):** keep, as drawn.

### WIKI-1
- **Who:** every member; in Design A the GM also sees a "Waiting for you" preview of suggested updates and the wiki health fold.
- **Devices:** desktop/tablet get a left category rail with a highlighted "Wiki home" entry (WK-003, hidden on phone); phone reaches search and "New article" through the main column instead.
- **Reached from:** Campaign Contents → "The wiki" → Front page & search; legacy `/lore` and `/wiki/entries` URLs silently redirect here (SH-006).
- **In Design A:** screen 6 — search, where the party is, recently revealed or updated, people met, browse by group, GM "Waiting for you" suggestions preview, wiki health fold; only search and category browsing are built today.
- **States to mock:** page loading ("Loading storyline…"); page error (plain red line, no retry, no links); search idle / searching / no-results / error; results list (titles only, up to 20).
- **Opens:** an article (WIKI-3) from a search result or category entry; nothing else from this page itself.
- **Watch for:** Design A's map/recent/people-met/GM-suggestions content (IS-124, IS-052) has no built equivalent yet — today's front page is search plus category browsing only; this page's error state has no retry and no links, unlike the article page's.
- **Decided (D60, 2026-09-19):** “recently revealed or updated” is the latest few entries of WIKI-17’s Recent changes — **one feed**, filtered per reader.

### WIKI-2
- **Who:** every member browses; the "New article" link in the rail is GM-only.
- **Devices:** the whole category rail is desktop/tablet-only (`hidden md:flex`) — on phone there is no route into the category browser or search from inside an article at all (WK-039), only from the wiki home page (WIKI-1).
- **Reached from:** Campaign Contents → "The wiki" → People / Places / Groups / Things (each its own entry); the same category rail persists onto every article page (WIKI-3).
- **In Design A:** not separately drawn — coded in A but not drawn as its own screen.
- **States to mock:** empty campaign (no categories render at all); a category collapsed vs. expanded (state persists per-tab across the wiki home and every article); "Load more" in flight and its own inline failure, separate from any page-level error; the current article highlighted within its section.
- **Opens:** an article (WIKI-3); the rail's own "New article" link (WIKI-8, GM only).
- **Watch for:** phone users have no path to browse-by-category or in-article search at all; the server-side NPC tracker (API-001–004) duplicates what People articles already do and has no screen — decision D1 folds it into People articles, so mock appearances on People, not a separate tracker.
- **Decided (D1, 2026-09-15):** fold the NPC tracker into People articles, which already record appearances, and retire the separate tracker.
- **Also settled (lane 6b, 2026-09-19):** the thirteen entry types stay as each page's type and sort into #593's six groups (People: player character, NPC, deity; Places: settlement, country, geography; Groups: organization, business; Things: artifact; Events: historical event; Lore: creature, concept, document); a group with more than one type can be narrowed to one. The wiki's own sidebar goes: its chapters are the Contents' and its search is the app bar's, which is also what gives a phone a way to browse from inside an article (`WK-039`).

### WIKI-3
- **Who:** every member reads it, with GM-only and owner-only layers (GM notes, private character notes visible to GM plus the character's primary owner, owner management, relationship editing).
- **Devices:** not called out as differing in the rows; the category rail beside it (WIKI-2) is desktop/tablet-only.
- **Reached from:** search or browse (WIKI-1, WIKI-2); `[[Title]]` links inside any article body; session and timeline references.
- **In Design A:** screen 7 — head, body with GM blocks, relationships, appearances, mentioned in, timeline, facts sidebar with stat block, "Edit this page", GM "See it as" toggle; the accepted shell decision also gives articles Read · Talk · History tabs plus a More menu (#656).
- **States to mock:** loading ("Loading article…"); load error / access denied (both share one generic blocked-state screen today); empty per-section states (no GM notes yet, no private notes yet, no explicit owners yet, no outgoing relationships yet); the varying field sets across the 13 entry types (pronouns/stat block/timeline only apply to some, WK-119–131); infobox image present vs. GM-only "+ Add image" prompt.
- **Opens:** infobox image editor (upload/URL tabs, remove with confirm); GM notes / private notes edit boxes; the Owner Manager (add/remove/change role — remove has no confirm); add/edit/delete relationship form (delete has confirm); onward to Talk (WIKI-4), History (WIKI-5) and a More menu (WIKI-6) per Design A.
- **Watch for:** a private article's access denial renders through the same generic error path as any other load failure — there's no dedicated "access denied" screen; GM blocks, per-item visibility, hover previews, and the Read · Talk · History tabs are accepted or planned but not built (IS-026–030, IS-201); the stat block only appears at all because the server already omits it for viewers without permission.
- **Decided (D1, 2026-09-15):** fold the NPC tracker into People articles, which already record appearances, and retire the separate tracker.
- **Also settled (lane 6b, 2026-09-19):** no notes boxes, as #593 plans — today's GM notes move into a GM block at the top of the text (`IS-028`), and a player character's private notes become a visibility block for its player and the GM (`IS-127`), picked with lane 6a's picker.
- **Also settled (lane 6b, 2026-09-19):** who plays a character is one link, shown on the page as who plays it and who also edits it, changed from More or from Members & characters (today's Owner Manager). A page that is not the reader's to see and a page that failed to load are two screens, not one. Removing a relationship or someone from a character is undone rather than confirmed (D12); removing a picture still asks.
- **Decided (D72, 2026-09-21):** a bare name that two pages once shared is a **disambiguation page** listing them with their kinds, so old links land somewhere useful (`IS-399`). The stat block on a page opens into lane 9's editor (D73, WIKI-19).
- **Decided (D75, D77, D84, 2026-09-21):** the block on the page is a projection of the stored sheet in the system's canonical order, GMs only until Show the table reveals it by field (`IS-419`, `IS-420`); Open the sheet leads to WIKI-19.

### WIKI-4
- **Who:** not yet designed — presumably inherits the article's own visibility, but this isn't stated anywhere in the one planned row.
- **Devices:** not yet specified.
- **Reached from:** the article's tab bar, per Design A's accepted Read · Talk · History tabs (#656, item 5); sessions get an equivalent Talk tab (SESS-6).
- **In Design A:** not drawn; accepted only as a shell decision (#656) that articles get a Talk tab.
- **States to mock:** nothing built yet — introduced by #654's Discussions proposal; there is no existing implementation to draw states from beyond a plausible thread list and its empty state.
- **Opens:** nothing today.
- **Watch for:** this is the same underlying thread mechanism as a session's Talk tab (see SESS-6) — design one thread UI, not two.
- **Decided (D59, 2026-09-19):** forum-style threads, the same as CAMP-20; the tab lists the board’s threads about this article, and its count is of open ones.

### WIKI-5
- **Who:** GM, plus the article's primary character-owner (not secondary owners) — one of the few places a non-GM gets this level of access.
- **Devices:** not called out as differing.
- **Reached from:** the article's "History" / "Hide history" toggle, alongside Read (WIKI-3) and, per Design A, Talk (WIKI-4).
- **In Design A:** Read · Talk · History tabs plus a More menu are accepted (#656) but not yet drawn.
- **States to mock:** toggled open/closed; loading; load failure ("Couldn't load the edit history: {msg}"); empty (suppressed instead of shown alongside an error, so the two never contradict each other); a populated version list with timestamp, truncated body preview, and a private-notes preview when visible.
- **Opens:** a confirm dialog before restoring a version ("Restore to version from {date}?").
- **Watch for:** the visible "Restore" button doesn't call the server's dedicated restore endpoint (API-007) — it rebuilds the old fields and does a plain save instead, so the backend's "restoring is itself an undoable version" guarantee isn't actually exercised; side-by-side comparison (IS-050) doesn't exist yet, only a flat list.
- **Decided (D69, 2026-09-21; proposed 2026-09-19):** **anyone who can edit a page sees its History**, each version filtered exactly as the page is; putting a version back stays with the GM and, on their own character, its player. The alternative is today's rule. Putting a version back uses the server's restore (`API-007`) and is undone, not confirmed (D12).

### WIKI-6
- **Who:** GM for the header actions; the article's own char-owner gets the View/Edit toggle for their own PC article (WK-042).
- **Devices:** not called out as differing.
- **Reached from:** the article's header buttons, alongside Read/Talk/History (per Design A's accepted #656 shell decision, this becomes a "More" menu).
- **In Design A:** not itself drawn as a screen — the More menu is an accepted shell addition (#656, item 5) bundling this row of actions.
- **States to mock:** actions hidden vs. shown per entry type (backstory/stat-block generation is npc/creature only) and hidden while a draft is already pending for this article; no-upcoming-session empty state on "Add to shelf"; the draft-start modal's three copy variants (rephrase / expand_backstory / generate_statblock) with submitting/error states; delete confirm.
- **Opens:** "Add to shelf" session picker (TABLE-1); the draft-start modal (Cancel / Start draft); draft review (WIKI-9) once a draft exists; a delete confirm dialog.
- **Watch for:** article-delete failure is the one remaining `alert()` left in the product — every other error here surfaces inline; the planned "Send to Foundry"/"Push update" actions (IS-279–288) still need their own stale-push and confirm-before-overwrite states designed.
- **Decided (D5, 2026-09-15):** link the game system in Settings → General; convert stats from an article's More menu, or in bulk from a Prep tool; approve in draft review.
- **Also settled (lane 6b, 2026-09-19):** a player's article has no More menu. Deleting a page is undone rather than confirmed (D12), since it waits in Deleted articles; what Foundry did with a page is said beside it, not in a toast (`IS-369`).
- **Decided (D192, 2026-09-26):** the "Send to Foundry"/"Push update" actions stay **undrawn** rather than getting their stale-push and confirm states — the same ruling as Table mode (D113) and Prep (D178): nothing is drawn until the connection exists (`IS-279`–`IS-288`).

### WIKI-7
- **Who:** GM for most entries; the article's char-owner can also edit their own PC article; anyone else visiting `/edit` sees a read-only denial notice with the read view still rendered underneath.
- **Devices:** not called out as differing today; Design A calls for a phone-specific single-section view vs. a desktop split source/preview (IS-038).
- **Reached from:** the article's "Edit" / "View article" toggle (WIKI-3, WIKI-6).
- **In Design A:** screen 8 — split source and preview on desktop, one section on phone, plus states for typing a link, someone else saved, and editing one section; none of that exists today, which is one plain textarea with a formatting toolbar.
- **States to mock:** edit-denied (read view underneath); saving / save error; empty link-suggestion panel with a reason ("no suggestions found" vs. "you dismissed the rest"); the stat-block editor's extra states — normal, system-mismatch (read-only), version-mismatch (read-only, "Update to v{n}"), no-schema-section (read-only, delete only); stat-block delete confirm.
- **Opens:** nothing as a separate dialog — the link-suggestion panel and stat block editor are both embedded inline; Cancel returns to the read view (WIKI-3) without saving.
- **Watch for:** today's editor is a single textarea with a manual "Check for link suggestions" button — Design A's live-preview split view, autocomplete, autosave, and section-only editing (IS-038–IS-048) are all still planned, not incremental polish on something existing; one unresolved audience model (#593 comment) is meant to eventually cover every visibility control at once, including this screen's — don't design a bespoke visibility picker just here.
- **Decided (D58, 2026-09-19):** **side by side** — write on the left, the preview on the right, with `[[link]]` autocomplete and autosave; on a phone, Write and Preview tabs. The visibility picker is lane 6a’s, characters first (`IS-126`).
- **Also settled (lane 6c, 2026-09-19):** one Save for the whole page — its fields, text, facts, timeline and stat block together; the stat block has no Save of its own. Facts and a timeline on every kind of page, each row with who sees it. A block for some people is written `:::for Ossian Vale`, naming characters, so it follows a character to whoever plays them; the toolbar opens lane 6a's picker for it. The toolbar keeps a numbered list, a web link and a picture, and loses underline, which Markdown does not have.
- **Decided (D72, 2026-09-21):** two pages that would share a name go **Wikipedia's way** — each carries its kind after it, *Kettlebridge (town)*, *Kettlebridge (boat)*, the editor offers the name and renames the existing page, and the bare name becomes a disambiguation page listing both (`IS-399`).
- **Decided (D73, 2026-09-21):** the stat block editor drawn here is a start, not the answer. A stat block is a **full, system-specific character sheet** — every field of the standard and extended sheet, items and spells from the loaded content, a backstory pulled from the page, rolling at creation — and gets its own lane, 9, with research before design (WIKI-19, `IS-400` to `IS-403`).
- **Decided (D74, D81, 2026-09-21):** the sheet is its own document with its own autosave (WIKI-19), so the page's one Save covers its fields, text, facts and timeline and no longer a stat block; the sheet shows the page's prose with Edit on the page (`IS-415`).

### WIKI-8
- **Who:** GM only.
- **Devices:** the rail's "New article" link is desktop-only; the main-column button (WK-011) is the only phone-reachable route to this page.
- **Reached from:** the wiki rail or main-column button (WIKI-1, WIKI-2); the article header's "New article" button (WIKI-3, WIKI-6).
- **In Design A:** coded as a stub in the mockup, not fully drawn.
- **States to mock:** loading/error (plain text, no retry); non-GM access denied; entry-type selection changing which fields show (pronouns and the sidebar/timeline builders are player_character/npc-only); empty sidebar and timeline builders; link-suggestion panel empty vs. populated; create error; creating-in-progress.
- **Opens:** nothing as a separate dialog — sidebar and timeline builders are inline "+ Field" / "+ Event" row builders; success navigates straight into the new article (WIKI-3).
- **Watch for:** a `linked_session_id` field is tracked and submitted but no control ever sets it — always `null`; related-entry pickers filter by title, not id, so a working title that collides with an existing entry's title makes that entry vanish from every picker on the page until the title changes.
- **Also settled (lane 6c, 2026-09-19):** a new page is the same editor, started from its kind's template (`IS-046`, kept per campaign in Settings → Wiki). Changing the kind keeps what was written and sets aside the fields that no longer apply (`WK-137`). Who may start one follows lane 2b's Who may edit; where players suggest, the page goes to Suggested wiki updates (`IS-054`).

### WIKI-9
- **Who:** GM only.
- **Devices:** no phone-specific layout mentioned in the rows; the side-by-side current/proposed panels (WK-169) suggest this follows the rest of Prep/Wiki editing in being desktop-oriented.
- **Reached from:** the article's "Open draft review" link once a draft exists (WIKI-6); "Review merge…" on a suggested-update proposal (WIKI-10).
- **In Design A:** not drawn at all.
- **States to mock:** access-denied non-GM; "no draft in progress"; generating (with iteration count); generating-stalled (>3 min, offers "Check again" / reset); poll failure while still retrying; failed-generic vs. failed "nothing to convert" (reframed as an expected outcome, not an LLM error); ready (with feedback-round count); each of six draft kinds' distinct heading/copy (rephrase, merge, expand_backstory, generate_statblock, convert_stats, promote); autosave idle/dirty/saving/saved.
- **Opens:** "Send back to the LLM" comments box; a discard confirm ("Any unsaved edits will be lost."); Approve, whose label and effect vary by draft kind; Cancel returns to the article (WIKI-3), draft untouched.
- **Watch for:** `convert_stats` reuses this whole screen but replaces the body diff with a read-only "unchanged" panel and matches its failure case against a hardcoded string rather than a status code — fragile, but a real distinction to keep; the "stuck — reset" action is itself refused by the server for a draft's first 15 minutes, on top of the 3-minute stall banner — both timeouts need distinct representation.
- **Decided (D5, 2026-09-15):** link the game system in Settings → General; convert stats from an article's More menu, or in bulk from a Prep tool; approve in draft review.
- **Also settled (lane 6c, 2026-09-19):** every kind of draft — rephrase, merge, backstory, stat block, converted stats, a card promoted from the shelf — sits beside the page it would change, and each kind's Approve says what it does. A failed draft is said in plain words, not the raw error (`IS-370`); throwing a draft away asks, since it is gone for good (D12).

### WIKI-10
- **Who:** GM only.
- **Devices:** the rail link is desktop-only; the main-column button (same badge) is the phone-reachable copy.
- **Reached from:** Campaign Contents → GM group "Running it" → Suggested wiki updates; session detail's "Review suggestions →" once lore status is ready (SESS-4); the wiki front page's "Waiting for you" preview (screen 6, WIKI-1).
- **In Design A:** not drawn as its own screen; accepted to keep its own full-queue page while the front page only previews the first few (#656, item 6).
- **States to mock:** loading/error; access-denied non-GM; empty ("Nothing suggested right now."); approved receipt banner; suggested-articles vs. suggested-relationships sections, each with its own count; per-row inline edit form; per-row error; every button disabled while any row is busy.
- **Opens:** inline edit form per proposal (entry type / name / pronouns / body); discard confirm ("Discard this suggestion?" / "...relationship?"); "Review merge…" on an update-type proposal routes into full draft review (WIKI-9) instead of approving in place.
- **Watch for:** a brand-new article approves instantly with a receipt; a suggested update to an existing article instead jumps the GM into draft review — the button label ("Approve" vs. "Review merge…") is the only signal of which happens before the click; the whole page locks to one action at a time campaign-wide, unlike the rest of the wiki, which locks only the control in flight.
- **Also settled (lane 6c, 2026-09-19):** a player's suggested change arrives as a draft to read, like an update from a recording, rather than as an in-place edit. The queue says where each session's suggestions stand (`IS-002`), and its count on the Contents is pages and relationships together.

### WIKI-11
- **Who:** every member reads it; the GM records the party trail and controls GM-only markers; players can add their own markers at one of three visibility levels.
- **Devices:** large map images are tiled for smooth panning on phones (IS-080).
- **Reached from:** Campaign Contents → "The wiki" → The map; travel-link markers connect any map to any map (portals, teleport circles, ship routes).
- **In Design A:** screen 9 draws the map itself; none of the underlying feature list (travel links, party trail, marker visibility, tiling) is built today — it's entirely new (#593).
- **States to mock:** no markers yet; a GM-only marker hidden vs. revealed; a player-added marker at each of its three visibility levels (only me + GM / party / everyone); a marker with no deeper map opening straight to its article; the party trail continuing across a portal; a crowded label collapsing to hover-only.
- **Opens:** a marker's article, or a deeper zoomed-in map (an atlas is a chain of zoom-linked maps with a trail back up); a filter control (e.g. "show quest markers").
- **Watch for:** there is no drawing tool — maps are uploaded images only; underground areas are a separate atlas reached through entrance markers, not a layer toggle; whether map images are included in backups is still an open, unverified item (IS-081), not something to assume covered.
- **Also settled (lane 6d, 2026-09-19):** a player's marker uses lane 6a's picker, cut to #593's three choices; the GM reveals a GM-only marker with the same picker, to everyone or to some, and a reveal is undone rather than confirmed (D12). Where the party ended a session is recorded from the map with the days the road took, which is what a trail stop's "12 days on the road" comes from (`IS-093`).
- **Decided (D195, 2026-09-26):** map images **are** covered — D143 (A6) brought every uploaded image, maps included, into the nightly backup, on by default — so `IS-081`'s "still an open, unverified item" no longer applies. Maps also gain their own upload cap, **75 MB**, cut into tiles on the server.

### WIKI-12
- **Who:** every member reads loot/XP/gold; adding an entry is GM or player if the campaign allows it (`players_can_add_loot`); editing/transferring/deleting an entry is GM or the entry's own owner, enforced server-side.
- **Devices:** not called out as differing.
- **Reached from:** Campaign Contents → "The wiki" → The party; today via campaign detail's "Loot & XP" panel and session detail's read-only per-session summary (SESS-3).
- **In Design A:** screen 10 — what we carry, who has been in it, handouts (WIKI-14, embedded here), where we stand (reputation); today only loot/XP/gold ledgers and the read-only session summary exist, nothing else on this list is built.
- **States to mock:** loading; empty loot/XP/gold lists; the holder filter (All / party pool / each member); inline add forms; per-entry edit/transfer/delete, each delete with a named confirm; the session-level summary simply absent (not erroring) when there's nothing to show.
- **Opens:** per-row confirm dialogs before deleting a loot, XP, or gold entry, each naming what it's deleting; inline edit/transfer forms, not separate screens.
- **Watch for:** the UI doesn't hide edit/transfer/delete controls on someone else's entry — the server rejects those instead; almost everything else Design A wants here (multiple parties, membership history, companions, map-linked location, reputation, allies/enemies, a party timeline, downtime) is still planned, not a redesign of something existing.
- **Decided (D3, 2026-09-15):** downtime is a section on the party page, beside "What we carry".
- **Decided (D6, 2026-09-15):** all loot & XP editing moves to the party page and all quest editing to quest articles, not just the display; players keep adding loot where the campaign allows it.
- **Also settled (lane 6d, 2026-09-19):** removing a loot line, an XP award or a gold entry is undone, not confirmed (D12). XP and gold show each character's total above the entries, and each entry names its session. Downtime is logged by the player and approved by the GM, who can edit it first. The party page shows each member's pronouns (`IS-234`).

### WIKI-13
- **Who:** every member reads the quest log; the GM manages plot threads today from Prep's Quest Tracker (PREP-2).
- **Devices:** not called out as differing.
- **Reached from:** Campaign Contents → "The wiki" → Quests; today via campaign detail's "Quests" panel.
- **In Design A:** screen 11 — a quest and the quest log, with rumours awaiting the GM; today's version is a flat player-visible panel, not yet its own wiki article type.
- **States to mock:** empty ("No quests yet."); active-quests cards (title, status badge, player summary, links to session/wiki entry); rumored-quests section; resolved-quests section, collapsed by default; the five status colours (Rumored/Active/Completed/Failed/Abandoned).
- **Opens:** nothing on this read-only panel — quest management itself lives in Prep's Quest Tracker (PREP-2), not here.
- **Watch for:** today's panel silently shows nothing on a load error instead of an error banner; a quest becoming its own wiki article type, objective checklists, rumour threads replacing the old "post a rumour" idea (#654 supersedes IS-106), and GM confirm/deny of a rumour are all still planned.
- **Decided (D6, 2026-09-15):** all loot & XP editing moves to the party page and all quest editing to quest articles, not just the display; players keep adding loot where the campaign allows it.
- **Also settled (lane 6d, 2026-09-19):** a quest's visibility is lane 6a's picker, replacing the Quest Tracker's "Visible to players" box. A quest page lists lane 6a's threads about it, rumours among them, and a rumour is started from there. Concluded chapters stay listed below the one in progress, replacing "Show closed". A deleted quest waits in Deleted articles like any page.

### WIKI-14
- **Who:** GM creates and reveals; players receive per the reveal and, reversing the original spec, can also upload their own handouts, subject to the campaign's edit-permission setting.
- **Devices:** not called out as differing.
- **Reached from:** Campaign Contents → "The wiki" → Handouts; revealed to players via the existing shelf-reveal mechanism (TABLE-1).
- **In Design A:** not its own drawn screen — handouts surface only as a line item inside "The party" (screen 10, WIKI-12); otherwise entirely new (#593, superseding #123).
- **States to mock:** nothing built yet — a handout is now a document article with a file attached, revealed through the existing reveal feature; mock revealed vs. not-yet-revealed, a player's own "Handouts" collection sorted by session, and a torn letter revealed as several separate pieces.
- **Opens:** the reveal control (shared with TABLE-1); a handout's own document article (WIKI-3 conventions).
- **Watch for:** this reshapes #123's original design — no separate Handout table or `revealed_at` column, and players can now upload handouts, which #123 had ruled out; whether reveal-on-Discord-post and PDF preview-vs-download survive from #123 are still open decisions.
- **Decided (D61, 2026-09-19):** **both survive** — revealing a handout posts it to Discord, switchable per handout, and a PDF previews on the page with a download button.
- **Also settled (lane 6d, 2026-09-19):** a handout for one player is posted to them, not the channel, when Discord posting is on. Taking a reveal back leaves what the player wrote about it with them.

### WIKI-15
- **Who:** GM mainly (search, "make it mine", asking rules questions); any member can view a rules hit or its licence attribution once one exists.
- **Devices:** not called out as differing.
- **Reached from:** Campaign Contents → "The wiki" → Rules; Prep's planned "Look up" tool (PREP-2, IS-172); a rules link inside any article body (e.g. `[[Frightened]]`).
- **In Design A:** not among the mockup's drawn screens.
- **States to mock:** nothing has a screen yet — content-pack import/search/export is already shipped server-side and reachable only from the separate Content Packs admin screen; mock empty vs. results for a rules search, a hit rendered as a structured stat block, and a hit rendered as a cited rule/condition/action with licence attribution.
- **Opens:** nothing yet.
- **Watch for:** this is flagged as the single largest "built the pipe, not the tap" gap in the whole sweep — a GM can already import and manage whole rulebook packs but can't search or browse inside one anywhere in the app; "Ask the rules" (IS-189) is an explicitly later, unscoped phase — don't design it alongside the search/browse work.
- **Also settled (lane 6d, 2026-09-19):** the rules are a chapter of the wiki with their own search, and every hit is tagged as rules so it never passes for the story. With no content pack loaded, the page says where a GM loads one. "Ask the rules" (`IS-189`) stays out.
- **Decided (D64, 2026-09-20):** the licence line at the foot of the chapter (`IS-178`) is where a pack's required attribution is shown to the people who read the content, and the only place outside Settings (`IS-392`).
- **Decided (D79, 2026-09-21):** a rules result offers Add to a sheet, listing the characters and blocks the reader may edit (`IS-433`).

### WIKI-16
- **Who:** GM only.
- **Devices:** not called out as differing.
- **Reached from:** Campaign Contents → "The wiki" → "Wiki health for GMs"; the wiki front page also folds in a "wiki health fold" (screen 6, WIKI-1).
- **In Design A:** not its own screen — folded into the wiki front page's health fold; otherwise entirely new (#593).
- **States to mock:** nothing built yet — mock the five categories as distinct sections: wanted pages (linked but unwritten), unlinked mentions (both directions), duplicate titles, orphan pages, and stale pages (e.g. "last edited session 3, appeared session 12").
- **Opens:** an article to fix a listed problem; a merge-duplicates flow that keeps both names as aliases and repoints links (WIKI-6).

### WIKI-17
- **Who:** every member (a campaign-wide feed).
- **Devices:** not called out as differing.
- **Reached from:** not its own Campaign Contents entry; presumably linked from the wiki front page, which separately shows "recently revealed or updated" (screen 6, WIKI-1).
- **In Design A:** not drawn; not represented in the mockup's screen list at all — planned only as one feature (#593).
- **States to mock:** nothing built yet — mock empty vs. populated states for a single "Recent changes" list, since there is no existing implementation to draw from.
- **Opens:** not specified in the one planned row beyond the list existing.
- **Watch for:** the wiki front page already plans a "recently revealed or updated" section (WIKI-1) — decide whether that is this same feed in miniature or a separate mechanism before mocking both.
- **Decided (D60, 2026-09-19):** the same feed — the front page shows its latest few. **One feed**, filtered per reader, so nobody learns that something they cannot see has changed.

### WIKI-18
- **Who:** GM only.
- **Devices:** not applicable yet — no UI exists.
- **Reached from:** nothing today — no link anywhere in the app leads here.
- **In Design A:** not drawn; not represented in the mockup's screen list — this is a new surface flagged by the sweep, not a numbered planned issue.
- **States to mock:** nothing built yet — mock a list of trashed entries, each showing when it purges permanently, with a restore action per row.
- **Opens:** nothing specified beyond a per-row restore action — the underlying API rows don't describe any UI.
- **Watch for:** the backend already supports listing and restoring trashed entries before permanent purge, but the product has never surfaced it — there is currently no way for a GM to see or recover a deleted article at all.
- **Also settled (lane 6b, 2026-09-19):** GM only, reached from where deleting happens — the Undo line after deleting, the deletion in Recent changes, and the foot of Wiki health — not from the Contents. Each page says when it goes for good; one put back returns whole.

### WIKI-19
- **Who:** the GM for any sheet or block; a character's own player for their character; other members read what the party sees.
- **Devices:** desktop first — a sheet is wide — and one column on a phone with the derivation on tap; resources change from a phone at the table.
- **Reached from:** Open the sheet on a page (WIKI-3, WIKI-7); Members & characters (CAMP-8); Find and a card at the table (TABLE-1); Prep's Instant NPC (PREP-2); a rules result (WIKI-15); Content packs for the definitions (ADMIN-11).
- **In Design A:** not drawn; today a per-system stat block form inside the editor (`WK-110` to `WK-118`), which lane 6c drew and the owner judged a start.
- **States to mock:** the sheet's pages, read and edited, GM and player, desktop and phone; Saving, Saved, Not saved, Changed elsewhere; a locked field; not yours to edit; the audience picker on a field; Add to the sheet and a row whose pack is gone; spells by rank; conditions with their penalty in the sum; Start a character with each generator (array, point buy, boosts, 4d6, fixed); Level up waiting in the header, its steps, What changes, HP at a new level, 5e's improvement or feat; the block on the page, Show the table by field, project to a block; the card at the table, GM and player sides; an older definition; another system's stats; the generic sheet; a kind with no sheet; Foundry import and export, Pathbuilder import; a pack's definitions and the validator's report; loading; would not load.
- **Opens:** Add to the sheet; the audience picker; Show the table…; Project to a block; Import from Foundry; Import from Pathbuilder; Export; Versions; Update to version n.
- **Watch for:** derived values are computed, never stored as truth, so the sheet cannot drift from its definition; a removed pack must degrade a row, never break a sheet; migrations are offered, never forced; rolling during play is Foundry's, not Quest Board's — nothing on the sheet or the card may promise it.
- **Decided (D73, 2026-09-21):** stat blocks are their own lane, 9, with research and design work of their own before anything is built (`IS-400` to `IS-403`).
- **Decided (D74 to D85, 2026-09-21):** lane 9 drawn from the research: a sheet is its own document with source values, entries with provenance and hot resources, computed from a **definition that is data in a pack** — two per system, character and creature — with per-field visibility, the system's own creation steps and generators, declarative modifiers, prose left on the page, Foundry both ways and Pathbuilder in, versioned definitions and the block as the card's face at the table (`IS-404` to `IS-436`). The shape is `docs/design/character-sheets-spec.md`. **Reviewed by the owner the same day** ("Looks great"): Q11 to Q14 yes; levelling up added to the sheet (`IS-437`, D78); every derivation shown once with its components beneath; rolling during play is Foundry's, not Quest Board's (D85 amended).
