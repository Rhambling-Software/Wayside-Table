// Build guard (#891): every `url()` in the built CSS must point at a file that
// is actually in `dist/`.
//
// Vite does not fail a build over a `url()` it cannot resolve. It prints
// "... didn't resolve at build time, it will remain unchanged to be resolved
// at runtime" and ships the reference as written. At runtime nginx then
// answered every one of those font requests with the SPA's index.html, and
// the whole app rendered in the fallback sans-serif for months without a red
// build anywhere. This turns that warning into a failure.
//
// A `data:` URI is fine unless it is a font (`font-src 'self'` refuses it).
// Anything else must be a file under dist/: a root-relative path (`/assets/x.woff2`) resolves against dist/, and a
// relative one (`./files/x.woff2`) against the stylesheet's own directory,
// the way a browser would. A remote URL fails too, since the CSP's
// `font-src 'self'` means the fonts, at least, must be self-hosted.
//
// Usage (from webapp/frontend, after `vite build`):
//   node scripts/check-dist-urls.mjs [distDir]
// `npm run build` runs it, so CI's build step and the frontend-builder stage
// of the Dockerfile both fail on a dangling reference.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";

const dist = resolve(process.argv[2] ?? "dist");

if (!existsSync(dist) || !statSync(dist).isDirectory()) {
  console.error(`check-dist-urls: ${dist} is not a directory; run \`vite build\` first.`);
  process.exit(1);
}

function* cssFiles(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* cssFiles(path);
    else if (entry.name.endsWith(".css")) yield path;
  }
}

// url( "a" ) / url('a') / url(a). Comments are stripped first, so a url() in
// a licence banner does not count.
const URL_RE = /url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"'\s]*))\s*\)/g;
const COMMENT_RE = /\/\*[\s\S]*?\*\//g;

const problems = [];
let checked = 0;
let sheets = 0;

for (const file of cssFiles(dist)) {
  sheets += 1;
  const css = readFileSync(file, "utf8").replace(COMMENT_RE, "");
  const where = relative(dist, file).split(sep).join("/");
  for (const match of css.matchAll(URL_RE)) {
    const raw = (match[1] ?? match[2] ?? match[3] ?? "").trim();
    if (raw === "" || raw.startsWith("#")) continue;
    checked += 1;
    if (raw.startsWith("data:")) {
      // An inlined image is let through here, and it is Leaflet's, which is
      // never drawn (a layers control and a default marker the map does not
      // use), so `img-src 'self'` (#1138) does not break it. An inlined font
      // is not fine: `font-src 'self'` blocks it. vite.config.js keeps fonts out of
      // `build.assetsInlineLimit`; this is what notices if that ever changes.
      if (/^data:(font\/|application\/(x-)?font)/i.test(raw)) {
        problems.push(`${where}: url(${raw.slice(0, 40)}...) inlines a font, which font-src 'self' blocks`);
      }
      continue;
    }
    if (/^[a-z][a-z0-9+.-]*:/i.test(raw) || raw.startsWith("//")) {
      problems.push(`${where}: url(${raw}) is not self-hosted`);
      continue;
    }
    const path = decodeURI(raw.split(/[?#]/)[0]);
    const target = path.startsWith("/") ? join(dist, path) : resolve(dirname(file), path);
    const inside = target === dist || target.startsWith(dist + sep);
    if (!inside || !existsSync(target) || !statSync(target).isFile()) {
      problems.push(`${where}: url(${raw}) does not resolve to a file in dist/`);
    }
  }
}

if (sheets === 0) {
  console.error(`check-dist-urls: no .css files under ${dist}; the build produced no stylesheet.`);
  process.exit(1);
}

if (problems.length) {
  const unique = [...new Set(problems)];
  console.error(`check-dist-urls: ${unique.length} bad url() reference(s) in the built CSS:`);
  for (const p of unique) console.error(`  ${p}`);
  console.error(
    "Vite leaves a url() it cannot resolve unchanged, and nginx answers it with a 404. " +
      "Fix the import so Vite can resolve and emit the asset (see src/ui/fonts.js).",
  );
  process.exit(1);
}

console.log(`check-dist-urls: ${checked} url() reference(s) in ${sheets} stylesheet(s), all resolve in dist/.`);
