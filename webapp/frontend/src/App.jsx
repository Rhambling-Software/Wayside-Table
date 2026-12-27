import { lazy, Suspense, useSyncExternalStore } from "react";
import {
  createBrowserRouter,
  createRoutesFromElements,
  isRouteErrorResponse,
  Route,
  Navigate,
  Outlet,
  useParams,
  useRouteError,
} from "react-router";
// RouterProvider comes from `react-router/dom`, not the package root: the DOM
// build is the one that hands the router `flushSync`, which is what lets a
// navigation commit synchronously. The root export's copy is for non-DOM
// renderers and quietly loses that.
import { RouterProvider } from "react-router/dom";
import { RoomRecorderProvider } from "./pages/session/RoomRecorderProvider.jsx";
import { AuthProvider } from "./hooks/useAuth.jsx";
import { ThemeProvider } from "./hooks/useTheme.jsx";
import { CampaignProvider } from "./components/CampaignContext.jsx";
import { ConfirmItsYou } from "./components/ConfirmItsYou.jsx";
import AuthGuard from "./components/AuthGuard.jsx";
import DesignAccess from "./components/DesignAccess.jsx";
import LoadingScreen from "./components/LoadingScreen.jsx";
// The crash screen (PUB-7). Eager, and it has to be: it is what is drawn when
// a chunk could not be had, so it cannot be in one.
import { Crashed } from "./pages/Crashed.jsx";
import {
  FETCHING_NEW_VERSION,
  isFetchingNewVersion,
  subscribeNewVersion,
} from "./newVersion.js";
// The shell every signed-in page renders inside (lane 1, #727). Eager, not
// route-split: it is on every authenticated screen, so splitting it would only
// add a round trip before anything at all can be drawn.
import AppFrame from "./shell/AppFrame.jsx";
import { LeavePrompt } from "./ui/LeavePrompt/index.jsx";
// The GM's board's old address (D111): a redirect, so eager and tiny.
import ShelfRedirect from "./pages/table/ShelfRedirect.jsx";
// Small, and in front of the old Prep page: sends a link that named a
// session to that session's sheet (P1, lane 6).
import LegacyPlanning from "./pages/prep/LegacyPlanning.jsx";

// Login stays eager (#105). It is small, and it is the landing point for every
// logged-out visitor: AuthGuard bounces them here right after the /api/me probe
// resolves, so lazily loading it would put a second chunk round-trip — and a
// fallback flash — on the most common cold-start path. Every other page is
// route-split, so the entry chunk no longer carries the admin panel and the
// markdown toolchain for a player just opening the dashboard.
import Login from "./pages/Login.jsx";
// The front door, at `/` (lane 2, #728). Eager for the same reason Login is,
// and more so: it is the landing point for everybody who types the bare
// address, so a chunk round trip — and the loading screen that comes with it —
// would sit in front of the first thing anyone sees of Wayside Table. It shares
// its frame with Login, which is already in the entry chunk.
import Front from "./pages/Front.jsx";

