import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react({ jsxRuntime: "automatic" }),
    VitePWA({
      // prompt, not autoUpdate (D13, lane 10 PR 7b, #736): a waiting service
      // worker now sits until `src/pwaUpdate.js`'s Reload button calls
      // `updateServiceWorker(true)`, instead of skipping waiting and
      // reloading on its own underneath whoever is mid-form. #108's original
      // worry — a route-split chunk 404ing because a tab was left open across
      // a deploy — is unaffected by this switch: it is `newVersion.js`'s
      // `vite:preloadError` handler that guards against that, one layer up
      // from the service worker, and it does not care which `registerType`
      // is in use. See `pwaUpdate.js`'s module docstring for the full story.
      registerType: "prompt",
      injectRegister: "auto",
      includeAssets: ["favicon.png", "apple-touch-icon.png"],
      manifest: {
        name: "Quest Board",
        short_name: "Quest Board",
        description:
          "Session scheduling for tabletop RPG groups — vote on times, get reminders, keep the campaign wiki.",
        start_url: "/dashboard",
        scope: "/",
        display: "standalone",
        // No `orientation` (headline 13, lane 10 survey): locking to portrait
        // would pin an installed Table mode sideways on an Android tablet.
        // Matches the dark app chrome. The light-mode counterpart is declared
        // via the media-scoped <meta name="theme-color"> in index.html, which
        // browsers prefer over this value for the UI chrome.
        theme_color: "#111827",
        background_color: "#111827",
        icons: [
          { src: "/pwa-192x192.png", sizes: "192x192", type: "image/png", purpose: "any" },
          { src: "/pwa-512x512.png", sizes: "512x512", type: "image/png", purpose: "any" },
          // Maskable art must keep its content inside the inner 80% safe zone,
          // or launchers crop the monogram when they apply their own shape.
          { src: "/pwa-maskable-512x512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      workbox: {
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
      },
      devOptions: {
        // Keep the service worker out of `vite dev`; it only confuses HMR.
        enabled: false,
      },
    }),
  ],
  build: {
    // Never inline a font as a data: URI. Vite inlines any asset under 4 KiB,
    // and one fontsource subset (Unbounded's cyrillic-ext, 1.8 KB) is that
    // small; the CSP's `font-src 'self'` blocks a data: font, so it would be
    // refused the moment a page needed it. Other assets keep the default.
    // scripts/check-dist-urls.mjs fails the build on an inlined font (#891).
    assetsInlineLimit: (filePath) => (/\.(woff2?|ttf|otf|eot)$/i.test(filePath) ? false : undefined),
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.js",
    // Only the unit suite. Without this, vitest's default glob also collects
    // `e2e/*.spec.js` — the Playwright journeys (#726), which live under this
    // directory because that is where their dependencies are declared, and
    // which cannot run under vitest at all. They are run by
    // `scripts/journeys.sh` against a real stack; `npm test` is the jsdom
    // suite, and saying so here is what keeps the two from colliding.
    include: ["src/**/*.{test,spec}.{js,jsx}"],
    // Headroom for heavy page renders under loaded CI runners. The suite grew
    // with the GM Workbench tests, and the 5s default intermittently timed out
    // slow pages (e.g. Profile) that pass comfortably in isolation.
    testTimeout: 15000,
  },
  server: {
    port: 5173,
    allowedHosts: process.env.VITE_ALLOWED_HOSTS
      ? process.env.VITE_ALLOWED_HOSTS.split(",").map((h) => h.trim())
      : [],
    proxy: {
      // Proxy API requests and concrete backend auth endpoints in development.
      // Keep frontend routes like /auth-error in the SPA instead of sending
      // them to FastAPI.
      "/api": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
      "/public": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
      "^/auth/(login|callback|logout|link)": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
    },
  },
});
