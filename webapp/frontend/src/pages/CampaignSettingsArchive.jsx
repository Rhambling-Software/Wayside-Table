/**
 * Settings → Archive, export & delete (CAMP-17): take a copy, put it away, or
 * end it — in that order, because that is the order of what each takes away.
 * Export takes nothing, archiving is undone with one button, and deleting is
 * not undone at all once the bin lets go of it. Delete sits in a band of its
 * own at the foot rather than as one more row of equal weight.
 *
 * **Whose each part is comes from the endpoints, not from the drawing.**
 * Export is `require_gm`; archive and delete are `require_owner` (#644), and
 * un-archiving is `require_owner_or_admin`. So a GM who is not the owner sees
 * the export and a line saying whose the rest is (`IS-199`), and an owner who
 * is not a GM sees archive and delete and no export. A part a reader may not
 * use is absent, not disabled.
 *
 * **What the page says is recoverable is what the server does.** A deleted
 * campaign is trashed, not dropped (#405): `DELETE /campaigns/{id}` sets
 * `deleted_at`, the campaign is absent everywhere at once, and
 * `purge_trashed_campaigns` removes it for good once `get_trash_retention_days`
 * has passed. The campaign response carries that number as
 * `trash_retention_days` (30 by default, floored at 7), so this page says
 * whatever the server would actually do rather than a constant that could
 * drift out of sync with it. Until then the owner (or an administrator) can
 * put it back from the bin on Home (`/undelete`). The drawing for SH-7 says
 * "a week"; that is the audio bin's number, not this one.
 *
 * **Starting another from this one (#125).** "Start a new campaign from this
 * one…" and "Save the setup as a file…" open the same dialog
 * (`components/StartFromThisDialog.jsx`). GM only, like the export.
 */

import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Banner, Button, Icon, InlineError, Modal, Section, SectionBoundary, useAsync } from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { archiveCampaign, deleteCampaign, exportCampaign, restoreCampaign } from "../api/campaigns.js";
import { formatZoned } from "../utils/datetime.js";
import { whyNot } from "../utils/plainError.js";
import { StartFromThisDialog } from "../components/StartFromThisDialog.jsx";

const SECTION = settingsSection("archive");
const LEAD = "Export, archive or delete the campaign.";

/** Fallback only: used before the campaign has loaded and carries its own
 * `trash_retention_days` (`settings_service.get_trash_retention_days`,
 * floored at 7 days). Once it has, that value is what is shown. */
export const TRASH_DAYS = 30;

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const onDay = (iso) => (iso ? formatZoned(iso, null, { day: "numeric", month: "long", year: "numeric" }) : null);

/* ── A copy of everything (`CA-022`) ──────────────────────────────────────── */

function TakeACopy({ campaign }) {
  const copy = useAsync(() => exportCampaign(campaign.id, campaign.name));
  return (
    <Section
      first
      title={
        <>
          <Icon name="lore" /> Export the campaign
        </>
      }
    >
      <p className="muted qb-set__lead">
        1 file with the wiki, the timeline, the ledger, who played, and every session’s transcript, summary and notes. You can keep it, or import it into another Wayside Table.
      </p>
      <div className="row-wrap qb-set__acts">
        <Button busy={copy.busy} onClick={() => copy.run()}>
          {copy.busy ? "Exporting…" : "Export the campaign"}
        </Button>
      </div>
      {copy.failed && (
        <InlineError onRetry={copy.retry}>Wayside Table couldn’t export the campaign. Nothing changed.</InlineError>
      )}
      <p className="form__hint">
        <Icon name="warning" /> Recordings and content packs aren’t in it. Export a pack on its own from Content packs.
      </p>
    </Section>
  );
}

/* ── Start another from this one (#125) ──────────────────────────────────── */

