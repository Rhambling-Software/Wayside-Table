import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, useParams } from "react-router-dom";
import { AuthProvider } from "./hooks/useAuth.jsx";
import { ThemeProvider } from "./hooks/useTheme.jsx";
import AuthGuard from "./components/AuthGuard.jsx";
import LoadingScreen from "./components/LoadingScreen.jsx";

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
const RecordingDashboard = lazy(() => import("./pages/RecordingDashboard.jsx"));
const Profile = lazy(() => import("./pages/Profile.jsx"));
const Admin = lazy(() => import("./pages/Admin.jsx"));
const CampaignNotes = lazy(() => import("./pages/CampaignNotes.jsx"));
const CampaignAnalytics = lazy(() => import("./pages/CampaignAnalytics.jsx"));
// Sole consumer of react-markdown; splitting it keeps micromark/mdast out of
// the entry chunk.
const WikiArticle = lazy(() => import("./pages/WikiArticle.jsx"));
const WikiNewEntry = lazy(() => import("./pages/WikiNewEntry.jsx"));
const CampaignStoryline = lazy(() => import("./pages/CampaignStoryline.jsx"));
const WikiProposals = lazy(() => import("./pages/WikiProposals.jsx"));
const WikiDraftReview = lazy(() => import("./pages/WikiDraftReview.jsx"));
const PublicAnalytics = lazy(() => import("./pages/PublicAnalytics.jsx"));
const CampaignPlanning = lazy(() => import("./pages/CampaignPlanning.jsx"));
const CampaignHighlights = lazy(() => import("./pages/CampaignHighlights.jsx"));
const SessionShelf = lazy(() => import("./pages/SessionShelf.jsx"));
const SessionTable = lazy(() => import("./pages/SessionTable.jsx"));

function LegacyWikiRedirect() {
  const { id } = useParams();
  return <Navigate to={`/campaigns/${id}/wiki`} replace />;
}

export default function App() {
  return (
    <ThemeProvider>
    <BrowserRouter>
      <AuthProvider>
        {/* One boundary around the whole route table: a page chunk is only
            fetched when its route is matched, and AuthGuard still gates
            protected routes before their chunk is requested. */}
        <Suspense fallback={<LoadingScreen />}>
        <Routes>
          {/* Public */}
          <Route path="/login" element={<Login />} />
          <Route path="/auth-error" element={<AuthError />} />
          <Route path="/analytics/share/:token" element={<PublicAnalytics />} />

          {/* Protected */}
          <Route
            path="/dashboard"
            element={
              <AuthGuard>
                <Dashboard />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id"
            element={
              <AuthGuard>
                <CampaignDetail />
              </AuthGuard>
            }
          />
          <Route
            path="/sessions/:id"
            element={
              <AuthGuard>
                <SessionDetail />
              </AuthGuard>
            }
          />
          <Route
            path="/sessions/:id/recording"
            element={
              <AuthGuard>
                <RecordingDashboard />
              </AuthGuard>
            }
          />
          <Route
            path="/sessions/:id/shelf"
            element={
              <AuthGuard>
                <SessionShelf />
              </AuthGuard>
            }
          />
          {/* The players' side of the shelf — any campaign member, not just the
              GM, so this is the one session surface a player can open (#245). */}
          <Route
            path="/sessions/:id/table"
            element={
              <AuthGuard>
                <SessionTable />
              </AuthGuard>
            }
          />

          <Route
            path="/profile"
            element={
              <AuthGuard>
                <Profile />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/planning"
            element={
              <AuthGuard>
                <CampaignPlanning />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/notes"
            element={
              <AuthGuard>
                <CampaignNotes />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/highlights"
            element={
              <AuthGuard>
                <CampaignHighlights />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/analytics"
            element={
              <AuthGuard>
                <CampaignAnalytics />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/lore"
            element={<LegacyWikiRedirect />}
          />
          <Route
            path="/campaigns/:id/wiki"
            element={
              <AuthGuard>
                <CampaignStoryline />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/wiki/entries"
            element={<LegacyWikiRedirect />}
          />
          <Route
            path="/campaigns/:id/wiki/proposals"
            element={
              <AuthGuard>
                <WikiProposals />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/wiki/new"
            element={
              <AuthGuard>
                <WikiNewEntry />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/wiki/:entryId/edit"
            element={
              <AuthGuard>
                <WikiArticle mode="edit" />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/wiki/:entryId/draft"
            element={
              <AuthGuard>
                <WikiDraftReview />
              </AuthGuard>
            }
          />
          <Route
            path="/campaigns/:id/wiki/:entryId"
            element={
              <AuthGuard>
                <WikiArticle />
              </AuthGuard>
            }
          />
          <Route
            path="/admin"
            element={
              <AuthGuard>
                <Admin />
              </AuthGuard>
            }
          />

          {/* Catch-all: send authenticated users to dashboard, others to login */}
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
        </Suspense>
      </AuthProvider>
    </BrowserRouter>
    </ThemeProvider>
  );
}