const AuthError = lazy(() => import("./pages/AuthError.jsx"));
// Home, at `/dashboard` (lane 1, #727). The address does not change — paths
// are contracts (build plan §2.4) — only what a person reads does.
const Home = lazy(() => import("./pages/Home.jsx"));
const NewCampaign = lazy(() => import("./pages/NewCampaign.jsx"));
// A campaign's two most-used pages (lane 3, #729). This week is what
// `/campaigns/:id` now is; the sessions list is a page of its own for the
// first time.
const ThisWeek = lazy(() => import("./pages/ThisWeek.jsx"));
const Sessions = lazy(() => import("./pages/Sessions.jsx"));
// The session form (CAMP-3, lane 3), at two addresses and in one chunk: it is
// a page and not a dialog, which is what makes Cancel the way back.
const SessionForm = lazy(() => import("./pages/SessionForm.jsx"));
// The session page (lane 4, #730): every state of a session, and a played
// one's Read and Review tabs. The old `SessionDetail` it replaced a state at a
// time, at the same address, is gone.
const SessionPage = lazy(() => import("./pages/session/SessionPage.jsx"));
const Profile = lazy(() => import("./pages/Profile.jsx"));
// The same section Profile carries, as a page of its own (#655 puts delivery
// settings with the person, not the campaign).
const Notifications = lazy(() => import("./pages/Notifications.jsx"));
// Reachable only when `/api/me/plan` says this instance is hosted — which no
// instance is today. The route is mounted regardless, because a page that
// exists and says "nothing to pay here" is better than a 404 for somebody who
// followed a link (#642).
const Addon = lazy(() => import("./pages/Addon.jsx"));
const Plan = lazy(() => import("./pages/Plan.jsx"));
// Admin: the index, and a page per section (D21, lane 9 page 4a). The same
// rollout as Settings' own (CAMP-9…17 below) — each section keeps its own
// address, and a section not yet rebuilt mounts `pages/Admin.jsx`'s legacy
// component at its new one rather than at the old page's tab bar, which is
// now gone entirely (page 4d, which also deleted the legacy page itself: the
// last few sections it still held — Content packs, AI models, AI usage &
// speed and Discord — had all moved to an address of their own by then). AI
// models, AI usage & speed and Discord (page 4c, #735) split what used to be
// one 49-field `BotSettings` tab; Instance health (also 4c) never had a
// screen before. Content notices and Plans & entitlements (page 4d) never had
// one either — Plans & entitlements is mounted regardless of whether this
// instance is hosted, the same choice `Plan` below makes for the same reason:
// `adminSections.js`'s `hostedOnly` keeps it out of the index and the
// Contents, and the page itself says plainly there is nothing to show rather
// than a stray 404 catching an old link from before self-hosting.
const AdminIndex = lazy(() => import("./pages/admin/AdminIndex.jsx"));
const AdminAbout = lazy(() => import("./pages/admin/AdminAbout.jsx"));
const AdminUsers = lazy(() => import("./pages/admin/AdminUsers.jsx"));
const AdminCampaigns = lazy(() => import("./pages/admin/AdminCampaigns.jsx"));
const AdminRecording = lazy(() => import("./pages/admin/AdminRecording.jsx"));
const AdminFiles = lazy(() => import("./pages/admin/AdminFiles.jsx"));
const AdminBackup = lazy(() => import("./pages/admin/AdminBackup.jsx"));
const AdminPacks = lazy(() => import("./pages/admin/AdminPacks.jsx"));
const AdminPackBrowse = lazy(() => import("./pages/admin/AdminPackBrowse.jsx"));
const AdminNotices = lazy(() => import("./pages/admin/AdminNotices.jsx"));
const AdminAi = lazy(() => import("./pages/admin/AdminAi.jsx"));
const AdminUsage = lazy(() => import("./pages/admin/AdminUsage.jsx"));
const AdminDiscord = lazy(() => import("./pages/admin/AdminDiscord.jsx"));
const AdminEmail = lazy(() => import("./pages/admin/AdminEmail.jsx"));
const AdminHealth = lazy(() => import("./pages/admin/AdminHealth.jsx"));
const AdminAudit = lazy(() => import("./pages/admin/AdminAudit.jsx"));
const AdminImport = lazy(() => import("./pages/admin/AdminImport.jsx"));
const AdminPlans = lazy(() => import("./pages/admin/AdminPlans.jsx"));
const CampaignAnalytics = lazy(() => import("./pages/CampaignAnalytics.jsx"));
// Settings: the index, and a page per section (CAMP-9…17, lane 3). Each
// section keeps its own address, which is what makes it linkable, makes Back
// work, and makes the unsaved-changes prompt fire at all — `SH-036` only
// triggers on a change of pathname (`IS-310`, D22). Foundry (CAMP-16, #5) is
// the last one mounted.
const CampaignSettings = lazy(() => import("./pages/CampaignSettings.jsx"));
const CampaignSettingsGeneral = lazy(() => import("./pages/CampaignSettingsGeneral.jsx"));
const CampaignSettingsInvites = lazy(() => import("./pages/CampaignSettingsInvites.jsx"));
const CampaignSettingsOwnership = lazy(() => import("./pages/CampaignSettingsOwnership.jsx"));
const CampaignSettingsDiscord = lazy(() => import("./pages/CampaignSettingsDiscord.jsx"));
const CampaignSettingsRecording = lazy(() => import("./pages/CampaignSettingsRecording.jsx"));
const CampaignSettingsPacks = lazy(() => import("./pages/CampaignSettingsPacks.jsx"));
const CampaignSettingsArchive = lazy(() => import("./pages/CampaignSettingsArchive.jsx"));
// Settings → Wiki (CAMP-14, lane 8 PR P3): who may edit, the templates, reputation.
const CampaignSettingsWiki = lazy(() => import("./pages/CampaignSettingsWiki.jsx"));
const CampaignSettingsFiles = lazy(() => import("./pages/CampaignSettingsFiles.jsx"));
const CampaignSettingsFoundry = lazy(() => import("./pages/CampaignSettingsFoundry.jsx"));
const CampaignSettingsCalendar = lazy(() => import("./pages/CampaignSettingsCalendar.jsx"));
// The editor and a new page (WIKI-7, WIKI-8, lane 8 PR P3, #734), replacing
// `WikiArticle.jsx`'s edit form and `WikiNewEntry.jsx` (both deleted); and
// D72's page for a name two pages share.
const WikiEditorPage = lazy(() => import("./pages/wiki/Editor.jsx"));
const WikiNamePage = lazy(() => import("./pages/wiki/NamePage.jsx"));
// The wiki's front page and a group (WIKI-1, WIKI-2, lane 8 PR P1, #734),
// replacing `WikiFront.jsx` (deleted). Aliased: `Front` is also the public
// landing page's name, and `Group` reads badly bare in this file's route
// table beside every other page's own name.
const WikiFrontPage = lazy(() => import("./pages/wiki/Front.jsx"));
const WikiGroupPage = lazy(() => import("./pages/wiki/Group.jsx"));
// An article's read view, its History, Recent changes and Deleted articles
// (WIKI-3, WIKI-5, WIKI-17, WIKI-18, lane 8 PR P2, #734).
const WikiArticlePage = lazy(() => import("./pages/wiki/Article.jsx"));
const WikiHistoryPage = lazy(() => import("./pages/wiki/History.jsx"));
const WikiComparePage = lazy(() => import("./pages/wiki/HistoryCompare.jsx"));
const WikiVersionPage = lazy(() => import("./pages/wiki/HistoryVersion.jsx"));
// A character's or a creature's sheet, read (lane 11 PR 9, #737, WIKI-19).
const SheetPage = lazy(() => import("./pages/sheet/SheetPage.jsx"));
// Start a character (lane 11 PR 15, #737, WIKI-19): from Members, or carried on.
const StartCharacter = lazy(() => import("./pages/sheet/StartCharacter.jsx"));
const NewCharacter = lazy(() => import("./pages/sheet/StartCharacter.jsx").then((m) => ({ default: m.NewCharacter })));
// Level up (lane 11 PR 16, #737, WIKI-19): from the sheet's header.
const LevelUp = lazy(() => import("./pages/sheet/LevelUp.jsx"));
const WikiRecentPage = lazy(() => import("./pages/wiki/Recent.jsx"));
const WikiDeletedPage = lazy(() => import("./pages/wiki/Deleted.jsx"));
// The party and the quest log (WIKI-12, WIKI-13, lane 8 PR P5, #734),
// replacing `LootLedger.jsx`, `QuestLog.jsx` and what was left of
// `CampaignDetail.jsx`.
const WikiPartyPage = lazy(() => import("./pages/wiki/Party.jsx"));
const WikiQuestsPage = lazy(() => import("./pages/wiki/Quests.jsx"));
// A draft, Suggested wiki updates and Wiki health (WIKI-9, WIKI-10, WIKI-16,
// lane 8 PR P4, #734), replacing `WikiDraftReview.jsx` and `WikiProposals.jsx`.
const WikiDraftPage = lazy(() => import("./pages/wiki/Draft.jsx"));
const WikiSuggestionsPage = lazy(() => import("./pages/wiki/Suggestions.jsx"));
const WikiHealthPage = lazy(() => import("./pages/wiki/Health.jsx"));
const WikiMapPage = lazy(() => import("./pages/wiki/Map.jsx"));
// Handouts and Rules & bestiary (WIKI-14, WIKI-15, lane 8 page P6, #734).
const WikiHandoutsPage = lazy(() => import("./pages/wiki/Handouts.jsx"));
const WikiRulesPage = lazy(() => import("./pages/wiki/Rules.jsx"));
// The server's rules library, outside any campaign (LIB-1, #1241).
const RulesLibrary = lazy(() => import("./pages/library/RulesLibrary.jsx"));
// Storyline: the story and the timeline (D47, CAMP-6, lane 3).
const CampaignStoryline = lazy(() => import("./pages/CampaignStoryline.jsx"));
// Members & characters (CAMP-8, lane 3). #656 took it out of Settings, where
// only the GM could reach it; it is a page every member opens.
const Members = lazy(() => import("./pages/Members.jsx"));
// Table rules & safety (CAMP-18, #121, lane 7): lines, veils, and the GMs'
// anonymous queue.
const TableRules = lazy(() => import("./pages/safety/TableRules.jsx"));
// The shared screen (#1552, TABLE-3): a TV, no chrome, no sign-in.
const SharedScreen = lazy(() => import("./pages/screen/SharedScreen.jsx"));
const PublicAnalytics = lazy(() => import("./pages/PublicAnalytics.jsx"));
const JoinCampaign = lazy(() => import("./pages/JoinCampaign.jsx"));
// The two pages an email opens, signed out (D154, D155, lane 10 PR 7b, #736).
const EmailStop = lazy(() => import("./pages/EmailStop.jsx"));
const RestoreAddress = lazy(() => import("./pages/RestoreAddress.jsx"));
const EmailAnswer = lazy(() => import("./pages/EmailAnswer.jsx"));
// A react-markdown consumer, and lazy so the markdown toolchain does not ride
// along in the entry chunk for everyone else: the guides are read once.
const HelpPage = lazy(() => import("./pages/HelpPage.jsx"));
// The three public pages that are nowhere but the footer (lane 2, #728). Each
// is read once, by somebody who went looking, so each is a chunk of its own.
const Accessibility = lazy(() => import("./pages/Accessibility.jsx"));
const Privacy = lazy(() => import("./pages/Privacy.jsx"));
const Licences = lazy(() => import("./pages/Licences.jsx"));
// An address that does not exist (PUB-7, `SH-009`).
const NotFound = lazy(() => import("./pages/NotFound.jsx"));
// Setting up a new server (PUB-8, lane 2). Read once, on a server's first day,
// by one person — so it is a chunk of its own and not in anybody else's.
const Setup = lazy(() => import("./pages/Setup.jsx"));
// Planning and its Generation history (PREP-4, PREP-3, lane 6).
const Planning = lazy(() => import("./pages/prep/Planning.jsx"));
const PlanningHistory = lazy(() => import("./pages/prep/History.jsx"));
// A session's prep sheet (PREP-1, lane 6, #732), and the next one's.
const PrepSheet = lazy(() => import("./pages/prep/PrepSheet.jsx"));
const NextSheet = lazy(() => import("./pages/prep/NextSheet.jsx"));
const CampaignHighlights = lazy(() => import("./pages/CampaignHighlights.jsx"));
// The page behind the app bar's search (SH-9, #1033).
const SearchResults = lazy(() => import("./pages/SearchResults.jsx"));
// Discussions (lane 7, #733): the board, a new thread, a thread, and an
// article's Talk tab. A session's Talk tab is the session page's own.
const DiscussionsBoard = lazy(() => import("./pages/discussions/Board.jsx"));
const NewThread = lazy(() => import("./pages/discussions/NewThread.jsx"));
const DiscussionThread = lazy(() => import("./pages/discussions/Thread.jsx"));
const ArticleTalk = lazy(() => import("./pages/discussions/ArticleTalk.jsx"));
// Table mode (lane 5, #731): one address, a GM's face and the players' face
// (D111), in a frame of its own rather than the Book's.
const TableMode = lazy(() => import("./pages/table/TableMode.jsx"));
// Printing handouts (#1554): signed in, no chrome, its own chunk.
const PrintHandouts = lazy(() => import("./pages/print/PrintHandouts.jsx"));
// The design system's reference page (build plan §3.5): every component in
// every state. Its own chunk; open to anyone in the dev build, administrators
// only in production (`DesignAccess` shows anyone else the not-found page).
const DesignReference = lazy(() => import("./pages/DesignReference.jsx"));

