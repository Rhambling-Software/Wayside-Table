/**
 * Settings → Invites & joining (CAMP-10): the links people join by, and
 * whether they wait for the GM first.
 *
 * **The panel splits in two (D23).** Getting a link — the common act, done to
 * paste into Discord — stays on Members & characters, in the compact
 * one-link-and-Copy form `CA-225` describes. Managing the *set* of them lives
 * here. Moving the whole panel into Settings would have put a one-tap act
 * behind a page most of the campaign cannot reach, so `CA-026`, `CA-031`,
 * `CA-012` and `CA-225` are the member page's and are not built here.
 *
 * **The toggle is here and the queue it fills is on another page.** "New
 * members need my approval" decides whether a link-join waits; the people
 * waiting are on the member list. Turning it on with three already queued and
 * saying nothing is the fault the drawing caught, so the count is on this page
 * and it is a link (`CA-032`).
 *
 * **Two tiers, and the difference is not which is scarier (D12).** Revoke
 * takes away a link somebody may have open right now, so it states the
 * consequence and waits. Remove takes away a row that already does nothing, so
 * it asks nothing and says what it did.
 */

import { useCallback, useEffect, useId, useState } from "react";
import { Link, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  Modal,
  Section,
  SectionBoundary,
  Segmented,
  Toggle,
  useAsync,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import {
  createCampaignInvite,
  listCampaignInvites,
  listJoinRequests,
  revokeCampaignInvite,
  setJoinApproval,
} from "../api/invites.js";
// The pure half of the old panel, which is the half that survives: the
// absolute URL a link is pasted as, and the two sentences a row reads.
// `InvitePanel` itself is the member page's (D23) and stays where it is.
import { describeExpiry, describeUses, inviteUrl } from "../components/InvitePanel.jsx";

const SECTION = settingsSection("invites");
const LEAD = "Anyone with a working link can join. You decide whether they wait for you first.";

/** How long "Copied" stays before the button says Copy again. */
const COPIED_FOR = 2000;

/**
 * The expiries the server will take.
 *
 * The drawing offers a fourth, "Never". `InviteCreate.expires_in_days` is
 * `int = Field(default=7, ge=1, le=30)` — not optional and capped at a month —
 * so a link that never expires cannot be made, and offering it would be a
 * control that 422s. Following the server; see the PR for the one-line schema
 * change it would take.
 */
const EXPIRIES = [
  { value: "1", label: "1 day" },
  { value: "7", label: "7 days" },
  { value: "30", label: "30 days" },
];
const USES = [
  { value: "1", label: "Once" },
  { value: "5", label: "5 times" },
  { value: "10", label: "10 times" },
  { value: "", label: "Any number" },
];

/**
 * Why a listed link no longer works.
 *
 * Only two of the drawing's three can actually appear: revoking takes the row
 * out of the list altogether (`list_invites` filters `revoked_at IS NULL`), so
 * "you stopped it on 2 September" is a state this list can never hold. The
 * third answer stays as the honest fallback for a row the server calls dead
 * for a reason we did not work out.
 */
function deadReason(invite) {
  if (invite.max_uses != null && invite.use_count >= invite.max_uses) return "Used up";
  if (invite.expires_at && new Date(invite.expires_at).getTime() <= Date.now()) return "Expired";
  return "No longer works";
}

/* ── One link ─────────────────────────────────────────────────────────────── */

function InviteRow({ invite, onRevoke, onRemove, removing }) {
  const url = inviteUrl(invite.code);
  const live = invite.is_live;
  const [copied, setCopied] = useState(false);

  const copy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      // A refused clipboard is not an error worth saying anything about: the
      // link is on screen and selectable, which is the fallback anyway.
      setCopied(false);
    }
  }, [url]);

  useEffect(() => {
    if (!copied) return undefined;
    const t = setTimeout(() => setCopied(false), COPIED_FOR);
    return () => clearTimeout(t);
  }, [copied]);

  return (
    <li className={live ? "ilink" : "ilink ilink--dead"}>
      <div className="ilink__main">
        <div className="ilink__top">
          <span className="ilink__label">{invite.label || "Invite link"}</span>
          {/* Dimming is never the only thing that says a link is dead. */}
          {!live && <Chip>{deadReason(invite)}</Chip>}
        </div>
        <div className="ilink__meta">
          {live && (
            <>
              <em>{describeExpiry(invite.expires_at)}</em> ·{" "}
            </>
          )}
          <span>{describeUses(invite)}</span>
        </div>
        <div className="ilink__url">
          <code>{url}</code>
        </div>
      </div>
      <div className="ilink__acts">
        {live ? (
          <>
            {copied ? (
              <span className="qb-set__copied" role="status">
                <Icon name="good" /> Copied
              </span>
            ) : (
              <Button size="sm" aria-label={`Copy ${invite.label || "the invite link"}`} onClick={copy}>
                Copy
              </Button>
            )}
            <Button
              variant="ghost"
              size="sm"
              aria-label={`Revoke ${invite.label || "the invite link"}`}
              onClick={() => onRevoke(invite)}
            >
              Revoke
            </Button>
          </>
        ) : (
          <Button
            variant="ghost"
            size="sm"
            busy={removing}
            aria-label={`Remove ${invite.label || "the invite link"}`}
            onClick={() => onRemove(invite)}
          >
            Remove
          </Button>
        )}
      </div>
    </li>
  );
}

