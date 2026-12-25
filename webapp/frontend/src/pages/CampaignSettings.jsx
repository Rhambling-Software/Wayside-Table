/**
 * Settings — the index, and the frame its nine sections hang off (CAMP-9…17).
 *
 * Two rules live here and nothing else does.
 *
 * **`IS-199`: the index says whose each section is.** Not every section is the
 * whole table's business — some are the GM's and some the owner's — and the
 * index says so *before* you press rather than after. A section this reader
 * may not open is **absent**, not disabled: the same rule as D57's step-down
 * control on the member page. The list itself is `shell/settingsSections.js`,
 * where the Contents reads it too.
 *
 * **`IS-310`: how you get between the nine, and back out.** Each section is a
 * page with its own address, which is what makes it linkable, makes Back work,
 * and makes D22's unsaved-changes prompt fire at all — `SH-036` only triggers
 * on a change of *pathname*, so nine sections built as tabs of one page would
 * lose an edit with the guard sitting right there. On a desktop the Contents
 * opens into the nine and the highlighted "Settings" row is the way out; on a
 * phone there is no Contents on screen, so a section carries a "‹ Settings"
 * bar of its own. `CampaignSettings.css` is what makes that bar a phone's —
 * a container query, not a prop.
 *
 * **Who may open it.** D45 moved what a *member* reads of a campaign — its
 * name, system and description — onto This week, so Settings is the GM's
 * cupboard and a player gets no door to it at all. The owner's sections are
 * the owner's whether or not they run the table (#644 lets the owner be a
 * plain player), so the gate here is "a GM, or the owner", and each row is
 * filtered by the one answer that governs it. The Contents entry is GM-only,
 * as drawn, because `GET /api/campaigns` — the list the shell reads — carries
 * `my_role` and not `is_owner`; an owner who is not a GM reaches this page by
 * its address and finds their own sections on it.
 */

import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { Banner, Busy, Button, Doc, Icon, Stop, useAsync } from "../ui/index.js";
import { useIsGm } from "../hooks/useCampaignRole.js";
import { fetchCampaign } from "../api/campaigns.js";
import { mayOpen, settingsFor } from "../shell/settingsSections.js";
import { SETTINGS } from "../vocabulary.js";
import "./CampaignSettings.css";

const count = (n) => `${n} section${n === 1 ? "" : "s"}`;

/**
 * Who is reading, and the campaign they are reading about.
 *
 * One read of the campaign for the whole of Settings: the shared client
 * de-dupes identical GETs, so the index and the section open inside it cost
 * one request between them, and a section's own form takes its values from
 * the same answer rather than asking again.
 *
 * The two answers land separately and are kept separate, because each governs
 * different rows. Until the campaign *list* has answered, nobody is known to
 * be a GM **and** nobody is known not to be (`useIsGm`), so a page that drew
 * "Not for you" in that gap would show the wrong answer to the person it
 * belongs to. Nothing here waits on an answer it does not need.
 *
 * **Two ways to read it again, and they are not the same.** `reload` is the
 * retry after a failure: there is nothing on screen to keep, so it goes back
 * through loading. `refresh` is a section telling the rest of the page that
 * the campaign changed under it — after a save, after a Discord test — and it
 * must keep the campaign it has on screen while it asks. Going back through
 * loading there takes the section's form down with it and draws a fresh one:
 * a Discord test run on values not yet saved wiped them and never showed its
 * verdict, and a save's "Saved" vanished the moment it appeared (J1 found
 * both, #729).
 */
export function useSettingsAccess(campaignId) {
  const { gm, known, failed: roleFailed, retry: retryRole } = useIsGm(campaignId);
  const load = useAsync(() => fetchCampaign(campaignId));

  // On the campaign in the address, not once on mount: the route keeps this
  // component alive when the id under it changes.
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId]);

  const loaded = load.status === "done" ? load.result : null;

  // A quiet re-read, and which load it was a re-read *of*: once the address
  // (or a retry) loads the campaign afresh, an older re-read is not newer
  // than it, so it is only honoured over the load it was made against.
  const [reread, setReread] = useState(null);
  const refresh = useCallback(async () => {
    try {
      const campaign = await fetchCampaign(campaignId);
      setReread({ over: loaded, campaign });
    } catch {
      // The campaign on screen is still the last one the server gave; the
      // section that asked has said what it did in its own words already.
    }
  }, [campaignId, loaded]);

  const campaign = reread && loaded && reread.over === loaded ? reread.campaign : loaded;
  return {
    campaign,
    gm,
    // Known the moment the campaign itself is in — `is_owner` is on it.
    owner: Boolean(campaign?.is_owner),
    ownerKnown: Boolean(campaign),
    gmKnown: known,
    reload: () => {
      if (roleFailed) retryRole();
      if (load.failed) load.retry();
    },
    refresh,
    failed: load.failed,
    // The role could not be read (#1722). Kept apart from `failed`: a section
    // that only asks who owns the campaign doesn't need it.
    roleFailed,
  };
}

