/**
 * PublicPage — the frame the twelve public pages share (lane 2, #728).
 *
 * Not `AppFrame`. A signed-out visitor has no campaigns to list, nothing
 * waiting on them and no session in progress, so there is no Contents, no
 * bell, no search box and no live bar to draw. What is left is the three
 * things every one of PUB-1 to PUB-12 has:
 *
 *   the head    the wordmark, or a breadcrumb — either way a link home (D109)
 *   the body    the page, in a card at reading width
 *   the footer  the version, and the doors that are nowhere else
 *
 *   <PublicPage head="Sign in">…</PublicPage>          Wayside Table › Sign in
 *   <PublicPage>…</PublicPage>                         the wordmark
 *   <PublicPage head={<header className="pnav">…} wide>  the front door
 *
 * **The word-heavy pages** — Help's guides, Privacy, Licences & notices and
 * Accessibility — say `onThisPage` (D110). Their card reads at the long
 * measure, and on a big screen "On this page" stands beside it, built from
 * the page's own `h2`s. `strip` is a bar under the head and over the body and
 * any side column: Help's list of guides.
 *
 * `footer={false}` is for the screens that are only a wait — the session
 * probe on PUB-1 (SH-074) — where a list of links under a spinner is
 * furniture.
 *
 * **Links.** Everything here and in the pages inside it draws a real
 * `<a href>`, and the frame hands an in-app one to the router, exactly as
 * `AppFrame` does for the chrome (`useChromeLinks`). The hook leaves the
 * Book's `<main>` alone; out here there is no Book, so it routes the whole
 * card — which is what these pages want, since they are all links to other
 * pages of the app. A link that must be a real navigation says so with
 * `rel="external"`: `/auth/login` is the server's, not a route.
 *
 * **`PublicFrame` is the same card with no router in it** (PUB-7, `SH-012`).
 * There is exactly one screen that needs that: the crash page, which is
 * rendered by the boundary around `<App />` in `main.jsx` and therefore
 * *above* `RouterProvider` — a `useNavigate` up there throws, and throwing
 * inside the screen that catches a throw is a loop. It is not a lesser frame:
 * every link in it is a real `<a href>` either way, and after a crash a real
 * navigation is the better of the two anyway, because it starts the app
 * again rather than routing inside a broken one.
 */

import { useContext, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { Columns, Footer, OnThisPage, cx } from "../ui/index.js";
import { AuthContext } from "../hooks/authContext.js";
import { fetchMeta } from "../api/meta.js";
import { useChromeLinks } from "./useChromeLinks.js";
import { useRouteFocus } from "./useRouteFocus.js";
import { PUBLIC_LINKS } from "./publicLinks.js";
import "./PublicPage.css";

/**
 * What this instance is running, for the footer.
 *
 * Asked without the session and without the 401 handler: this is a page for
 * people who have no session, and a public page is never a reason to send
 * anybody to a sign-in screen. A failure means the footer has no version on
 * it, which is what `AppFrame` does with the same call.
 */
function useVersion(on) {
  const [version, setVersion] = useState(null);
  useEffect(() => {
    if (!on) return undefined;
    const ctrl = new AbortController();
    fetchMeta({ signal: ctrl.signal, auth: false, handleUnauthorized: false })
      .then((d) => setVersion(d?.version ?? null))
      .catch(() => {});
    return () => ctrl.abort();
  }, [on]);
  return version;
}

/**
 * Where the wordmark leads (R1-4, D109): Home for somebody signed in, the
 * front door for anybody else.
 *
 * Read from the context rather than through `useAuth`, which throws outside a
 * provider — and `PublicFrame` is drawn by the crash screen, above every
 * provider there is. No provider is nobody signed in, and the front door is
 * the right answer then too.
 */
function useHome() {
  const auth = useContext(AuthContext);
  return auth?.user ? "/dashboard" : "/";
}

/**
 * The wordmark, and on every public page a link home (D109).
 *
 * It was a link only on shared analytics and in the crumb heads, so the pages
 * with the plain wordmark — Accessibility, Privacy, Licences & notices, the
 * invitation, the stops — had no way back into Wayside Table at all but the
 * browser's own button. The name says where it goes, since two words of a
 * logo do not.
 */
export function Wordmark({ className = "pbrand" }) {
  const home = useHome();
  return (
    <a className={className} href={home} aria-label="Wayside Table, home">
      Wayside <b>Table</b>
    </a>
  );
}

function Head({ head }) {
  const home = useHome();
  if (head === "brand") return <Wordmark />;
  // A crumb label: "Wayside Table › Sign in", with the wordmark as the way back
  // (D62, D109). Read the same way the app bar's breadcrumb is.
  if (typeof head === "string") {
    return (
      <nav className="pcrumb" aria-label="Breadcrumb">
        <a href={home} aria-label="Wayside Table, home">
          <b>Wayside Table</b>
        </a>
        <span aria-hidden="true">›</span>
        <span aria-current="page">{head}</span>
      </nav>
    );
  }
  return head;
}

export function PublicFrame({
  head = "brand",
  wide = false,
  footer = true,
  className,
  bodyRef,
  mainRef,
  strip,
  onThisPage = false,
  children,
}) {
  const version = useVersion(footer);
  const own = useRef(null);
  // `PublicPage` passes its own so it can move focus into it on a navigation;
  // the crash page has no router to do that with and keeps this one.
  const main = mainRef ?? own;

  return (
    <div className="qb pubpage" ref={bodyRef}>
      <div className={cx("pub", wide && "pub--wide", onThisPage && "pub--read", className)}>
        <Head head={head} />
        {strip}
        {onThisPage ? (
          <Columns side={<OnThisPage of={main} />} sideWhen="beside">
            <main className="pub__body" ref={main} tabIndex={-1}>
              {children}
            </main>
          </Columns>
        ) : (
          <main className="pub__body" ref={main} tabIndex={-1}>
            {children}
          </main>
        )}
        {footer && <Footer className="pfoot" version={version} links={PUBLIC_LINKS} />}
      </div>
    </div>
  );
}

export function PublicPage(props) {
  const navigate = useNavigate();
  const ref = useRef(null);
  useChromeLinks(ref, navigate);
  const main = useRef(null);
  const { pathname, hash, key } = useLocation();
  // A public page is a page like any other: following a link to one moves
  // focus to its heading, so a screen reader hears where it is (#367).
  useRouteFocus(main, pathname, hash, { arrived: key !== "default" });

  return <PublicFrame {...props} bodyRef={ref} mainRef={main} />;
}