function LegacyWikiRedirect() {
  const { id } = useParams();
  return <Navigate to={`/campaigns/${id}/wiki`} replace />;
}

// The old campaign page's last address (lane 8 PR P5, #734): the quest log
// and the loot ledger moved to the wiki's own Party and Quests pages, and
// `OwnershipNotices` moved to This week's banner and Settings → Ownership.
// The party page is the closest of the three to what `/manage` used to open
// on (the member roster it drew above the ledger).
function LegacyManageRedirect() {
  const { id } = useParams();
  return <Navigate to={`/campaigns/${id}/wiki/party`} replace />;
}

/**
 * The recording controls used to be a page of their own; they are a panel on
 * the session page now (#386). The address stays, because it is bookmarked and
 * has been linked from Discord, and it lands on the panel by its anchor.
 */
function LegacyRecordingRedirect() {
  const { id } = useParams();
  return <Navigate to={`/sessions/${id}#recording`} replace />;
}

/**
 * Everything that has to sit above the route table but below the router.
 *
 * Under `<BrowserRouter>` these were plain wrappers around `<Routes>`. A data
 * router has no such place: `<RouterProvider>` is the router, so anything that
 * calls a router hook — `CampaignProvider` reads `useLocation`/`useMatch` —
 * has to be *inside* the route tree. A pathless layout route at the root keeps
 * the same nesting as before (auth inside the router, campaign context inside
 * auth) without adding a path segment or a second AuthGuard.
 */
