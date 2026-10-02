/**
 * `/campaigns/:id/prep` — the next session's sheet, wherever it is.
 *
 * The Contents' "Prep · Session 14" goes straight to that sheet; this is the
 * address for everything that means "prep the next one" without knowing which
 * one that is — the old campaign page's Prep button, and the Contents itself
 * when nothing is on the calendar. The next session is the campaign list's
 * `prep_session` (being played, else the soonest coming), the server's one
 * answer, so the rail and this page cannot disagree.
 *
 * With nothing coming it is PR-026's "No session to prep", with Propose the
 * next session, and Plan without a date (IS-354): Planning's For later, where
 * the tools keep what they make for no session yet.
 */

import { useEffect, useState } from "react";
import { Navigate, useLocation, useParams } from "react-router";
import { Banner, Busy, Button, Doc, Icon, Stop } from "../../ui/index.js";
import { fetchCampaigns } from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { YOUR_CAMPAIGNS } from "../../vocabulary.js";
import { useRouted } from "../session/useRouted.js";
import { numbered } from "./prepText.js";

const LABEL = "Prep";

/** The campaign, and the last session it has had, read once. */
async function readNext(campaignId) {
  const list = await fetchCampaigns({ cache: false });
  const campaign = (Array.isArray(list) ? list : []).find((c) => c.id === campaignId) ?? null;
  if (!campaign || campaign.my_role !== "gm" || campaign.prep_session) return { campaign, last: null };
  const sessions = await fetchSessions(campaignId).catch(() => []);
  const last = (Array.isArray(sessions) ? sessions : [])
    .filter((s) => s.status !== "cancelled" && s.number != null)
    .sort((a, b) => b.number - a.number)[0];
  return { campaign, last: last ?? null };
}

export default function NextSheet() {
  const { id } = useParams();
  const routed = useRouted();
  // A tool asked for (`?tool=`, from an old link) goes on to the sheet.
  const { search } = useLocation();
  const [read, setRead] = useState({ id: null, data: null, failed: false });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    readNext(id)
      .then((data) => live && setRead({ id, data, failed: false }))
      .catch(() => live && setRead({ id, data: null, failed: true }));
    return () => {
      live = false;
    };
  }, [id, attempt]);

  const here = read.id === id ? read : { data: null, failed: false };

  if (here.failed) {
    return (
      <Doc className="qb qb-prep" label={LABEL} title={LABEL}>
        <Banner
          kind="warn"
          title="Prep could not be loaded"
          actions={
            <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
          }
        >
          Nothing has been lost.
        </Banner>
      </Doc>
    );
  }
  if (!here.data) {
    return (
      <Doc className="qb qb-prep" label={LABEL} title={LABEL}>
        <Busy>Loading…</Busy>
      </Doc>
    );
  }

  const { campaign, last } = here.data;
  if (campaign?.my_role !== "gm") {
    return (
      <Doc className="qb qb-prep">
        <Stop
          label={LABEL}
          voice="You have strayed from the path"
          plain="Prep is for the GMs of this campaign: it is where a GM gets each session ready. What the table sees of it arrives on the night."
          actions={
            <>
              <Button variant="primary" {...routed(campaign ? `/campaigns/${id}` : "/dashboard")}>
                Back to the campaign
              </Button>
              <Button variant="ghost" {...routed("/dashboard")}>
                {YOUR_CAMPAIGNS}
              </Button>
            </>
          }
        />
      </Doc>
    );
  }
  if (campaign.prep_session) {
    return <Navigate replace to={`/sessions/${campaign.prep_session.id}/prep${search}`} />;
  }

  return (
    <Doc className="qb qb-prep" label={LABEL} title="No session to prep">
      <p className="prose">
        {last ? `Nothing is on the calendar after ${numbered(last)}.` : "Nothing is on the calendar yet."}
      </p>
      <div className="row-wrap">
        <Button variant="primary" {...routed(`/campaigns/${id}/sessions/new`)}>
          <Icon name="calendar-add" /> Propose the next session
        </Button>
        <Button variant="ghost" {...routed(`/campaigns/${id}/planning#later`)}>
          Plan without a date
        </Button>
      </div>
    </Doc>
  );
}
