/*
 * The design system's faces, self-hosted from @fontsource (the CSP's
 * `font-src 'self'` allows nothing else). Imported by `main.jsx` ahead of
 * `index.css`.
 *
 * ## Why these are imported from JavaScript, not `@import`ed from CSS (#891)
 *
 * They were `@import`s at the top of `src/ui/index.css`, and no production
 * build ever shipped a font file. Vite inlines a stylesheet's `@import`s
 * before the PostCSS plugins run, and each inlined rule remembers the file it
 * came from, which is what Vite later resolves a relative `url()` against. But
 * `@tailwindcss/postcss` rebuilds the whole tree, and every node it hands back
 * is stamped as coming from `src/index.css`. So fontsource's
 * `url(./files/figtree-latin-wght-normal.woff2)` was resolved against `src/`,
 * found nothing, and Vite, which only warns about an unresolved `url()`, left
 * it as written. In the browser each font request got nginx's SPA fallback,
 * `index.html`, and the app rendered in the fallback sans-serif.
 *
 * Imported from here, each fontsource stylesheet is a CSS module of its own.
 * Tailwind has nothing to do in it (no `@import`, `@theme` or `@apply`) and
 * leaves it alone, so Vite resolves the `url()`s against the real file in
 * `node_modules`, emits the fonts into `dist/assets` with hashed names, and
 * rewrites the references to match. `scripts/check-dist-urls.mjs`, run by
 * `npm run build`, fails the build if a `url()` ever dangles again.
 *
 * Order does not matter for `@font-face`, so being a separate stylesheet costs
 * the cascade nothing. Do not move these back into a stylesheet that Tailwind
 * processes.
 */
import "@fontsource-variable/figtree";
import "@fontsource-variable/unbounded";
import "@fontsource/alegreya/700.css";