function StartAnother({ campaign }) {
  const [mode, setMode] = useState(null);
  return (
    <Section
      title={
        <>
          <Icon name="add" /> Start another from this one
        </>
      }
    >
      <div className="row-wrap qb-set__acts">
        <Button onClick={() => setMode("clone")}>Start a new campaign from this one…</Button>
        <Button onClick={() => setMode("file")}>Save the setup as a file…</Button>
      </div>
      {mode && (
        <StartFromThisDialog open campaign={campaign} mode={mode} onClose={() => setMode(null)} />
      )}
    </Section>
  );
}

/* ── Put it away (`CA-023`) ───────────────────────────────────────────────── */

function PutItAway({ campaign, owner, admin, first, onChanged }) {
  const [asking, setAsking] = useState(false);
  const [silenced, setSilenced] = useState(null);
  const archive = useAsync(async () => {
    const updated = await archiveCampaign(campaign.id);
    setAsking(false);
    setSilenced(updated?.silenced_future_sessions ?? 0);
    onChanged(updated);
  });
  const restore = useAsync(async () => {
    const updated = await restoreCampaign(campaign.id);
    setSilenced(null);
    onChanged(updated);
  });

  // Un-archiving is the owner's or an administrator's; archiving only the owner's.
  if (!owner && !(admin && campaign.is_archived)) return null;

  return (
    <Section
      first={first}
      title={
        <>
          <Icon name="shelf" /> Archive
        </>
      }
    >
      {campaign.is_archived ? (
        <>
          <p className="muted qb-set__lead">
            <b>{campaign.archived_at ? `Archived on ${onDay(campaign.archived_at)}.` : "Archived."}</b> Nobody can
            schedule anything in it, and its reminders have stopped. Everyone can still read it.
          </p>
          {silenced > 0 && (
            <Banner kind="quiet" title={`You archived ${campaign.name}`}>
              The {plural(silenced, "session")} already on the calendar stay there, and nobody is reminded of them.
            </Banner>
          )}
          <div className="row-wrap qb-set__acts">
            <Button busy={restore.busy} onClick={() => restore.run()}>
              {restore.busy ? "Restoring…" : "Restore campaign"}
            </Button>
          </div>
          {restore.failed && (
            <InlineError onRetry={restore.retry}>Wayside Table couldn’t restore the campaign. It’s still archived.</InlineError>
          )}
        </>
      ) : (
        <>
          <p className="muted qb-set__lead">
            Archiving moves the campaign out of everyone’s active list and stops its reminders. Nothing is deleted, everyone keeps their access, and you can restore it any time.
          </p>
          <div className="row-wrap qb-set__acts">
            <Button busy={archive.busy} onClick={() => setAsking(true)}>
              {archive.busy ? "Archiving…" : "Archive campaign"}
            </Button>
          </div>
        </>
      )}

      {/* D12's middle tier: what changes, and that it can be undone. */}
      <Modal
        open={asking}
        onClose={() => !archive.busy && setAsking(false)}
        tier="confirm"
        title={`Archive ${campaign.name}?`}
        confirmLabel="Archive campaign"
        busy={archive.busy}
        onConfirm={() => archive.run()}
      >
        <p>
          It leaves everyone’s active list, nobody can schedule anything more in it, and its reminders stop. Nothing is deleted, everyone can still read it, and you can restore it any time.
        </p>
        {archive.failed && <InlineError>Wayside Table couldn’t archive the campaign. Nothing changed. Try again.</InlineError>}
      </Modal>
    </Section>
  );
}

/* ── End it (`CA-024`, `CA-198`–`CA-202`, SH-7's `IS-012`) ─────────────────── */

