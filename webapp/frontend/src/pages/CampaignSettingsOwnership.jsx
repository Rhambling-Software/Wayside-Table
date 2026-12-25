/**
 * Settings → Ownership (CAMP-11): who holds the campaign, and handing it on.
 *
 * **It is "Ownership", and the role controls stay where they are (D26).** Make
 * GM, Remove GM and the owner badge all live beside the person they affect, on
 * Members & characters, and this page says so rather than growing a second
 * copy of them. What is left is the transfer itself and a plain statement of
 * who holds what — which is worth a page, because ownership is the one thing
 * about a campaign nobody can see from anywhere else.
 *
 * **Owning and running are different things, and the page says both in the
 * same breath.** The owner may be a plain player (#644), and a campaign may
 * have no GM at all — that is a legitimate state and nothing here re-adds a
 * guard against it. "Run by" simply says nobody yet.
 *
 * **D57 / `IS-383`: stepping down.** The owner may stop being a GM only while
 * another member is one, so a campaign never ends up with nobody running it.
 * The control for it is on the member page, beside their own name, and it is
 * absent rather than greyed when there is no other GM — so all this page owes
 * is to say where it is, and only when it is there to be found.
 *
 * **`IS-195`: a slot, on a hosted server.** A campaign takes one of its
 * owner's campaign slots there, so taking one on may need one. Each side is
 * told what it needs to know and nothing about the other's: here, the owner
 * hears that whoever they choose may be asked to add a slot. What the
 * *recipient* sees — the offer, and whether they have a slot free — is the
 * SH-8 banner on their own campaign and Home (lane 1b, lane 2), not this page.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Form,
  FormActions,
  Icon,
  InlineError,
  KV,
  Section,
  SectionBoundary,
  Select,
  useAsync,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import {
  cancelOwnershipOffer,
  fetchMembers,
  fetchOwnershipOffer,
  offerOwnership,
} from "../api/campaigns.js";
import { fetchMyPlan } from "../api/plan.js";
import { MEMBERS } from "../vocabulary.js";

const SECTION = settingsSection("ownership");
const LEAD =
  "The owner is responsible for the campaign. It isn’t the same as running the table: you can own a campaign you play in.";

/**
 * When an offer runs out, as a date.
 *
 * A date and not an instant: the offer expires at the end of a day somebody is
 * thinking about in weeks, and D17's rule — one time, the reader's own, with
 * its abbreviation — is about the *times* a table sits down at. Exported so a
 * test can assert the sentence without pinning the machine's locale.
 */