/* ── A new link (CA-223) ──────────────────────────────────────────────────── */

function NewLink({ onCreate, busy, failed, onRetry }) {
  const [label, setLabel] = useState("");
  const [days, setDays] = useState("7");
  const [uses, setUses] = useState("5");
  const expiryId = useId();
  const usesId = useId();

  return (
    <Form
      onSubmit={() =>
        onCreate({
          label: label.trim() || null,
          expires_in_days: Number(days),
          max_uses: uses === "" ? null : Number(uses),
        })
      }
    >
      <Field
        label={
          <>
            What it is for <span className="faint">· optional</span>
          </>
        }
        maxLength={100}
        placeholder="Autumn table"
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        hint="Only you see this. It is how you tell two links apart later."
      />
      <FormTwo>
        <div className="form__row">
          <span className="form__lab" id={expiryId}>
            Stops working after
          </span>
          <Segmented options={EXPIRIES} value={days} onChange={setDays} aria-labelledby={expiryId} />
        </div>
        <div className="form__row">
          <span className="form__lab" id={usesId}>
            Can be used
          </span>
          <Segmented options={USES} value={uses} onChange={setUses} aria-labelledby={usesId} />
        </div>
      </FormTwo>
      {failed && (
        <InlineError onRetry={onRetry}>
          The link was not made, and nothing has changed.
        </InlineError>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={busy}>
          {busy ? "Creating…" : "Make the link"}
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── The section ──────────────────────────────────────────────────────────── */

function Invites({ campaignId, campaign }) {
  const [invites, setInvites] = useState(null);
  const [approval, setApproval] = useState(Boolean(campaign.join_requires_approval));
  const [asking, setAsking] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [removed, setRemoved] = useState(null);

  const links = useAsync(async () => {
    const rows = await listCampaignInvites(campaignId);
    setInvites(rows ?? []);
  });
  const { run: loadLinks } = links;
  useEffect(() => {
    loadLinks();
  }, [loadLinks, campaignId]);

  // Who is waiting, for the count beside the toggle (CA-032). A failure here
  // leaves the line off rather than putting an error where a link would be:
  // the queue lives on another page and that page says so itself.
  const [waiting, setWaiting] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    listJoinRequests(campaignId, { signal: ctrl.signal })
      .then((rows) => setWaiting(Array.isArray(rows) ? rows.length : 0))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId]);

  const approve = useAsync(async (next) => {
    setApproval(next);
    try {
      await setJoinApproval(campaignId, next);
    } catch (e) {
      setApproval(!next);
      throw e;
    }
  });

  const create = useAsync(async (body) => {
    const invite = await createCampaignInvite(campaignId, body);
    setInvites((prev) => [invite, ...(prev ?? [])]);
  });

  const revoke = useAsync(async (invite) => {
    await revokeCampaignInvite(campaignId, invite.id);
    setInvites((prev) => (prev ?? []).filter((row) => row.id !== invite.id));
    setAsking(null);
  });

  const remove = useAsync(async (invite) => {
    setRemoving(invite.id);
    try {
      await revokeCampaignInvite(campaignId, invite.id);
      setInvites((prev) => (prev ?? []).filter((row) => row.id !== invite.id));
      setRemoved({ label: invite.label || "that link", reason: deadReason(invite) });
    } finally {
      setRemoving(null);
    }
  });

  return (
    <>
      <SectionBoundary name="Who may join">
        <Section first>
          <Toggle
            label="New members need my approval"
            hint="They wait in the member list until you say yes, and see nothing in the campaign meanwhile."
            checked={approval}
            onChange={(next) => approve.run(next)}
          />
          {waiting > 0 && (
            /* The link goes to today's member list; Members & characters
               (CAMP-8) takes it over when that page lands in this lane. */
            <p className="tog__link">
              <Link to={`/campaigns/${campaignId}`}>
                <Icon name="needs-you" />{" "}
                {waiting === 1 ? "1 person is waiting now" : `${waiting} people are waiting now`}
              </Link>
            </p>
          )}
          {approve.failed && (
            <InlineError onRetry={approve.retry}>
              That was not saved, so joining still works the way it did.
            </InlineError>
          )}
        </Section>
      </SectionBoundary>

      <SectionBoundary name="Links">
        <Section
          title={
            <>
              <Icon name="invite" /> Links
            </>
          }
        >
          {/* D12's lightest tier, minus the Undo the drawing gives it: there
              is no inverse of a revoke on the server, and remaking the link
              would hand back a different address. So it says what went and
              why it had stopped working, and stays until the next removal. */}
          {removed && (
            <Banner kind="quiet" title={`Removed “${removed.label}”`}>
              {removed.reason === "Used up"
                ? "It had run out of uses and was not letting anyone in."
                : removed.reason === "Expired"
                  ? "It had expired and was not letting anyone in."
                  : "It had stopped working and was not letting anyone in."}
            </Banner>
          )}
          {invites === null && !links.failed && <Busy>Loading the links…</Busy>}
          {links.failed && (
            <Banner
              kind="warn"
              title="The links would not load"
              actions={
                <Button size="sm" onClick={links.retry}>
                  Try again
                </Button>
              }
            >
              Nothing has changed: the links that were working still work.
            </Banner>
          )}
          {invites?.length > 0 && (
            <ul className="ilinks">
              {invites.map((invite) => (
                <InviteRow
                  key={invite.id}
                  invite={invite}
                  onRevoke={setAsking}
                  onRemove={(row) => remove.run(row)}
                  removing={removing === invite.id}
                />
              ))}
            </ul>
          )}
          {invites?.length === 0 && (
            <p className="muted qb-set__say">
              No invite links yet. Make one and send it to whoever you want at the table — they do
              not need an account first.
            </p>
          )}
          {remove.failed && (
            <InlineError onRetry={remove.retry}>
              That link was not removed, and it is still listed.
            </InlineError>
          )}
        </Section>
      </SectionBoundary>

      <SectionBoundary name="A new link">
        <Section
          title={
            <>
              <Icon name="add" /> A new link
            </>
          }
        >
          <NewLink
            onCreate={(body) => create.run(body)}
            busy={create.busy}
            failed={create.failed}
            onRetry={create.retry}
          />
        </Section>
      </SectionBoundary>

      {/* D12's middle tier: somebody may have this open right now, so it says
          what stopping it costs and what it does not touch. */}
      <Modal
        open={Boolean(asking)}
        onClose={() => setAsking(null)}
        tier="confirm"
        title={`Stop “${asking?.label || "this link"}” working?`}
        consequence={
          asking?.use_count > 0
            ? `Anyone who still has this link will not be able to join with it, including the ${
                asking.use_count === 1 ? "person" : `${asking.use_count} people`
              } it has already let in — they stay, this only stops new ones. You cannot turn it back on; make a new link instead.`
            : "Anyone who still has this link will not be able to join with it. You cannot turn it back on; make a new link instead."
        }
        confirmLabel="Stop it working"
        busy={revoke.busy}
        onConfirm={() => revoke.run(asking)}
      >
        {revoke.failed && (
          <InlineError>That link was not stopped, and it still works.</InlineError>
        )}
      </Modal>
    </>
  );
}

export default function CampaignSettingsInvites() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <Invites key={access.campaign?.id} campaignId={campaignId} campaign={access.campaign} />
    </SettingsSection>
  );
}
