/**
 * ADMIN-2 · Campaigns (API-014, API-015, IS-247 to IS-250, IS-395).
 *
 * Every campaign on the instance, whether you are in it or not. Who owns it
 * and who runs it, how big it is, where it posts and whether that is working,
 * and anything it keeps for longer than the instance does. Metadata only: no
 * link goes inside a campaign (IS-248) — what is in each is its members' own
 * business, never Admin's.
 *
 * **Hand it on… is always immediate, never an offer** (API-015): the endpoint
 * is the admin's recovery path whether or not the owner is around, so unlike
 * D68's server offer this reassigns the moment it is confirmed. Kept on every
 * row for the reason the survey gives: the owner might as easily be present
 * as gone, and the dialog says which is true this time.
 */

import { useRef, useState } from "react";
import { Banner, Busy, Button, Chip, InlineError, Modal, Section, Select, useAsync } from "../../ui/index.js";
import { fetchAdminCampaignMembers, fetchAdminCampaigns, reassignAdminCampaignOwner } from "../../api/admin.js";
import ShowMore from "../../components/ShowMore.jsx";
import { useShowMore } from "../../hooks/useShowMore.js";
import { whyNot } from "../../utils/plainError.js";
import { AdminDoc } from "./AdminDoc.jsx";

function fmt(iso) {
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short" });
}

/** "has not been here for seven months" — the drawing's own phrase, computed
 *  rather than hardcoded, since a real server's owners drift at every gap. */
function sinceText(iso) {
  if (!iso) return "has never signed in";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  if (days < 1) return "was here today";
  if (days < 30) return `was last here ${days === 1 ? "yesterday" : `${days} days ago`}`;
  const months = Math.round(days / 30);
  return `hasn’t been here for ${months} ${months === 1 ? "month" : "months"}`;
}

function keepsText(c) {
  const overrides = Object.keys(c.retention_overrides ?? {});
  if (overrides.length === 0) return <span className="faint">The instance’s</span>;
  // The server's own values (`retention_overrides` echoes the campaign's
  // columns): retain_days / retain_indefinitely / trash_after_approval for
  // audio, retain_months / retain_indefinitely for transcripts. "Audio 90
  // days" and "Transcripts for good" are drawn; the rest follow their shape.
  const o = c.retention_overrides;
  const parts = [];
  const days = o.audio_retention_days;
  if (o.audio_retention_mode === "retain_days") parts.push(`Audio ${days ?? ""} days`.replace("  ", " "));
  else if (o.audio_retention_mode === "retain_indefinitely") parts.push("Audio for good");
  else if (o.audio_retention_mode === "trash_after_approval") parts.push("Audio moves to the trash once approved");
  const months = o.transcript_retention_months;
  if (o.transcript_retention_mode === "retain_months") parts.push(`Transcripts ${months ?? ""} months`.replace("  ", " "));
  else if (o.transcript_retention_mode === "retain_indefinitely") parts.push("Transcripts for good");
  return parts.length > 0 ? parts.join(" · ") : "Its own settings";
}

/** "Deleted user", who owns a campaign that went with its owner's account until
 *  its days in the trash are over (#1872). The server's own constant. */
const DELETED_USER = "de1e7ed0-0000-0000-0000-000000000000";

function HandOnModal({ campaign, open, onClose, onDone }) {
  const members = useAsync(() => fetchAdminCampaignMembers(campaign.id), { immediate: open });
  const [to, setTo] = useState("");
  const reassign = useAsync(async (userId) => {
    await reassignAdminCampaignOwner(campaign.id, userId);
    onDone();
  });

  if (!campaign) return null;
  const pickable = members.status === "done" ? members.result.filter((m) => m.user_id !== campaign.owner.id) : [];

  return (
    <Modal
      open={open}
      onClose={() => !reassign.busy && onClose()}
      tier="confirm"
      title={`Hand ${campaign.name} on`}
      confirmLabel={reassign.busy ? "Handing it on…" : "Hand it on"}
      confirmVariant="primary"
      busy={reassign.busy}
      confirmWhy={
        members.failed
          ? "Wayside Table couldn’t load its members."
          : members.status !== "done"
            ? "Loading its members…"
            : pickable.length === 0
              ? "There’s nobody else in this campaign to hand it to."
              : undefined
      }
      onConfirm={() => reassign.run(to || pickable[0]?.user_id)}
    >
      <p style={{ margin: 0 }}>
        {campaign.owner.id === DELETED_USER ? (
          "Its owner deleted their account. Whoever you choose owns it straight away, and can restore it from their trash."
        ) : (
          <>
            {campaign.owner.display_name} owns it and {sinceText(campaign.owner_last_seen_at)}, so it can’t be
            offered: whoever you choose owns it straight away. {campaign.owner.display_name} stays a member.
          </>
        )}
      </p>
      {members.failed ? (
        <InlineError onRetry={members.retry}>Wayside Table couldn’t load its members.</InlineError>
      ) : members.status !== "done" ? (
        <Busy>Loading its members…</Busy>
      ) : (
        // With nobody to choose, the reason stands beside the button.
        pickable.length > 0 && (
          <Select
            label="New owner"
            value={to || pickable[0].user_id}
            onChange={(e) => setTo(e.target.value)}
            options={pickable.map((m) => ({ value: m.user_id, label: m.display_name }))}
          />
        )
      )}
      <p className="form__hint">Only its members can be chosen. {campaign.owner.id === DELETED_USER ? "They are" : "Both are"} told, and it goes in the audit log.</p>
      {reassign.failed && <InlineError>{whyNot(reassign.error, "hand it on")}</InlineError>}
    </Modal>
  );
}

