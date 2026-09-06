/**
 * InvitePanel — the shareable invite link, and the raw code behind it (#387).
 *
 * A GM inviting their first player used to have exactly one affordance: a 12px
 * "▼ Show invite code" disclosure, below the description and the Archive/Delete
 * row, that revealed an 11-character string with no instructions. Nothing said
 * what to do with it, and there was nowhere to paste it that did anything — the
 * player had to sign up first, find the Join button on their dashboard, and
 * type it in.
 *
 * So the link is the primary artifact here and the code is the fallback: a
 * `/join/<code>` URL can be pasted into a group chat and it explains itself.
 * The code stays visible because Discord and phones mangle links, and because
 * the dashboard's Join box still takes one.
 *
 * Rendered in two places — the member-list header and the "no account found"
 * branch of the member search — so it is a component rather than a block of
 * JSX repeated twice with one of the copies drifting.
 */

import { useEffect, useRef, useState } from "react";

/** The URL to hand to a player. Absolute, because it is going into a chat. */
export function inviteUrl(code) {
  const origin =
    typeof window !== "undefined" && window.location ? window.location.origin : "";
  return `${origin}/join/${code}`;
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
      {copied ? "Copied!" : label}
    </button>
  );
}

export default function InvitePanel({ code, onRegenerate, compact = false }) {
  if (!code) return null;
  const url = inviteUrl(code);

  return (
    <div className="space-y-1.5">
      {!compact && (
        <p className="text-xs text-gray-600 dark:text-gray-400">
          Send this link to your players. It works whether or not they already have a
          Quest Board account.
        </p>
      )}
      <div className="flex items-center gap-2">
        <code
          data-testid="invite-link"
          className="min-w-0 flex-1 truncate rounded bg-gray-100 dark:bg-gray-800 px-2.5 py-1.5 font-mono text-xs"
        >
          {url}
        </code>
        <CopyButton value={url} />
      </div>
      <div className="flex items-center gap-2 text-xs text-gray-500">
        <span className="shrink-0">Or the code:</span>
        <code className="min-w-0 flex-1 truncate font-mono tracking-widest text-gray-600 dark:text-gray-400">
          {code}
        </code>
        <CopyButton value={code} label="Copy code" />
        {onRegenerate && (
          <button
            type="button"
            onClick={onRegenerate}
            className="shrink-0 rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 transition"
          >
            Regenerate
          </button>
        )}
      </div>
    </div>
  );
}