function EndIt({ campaign }) {
  const navigate = useNavigate();
  const [asking, setAsking] = useState(false);
  const copy = useAsync(() => exportCampaign(campaign.id, campaign.name));
  const trashDays = campaign.trash_retention_days ?? TRASH_DAYS;
  const del = useAsync(async () => {
    await deleteCampaign(campaign.id, campaign.name);
    // It is absent everywhere now (#405), this page included; Home is where
    // its bin is.
    navigate("/dashboard");
  });

  return (
    <Section
      className="sec--danger"
      title={
        <>
          <Icon name="warning" /> Delete the campaign
        </>
      }
    >
      <p className="muted qb-set__lead">
        Deleting removes the campaign and everything in it. If you aren’t sure, archive it instead: you can restore an archived campaign, but a deleted one is gone after {trashDays} days.
      </p>
      <div className="row-wrap qb-set__acts">
        <Button
          variant="danger"
          onClick={() => {
            del.reset();
            setAsking(true);
          }}
        >
          Delete the campaign…
        </Button>
      </div>

      {/* The typed tier (D12), the same as erasing a member's recordings. The
          name is checked again by the server (`confirm_name`), exactly. */}
      <Modal
        open={asking}
        onClose={() => !del.busy && setAsking(false)}
        tier="typed"
        typedName={campaign.name}
        title={`Delete ${campaign.name}?`}
        confirmLabel={del.busy ? "Deleting…" : "Delete campaign"}
        confirmVariant="danger"
        busy={del.busy}
        onConfirm={() => del.run()}
      >
        <p className="modal__danger">
          This takes every session with it, and their recordings, transcripts and summaries; every wiki article;
          every note; every loot and XP entry; and the campaign itself. Everyone in it loses access at once.
        </p>
        <p>
          <b>You have {trashDays} days to change your mind.</b> Until then it stays in the trash on Home, and you can
          restore it. After that, Wayside Table deletes it permanently.
        </p>
        {/* `CA-200`: the one moment the offer of a copy is actually useful. */}
        <div className="modal__take">
          <div>
            <b>Export the campaign first?</b>
            <span className="form__hint">1 file with everything in it.</span>
          </div>
          <Button size="sm" busy={copy.busy} onClick={() => copy.run()}>
            {copy.busy ? (
              "Exporting…"
            ) : (
              <>
                <Icon name="lore" /> Export the campaign
              </>
            )}
          </Button>
        </div>
        {copy.failed && <InlineError onRetry={copy.retry}>Wayside Table couldn’t export the campaign.</InlineError>}
        {del.failed && (
          <InlineError>
            {del.error?.status === 400
              ? "Wayside Table didn’t delete the campaign: the name didn’t match. Nothing changed."
              : `${whyNot(del.error, "delete the campaign")} Nothing changed.`}
          </InlineError>
        )}
      </Modal>
    </Section>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function Archive({ campaign: loaded, gm, owner }) {
  const { user } = useAuth();
  const [campaign, setCampaign] = useState(loaded);
  const ownerName = campaign.owner?.display_name;

  return (
    <>
      {gm && (
        <SectionBoundary name="Export the campaign">
          <TakeACopy campaign={campaign} />
        </SectionBoundary>
      )}
      {gm && (
        <SectionBoundary name="Start another from this one">
          <StartAnother campaign={campaign} />
        </SectionBoundary>
      )}

      {/* `IS-199`: whose the rest is, said rather than left to be discovered. */}
      {!owner && (
        <p className="form__hint qb-set__whose">
          <Icon name="owner" /> Archiving and deleting the campaign are {ownerName ? `${ownerName}’s` : "its owner’s"},
          as its owner.
        </p>
      )}
      {owner && !gm && (
        <p className="form__hint qb-set__whose">
          <Icon name="owner" /> You own this campaign, so archiving and deleting it are yours. Taking a copy is for
          whoever runs it.
        </p>
      )}

      <SectionBoundary name="Archive">
        <PutItAway
          campaign={campaign}
          owner={owner}
          admin={Boolean(user?.is_admin)}
          first={!gm}
          onChanged={setCampaign}
        />
      </SectionBoundary>

      {owner && (
        <SectionBoundary name="Delete the campaign">
          <EndIt campaign={campaign} />
        </SectionBoundary>
      )}
    </>
  );
}

export default function CampaignSettingsArchive() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);
  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <Archive key={access.campaign?.id} campaign={access.campaign} gm={access.gm} owner={access.owner} />
    </SettingsSection>
  );
}