/** The drawing lists a campaign in the bin in the same table, dimmed ("In the
 *  bin, gone 3 October"), so the page always asks for them. */
/** How many campaigns one read brings back (#1670). */
const CAMPAIGNS_SHOWN = 100;
const fetchEveryCampaign = (limit) => fetchAdminCampaigns({ includeDeleted: true, limit });

function fmtDay(iso) {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

export default function AdminCampaigns() {
  const load = useShowMore(fetchEveryCampaign, CAMPAIGNS_SHOWN);
  const table = useRef(null);
  const [handingOn, setHandingOn] = useState(null);

  return (
    <AdminDoc
      section="Campaigns"
      lead="Every campaign on this server, whether you’re in it or not. What’s in each is its members’ business: this is who and how, never what."
    >
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load the campaigns" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      )}
      {!load.rows ? (
        !load.failed && <Busy>Loading every campaign…</Busy>
      ) : load.rows.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>No campaigns on this server yet.</p>
      ) : (
        <Section first>
          {/* A tab stop on the scrolling box is what lets a keyboard scroll it. */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="tscroll" role="region" aria-label="Every campaign on this server" tabIndex={0} ref={table}>
            <table className="atbl atbl--wider">
              <thead>
                <tr>
                  <th>Campaign</th>
                  <th>Owner</th>
                  <th>GMs</th>
                  <th className="atbl__wraphead">Members · sessions</th>
                  <th>Discord</th>
                  <th>Keeps its own</th>
                  <th className="atbl__date">Started</th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {load.rows.map((c) => (
                  <tr key={c.id} className={c.is_archived || c.deleted_at ? "is-dim" : ""}>
                    <td>
                      <b>{c.name}</b>
                      {c.deleted_at ? (
                        <span className="atbl__sub2">
                          {c.purge_at ? `In the trash, gone ${fmtDay(c.purge_at)}` : "In the trash"}
                        </span>
                      ) : c.is_archived ? (
                        <span className="atbl__sub2">Archived</span>
                      ) : null}
                    </td>
                    <td className="atbl__nowrap">{c.owner.display_name}</td>
                    <td>
                      {c.gms.map((g) => g.display_name).join(", ") || <span className="faint">None</span>}
                      {c.gm_count > 1 && <Chip>{c.gm_count} GMs</Chip>}
                    </td>
                    <td className="atbl__nowrap">
                      {c.member_count} · {c.session_count}
                    </td>
                    <td>
                      {c.has_notification_channel ? (
                        <>
                          Set up
                          {c.discord_delivery_failing && (
                            <span className="atbl__sub2 bad">Posts failing since {fmt(c.delivery_failing_since)}</span>
                          )}
                        </>
                      ) : (
                        <>
                          <span className="faint">None</span>
                          <span className="atbl__sub2">Nothing is posted for it</span>
                        </>
                      )}
                    </td>
                    <td>{keepsText(c)}</td>
                    <td className="atbl__date">{fmt(c.created_at)}</td>
                    <td className="rowacts">
                      <Button size="sm" variant="ghost" onClick={() => setHandingOn(c)}>
                        Hand it on…
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ShowMore list={load} focusList={() => table.current} />
        </Section>
      )}

      <HandOnModal
        // A fresh instance per campaign (and once more on close): the person
        // picked for one must never be sent for another (#1683).
        key={`hand-${handingOn?.id ?? "closed"}`}
        campaign={handingOn}
        open={Boolean(handingOn)}
        onClose={() => setHandingOn(null)}
        onDone={() => {
          setHandingOn(null);
          load.retry();
        }}
      />
    </AdminDoc>
  );
}