function RootProviders() {
  // `SH-013`: a deploy landed while this tab was open, the chunk it just asked
  // for is gone, and the reload to fetch the new build is already in flight.
  // The page says so rather than blanking and coming back by itself, which
  // reads as a fault. See `newVersion.js`.
  const fetchingNew = useSyncExternalStore(
    subscribeNewVersion,
    isFetchingNewVersion,
    isFetchingNewVersion,
  );

  return (
    <AuthProvider>
      <CampaignProvider>
        {/* Above the routes, so opening another page doesn't stop a recording
            from this device's microphone (#1726). */}
        <RoomRecorderProvider>
          {/* D22's "Leave without saving?", drawn once for every editor in the
              app: a guard catches the navigation (`useLeaveGuard`), this asks.
              Inside the router, because the guards are. */}
          <LeavePrompt>
            <ConfirmItsYou />
            {/* One boundary around the whole route table: a page chunk is only
                fetched when its route is matched, and AuthGuard still gates
                protected routes before their chunk is requested. */}
            <Suspense fallback={<LoadingScreen />}>
              {fetchingNew ? <LoadingScreen>{FETCHING_NEW_VERSION}</LoadingScreen> : <Outlet />}
            </Suspense>
          </LeavePrompt>
        </RoomRecorderProvider>
      </CampaignProvider>
    </AuthProvider>
  );
}

