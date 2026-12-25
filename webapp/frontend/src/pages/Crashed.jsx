/**
 * The two crash screens (PUB-7; `SH-010`, `SH-012`, `IS-393`).
 *
 * A page in `src/pages/` with no route of its own, because it is not reached
 * by an address: it is what the two error boundaries draw. There are two of
 * them (#464) and they catch at different depths —
 *
 *   `RouteError` in App.jsx      a route's render threw; the router caught it
 *                                first, before any class boundary above it
 *   `ErrorBoundary` in main.jsx  something above the router threw, so the app
 *                                never started
 *
 * — and both land here, because which of the two caught it is the app's
 * business and not the reader's. What differs is only what is true: a page
 * that could not be *shown*, against an app that could not *start*, and
 * therefore what "try again" can mean. That is the `boot` prop, and it is the
 * whole of the difference.
 *
 * D65 gives both the same shape: the world's voice, then the plain fact, then
 * the way out. The drawing's words, unchanged. Two of them are worth reading
 * twice, because they are the only reassurance the screen can offer and they
 * are true: *Nothing you were doing is lost; it is still on the server.* This
 * app writes through to the backend; a render that fell over has destroyed
 * nothing.
 *
 * **The detail stays behind a fold** (the owner's review of PUB-7). The first
 * line is what a reader needs and a stack trace is what whoever they report it
 * to needs, and putting the second above the first has told a great many
 * people that their data is gone when it is not. `Stop`'s `said` is a
 * `<details>`, so it is one element, keyboard-reachable, and shut.
 *
 * The drawing draws the boot crash with nothing behind its fold, and this does
 * not: an error caught up there still has a message, and it is the only
 * diagnostic a self-hoster gets for a Wayside Table that will not start. The
 * fold is drawn when there is something in it, on both screens, which is the
 * rule the still is an instance of rather than an exception to it.
 *
 * It draws in `PublicFrame`, not `PublicPage`: the boot boundary is above
 * `RouterProvider`, where a router hook throws. See `shell/PublicPage.jsx`.
 */

import { Button, Stop } from "../ui/index.js";
import { PublicFrame } from "../shell/PublicPage.jsx";
import { HOME } from "../vocabulary.js";

const WORDS = {
  page: {
    voice: "The page tripped over its own feet.",
    plain: "It could not be shown. Nothing you were doing is lost; it is still on the server.",
    again: "Reload the page",
  },
  boot: {
    voice: "Wayside Table did not make it through the door.",
    plain: "It could not start. Nothing you were doing is lost; it is still on the server.",
    again: "Try again",
  },
};

export function Crashed({ boot = false, said = null, onRetry }) {
  const words = boot ? WORDS.boot : WORDS.page;

  return (
    <PublicFrame>
      <Stop
        voice={words.voice}
        plain={words.plain}
        said={said}
        actions={
          <>
            <Button variant="primary" onClick={onRetry}>
              {words.again}
            </Button>
            {/* A real navigation, and the only kind available above the
                router. It is also the right kind here: a crashed app should
                be started again, not routed inside. */}
            <Button variant="ghost" href="/dashboard">
              Go to {HOME}
            </Button>
          </>
        }
      />
    </PublicFrame>
  );
}
