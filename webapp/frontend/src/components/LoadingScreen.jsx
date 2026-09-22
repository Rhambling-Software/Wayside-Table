/**
 * A whole screen that is only a wait (PUB-7; `SH-011`, `SH-030`, `SH-013`).
 *
 * Shared by `AuthGuard`, while the session check is in flight, and by App's
 * route Suspense boundary, while a lazily-loaded page chunk downloads, so
 * both show the same thing rather than two different spinners.
 *
 * **It stays plain.** D65 gives the world's voice to the full-page *stops* and
 * to nothing else: a stop is somewhere a reader has arrived and has to decide
 * what to do, and a themed line earns its place there. A wait is a moment, it
 * is about to be replaced by the page, and a joke on a spinner is a joke every
 * single time the app is opened.
 *
 * What it says is the one thing worth knowing, which is *which* wait this is —
 * "Loading…" is a page on its way, "Signing you in…" is the session probe. It
 * is the kit's `Busy`, so it is announced once, politely, rather than read out
 * again every second.
 *
 * No footer, deliberately (`PublicPage`'s own `footer={false}`): a list of
 * doors under a spinner is furniture on a screen nobody is reading.
 */

import { Busy } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";

export default function LoadingScreen({ children = "Loading…" }) {
  return (
    <PublicPage footer={false}>
      <Busy>{children}</Busy>
    </PublicPage>
  );
}