/** The "it would not load" banner both shapes use. */
function CouldNotLoad({ onRetry }) {
  return (
    <Banner
      kind="warn"
      title="Wayside Table couldn’t load this campaign"
      actions={
        <Button size="sm" onClick={onRetry}>
          Try again
        </Button>
      }
    >
      Nothing changed. Try again in a moment.
    </Banner>
  );
}

/** D65's full-page stop, in the one voice the app is allowed a themed line (D66). */
function NotYours({ campaignId, owner = false }) {
  return (
    <Stop
      label="Not for you"
      voice={owner ? "This one is the owner’s to decide." : "Only the GM can open this section."}
      plain={
        owner
          ? "Only the person who owns this campaign can open this section."
          : "Settings is for whoever runs this campaign. Members read the name, the game and what it’s about on This week."
      }
      actions={
        <Link className="btn btn--primary" to={`/campaigns/${campaignId}`}>
          Back to the campaign
        </Link>
      }
    />
  );
}

/**
 * The document every section is drawn in: the way back out, the eyebrow, the
 * heading and the lead — or, when this is not the reader's section, the stop
 * instead of all of it.
 */
export function SettingsSection({ campaignId, section, lead, access, children }) {
  const allowed = mayOpen(section, access);
  // A section open to either answer is settled the moment one of them says
  // yes, and refused only once both have said no.
  const settled = section.owner
    ? access.ownerKnown
    : section.alsoOwner
      ? allowed || (access.gmKnown && access.ownerKnown)
      : access.gmKnown;

  if (settled && !allowed) {
    return (
      <Doc className="qb qb-set">
        <NotYours campaignId={campaignId} owner={section.owner} />
      </Doc>
    );
  }

  return (
    <Doc
      className="qb qb-set"
      before={
        <div className="leafbar">
          <Link
            className="btn btn--ghost btn--sm leafbar__back"
            to={`/campaigns/${campaignId}/settings`}
          >
            <Icon name="back" /> {SETTINGS}
          </Link>
        </div>
      }
      label={`${SETTINGS} · ${section.label}`}
      title={section.label}
      lead={lead}
    >
      {access.failed || (access.roleFailed && !settled) ? (
        <CouldNotLoad onRetry={access.reload} />
      ) : settled && access.campaign ? (
        children
      ) : (
        <Busy>Loading…</Busy>
      )}
    </Doc>
  );
}

/* ── The index ────────────────────────────────────────────────────────────── */

export default function CampaignSettings() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);
  const sections = settingsFor({ gm: access.gm, owner: access.owner });
  const settled = access.gmKnown && access.ownerKnown;

  // Without the role the list would be short with nothing saying so.
  if (access.failed || access.roleFailed) {
    return (
      <Doc className="qb qb-set" label={SETTINGS} title={SETTINGS}>
        <CouldNotLoad onRetry={access.reload} />
      </Doc>
    );
  }

  // A row appears as soon as the answer that governs it is in, and never
  // disappears again — so the page is drawn the moment it has anything to
  // draw, and only stops when both answers say there is nothing.
  if (sections.length === 0) {
    return (
      <Doc className="qb qb-set" label={SETTINGS} title={SETTINGS}>
        {settled ? <NotYours campaignId={campaignId} /> : <Busy>Loading…</Busy>}
      </Doc>
    );
  }

  return (
    <Doc
      className="qb qb-set"
      label={SETTINGS}
      title={SETTINGS}
      // The drawing says "Nine sections", and nine is where this ends up. It
      // counts what is on the page instead, because the rebuild lands a
      // section at a time (build plan §2) and a page that says nine while
      // showing three is the one thing an index must not do.
      lead={`${count(sections.length)}. Each says whose it is.`}
    >
      <nav className="setnav" aria-label={SETTINGS}>
        {sections.map((s) => (
          <Link key={s.id} className="setnav__row" to={`/campaigns/${campaignId}/settings/${s.id}`}>
            <Icon name={s.icon} />
            <span className="setnav__main">
              <span className="setnav__name">{s.label}</span>
              <span className="setnav__sum">{s.summary}</span>
            </span>
            <span className="setnav__who">
              {s.owner && <Icon name="owner" />}
              {s.who}
            </span>
          </Link>
        ))}
      </nav>
    </Doc>
  );
}
