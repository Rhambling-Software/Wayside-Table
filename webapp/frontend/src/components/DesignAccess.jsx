import { lazy } from "react";
import { useAuth } from "../hooks/useAuth.jsx";
import LoadingScreen from "./LoadingScreen.jsx";

const NotFound = lazy(() => import("../pages/NotFound.jsx"));

/**
 * Guards `/design`, the design system's reference page.
 *
 * Development builds leave it open to anyone. In a production build only a
 * signed-in server administrator sees it; a signed-out visitor and a
 * non-admin get the same "not found" page as any unknown address, so nothing
 * hints that the page exists. `open` is the dev-build flag, a prop so a test
 * can pass it (`import.meta.env.DEV` is fixed at compile time).
 */
export default function DesignAccess({ children, open = import.meta.env.DEV }) {
  const { user, loading } = useAuth();

  if (open) return children;
  if (loading) return <LoadingScreen>Signing you in…</LoadingScreen>;
  if (!user?.is_admin) return <NotFound />;
  return children;
}
