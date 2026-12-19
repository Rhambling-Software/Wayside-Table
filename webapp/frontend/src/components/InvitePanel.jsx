/**
 * InvitePanel — a campaign's invite links, and who has to be let in (#387, #643).
 *
 * #387 made the shareable `/join/<code>` link the primary way to invite a
 * player. It was one link per campaign, though, and it never expired or ran
 * out: pasted into a group chat once, it stayed a way into that campaign's
 * transcripts and summaries until somebody remembered "Regenerate".
 *
 * So since #643 this is a list. Each invite shows what a GM needs to decide
 * whether it is still safe to leave lying around — its label, how long it has
 * left, how many of its uses are gone — with Copy and Revoke beside it. A new
 * link is made with an expiry (a week unless the GM says otherwise) and an
 * optional use limit; "Regenerate" is gone, because revoke-plus-new says what
 * it does. Links that have expired or run out stay listed, marked, so a GM can
 * see that the link they sent last month has stopped working rather than
 * wonder where it went.
 *
 * The "New members need my approval" toggle lives here too: it decides what an
 * invite *does* when someone uses it, and this is where a GM is standing when
 * they think about that.
 *
 * Rendered in two places — the member-list header, and in `compact` form in
 * the "no account found" branch of the member search, which only needs a link
 * to hand over.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  createCampaignInvite,
  listCampaignInvites,
  revokeCampaignInvite,
  setJoinApproval,
} from "../api/invites.js";

/** The URL to hand to a player. Absolute, because it is going into a chat. */
export function inviteUrl(code) {
  const origin =
    typeof window !== "undefined" && window.location ? window.location.origin : "";
  return `${origin}/join/${code}`;
}

export const EXPIRY_CHOICES = [
  { days: 1, label: "1 day" },
  { days: 7, label: "7 days" },
  { days: 30, label: "30 days" },
];
export const USE_CHOICES = [
  { value: "1", label: "1 use" },
  { value: "5", label: "5 uses" },
  { value: "10", label: "10 uses" },
  { value: "", label: "Unlimited" },
];

function plural(n, word) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** "expires in 3 days", in the largest whole unit that is not zero. */
export function describeExpiry(expiresAt, now = Date.now()) {
  if (!expiresAt) return "never expires";
  const ms = new Date(expiresAt).getTime() - now;
  if (ms <= 0) return "expired";
  const minutes = Math.floor(ms / 60_000);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  if (days >= 1) return `expires in ${plural(days, "day")}`;
  if (hours >= 1) return `expires in ${plural(hours, "hour")}`;
  if (minutes >= 1) return `expires in ${plural(minutes, "minute")}`;
  return "expires in under a minute";
}

/** "2 of 5 used", or a plain count when the invite has no limit. */
export function describeUses({ use_count: used, max_uses: max }) {
  if (max == null) return `${used} used · no limit`;
  return `${used} of ${max} used`;
}

/** Why a listed invite no longer works, for the row's status text. */
function deadReason(invite, now = Date.now()) {
  if (invite.max_uses != null && invite.use_count >= invite.max_uses) return "Used up";
  if (invite.expires_at && new Date(invite.expires_at).getTime() <= now) return "Expired";
  return "No longer works";
}

function CopyButton({ value, label = "Copy link" }) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef(null);

  // Without this, a copy on a panel that then closes (or a campaign page left
  // during the two seconds) sets state on an unmounted component.
  useEffect(() => () => clearTimeout(timerRef.current), []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      timerRef.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      // A refused clipboard is not an error worth a banner: the link is on
      // screen and selectable, which is the fallback anyway.
      setCopied(false);
    }
  };

  return (
    <button
      type="button"
      onClick={copy}
      className="shrink-0 rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
    >
      {copied ? "Link copied" : label}
    </button>
  );
}

const buttonClass =
  "shrink-0 rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition disabled:opacity-50";
const selectClass =
  "rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500";

function InviteRow({ invite, onRevoke, busy }) {
  const url = inviteUrl(invite.code);
  const live = invite.is_live;
  return (
    <li
      data-testid="invite-row"
      className={`rounded-lg border border-gray-200 dark:border-gray-800 p-2 space-y-1.5 ${live ? "" : "opacity-60"}`}
    >
      <div className="flex flex-wrap items-baseline gap-x-2 text-xs">
        <span className="font-medium text-gray-800 dark:text-gray-200">
          {invite.label || "Invite link"}
        </span>
        {live ? (
          <span className="text-gray-500">{describeExpiry(invite.expires_at)}</span>
        ) : (
          <span className="text-amber-700 dark:text-amber-400">{deadReason(invite)}</span>
        )}
        <span className="text-gray-500">{describeUses(invite)}</span>
      </div>
      <div className="flex items-center gap-2">
        <code
          data-testid={live ? "invite-link" : undefined}
          className="min-w-0 flex-1 truncate rounded bg-gray-100 dark:bg-gray-800 px-2.5 py-1.5 font-mono text-xs"
        >
          {url}
        </code>
        {live && <CopyButton value={url} />}
        <button
          type="button"
          onClick={() => onRevoke(invite)}
          disabled={busy}
          className={`${buttonClass} text-gray-600 dark:text-gray-400`}
        >
          {live ? "Revoke link" : "Remove link"}
        </button>
      </div>
    </li>
  );
}

