/**
 * The invitation — what a `/join/<code>` link lands on (PUB-3; #387, #643).
 *
 * The one page of Wayside Table a stranger meets first, so it is public and it
 * is outside the authenticated shell: the person most likely to open one of
 * these has no account yet, and bouncing them to a sign-in page that says only
 * "Wayside Table" tells them nothing about what they are being asked to join.
 * The campaign's name, its system, its size and the GM's name come from
 * `GET /api/invites/{code}` without a session — the code is the secret — and
 * the sign-in button carries a `next` that brings them straight back here.
 *
 * The states, all of which a real link reaches:
 *
 *   looking it up → it does not work → asked → already in it → signed out → join
 *
 * Four things here are decisions rather than layout:
 *
 * - **A dead link is a stop, not a failure** (D65, IS-393). It opens in the
 *   world's voice — *This invitation has run its course* — and then says the
 *   one plain line that covers all five reasons: unknown, revoked, expired,
 *   used up, or a campaign that is gone. There is no retry, because there is
 *   nothing to retry. Only the server's own 404 or 410 says that; a lookup
 *   that never got an answer says so and can be tried again (#1680). The line under it says *why* it says no more, which is
 *   the point of the state: without it the page looks evasive, and with it a
 *   reader knows the silence is protecting somebody rather than hiding a bug.
 * - **Where the campaign records, the invitation says so before anyone joins**
 *   (IS-196). The consent is standing and the table already has it; what was
 *   missing was that a newcomer found out afterwards. `records_sessions` is
 *   the server's answer and it is read defensively — an older backend simply
 *   does not draw the line.
 * - **"Asked to join" does not depend on the preview.** It is reached two
 *   ways: pressing Join here, or signing up through the link on an instance
 *   with `INVITE_CODE` set, where the callback redeems the invite itself and
 *   sends the player back with `?requested=1`. That second route is why the
 *   state stands on its own: when the player took the invite's last use, the
 *   preview now says the link is dead, and "the GM has been asked" is still
 *   the true answer.
 * - **Already a member is checked before the button is offered**, not only
 *   handled after a join, because the most common re-click of an invite link
 *   is by somebody who already used it, and "you are already in this, here it
 *   is" is the answer they want. The join's own `already_member` outcome folds
 *   into the same view, for the tab that raced another tab (SH-089).
 *
 * A link pasted into Join on Home takes this same path — the same
 * `POST /api/campaigns/join`, the same three outcomes — so what it says is the
 * same both ways (IS-357, D46).
 */

import { Fragment, useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Banner, Busy, Button, Icon, InlineError, Stop, useAsync } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { fetchInvite } from "../api/invites.js";
import { fetchCampaigns, joinCampaign } from "../api/campaigns.js";
import { HOME, pageTitle } from "../vocabulary.js";

/** "An invitation", the way the page's own eyebrow reads (`Head`, below). */
const AN_INVITATION = "An invitation";

/* ── The words ────────────────────────────────────────────────────────────── */

/** D65's stop for every dead link there is. One sentence, five reasons. */
export const DEAD_INVITE_VOICE = "This invitation no longer works.";
export const DEAD_INVITE_TEXT =
  "It may be used up, withdrawn, run out, or its campaign gone. " +
  "Ask whoever sent it for another.";
/** Why it says no more than that (D65's second half). */
const DEAD_INVITE_WHY =
  "Wayside Table doesn’t say which, so nobody can try codes to learn which ones are real.";

/** IS-196, and only where the campaign actually records. */
const RECORDS_TEXT =
  "This table records its sessions and keeps the summaries. Everyone who plays here " +
  "has said yes to that.";

/* ── Pieces ───────────────────────────────────────────────────────────────── */

/**
 * "Pathfinder 2e · 6 members · invited by Dana".
 *
 * Every part is drawn only when the server has one. `game_system` is null on a
 * campaign that has never set one and on any backend older than this lane, so
 * the line simply has one fewer part; the same is true of the GM's name, which
 * a campaign whose GM left can lack.
 */
function Meta({ invite }) {
  const parts = [];
  if (invite.game_system) parts.push(invite.game_system);
  if (Number.isFinite(invite.member_count)) {
    parts.push(`${invite.member_count} member${invite.member_count === 1 ? "" : "s"}`);
  }
  if (invite.gm_display_name) {
    parts.push(
      <>
        invited by <b>{invite.gm_display_name}</b>
      </>,
    );
  }
  if (parts.length === 0) return null;
  return (
    <p className="pub__lead">
      {parts.map((part, i) => (
        <Fragment key={i}>
          {i > 0 && " · "}
          {part}
        </Fragment>
      ))}
    </p>
  );
}

