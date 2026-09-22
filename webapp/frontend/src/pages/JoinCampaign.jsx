/**
 * JoinCampaign — what a `/join/<code>` link lands on (#387, #643).
 *
 * Public on purpose, and outside the authenticated shell: the person most
 * likely to open one of these has no account yet, and bouncing them to a login
 * page that says only "Quest Board" tells them nothing about what they are
 * being asked to sign up for. So the campaign name and the GM's name are
 * fetched without a session (`GET /api/invites/{code}`, the code being the
 * secret), and the sign-in button carries a `next` that brings them back here
 * afterwards to finish the join.
 *
 * The states, all of which a real link reaches:
 *
 *   loading → no longer valid → requested → already a member → signed out → join
 *
 * **No longer valid** is one message for every dead link (#643): unknown,
 * revoked, expired, used up, or into a campaign that is archived or deleted.
 * The backend does not say which, so neither can this page — and a player can
 * do the same thing about all of them, which is ask the GM for a new one.
 *
 * **Requested** is a campaign whose GM approves new members. Using the link
 * queued a request rather than a membership, so there is no campaign to open
 * yet. It is reached two ways: pressing Join here, or signing up through the
 * link on an instance with `INVITE_CODE` set, where the callback redeems the
 * invite itself and sends the player back with `?requested=1`. That second
 * route is why the state does not depend on the preview: when the player took
 * the invite's last use, the preview now says the link is dead, and "your
 * request has been sent" is still the true answer.
 *
 * "Already a member" is checked before offering the button rather than only
 * handled after a join, because the most common re-click of an invite link is
 * by somebody who already used it, and "You're already in this campaign, here
 * it is" is the answer they want.
 */

import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { fetchInvite } from "../api/invites.js";
import { fetchCampaigns, joinCampaign } from "../api/campaigns.js";
import { HOME } from "../vocabulary.js";

/** Kept in step with the backend's `DEAD_INVITE_MESSAGE`. */
export const DEAD_INVITE_TEXT =
  "This invite link is no longer valid. Ask your GM for a new one.";

function Shell({ children }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 px-4 text-gray-900 dark:text-white">
      <div className="w-full max-w-md rounded-2xl bg-gray-50 dark:bg-gray-900 p-8 shadow-xl">
        {children}
      </div>
    </div>
  );
}

function HelpFooter() {
  return (
    // The reader most likely to be here has never used Quest Board (#390).
    <p className="mt-6 text-center text-xs text-gray-500">
      New to Quest Board?{" "}
      <Link to="/help/player" className="text-indigo-500 hover:underline">
        What joining a campaign gets you
      </Link>
    </p>
  );
}

function Requested({ campaignName }) {
  return (
    <Shell>
      <h1 className="text-xl font-bold">Request sent</h1>
      <p className="mt-2 text-sm text-gray-600 dark:text-gray-400">
        {campaignName ? (
          <>
            The GM of <span className="font-medium">{campaignName}</span> approves new
            members.
          </>
        ) : (
          "This campaign's GM approves new members."
        )}{" "}
        You&apos;ll be able to open it from your dashboard once they let you in.
      </p>
      <Link
        to="/dashboard"
        className="mt-6 block w-full rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-center text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
      >
        {HOME}
      </Link>
      <HelpFooter />
    </Shell>
  );
}

