/**
 * Sign-in failed (PUB-2; SH-078 to SH-080, IS-393).
 *
 * Where the OIDC flow lands when it does not work — a bad state, a provider
 * error, an invite code that no longer opens anything. The backend redirects
 * here with `?message=…` so that what the provider actually said is what is
 * read, rather than raw JSON.
 *
 * D65: a full-page stop opens in the world's voice and then says the plain
 * thing, with one way out. That rule is the library's `Stop`; this page is
 * the words and the way back.
 */

import { useSearchParams } from "react-router";
import { Button, Stop } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";

/* Said when the provider said nothing we were given. "We were not told what"
   is the honest version: the flow failed somewhere neither side narrated. */
const NO_REASON =
  "Something went wrong on the way in, and we were not told what. Try again; if it keeps " +
  "happening, tell whoever runs this server.";

export default function AuthError() {
  const [params] = useSearchParams();
  const message = params.get("message");

  return (
    <PublicPage>
      <Stop
        voice="The gate stayed shut."
        plain={message || NO_REASON}
        actions={
          <Button variant="primary" href="/login">
            Back to sign in
          </Button>
        }
      />
    </PublicPage>
  );
}