/** The eyebrow, the campaign's name, and the line about it. */
function Head({ name, invite }) {
  return (
    <>
      <span className="label">{AN_INVITATION}</span>
      <h1>{name}</h1>
      {invite && <Meta invite={invite} />}
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function JoinCampaign() {
  const { code } = useParams();
  const [searchParams] = useSearchParams();
  const { user, loading: authLoading } = useAuth();
  const navigate = useNavigate();

  const [invite, setInvite] = useState(null);
  // Which invite code the preview in hand describes. "Looking it up" is the
  // comparison against the code in the URL rather than a flag the fetch has to
  // raise as it starts — and an aborted read no longer lowers it, which used
  // to blank the page for a beat when the code changed (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const looking = loadedFor !== code;
  const [dead, setDead] = useState(false);
  // The lookup itself failed, which says nothing about the invitation (#1680).
  const [unchecked, setUnchecked] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [alreadyMember, setAlreadyMember] = useState(false);
  const [requested, setRequested] = useState(null);

  // Arrived back from a sign-up that already redeemed the invite (#643).
  const arrivedRequested = searchParams.get("requested") === "1" && Boolean(user);

  useEffect(() => {
    const controller = new AbortController();
    fetchInvite(code, { signal: controller.signal })
      .then((data) => {
        setInvite(data);
        setDead(false);
        setUnchecked(false);
        setLoadedFor(code);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        const gone = e.status === 404 || e.status === 410;
        setDead(gone);
        setUnchecked(!gone);
        setInvite(null);
        setLoadedFor(code);
      });
    return () => controller.abort();
  }, [code, attempt]);

  const checkAgain = () => {
    setLoadedFor(null);
    setAttempt((n) => n + 1);
  };

  // Membership is not part of the public preview — it would make the invite
  // code a way to ask "is this person in that campaign?". So it is answered
  // from the signed-in user's own campaign list, which the frame has usually
  // already fetched and the shared client de-dupes.
  useEffect(() => {
    if (!user || !invite) return undefined;
    const controller = new AbortController();
    fetchCampaigns({ signal: controller.signal })
      .then((list) => {
        if (!Array.isArray(list)) return;
        setAlreadyMember(list.some((c) => c.id === invite.campaign_id));
      })
      .catch(() => {});
    return () => controller.abort();
  }, [user, invite]);

  // The campaign's name once the preview or the join has one; the eyebrow
  // alone until then, and again for a dead link, which never gets a name.
  useDocumentTitle(pageTitle(AN_INVITATION, invite?.campaign_name ?? requested?.campaignName ?? null));

  const join = useAsync(async () => {
    const result = await joinCampaign(code);
    if (result?.outcome === "requested") {
      setRequested({ campaignName: result.campaign_name });
    } else if (result?.outcome === "already_member") {
      // Two clicks, two tabs, or a stale list: the join is the authority.
      setAlreadyMember(true);
    } else {
      navigate(`/campaigns/${result.campaign_id}`);
    }
    return result;
  });

  if (looking || authLoading) {
    return (
      <PublicPage>
        <Busy>Looking up the invitation…</Busy>
      </PublicPage>
    );
  }

  // Before the dead check: the request was made, so the invite being spent
  // since is not news the reader needs (#643).
  if (requested || arrivedRequested) {
    const name = requested?.campaignName ?? invite?.campaign_name ?? null;
    const gm = invite?.gm_display_name;
    return (
      <PublicPage>
        {name ? <Head name={name} invite={invite} /> : <span className="label">{AN_INVITATION}</span>}
        <Banner
          kind="quiet"
          title={`You asked ${gm || "the GM"} to let you join`}
          // A way onward, not just a wait (SH-088): this state is only ever
          // reached signed in, so Home is always somewhere to go.
          actions={
            <Button size="sm" href="/dashboard">
              {HOME}
            </Button>
          }
        >
          Its GM approves who joins. You’ll hear when they do.
        </Banner>
      </PublicPage>
    );
  }

  if (unchecked) {
    return (
      <PublicPage>
        <span className="label">{AN_INVITATION}</span>
        <Banner
          kind="warn"
          title="Wayside Table couldn’t check this invitation"
          actions={
            <Button size="sm" onClick={checkAgain}>
              Try again
            </Button>
          }
        >
          The invitation itself may still work.
        </Banner>
      </PublicPage>
    );
  }

  if (dead || !invite) {
    return (
      <PublicPage>
        <Stop voice={DEAD_INVITE_VOICE} plain={DEAD_INVITE_TEXT} />
        <p className="pub__small">{DEAD_INVITE_WHY}</p>
      </PublicPage>
    );
  }

  const records = invite.records_sessions === true;
  const failure = join.failed ? reasonFor(join.error) : null;

  return (
    <PublicPage>
      <Head name={invite.campaign_name} invite={invite} />

      {alreadyMember ? (
        <>
          <p>You’re already in this campaign.</p>
          <div className="row-wrap">
            <Button variant="primary" href={`/campaigns/${invite.campaign_id}`}>
              Open {invite.campaign_name}
            </Button>
          </div>
        </>
      ) : (
        <>
          {records && (
            <p className="pub__small">
              <Icon name="record" /> {RECORDS_TEXT}
            </p>
          )}
          {user ? (
            <>
              <div className="row-wrap">
                <Button variant="primary" busy={join.busy} onClick={() => join.run()}>
                  {join.busy ? "Joining…" : "Join the campaign"}
                </Button>
              </div>
              {failure && <InlineError>{failure}</InlineError>}
              {join.status === "idle" && (
                <p className="pub__small">
                  New to Wayside Table? Read <a href="/help/player">joining a campaign</a>.
                </p>
              )}
            </>
          ) : (
            <>
              <div className="row-wrap">
                {/* The server's, not a route: it leaves for the provider. */}
                <Button
                  variant="primary"
                  href={`/auth/login?next=${encodeURIComponent(`/join/${code}`)}`}
                  rel="external"
                >
                  Sign in to join
                </Button>
              </div>
              <p className="pub__small">You’ll come straight back here.</p>
            </>
          )}
        </>
      )}
    </PublicPage>
  );
}

/**
 * What to say about a join that did not land.
 *
 * The server's own sentence when there is one — it is written for a reader and
 * says something this page cannot know, such as the invite having been spent
 * between the preview and the press. When the request never reached anybody
 * there is no sentence to borrow, and the plain fact is the whole of it. Both
 * end the same way, because the button above is still there and still works.
 */
export function reasonFor(error) {
  const said = typeof error?.status === "number" ? error.message : null;
  return said
    ? `Wayside Table couldn’t add you to the campaign. ${said} Nothing has changed. Try again.`
    : "Wayside Table didn’t answer, so you haven’t joined the campaign. Try again.";
}
