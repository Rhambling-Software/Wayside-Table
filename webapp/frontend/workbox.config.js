/**
 * The service worker's rules, apart from `vite.config.js` so a test can read
 * them (#1763).
 */
export const workbox = {
  // Precache the whole build, including every route chunk from #105, so
  // lazily-loaded pages are cache-first and work offline once visited.
  globPatterns: ["**/*.{js,css,html,ico,png,svg,woff,woff2}"],
  // The route chunks make the precache manifest large; the default 2 MiB
  // cap would silently drop the biggest entries (e.g. the wiki's markdown
  // chunk) from the precache.
  maximumFileSizeToCacheInBytes: 4 * 1024 * 1024,
  // SPA navigations resolve to the cached app shell, so a hard refresh
  // while offline renders the real UI (and the app's own error states)
  // rather than the browser's offline page.
  navigateFallback: "/index.html",
  // ...but never hijack the backend. These must always hit the network.
  // `/feedback/` is a separate site the edge proxy serves under this
  // origin for the v4.4.0 design review (tools/feedback-site); without
  // this entry the worker answers its navigations with the app shell and
  // the router bounces them to the dashboard. Any non-app path served on
  // this hostname needs the same treatment: a calendar feed's address,
  // and a stored file's, opened in a tab (#1764).
  navigateFallbackDenylist: [/^\/api\//, /^\/auth\//, /^\/public\//, /^\/calendar\//, /^\/media\//, /^\/feedback(\/|$)/],
  cleanupOutdatedCaches: true,
  clientsClaim: true,
  // No `skipWaiting` (D13): baking it in would activate a new worker on
  // install regardless of `registerType`, which is exactly what
  // `"prompt"` exists to stop. The waiting worker now activates only
  // when `pwaUpdate.js`'s Reload button calls
  // `updateServiceWorker(true)`.
  runtimeCaching: [
    {
      // Authenticated JSON is NEVER cached. Not NetworkFirst with a short
      // TTL: any cached copy can still be served as though fresh once the
      // network drops, and for session-scoped data that means showing one
      // user's campaigns after a logout or an expiry. NetworkOnly is the
      // only strategy that cannot do that. Offline, these simply fail and
      // the app surfaces its normal error state.
      urlPattern: ({ url }) => url.pathname.startsWith("/api/"),
      handler: "NetworkOnly",
    },
    {
      // The OIDC flow and public share links must never be intercepted.
      urlPattern: ({ url }) =>
        url.pathname.startsWith("/auth/") || url.pathname.startsWith("/public/"),
      handler: "NetworkOnly",
    },
    {
      // The design-review feedback site under /feedback/ is not this app;
      // its pages and its API go straight to the network, uncached.
      urlPattern: ({ url }) => url.pathname === "/feedback" || url.pathname.startsWith("/feedback/"),
      handler: "NetworkOnly",
    },
  ],
};
