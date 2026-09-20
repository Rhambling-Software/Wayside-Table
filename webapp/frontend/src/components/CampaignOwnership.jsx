/**
 * Campaign ownership on the campaign page (#644).
 *
 * The owner is a property of the campaign, not a role: they may be a GM or a
 * player, and owning shows them nothing a player cannot see. What it gives
 * them is the campaign-level decisions — who is a GM, archiving, deleting —
 * and the one thing that moves ownership itself: an offer the recipient has to
 * accept. Nothing changes until they do.
 *
 * Two pieces, because they belong in two places on the page:
 *
 * - `OwnershipNotices` sits at the top, with the other banners. It tells the
 *   owner their campaign has no GM, tells a recipient they have been offered
 *   ownership (Accept / Decline), and tells the owner an offer is waiting
 *   (Cancel). A banner that only appeared in the member list would be missed.
 * - `TransferOwnership` sits in the member list, where the owner is looking
 *   when they think about who should take the campaign on.
 *
 * The page holds the offer (`fetchOwnershipOffer`) and passes it to both, so
 * making an offer in one updates the other.
 */

import { useState } from "react";
import {
  acceptOwnershipOffer,
  cancelOwnershipOffer,
  declineOwnershipOffer,
  offerOwnership,
} from "../api/campaigns.js";

function formatDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function OwnershipNotices({
  campaign,
  currentUserId,
  hasGm,
  offer,
  onOfferChange,
  onCampaignChange,
  onError,
}) {
  const [busy, setBusy] = useState(false);
  const isOwner = Boolean(campaign?.is_owner);
  const isRecipient = Boolean(offer && offer.to_user?.id === currentUserId);

  const run = async (action) => {
    setBusy(true);
    try {
      await action();
    } catch (e) {
      onError?.(e.message);
    } finally {
      setBusy(false);
    }
  };

  const accept = () =>
    run(async () => {
      const updated = await acceptOwnershipOffer(campaign.id);
      onOfferChange(null);
      if (updated) onCampaignChange(updated);
    });
  const decline = () =>
    run(async () => {
      await declineOwnershipOffer(campaign.id);
      onOfferChange(null);
    });
  const cancel = () =>
    run(async () => {
      await cancelOwnershipOffer(campaign.id);
      onOfferChange(null);
    });

  return (
    <>
      {/* A campaign may have no GM since #644 — the last GM can step down.
          GM-only actions are refused until someone is appointed, and only the
          owner can appoint, so only the owner is told. */}
      {isOwner && !hasGm && (
        <section
          role="status"
          data-testid="no-gm-banner"
          className="mb-4 rounded-xl border border-amber-900/50 bg-amber-950/30 px-5 py-4"
        >
          <p className="text-sm font-semibold text-amber-300">This campaign has no GM.</p>
          <p className="mt-1 text-sm text-amber-100/80">
            Assign one: use <strong>Make GM</strong> beside a member below — you can choose
            yourself. Until then, anything only a GM can do — scheduling sessions, for one — is
            unavailable.
          </p>
        </section>
      )}

      {isRecipient && (
        <section
          role="status"
          data-testid="ownership-offer-received"
          className="mb-4 rounded-xl border border-indigo-900/50 bg-indigo-950/30 px-5 py-4"
        >
          <div className="flex items-start justify-between gap-4 flex-wrap">
            <div>
              <p className="text-sm font-semibold text-indigo-200">
                {offer.from_user?.display_name ?? "The owner"} has offered you ownership of this
                campaign.
              </p>
              <p className="mt-1 text-sm text-indigo-100/80">
                The owner decides who is a GM, and can archive or delete the campaign. It
                doesn&apos;t change your role or show you anything new. The offer expires on{" "}
                {formatDate(offer.expires_at)}.
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={accept}
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 transition disabled:opacity-50"
              >
                Accept
              </button>
              <button
                type="button"
                onClick={decline}
                disabled={busy}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition disabled:opacity-50"
              >
                Decline
              </button>
            </div>
          </div>
        </section>
      )}

      {isOwner && offer && (
        <section
          role="status"
          data-testid="ownership-offer-pending"
          className="mb-4 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-5 py-3"
        >
          <div className="flex items-center justify-between gap-4 flex-wrap">
            <p className="text-sm text-gray-700 dark:text-gray-300">
              Ownership offered to <strong>{offer.to_user?.display_name}</strong> — waiting for
              them to accept (expires {formatDate(offer.expires_at)}). You own the campaign until
              they do.
            </p>
            <button
              type="button"
              onClick={cancel}
              disabled={busy}
              className="shrink-0 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition disabled:opacity-50"
            >
              Cancel offer
            </button>
          </div>
        </section>
      )}
    </>
  );
}

export function TransferOwnership({ campaign, members, offer, onOfferChange, onError }) {
  const [open, setOpen] = useState(false);
  const [recipientId, setRecipientId] = useState("");
  const [busy, setBusy] = useState(false);

  // Only the owner transfers, and one offer at a time: while one is pending
  // the notice at the top of the page is where it is cancelled.
  if (!campaign?.is_owner || offer) return null;

  const candidates = members.filter((m) => m.user_id !== campaign.owner?.id);

  const submit = async (e) => {
    e.preventDefault();
    if (!recipientId) return;
    setBusy(true);
    try {
      const created = await offerOwnership(campaign.id, recipientId);
      onOfferChange(created);
      setOpen(false);
      setRecipientId("");
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusy(false);
    }
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={candidates.length === 0}
        title={candidates.length === 0 ? "Add another member first" : undefined}
        className="text-xs text-gray-500 hover:text-indigo-400 transition disabled:opacity-50"
      >
        Transfer ownership…
      </button>
    );
  }

  return (
    <form
      onSubmit={submit}
      className="mb-3 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950/40 p-3 space-y-2"
    >
      <label className="block text-xs text-gray-600 dark:text-gray-400">
        Offer ownership to
        <select
          aria-label="New owner"
          value={recipientId}
          onChange={(e) => setRecipientId(e.target.value)}
          className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1 text-sm"
        >
          <option value="">Choose a member…</option>
          {candidates.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name}
            </option>
          ))}
        </select>
      </label>
      <p className="text-xs text-gray-500">
        They have to accept, and the offer expires after 7 days. Nothing changes until they
        accept — then they can archive, delete, and choose GMs, and you can&apos;t. Your role
        stays as it is.
      </p>
      <div className="flex justify-end gap-2">
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            setRecipientId("");
          }}
          className="rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={!recipientId || busy}
          className="rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          {busy ? "Offering…" : "Offer ownership"}
        </button>
      </div>
    </form>
  );
}
