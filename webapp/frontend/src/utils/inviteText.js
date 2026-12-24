/** What the invite pages say about one invite link (#643). */

/** The URL to hand to a player. Absolute, because it is going into a chat. */
export function inviteUrl(code) {
  const origin =
    typeof window !== "undefined" && window.location ? window.location.origin : "";
  return `${origin}/join/${code}`;
}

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