export function offerExpiry(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

/** "Dana", "Dana and Marcus", "Dana, Marcus and Ines". */
function andList(names) {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function Ownership({ campaignId, campaign }) {
  const [offer, setOffer] = useState(undefined); // undefined = not asked yet
  const [chosen, setChosen] = useState("");

  const members = useAsync(() => fetchMembers(campaignId));
  const { run: loadMembers } = members;
  useEffect(() => {
    loadMembers();
  }, [loadMembers, campaignId]);

  const live = useAsync(async () => {
    setOffer((await fetchOwnershipOffer(campaignId)) ?? null);
  });
  const { run: loadOffer } = live;
  useEffect(() => {
    loadOffer();
  }, [loadOffer, campaignId]);

  // Whether this instance bills anybody (D49). Every instance today answers
  // no, and on one that does not bill, the slot sentence is simply absent.
  const [hosted, setHosted] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    fetchMyPlan({ signal: ctrl.signal })
      .then((d) => setHosted(Boolean(d?.hosted)))
      .catch(() => {});
    return () => ctrl.abort();
  }, []);

  const rows = members.status === "done" ? (members.result ?? []) : [];
  const ownerId = campaign.owner?.id;
  const gms = rows.filter((m) => m.role === "gm");
  const candidates = useMemo(() => rows.filter((m) => m.user_id !== ownerId), [rows, ownerId]);

  // D57 in one sentence: the step-down control exists on the member page only
  // while somebody else is GM, so this only points at it when it is there.
  const otherGms = gms.filter((m) => m.user_id !== ownerId);
  const ownerIsGm = gms.some((m) => m.user_id === ownerId);
  const canStepDown = ownerIsGm && otherGms.length > 0;

  const make = useAsync(async () => {
    setOffer(await offerOwnership(campaignId, chosen));
    setChosen("");
  });
  const cancel = useAsync(async () => {
    await cancelOwnershipOffer(campaignId);
    setOffer(null);
  });

  const runBy = gms.length
    ? andList(gms.map((m) => (m.user_id === ownerId ? `${m.display_name} (you)` : m.display_name)))
    : "Nobody yet";

  return (
    <>
      <SectionBoundary name="As it stands">
        <Section
          first
          title={
            <>
              <Icon name="owner" /> As it stands
            </>
          }
        >
          {members.failed ? (
            <Banner
              kind="warn"
              title="Wayside Table couldn’t load the campaign’s members"
              actions={
                <Button size="sm" onClick={members.retry}>
                  Try again
                </Button>
              }
            >
              Who owns it hasn’t changed. Try again in a moment.
            </Banner>
          ) : (
            <>
              <KV
                rows={[
                  [
                    "Owned by",
                    <>
                      <b>{campaign.owner?.display_name ?? "Nobody"}</b>
                      {campaign.is_owner && " (you)"}
                    </>,
                  ],
                  ["Run by", members.busy || members.status === "idle" ? "…" : runBy],
                  ["Members", members.status === "done" ? rows.length : "…"],
                ]}
              />
              <p className="form__hint">
                You set who runs the table beside each person on{" "}
                <Link className="textlink" to={`/campaigns/${campaignId}/members`}>{MEMBERS}</Link>.
                {canStepDown && (
                  <>
                    {" "}
                    While {andList(otherGms.map((m) => m.display_name))}{" "}
                    {otherGms.length === 1 ? "is" : "are"} GM too, you can step down there, beside
                    your own name, and still own the campaign.
                  </>
                )}
              </p>
            </>
          )}
        </Section>
      </SectionBoundary>

      <SectionBoundary name="Offer ownership">
        {offer === undefined ? (
          <Section
            title={
              <>
                <Icon name="clock" /> Offer ownership
              </>
            }
          >
            {live.failed ? (
              <Banner
                kind="warn"
                title="Wayside Table couldn’t load the ownership offer"
                actions={
                  <Button size="sm" onClick={live.retry}>
                    Try again
                  </Button>
                }
              >
                If you’ve offered the campaign to someone, that offer still stands.
              </Banner>
            ) : (
              <Busy>Loading…</Busy>
            )}
          </Section>
        ) : offer ? (
          /* The form goes while an offer is live: there is nothing useful to
             do until it is answered or cancelled. */
          <Section
            title={
              <>
                <Icon name="clock" /> Your ownership offer
              </>
            }
          >
            <Banner
              kind="quiet"
              icon="clock"
              title={`You have offered the campaign to ${offer.to_user?.display_name ?? "someone"}`}
              actions={
                <Button size="sm" busy={cancel.busy} onClick={() => cancel.run()}>
                  Cancel the offer
                </Button>
              }
            >
              Nothing changes until they accept.
              {offer.expires_at ? ` The offer expires on ${offerExpiry(offer.expires_at)}.` : ""}
            </Banner>
            {cancel.failed && (
              <InlineError onRetry={cancel.retry}>
                Wayside Table couldn’t cancel the offer. It’s still open.
              </InlineError>
            )}
          </Section>
        ) : (
          <Section
            title={
              <>
                <Icon name="members" /> Offer ownership
              </>
            }
          >
            <p className="muted qb-set__say">
              The person you choose has 7 days to accept. Nothing changes until they do. Then they can archive it, delete it and offer ownership to someone else, and you can’t. Everything else stays the same.
              {hosted && (
                <>
                  {" "}
                  <b>On this server a campaign takes 1 of its owner’s campaign slots</b>, so
                  Wayside Table may ask whoever you choose to add one before they can accept.
                </>
              )}
            </p>
            <Form onSubmit={() => make.run()}>
              <Select
                label="Offer it to"
                className="qb-set__to"
                value={chosen}
                disabled={candidates.length === 0}
                onChange={(e) => setChosen(e.target.value)}
                hint={
                  members.status === "done" && candidates.length === 0 ? (
                    <>
                      <Icon name="warning" /> There’s nobody to offer it to. Add someone to the campaign first.
                    </>
                  ) : undefined
                }
              >
                {candidates.length === 0 ? (
                  <option value="">
                    {members.failed
                      ? "The members didn’t load"
                      : members.status === "done"
                        ? "Nobody else is in this campaign yet"
                        : "Loading the members…"}
                  </option>
                ) : (
                  <>
                    <option value="">Choose someone…</option>
                    {candidates.map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.display_name}
                      </option>
                    ))}
                  </>
                )}
              </Select>
              {make.failed && (
                <InlineError onRetry={make.retry}>
                  Wayside Table couldn’t make the offer. You still own the campaign.
                </InlineError>
              )}
              <FormActions>
                <Button
                  type="submit"
                  variant="primary"
                  busy={make.busy}
                  /* A control that cannot work says why, beside it, rather
                     than sitting there greyed and silent. */
                  why={
                    candidates.length === 0
                      ? "There’s nobody else in this campaign to offer it to."
                      : !chosen
                        ? "Choose who to offer it to."
                        : undefined
                  }
                >
                  {make.busy ? "Offering…" : "Offer ownership"}
                </Button>
              </FormActions>
            </Form>
          </Section>
        )}
      </SectionBoundary>
    </>
  );
}

export default function CampaignSettingsOwnership() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <Ownership key={access.campaign?.id} campaignId={campaignId} campaign={access.campaign} />
    </SettingsSection>
  );
}