/**
 * The router's own error screen, and the reason the root route needs one.
 *
 * A data router puts an error boundary around the root match whether you ask
 * for one or not, so a page that throws no longer reaches the `<ErrorBoundary>`
 * around `<App />` in main.jsx — the router catches it first. Its built-in
 * fallback is an unstyled "Unexpected Application Error!" over a raw stack
 * trace, in production as much as in development, with nothing to click. So
 * the root route claims the error itself and renders the same screen as
 * the boundary above the router does (`pages/Crashed.jsx`).
 */
function RouteError() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error?.message ?? null;
  // The route that threw is still the matched route, so re-rendering it would
  // only throw again. A reload is the only "try again" that means anything,
  // which is why this screen's button says so and the boot one's does not.
  return <Crashed said={message} onRetry={() => window.location.reload()} />;
}

/**
 * A page belongs to the thing its address names. React keeps one component
 * across `/wiki/a/sheet` and `/wiki/b/sheet`, and with it everything the page
 * holds: what is typed and not saved, an open dialog, a save on its way. So
 * another campaign, session, page, sheet or thread is a new page, and leaving
 * the old one is leaving it (#1745). Names and groups (`:title`, `:group`)
 * are left out: those pages hold nothing of the reader's.
 */
function PerAddress() {
  const { id, entryId, sheetId, threadId } = useParams();
  return <Outlet key={[id, entryId, sheetId, threadId].join("/")} />;
}

/**
 * The route table, exported so tests can mount it under `createMemoryRouter`
 * without touching `window.history`.
 */
