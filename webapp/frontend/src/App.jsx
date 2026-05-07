import { BrowserRouter, Routes, Route, Navigate, useParams } from "react-router-dom";
import { AuthProvider } from "./hooks/useAuth.jsx";
import { ThemeProvider } from "./hooks/useTheme.jsx";
import AuthGuard from "./components/AuthGuard.jsx";
import Login from "./pages/Login.jsx";
import AuthError from "./pages/AuthError.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import CampaignDetail from "./pages/CampaignDetail.jsx";
import SessionDetail from "./pages/SessionDetail.jsx";
import RecordingDashboard from "./pages/RecordingDashboard.jsx";
import Profile from "./pages/Profile.jsx";
import Admin from "./pages/Admin.jsx";
import CampaignNotes from "./pages/CampaignNotes.jsx";
import CampaignAnalytics from "./pages/CampaignAnalytics.jsx";
import WikiArticle from "./pages/WikiArticle.jsx";
import WikiNewEntry from "./pages/WikiNewEntry.jsx";
import CampaignStoryline from "./pages/CampaignStoryline.jsx";
import WikiProposals from "./pages/WikiProposals.jsx";
import WikiDraftReview from "./pages/WikiDraftReview.jsx";
import PublicAnalytics from "./pages/PublicAnalytics.jsx";
import CampaignPlanning from "./pages/CampaignPlanning.jsx";

function LegacyWikiRedirect() {
  const { id } = useParams();
  return <Navigate to={`/campaigns/${id}/wiki`} replace />;
}

export default function App() {
  return (
    <ThemeProvider>
    <BrowserRouter>
      <AuthProvider>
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
      </AuthProvider>
    </BrowserRouter>
    </ThemeProvider>
  );
}
