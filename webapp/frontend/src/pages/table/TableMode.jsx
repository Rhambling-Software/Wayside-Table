/**
 * Table mode, at `/sessions/:id/table`, for everyone (D111; lane 5, #731).
 *
 * One address with two faces, decided by who is asking:
 *
 * - **A GM of the session's campaign gets the GM's face** — the stage, the
 *   board, what is shown (TABLE-1).
 * - **Anyone else in the campaign gets the players' face** (TABLE-2): what
 *   the GM has shown, and last session’s recap.
 * - **`?view=players` shows the players' face to a GM as well.** It is what
 *   the GM's "Players' view ↗" opens, in a new tab, so a GM can see exactly
 *   what the table sees without leaving the board.
 *
 * So every "Open the table" and "Back to the table" that lanes 1–4 built — This
 * week, the sessions list, the session page, the live bar, Home — already
 * lands a GM on the board, and `/sessions/:id/shelf` (the old board's
 * address, kept because paths are contracts) redirects here.
 *
 * The face is decided from the session's own `my_role`, so there is one
 * request before anything is drawn, and the frame (the bar, the skip link)
 * is up while it is asked.
 */

import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Banner, Busy, Button } from "../../ui/index.js";
import { fetchSession } from "../../api/sessions.js";
import { fetchCampaign, fetchCampaignLive } from "../../api/campaigns.js";
import { usePoll } from "../../shell/usePoll.js";
import { useRouted } from "../session/useRouted.js";
import { TABLE_MODE, YOUR_CAMPAIGNS, pageTitle, sessionLabel } from "../../vocabulary.js";
import { PlayersTable } from "./PlayersTable.jsx";
import { GmTable } from "./GmTable.jsx";
import { TableBar } from "./TableBar.jsx";
import { TableFrame } from "./TableFrame.jsx";

const LIVE_EVERY = 30_000;

/** Whether the bot is recording, for the players’ bar; a failure is simply no answer. */
function useLive(campaignId) {
  const [state, setState] = useState({ id: null, data: null });
  const refresh = useCallback(() => {
    if (!campaignId) return;
    fetchCampaignLive(campaignId)
      .then((d) => setState({ id: campaignId, data: d }))
      .catch(() => setState({ id: campaignId, data: null }));
  }, [campaignId]);
  usePoll(refresh, LIVE_EVERY, { on: Boolean(campaignId) });
  return state.id === campaignId ? state.data : null;
}

/**
 * The campaign's name, for the tab title alone: every other page's title
 * carries it (#796), and Table mode sits outside the frame that knows it. A
 * failure leaves the title without it rather than holding the table up.
 */
function useCampaignName(campaignId) {
  const [state, setState] = useState({ id: null, name: null });
  useEffect(() => {
    if (!campaignId) return undefined;
    let gone = false;
    fetchCampaign(campaignId)
      .then((c) => !gone && setState({ id: campaignId, name: c?.name ?? null }))
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [campaignId]);
  return state.id === campaignId ? state.name : null;
}

export default function TableMode() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const routed = useRouted();
  const navigate = useNavigate();
  const [answer, setAnswer] = useState({ id: null, session: null, error: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let gone = false;
    fetchSession(id)
      .then((s) => !gone && setAnswer({ id, session: s, error: null }))
      // A re-read that fails keeps the session already on screen: the table
      // stays up, and the next re-read will catch up.
      .catch((e) => !gone && setAnswer((prev) => (prev.id === id && prev.session ? prev : { id, session: null, error: e })));
    return () => {
      gone = true;
    };
  }, [id, attempt]);

  const session = answer.id === id ? answer.session : null;
  const error = answer.id === id ? answer.error : null;
  const gmFace = session?.my_role === "gm" && params.get("view") !== "players";
  // The member-readable live read is the players' face's; the GM's bar reads
  // the recording's own stream (TB-008).
  const live = useLive(session && !gmFace ? session.campaign_id : null);
  const campaignName = useCampaignName(session?.campaign_id ?? null);
  const name = session ? sessionLabel(session) : "Session";
  const title = pageTitle(name, TABLE_MODE, campaignName);
  // Starting the recording starts the session (D116): read it again, so the
  // board knows it is being played.
  const reread = useCallback(() => setAttempt((n) => n + 1), []);

  if (session && gmFace) {
    return <GmTable session={session} routed={routed} title={title} onSessionChanged={reread} />;
  }

  if (session) {
    return <PlayersTable session={session} name={name} live={live} routed={routed} title={title} />;
  }

  const bar = <TableBar sessionId={id} name={name} routed={routed} />;

  if (error?.status === 404 || error?.status === 403) {
    return (
      <TableFrame bar={bar} title={pageTitle("Not here")}>
        <div className="fb fb--state">
          <div className="fb__empty">
            <b>This session is not here.</b>
            <span>It may have been deleted, or the link is from another campaign.</span>
            <div className="row-wrap">
              <Button
                variant="primary"
                href="/dashboard"
                onClick={(e) => {
                  e.preventDefault();
                  navigate("/dashboard");
                }}
              >
                {YOUR_CAMPAIGNS}
              </Button>
            </div>
          </div>
        </div>
      </TableFrame>
    );
  }

  return (
    <TableFrame bar={bar} title={title}>
      <div className="fb fb--state">
        {error ? (
          <Banner
            kind="warn"
            title="The table would not open"
            actions={
              <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
                Try again
              </Button>
            }
          >
            Nothing on it has changed.
          </Banner>
        ) : (
          <Busy>Opening the table…</Busy>
        )}
      </div>
    </TableFrame>
  );
}
