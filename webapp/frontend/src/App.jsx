import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, Outlet, useParams } from "react-router";
import { AuthProvider } from "./hooks/useAuth.jsx";
import { ThemeProvider } from "./hooks/useTheme.jsx";
import { CampaignProvider } from "./components/CampaignContext.jsx";
import AuthGuard from "./components/AuthGuard.jsx";
import LoadingScreen from "./components/LoadingScreen.jsx";
import NavBar from "./components/NavBar.jsx";

// Login stays eager (#105). It is small, and it is the landing point for every
// logged-out visitor: AuthGuard bounces them here right after the /api/me probe
// resolves, so lazily loading it would put a second chunk round-trip — and a
// fallback flash — on the most common cold-start path. Every other page is
// route-split, so the entry chunk no longer carries the admin panel and the
// markdown toolchain for a player just opening the dashboard.
import Login from "./pages/Login.jsx";

const AuthError = lazy(() => import("./pages/AuthError.jsx"));
const Dashboard = lazy(() => import("./pages/Dashboard.jsx"));
const CampaignDetail = lazy(() => import("./pages/CampaignDetail.jsx"));
const SessionDetail = lazy(() => import("./pages/SessionDetail.jsx"));
const Profile = lazy(() => import("./pages/Profile.jsx"));
const Admin = lazy(() => import("./pages/Admin.jsx"));
const CampaignAnalytics = lazy(() => import("./pages/CampaignAnalytics.jsx"));
// One of the two react-markdown consumers (HelpPage is the other); splitting
// them keeps micromark/mdast out of the entry chunk.
const WikiArticle = lazy(() => import("./pages/WikiArticle.jsx"));
const WikiNewEntry = lazy(() => import("./pages/WikiNewEntry.jsx"));
const CampaignStoryline = lazy(() => import("./pages/CampaignStoryline.jsx"));
const WikiProposals = lazy(() => import("./pages/WikiProposals.jsx"));
const WikiDraftReview = lazy(() => import("./pages/WikiDraftReview.jsx"));
const PublicAnalytics = lazy(() => import("./pages/PublicAnalytics.jsx"));
const JoinCampaign = lazy(() => import("./pages/JoinCampaign.jsx"));
// The second consumer of react-markdown, and lazy for the same reason
// WikiArticle is: the guides are read once, and the markdown toolchain should
// not ride along in the entry chunk for everyone else.
const HelpPage = lazy(() => import("./pages/HelpPage.jsx"));
const CampaignPlanning = lazy(() => import("./pages/CampaignPlanning.jsx"));
const CampaignHighlights = lazy(() => import("./pages/CampaignHighlights.jsx"));
const SessionShelf = lazy(() => import("./pages/SessionShelf.jsx"));
const SessionTable = lazy(() => import("./pages/SessionTable.jsx"));

function LegacyWikiRedirect() {
  const { id } = useParams();
  return <Navigate to={`/campaigns/${id}/wiki`} replace />;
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
 * The authenticated app shell (#378): one nav bar above every signed-in page,
 * rather than a copy of the user cluster pasted into each page header. It is a
 * layout route, so it survives navigation — which is why the bar can hold the
 * campaign list in state and fetch it once per app load.
 *
 * It also owns the viewport height for every page below it, so pages render
 * their own content and let the shell fill the screen.
 */
function AppLayout() {
  return (
    <div className="flex min-h-screen flex-col bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <NavBar />
      <div className="flex flex-1 flex-col">
        <Outlet />
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
    <BrowserRouter>
      <AuthProvider>
        <CampaignProvider>
        {/* One boundary around the whole route table: a page chunk is only
            fetched when its route is matched, and AuthGuard still gates
            protected routes before their chunk is requested. */}
        <Suspense fallback={<LoadingScreen />}>
        <Routes>
          {/* Public */}
          <Route path="/login" element={<Login />} />
          <Route path="/auth-error" element={<AuthError />} />
          <Route path="/analytics/share/:token" element={<PublicAnalytics />} />
          {/* Invite links (#387). Public, and outside the shell: whoever opens
              one most likely has no account yet, and AuthGuard would bounce
              them to a login page that never says what they were invited to. */}
          <Route path="/join/:code" element={<JoinCampaign />} />
          {/* The end-user guides (#390). Public: a player reads "Joining a
              campaign" before they have an account, and the login page links
              to both. */}
          <Route path="/help" element={<HelpPage />} />
          <Route path="/help/:guide" element={<HelpPage />} />

          {/* Legacy URLs — outside the shell so no chrome paints for a route
              that immediately redirects. */}
          <Route path="/campaigns/:id/lore" element={<LegacyWikiRedirect />} />
          <Route path="/campaigns/:id/wiki/entries" element={<LegacyWikiRedirect />} />
          <Route path="/sessions/:id/recording" element={<LegacyRecordingRedirect />} />

          {/* Protected: one AuthGuard and one nav bar for the whole signed-in
              app. */}
          <Route
            element={
              <AuthGuard>
                <AppLayout />
              </AuthGuard>
            }
          >
            <Route path="/dashboard" element={<Dashboard />} />
            <Route path="/campaigns/:id" element={<CampaignDetail />} />
            <Route path="/sessions/:id" element={<SessionDetail />} />
            <Route path="/sessions/:id/shelf" element={<SessionShelf />} />
            {/* The players' side of the shelf — any campaign member, not just
                the GM, so this is the one session surface a player can open
                (#245). */}
            <Route path="/sessions/:id/table" element={<SessionTable />} />

            <Route path="/profile" element={<Profile />} />
            <Route path="/campaigns/:id/planning" element={<CampaignPlanning />} />
            <Route path="/campaigns/:id/highlights" element={<CampaignHighlights />} />
            <Route path="/campaigns/:id/analytics" element={<CampaignAnalytics />} />
            <Route path="/campaigns/:id/wiki" element={<CampaignStoryline />} />
            <Route path="/campaigns/:id/wiki/proposals" element={<WikiProposals />} />
            <Route path="/campaigns/:id/wiki/new" element={<WikiNewEntry />} />
            <Route path="/campaigns/:id/wiki/:entryId/edit" element={<WikiArticle mode="edit" />} />
            <Route path="/campaigns/:id/wiki/:entryId/draft" element={<WikiDraftReview />} />
            <Route path="/campaigns/:id/wiki/:entryId" element={<WikiArticle />} />
            <Route path="/admin" element={<Admin />} />
          </Route>

          {/* Catch-all: send authenticated users to dashboard, others to login */}
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
        </Suspense>
        </CampaignProvider>
      </AuthProvider>
    </BrowserRouter>
    </ThemeProvider>
  );
}
