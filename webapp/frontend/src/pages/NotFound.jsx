/**
 * There is no such place on the map — a real 404 (PUB-7; `SH-009`, `IS-393`).
 *
 * Until this page the catch-all route was `<Navigate to="/dashboard">`, which
 * is the whole of `SH-009`: a mistyped address and being signed out looked
 * identical, because both bounced through Home to the sign-in page. Whoever
 * followed an old link was told, in effect, that they were not logged in.
 *
 * So the address that does not exist now says so, and it says so to
 * **everybody** — this route is outside `AuthGuard`, so a signed-in person who
 * mistypes reads it as well, where before they were silently bounced to Home
 * and left to wonder what had happened to the link they followed.
 *
 * D65: a full-page stop opens in the world's voice and then says the plain
 * thing, with the way out. The voice and the plain line are the drawing's.
 *
 * **The way out is not the same for everybody**, and that is the point rather
 * than a flourish. The drawing has one still and its button says *Go to Home*,
 * which is right for the reader it was drawn for. For somebody with no
 * session, Home is `/dashboard`, and `/dashboard` is exactly the bounce to a
 * sign-in page this page exists to stop happening — one click later. A
 * stranger who followed a dead link gets the front door instead, which is a
 * place they can actually use.
 *
 * Which of the two it is depends on the `/api/me` probe, so the actions wait
 * for it. A page whose first paint offers the wrong door and then changes its
 * mind is worse than a page whose one action arrives a moment after its words;
 * the words are the part that matters and they are there immediately.
 */

import { Button, Stop } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { FRONT_DOOR, HELP, HOME, pageTitle } from "../vocabulary.js";

export const LOST_VOICE = "There is no such place on the map.";
export const LOST_TEXT = "The link may be old, or mistyped. Nothing has gone wrong.";
const NOT_FOUND = "Not found";

export default function NotFound() {
  const { user, loading } = useAuth();
  useDocumentTitle(pageTitle(NOT_FOUND));

  return (
    <PublicPage>
      <Stop
        voice={LOST_VOICE}
        plain={LOST_TEXT}
        actions={
          loading ? null : (
            <>
              {user ? (
                <Button variant="primary" href="/dashboard">
                  Go to {HOME}
                </Button>
              ) : (
                <Button variant="primary" href="/">
                  {FRONT_DOOR}
                </Button>
              )}
              <Button variant="ghost" href="/help">
                {HELP}
              </Button>
            </>
          )
        }
      />
    </PublicPage>
  );
}
