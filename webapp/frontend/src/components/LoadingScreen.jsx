/**
 * Full-viewport loading state.
 *
 * Shared by AuthGuard (while the session check is in flight) and App's route
 * Suspense boundary (while a lazily-loaded page chunk downloads), so both show
 * the same thing rather than two different spinners.
 */
export default function LoadingScreen() {
  return (
    <div className="flex h-screen items-center justify-center">
      <p className="text-gray-600 dark:text-gray-400">Loading…</p>
    </div>
  );
}