export default function JoinCampaign() {
  const { code } = useParams();
  const [searchParams] = useSearchParams();
  const { user, loading: authLoading } = useAuth();
  const navigate = useNavigate();

  const [invite, setInvite] = useState(null);
  // Which invite code the preview in hand describes. "Loading" is the
  // comparison against the code in the URL rather than a flag the fetch has to
  // raise as it starts — and an aborted read no longer lowers it, which used
  // to blank the page for a beat when the code changed (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const loading = loadedFor !== code;
  const [error, setError] = useState(null);
  const [alreadyMember, setAlreadyMember] = useState(false);
  const [requested, setRequested] = useState(null);
  const [joining, setJoining] = useState(false);
  const [joinError, setJoinError] = useState(null);

  // Arrived back from a sign-up that already redeemed the invite (#643).
  const arrivedRequested = searchParams.get("requested") === "1" && Boolean(user);

  useEffect(() => {
    const controller = new AbortController();
    fetchInvite(code, { signal: controller.signal })
      .then((data) => {
        setInvite(data);
        setError(null);
        setLoadedFor(code);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoadedFor(code);
      });
    return () => controller.abort();
  }, [code]);

  // Membership is not part of the public preview — it would make the invite
  // code a way to ask "is this person in that campaign?". So it is answered
  // from the signed-in user's own campaign list, which the nav bar has usually
  // already fetched and the shared client de-dupes.
  useEffect(() => {
    if (!user || !invite) return;
    const controller = new AbortController();
    fetchCampaigns({ signal: controller.signal })
      .then((list) => {
        if (!Array.isArray(list)) return;
        setAlreadyMember(list.some((c) => c.id === invite.campaign_id));
      })
      .catch(() => {});
    return () => controller.abort();
  }, [user, invite]);

  const handleJoin = useCallback(async () => {
    setJoining(true);
    setJoinError(null);
    try {
      const result = await joinCampaign(code);
      if (result?.outcome === "requested") {
        setRequested({ campaignName: result.campaign_name });
      } else if (result?.outcome === "already_member") {
        // Two clicks, two tabs, or a stale list: the join is the authority.
        setAlreadyMember(true);
      } else {
        navigate(`/campaigns/${result.campaign_id}`);
      }
    } catch (e) {
      setJoinError(e.message);
    } finally {
      setJoining(false);
    }
  }, [code, navigate]);

  if (loading || authLoading) {
    return (
      <Shell>
        <p className="text-center text-sm text-gray-600 dark:text-gray-400">Loading…</p>
      </Shell>
    );
  }

  if (requested || arrivedRequested) {
    return <Requested campaignName={requested?.campaignName ?? invite?.campaign_name} />;
  }

  if (error || !invite) {
    return (
      <Shell>
        <h1 className="text-xl font-bold">This invite link doesn&apos;t work</h1>
        <p className="mt-2 text-sm text-gray-600 dark:text-gray-400">{DEAD_INVITE_TEXT}</p>
        <Link
          to="/dashboard"
          className="mt-6 block w-full rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-center text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
        >
          Go to Quest Board
        </Link>
      </Shell>
    );
  }

  const invitedBy = invite.gm_display_name ? ` by ${invite.gm_display_name}` : "";

  return (
    <Shell>
      <p className="text-sm text-gray-600 dark:text-gray-400">
        You&apos;ve been invited to
      </p>
      <h1 className="mt-1 text-2xl font-bold">{invite.campaign_name}</h1>
      <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
        {`${invite.member_count} member${invite.member_count === 1 ? "" : "s"}${invitedBy}`}
      </p>

      {alreadyMember ? (
        <>
          <p className="mt-6 text-sm text-gray-700 dark:text-gray-300">
            You&apos;re already in this campaign.
          </p>
          <Link
            to={`/campaigns/${invite.campaign_id}`}
            className="mt-3 block w-full rounded-lg bg-indigo-600 px-4 py-2 text-center font-semibold text-white hover:bg-indigo-500 transition"
          >
            Open {invite.campaign_name}
          </Link>
        </>
      ) : user ? (
        <>
          {joinError && (
            <p className="mt-4 text-sm text-red-500 dark:text-red-400">{joinError}</p>
          )}
          <button
            type="button"
            onClick={handleJoin}
            disabled={joining}
            className="mt-6 block w-full rounded-lg bg-indigo-600 px-4 py-2 text-center font-semibold text-white hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {joining ? "Joining…" : "Join campaign"}
          </button>
        </>
      ) : (
        <>
          <a
            href={`/auth/login?next=${encodeURIComponent(`/join/${code}`)}`}
            className="mt-6 block w-full rounded-lg bg-indigo-600 px-4 py-2 text-center font-semibold text-white hover:bg-indigo-500 transition"
          >
            Sign in to join
          </a>
          <p className="mt-2 text-center text-xs text-gray-500">
            You&apos;ll come straight back here afterwards.
          </p>
        </>
      )}

      <HelpFooter />
    </Shell>
  );
}