function NewInviteForm({ onCreate, onCancel, busy }) {
  const [label, setLabel] = useState("");
  const [days, setDays] = useState("7");
  const [uses, setUses] = useState("");

  const submit = (e) => {
    e.preventDefault();
    onCreate({
      label: label.trim() || null,
      expires_in_days: Number(days),
      max_uses: uses === "" ? null : Number(uses),
    });
  };

  return (
    <form
      onSubmit={submit}
      aria-label="New invite link"
      className="rounded-lg border border-gray-200 dark:border-gray-800 p-2 space-y-2"
    >
      <input
        type="text"
        aria-label="Label (optional)"
        placeholder="Label, e.g. for Sam (optional)"
        maxLength={100}
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        className="w-full rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
      />
      <div className="flex flex-wrap items-center gap-2 text-xs text-gray-600 dark:text-gray-400">
        <label className="flex items-center gap-1">
          Expires after
          <select aria-label="Expires after" value={days} onChange={(e) => setDays(e.target.value)} className={selectClass}>
            {EXPIRY_CHOICES.map((c) => (
              <option key={c.days} value={String(c.days)}>{c.label}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-1">
          Can be used
          <select aria-label="Can be used" value={uses} onChange={(e) => setUses(e.target.value)} className={selectClass}>
            {USE_CHOICES.map((c) => (
              <option key={c.label} value={c.value}>{c.label}</option>
            ))}
          </select>
        </label>
        <div className="ml-auto flex gap-2">
          <button type="button" onClick={onCancel} className={buttonClass}>
            Cancel
          </button>
          <button
            type="submit"
            disabled={busy}
            className="shrink-0 rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 transition disabled:opacity-50"
          >
            {busy ? "Creating…" : "Create link"}
          </button>
        </div>
      </div>
    </form>
  );
}

export default function InvitePanel({
  campaignId,
  joinRequiresApproval = false,
  onApprovalChange,
  compact = false,
}) {
  const [invites, setInvites] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [showForm, setShowForm] = useState(false);

  useEffect(() => {
    if (!campaignId) return undefined;
    const controller = new AbortController();
    listCampaignInvites(campaignId, { signal: controller.signal })
      .then((rows) => setInvites(rows ?? []))
      .catch((e) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setInvites([]);
      });
    return () => controller.abort();
  }, [campaignId]);

  const create = useCallback(
    async (body) => {
      setBusy(true);
      setError(null);
      try {
        const invite = await createCampaignInvite(campaignId, body);
        setInvites((prev) => [invite, ...(prev ?? [])]);
        setShowForm(false);
      } catch (e) {
        setError(e.message);
      } finally {
        setBusy(false);
      }
    },
    [campaignId],
  );

  const revoke = useCallback(
    async (invite) => {
      if (
        invite.is_live &&
        !confirm("Revoke this invite link? Anyone who hasn’t used it yet can’t join with it, and this can’t be undone.")
      ) {
        return;
      }
      setBusy(true);
      setError(null);
      try {
        await revokeCampaignInvite(campaignId, invite.id);
        setInvites((prev) => (prev ?? []).filter((row) => row.id !== invite.id));
      } catch (e) {
        setError(e.message);
      } finally {
        setBusy(false);
      }
    },
    [campaignId],
  );

  const toggleApproval = async (e) => {
    const next = e.target.checked;
    setBusy(true);
    setError(null);
    try {
      const updated = await setJoinApproval(campaignId, next);
      onApprovalChange?.(updated);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  if (!campaignId) return null;
  if (invites === null) {
    return <p className="text-xs text-gray-500">Loading invite links…</p>;
  }

  const live = invites.filter((invite) => invite.is_live);

  if (compact) {
    const newest = live[0];
    return (
      <div className="space-y-1.5">
        {newest ? (
          <div className="flex items-center gap-2">
            <code
              data-testid="invite-link"
              className="min-w-0 flex-1 truncate rounded bg-gray-100 dark:bg-gray-800 px-2.5 py-1.5 font-mono text-xs"
            >
              {inviteUrl(newest.code)}
            </code>
            <CopyButton value={inviteUrl(newest.code)} />
          </div>
        ) : (
          <button
            type="button"
            onClick={() => create({ expires_in_days: 7, max_uses: null, label: null })}
            disabled={busy}
            className={buttonClass}
          >
            {busy ? "Creating…" : "Create an invite link"}
          </button>
        )}
        {error && <p className="text-xs text-red-500 dark:text-red-400">{error}</p>}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-gray-600 dark:text-gray-400">
        Send a link to your players. It works whether or not they already have a
        Quest Board account, and stops working when it expires or runs out.
      </p>

      <label className="flex items-start gap-2 text-xs text-gray-700 dark:text-gray-300">
        <input
          type="checkbox"
          checked={joinRequiresApproval}
          onChange={toggleApproval}
          disabled={busy}
          className="mt-0.5"
        />
        <span>
          New members need my approval
          <span className="block text-gray-500">
            {joinRequiresApproval
              ? "People who use a link wait in the member list until you approve them."
              : "Anyone with a working link joins straight away."}
          </span>
        </span>
      </label>

      {invites.length > 0 ? (
        <ul className="space-y-1.5">
          {invites.map((invite) => (
            <InviteRow key={invite.id} invite={invite} onRevoke={revoke} busy={busy} />
          ))}
        </ul>
      ) : (
        <p className="text-xs text-gray-500">No invite links yet.</p>
      )}

      {showForm ? (
        <NewInviteForm onCreate={create} onCancel={() => setShowForm(false)} busy={busy} />
      ) : (
        <button type="button" onClick={() => setShowForm(true)} className={buttonClass}>
          Create an invite link
        </button>
      )}

      {error && <p className="text-xs text-red-500 dark:text-red-400">{error}</p>}
    </div>
  );
}