export const routes = createRoutesFromElements(
  <>
  {/* The shared screen (#1552): a TV on the table, with no user. It sits
      beside the root route, not under it, so it has no AuthProvider and
      nothing asks `/api/me` who is looking, and no 401 can send it to the
      sign-in page. It brings its own Suspense for the same reason. */}
  <Route
    path="/screen"
    errorElement={<RouteError />}
    element={
      <Suspense fallback={null}>
        <SharedScreen />
      </Suspense>
    }
  />
  <Route element={<RootProviders />} errorElement={<RouteError />}>
    {/* Public */}
    {/* The front door (PUB-11, D62): signed out, `/` is a page about Wayside
        Table rather than a redirect to a sign-in button for an account the
        visitor has not got. Outside AuthGuard, and outside the shell — a
        visitor with no session has no Contents, no bell and no campaigns.
        The catch-all at the foot of this table says so now (`SH-009`). */}
    <Route path="/" element={<Front />} />
    <Route path="/login" element={<Login />} />
    <Route path="/auth-error" element={<AuthError />} />
    <Route path="/analytics/share/:token" element={<PublicAnalytics />} />
    {/* Invite links (#387). Public, and outside the shell: whoever opens
        one most likely has no account yet, and AuthGuard would bounce
        them to a login page that never says what they were invited to. */}
    <Route path="/join/:code" element={<JoinCampaign />} />
    {/* The two pages an email opens (D154, D155, #736). Public, and outside
        the shell: the reader who clicks either is, by construction, not
        signed in anywhere the browser that opens the link. */}
    <Route path="/email/stop" element={<EmailStop />} />
    <Route path="/restore-address" element={<RestoreAddress />} />
    <Route path="/email/answer" element={<EmailAnswer />} />
    {/* The end-user guides (#390). Public: a player reads "Joining a
        campaign" before they have an account, and the login page links
        to both. */}
    <Route path="/help" element={<HelpPage />} />
    <Route path="/help/:guide" element={<HelpPage />} />
    {/* The three doors that are only in the footer (PUB-10, PUB-12, PUB-6).
        Public: an accessibility statement and a privacy policy that can only
        be read by somebody who already has an account are not statements of
        anything, and the licences page is where a rightsholder who has never
        heard of this server is told to write. */}
    <Route path="/accessibility" element={<Accessibility />} />
    <Route path="/privacy" element={<Privacy />} />
    <Route path="/licences" element={<Licences />} />

    {/* Setting up a new server (PUB-8). Signed in and admin-only — the page
        redirects a member the way Admin does — but *outside* the shell, since
        it is drawn in the public frame: a server being set up has no campaign
        to list, nothing waiting and nowhere to search, so the Contents, the
        bell and the live bar would all be furniture. The crumb's wordmark is
        the way off it, which is D70's "never blocks" in one link. */}
    <Route
      path="/setup"
      element={
        <AuthGuard>
          <Setup />
        </AuthGuard>
      }
    />

    {/* Legacy URLs — outside the shell so no chrome paints for a route
        that immediately redirects. */}
    <Route path="/campaigns/:id/lore" element={<LegacyWikiRedirect />} />
    <Route path="/campaigns/:id/wiki/entries" element={<LegacyWikiRedirect />} />
    <Route path="/sessions/:id/recording" element={<LegacyRecordingRedirect />} />
    <Route path="/sessions/:id/shelf" element={<ShelfRedirect />} />

    {/* Table mode (D111, lane 5): signed in, but outside the shell. It
        replaces the Book — no Contents, no footer, no live bar (IS-309) — and
        draws its own bar, skip link and focus on arrival (#780). A GM of the
        campaign gets the board; anyone else, or `?view=players`, the
        players' face. */}
    <Route element={<PerAddress />}>
      <Route
        path="/sessions/:id/print"
        element={
          <AuthGuard>
            <PrintHandouts />
          </AuthGuard>
        }
      />
      <Route
        path="/sessions/:id/table"
        element={
          <AuthGuard>
            <TableMode />
          </AuthGuard>
        }
      />
    </Route>

    {/* Protected: one AuthGuard and one shell for the whole signed-in app.
        It is a layout route, so the frame survives navigation — which is why
        it can hold the campaign list and the notification count in state
        rather than start from nothing on every page. (The campaign list is
        still asked again per page, from the client's cache, so the Contents
        keeps up with this tab: B11.) */}
    <Route
      element={
        <AuthGuard>
          <AppFrame />
        </AuthGuard>
      }
    >
      <Route element={<PerAddress />}>
        <Route path="/dashboard" element={<Home />} />
        {/* Before `/campaigns/:id`, so "new" is a page and not a campaign id.
            React Router ranks the static segment higher either way; the order
            here is for whoever reads it. `useActiveCampaignId` knows the same
            thing, or the frame would go looking for a campaign called "new". */}
        <Route path="/campaigns/new" element={<NewCampaign />} />
        {/* The campaign's landing page is This week (CAMP-1, lane 3). The
            address does not change — paths are contracts (build plan §2.4) —
            only what is read there. */}
        <Route path="/campaigns/:id" element={<ThisWeek />} />
        <Route path="/campaigns/:id/sessions" element={<Sessions />} />
        {/* Before `/campaigns/:id/sessions`'s siblings for the same reason
            `/campaigns/new` is: "new" is a page, not an id. Reached from the
            list's "New session" and its "Reuse", and from This week's
            checklist. */}
        <Route path="/campaigns/:id/sessions/new" element={<SessionForm />} />
        {/* `/manage` is bookmarked and linked from Discord, so it keeps
            working — see `LegacyManageRedirect` (lane 8 PR P5, #734). */}
        <Route path="/campaigns/:id/manage" element={<LegacyManageRedirect />} />
        <Route path="/sessions/:id" element={<SessionPage />} />
        {/* A played session's Review tab (D27, SESS-4): the GM's, beside Read.
            A player who opens it is sent to the session itself. */}
        <Route path="/sessions/:id/review" element={<SessionPage tab="review" />} />
        {/* Talk (SESS-6, lane 7): every session's but a cancelled one's (T1(a)),
            and everybody's. */}
        <Route path="/sessions/:id/talk" element={<SessionPage tab="talk" />} />
        {/* The same form as New session, editing one (`SE-011`, CAMP-3). Its own
            address rather than the campaign's, because a session is reached from
            its own page and not from a list of its campaign's. */}
        <Route path="/sessions/:id/edit" element={<SessionForm editing />} />
        {/* The session's prep sheet (PREP-1, P1): under the session, the GMs'. */}
        <Route path="/sessions/:id/prep" element={<PrepSheet />} />

        <Route path="/profile" element={<Profile />} />
        <Route path="/profile/notifications" element={<Notifications />} />
        <Route path="/profile/plan" element={<Plan />} />
        <Route path="/addon/*" element={<Addon />} />
        {/* Planning (PREP-4, P1); a link from the old Prep page that named a
            session or a sheet's tool goes to that sheet. */}
        <Route
          path="/campaigns/:id/planning"
          element={
            <LegacyPlanning>
              <Planning />
            </LegacyPlanning>
          }
        />
        <Route path="/campaigns/:id/planning/history" element={<PlanningHistory />} />
        {/* "Prep the next session": its sheet, or "No session to prep". */}
        <Route path="/campaigns/:id/prep" element={<NextSheet />} />
        <Route path="/campaigns/:id/highlights" element={<CampaignHighlights />} />
        {/* Every match of a search, by kind: `?q=`, `?kind=`, and a GM's
            `?transcripts=1` (SH-9, #1033). Reached from the app bar's box. */}
        <Route path="/campaigns/:id/search" element={<SearchResults />} />
        <Route path="/campaigns/:id/analytics" element={<CampaignAnalytics />} />
        {/* Every member reads it; the GM's and the owner's controls are inline
            on the rows they affect (CAMP-8, #656). */}
        <Route path="/campaigns/:id/members" element={<Members />} />
        <Route path="/campaigns/:id/characters/new" element={<NewCharacter />} />
        <Route path="/campaigns/:id/sheets/:sheetId/start" element={<StartCharacter />} />
        <Route path="/campaigns/:id/safety" element={<TableRules />} />
        <Route path="/campaigns/:id/settings" element={<CampaignSettings />} />
        <Route path="/campaigns/:id/settings/general" element={<CampaignSettingsGeneral />} />
        <Route path="/campaigns/:id/settings/invites" element={<CampaignSettingsInvites />} />
        <Route path="/campaigns/:id/settings/ownership" element={<CampaignSettingsOwnership />} />
        <Route path="/campaigns/:id/settings/discord" element={<CampaignSettingsDiscord />} />
        <Route path="/campaigns/:id/settings/recording" element={<CampaignSettingsRecording />} />
        <Route path="/campaigns/:id/settings/packs" element={<CampaignSettingsPacks />} />
        <Route path="/campaigns/:id/settings/archive" element={<CampaignSettingsArchive />} />
        <Route path="/campaigns/:id/settings/wiki" element={<CampaignSettingsWiki />} />
        <Route path="/campaigns/:id/settings/foundry" element={<CampaignSettingsFoundry />} />
        <Route path="/campaigns/:id/settings/files" element={<CampaignSettingsFiles />} />
        <Route path="/campaigns/:id/settings/calendar" element={<CampaignSettingsCalendar />} />
        {/* D47 split the old `/wiki` page in two: the story and the timeline are
            Storyline, at an address of their own. `/wiki` is unchanged — it is
            in people's history and in the Contents. Lane 8 PR P1 rebuilds the
            front page and gives four of the six groups their own address
            (`/wiki/g/:group`); the article page and its History, Recent
            changes and Deleted articles are P2's; the editor, a new page and
            D72's shared-name page are P3's. */}
        <Route path="/campaigns/:id/storyline" element={<CampaignStoryline />} />
        <Route path="/campaigns/:id/wiki" element={<WikiFrontPage />} />
        <Route path="/campaigns/:id/wiki/g/:group" element={<WikiGroupPage />} />
        <Route path="/campaigns/:id/wiki/proposals" element={<WikiSuggestionsPage />} />
        <Route path="/campaigns/:id/wiki/health" element={<WikiHealthPage />} />
        <Route path="/campaigns/:id/wiki/recent" element={<WikiRecentPage />} />
        <Route path="/campaigns/:id/wiki/deleted" element={<WikiDeletedPage />} />
        {/* The party and the quest log (WIKI-12, WIKI-13, lane 8 PR P5, #734):
            static segments, so they need to come before `/wiki/:entryId`
            the same way `/wiki/deleted` and `/wiki/new` do. */}
        <Route path="/campaigns/:id/wiki/party" element={<WikiPartyPage />} />
        <Route path="/campaigns/:id/wiki/quests" element={<WikiQuestsPage />} />
        <Route path="/campaigns/:id/wiki/map" element={<WikiMapPage />} />
        <Route path="/campaigns/:id/wiki/handouts" element={<WikiHandoutsPage />} />
        <Route path="/campaigns/:id/wiki/rules" element={<WikiRulesPage />} />
        <Route path="/rules" element={<RulesLibrary />} />
        <Route path="/campaigns/:id/wiki/new" element={<WikiEditorPage />} />
        <Route path="/campaigns/:id/wiki/name/:title" element={<WikiNamePage />} />
        <Route path="/campaigns/:id/wiki/:entryId/edit" element={<WikiEditorPage key="edit" />} />
        <Route path="/campaigns/:id/wiki/:entryId/draft" element={<WikiDraftPage />} />
        <Route path="/campaigns/:id/wiki/:entryId/history" element={<WikiHistoryPage />} />
        <Route path="/campaigns/:id/wiki/:entryId/history/compare" element={<WikiComparePage />} />
        <Route path="/campaigns/:id/wiki/:entryId/history/:versionId" element={<WikiVersionPage />} />
        <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<SheetPage />} />
        <Route path="/campaigns/:id/wiki/:entryId/sheet/level-up" element={<LevelUp />} />
        <Route path="/campaigns/:id/wiki/:entryId" element={<WikiArticlePage />} />
        {/* An article's Talk tab (WIKI-4, T8(a)), beside its edit and draft. */}
        <Route path="/campaigns/:id/wiki/:entryId/talk" element={<ArticleTalk />} />
        {/* Discussions (CAMP-19, CAMP-20, lane 7): the board, starting a
            thread, and a thread. `new` is a static segment, so it outranks a
            thread's id. */}
        <Route path="/campaigns/:id/discussions" element={<DiscussionsBoard />} />
        <Route path="/campaigns/:id/discussions/new" element={<NewThread />} />
        <Route path="/campaigns/:id/discussions/:threadId" element={<DiscussionThread />} />
        {/* `/admin` also answers `?tab=x`, redirecting to its section — R1-8
            published those addresses, and paths are contracts (build plan
            §2.4). `AdminIndex` reads the query itself, the same way legacy
            `Admin.jsx` used to read it to pick a tab. */}
        <Route path="/admin" element={<AdminIndex />} />
        <Route path="/admin/about" element={<AdminAbout />} />
        <Route path="/admin/users" element={<AdminUsers />} />
        <Route path="/admin/campaigns" element={<AdminCampaigns />} />
        <Route path="/admin/recording" element={<AdminRecording />} />
        <Route path="/admin/files" element={<AdminFiles />} />
        <Route path="/admin/backup" element={<AdminBackup />} />
        <Route path="/admin/packs" element={<AdminPacks />} />
        <Route path="/admin/packs/:packId/browse" element={<AdminPackBrowse />} />
        <Route path="/admin/notices" element={<AdminNotices />} />
        <Route path="/admin/ai" element={<AdminAi />} />
        <Route path="/admin/usage" element={<AdminUsage />} />
        <Route path="/admin/discord" element={<AdminDiscord />} />
        <Route path="/admin/email" element={<AdminEmail />} />
        <Route path="/admin/health" element={<AdminHealth />} />
        <Route path="/admin/audit" element={<AdminAudit />} />
        <Route path="/admin/import" element={<AdminImport />} />
        <Route path="/admin/plans" element={<AdminPlans />} />
      </Route>
    </Route>

    <Route
      path="/design"
      element={
        <DesignAccess>
          <DesignReference />
        </DesignAccess>
      }
    />

    {/* Catch-all: an address that does not exist says so (PUB-7, `SH-009`).
        It used to be `<Navigate to="/dashboard">`, which made a mistyped link
        and a dead session look identical — both bounced through Home to the
        sign-in page. Outside AuthGuard on purpose: a signed-in person who
        mistypes reads the same page rather than being silently redirected. */}
    <Route path="*" element={<NotFound />} />
  </Route>
  </>
);

// Created once, at module scope, and deliberately not in React state: a data
// router starts listening to history the moment it is created, so building one
// per render (or per StrictMode double-invoke) leaves orphans subscribed to the
// same history. React Router says as much in `createBrowserRouter`'s own docs.
const router = createBrowserRouter(routes);

export default function App() {
  return (
    <ThemeProvider>
      <RouterProvider router={router} />
    </ThemeProvider>
  );
}
