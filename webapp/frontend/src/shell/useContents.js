/**
 * What the Contents says, and what the app bar says above it (SH-1, SH-2).
 *
 * Pure functions plus one small hook, kept out of `AppFrame.jsx` because this
 * is the part with rules in it: which entry is current, which entries a player
 * may not see, and what the breadcrumb reads at each address. It is also the
 * part every lane touches — each one adds the entries for the pages it built —
 * so it is the file to open, not the frame.
 *
 * **The rollout rule (build plan §2): only pages that exist are listed.** A
 * Contents full of doors that lead nowhere is worse than a short one, so the
 * entries the redesign has drawn but not yet built are named in comments
 * against the lane that adds them, and nothing else.
 *
 * A `meta` comes back as lines rather than as markup, because this file has no
 * JSX in it on purpose: it is the one part of the shell that is worth testing
 * without rendering anything.
 */

import { useMemo } from "react";
import {
  ALL_CAMPAIGNS,
  HIGHLIGHTS,
  HOME,
  NEEDS_YOU,
  NEW_CAMPAIGN,
  PREP,
  PROFILE,
  SESSIONS,
  SUGGESTED_WIKI_UPDATES,
  TABLE_MODE,
  THE_SHELF,
  WIKI,
  WIKI_FRONT,
} from "../vocabulary.js";

/**
 * Which entry is current.
 *
 * Exact match first, then the longest `prefix` entry the address sits under.
 * The wiki is the only entry with children of its own — an article, a new
 * entry, a draft — and all of those are "you are in the wiki"; but
 * `…/wiki/proposals` is an entry in its own right and must win over the wiki
 * it sits under, which is what "longest" buys and what a plain `startsWith`
 * would get backwards.
 */
export function currentHref(entries, pathname) {
  const exact = entries.find((e) => e.href === pathname);
  if (exact) return exact.href;
  let best = null;
  for (const e of entries) {
    if (!e.prefix) continue;
    if (!pathname.startsWith(`${e.href}/`)) continue;
    if (!best || e.href.length > best.length) best = e.href;
  }
  return best;
}

/** Turn the flat definitions into the groups `Contents` draws. */
function toGroups(defs, pathname) {
  const here = currentHref(
    defs.flatMap((g) => g.items),
    pathname,
  );
  return defs
    .filter((g) => g.items.length > 0)
    .map((g) => ({
      label: g.label,
      // Named one by one rather than spread: `prefix` and `crumb` are this
      // file's business and have nothing to say to the component.
      items: g.items.map((item) => ({
        id: item.id,
        label: item.label,
        icon: item.icon,
        count: item.count,
        href: item.href,
        current: item.href === here,
      })),
    }));
}

/* ── Home ────────────────────────────────────────────────────────────────── */

/**
 * Home's Contents: where you are, what needs you, and every campaign you are
 * in — one campaign is still a row and none says so, never a dropdown that
 * hides the list until there are two (SH-018, SH-019).
 */
export function homeContents({ name, campaigns = [], needs, pathname }) {
  const live = campaigns.filter((c) => !c.is_archived);
  const defs = [
    {
      label: "Contents",
      items: [
        { id: "home", label: HOME, href: "/dashboard" },
        // A count, not a badge: the same list the page below shows under the
        // same name, so the number has somewhere to lead.
        { id: "needs", label: NEEDS_YOU, href: "/dashboard#needs-you", count: needs ?? undefined },
      ],
    },
    {
      label: "Campaigns",
      items: live.map((c) => ({
        id: c.id,
        label: c.name,
        // The kit reuses `thisweek`'s key for these rows, so each one names its
        // own icon rather than taking the key's.
        icon: "campaigns",
        href: `/campaigns/${c.id}`,
      })),
    },
  ];

  const metaLines =
    live.length === 0
      ? // The kit draws this as a faint line under an empty Campaigns group.
        // `Contents` has no slot for one — a group is a label and a list — so
        // it is said here, where there is a slot and where it reads as one
        // thought rather than a heading over an empty box.
        ["No campaigns yet", "Start one from Home, or open an invite link."]
      : [live.length === 1 ? "1 campaign" : `${live.length} campaigns`];

  return { title: name || "Quest Board", metaLines, groups: toGroups(defs, pathname), defs };
}

/* ── Inside a campaign ───────────────────────────────────────────────────── */

/**
 * A campaign's Contents.
 *
 * Three groups and the way out. What is *not* here is the point: This week,
 * Storyline, Members & characters, Table rules & safety and Settings (lane 3),
 * Discussions (lane 7), and the wiki's six type groups and Wiki health (lane
 * 8) are all drawn, and none of them has a page yet.
 */
export function campaignContents({ campaign, campaignId, pathname }) {
  const at = (suffix = "") => `/campaigns/${campaignId}${suffix}`;
  const gm = campaign?.my_role === "gm";

  const defs = [
    {
      label: "Contents",
      items: [
        // lane 3 adds This week above this, and the campaign's landing role
        // moves to it.
        { id: "sessions", label: SESSIONS, href: at() },
        // lane 7 adds Discussions here; lane 3 adds Storyline, Members &
        // characters, Table rules & safety and Settings.
        { id: "highlights", label: HIGHLIGHTS, href: at("/highlights") },
        { id: "analytics", label: "Analytics", href: at("/analytics") },
      ],
    },
    {
      label: "The wiki",
      items: [
        // Current for everything under it — an article, a new entry, a draft.
        // lane 8 adds the six type groups under this one.
        { id: "wiki", label: WIKI_FRONT, crumb: WIKI, href: at("/wiki"), prefix: true },
      ],
    },
    {
      label: "Running it",
      // Empty for a player, and then dropped: every door in it is GM-gated on
      // the server too, so a player who followed one would only be bounced.
      items: gm
        ? [
            { id: "prep", label: PREP, href: at("/planning") },
            { id: "suggestions", label: SUGGESTED_WIKI_UPDATES, href: at("/wiki/proposals") },
            // lane 8 adds Wiki health.
          ]
        : [],
    },
  ];

  return {
    title: campaign?.name ?? "Campaign",
    // Two lines, as the rail draws it: what you are playing, then what you are
    // to it. The character's name would be a second request for one word, so a
    // player is just a player until Members & characters is in hand (lane 3).
    metaLines: [campaign?.game_system, gm ? "You run it" : "You're a player"].filter(Boolean),
    groups: toGroups(defs, pathname),
    back: { label: ALL_CAMPAIGNS, href: "/dashboard" },
    defs,
  };
}

/* ── The bar above it ────────────────────────────────────────────────────── */

/** The trail a session address gets in the crumb, or null if it is not one. */
function sessionTrail(pathname) {
  const m = /^\/sessions\/([^/]+)(?:\/(shelf|table))?$/.exec(pathname);
  if (!m) return null;
  // A session has no number to show until the redesign's session record has
  // one, so "Session" is the whole of it; lane 4 makes it "Session 14".
  if (m[2] === "shelf") return [{ label: "Session", href: `/sessions/${m[1]}` }, { label: THE_SHELF }];
  if (m[2] === "table") return [{ label: "Session", href: `/sessions/${m[1]}` }, { label: TABLE_MODE }];
  return [{ label: "Session" }];
}

/** The label for the page you are on, taken from the entry that is current. */
function pageLabel(defs, pathname) {
  if (!defs) return null;
  const items = defs.flatMap((g) => g.items);
  const here = currentHref(items, pathname);
  const item = items.find((i) => i.href === here);
  return item ? (item.crumb ?? item.label) : null;
}

/**
 * The pages that are nobody's campaign. `/campaigns/new` is one of them
 * despite its address: starting a campaign happens before there is one
 * (HOME-2), so the crumb reads "Home › New campaign" and the Contents stays
 * Home's.
 */
const OUTSIDE = { "/profile": PROFILE, "/admin": "Admin", "/campaigns/new": NEW_CAMPAIGN };

/**
 * The breadcrumb, the phone's title and its sub-line — one answer, because
 * they are the same fact in two shapes and the container query, not the
 * caller, decides which is drawn.
 */
export function barFor({ pathname, campaign, campaignId, defs }) {
  if (!campaignId) {
    const outside = OUTSIDE[pathname];
    if (outside) return { crumb: [{ label: HOME, href: "/dashboard" }, { label: outside }], title: outside };
    return { crumb: [{ label: HOME }], title: HOME };
  }

  const root = { label: campaign?.name ?? "Campaign", href: `/campaigns/${campaignId}` };
  const trail = sessionTrail(pathname) ?? [{ label: pageLabel(defs, pathname) ?? SESSIONS }];
  return {
    crumb: [root, ...trail],
    title: trail[trail.length - 1].label,
    sub: root.label,
  };
}

/**
 * The Contents and the bar for wherever you are.
 *
 * One hook, so the two can never disagree about which entry is current: the
 * crumb's last item *is* the Contents entry that is current, and working them
 * out separately is how they drift apart.
 */
export function useShellPlace({ pathname, user, campaigns, campaign, campaignId, needs }) {
  return useMemo(() => {
    const { defs, ...contents } = campaignId
      ? campaignContents({ campaign, campaignId, pathname })
      : homeContents({
          name: user?.effective_display_name ?? user?.display_name,
          campaigns,
          needs,
          pathname,
        });
    return { contents, bar: barFor({ pathname, campaign, campaignId, defs }) };
  }, [pathname, user, campaigns, campaign, campaignId, needs]);
}
