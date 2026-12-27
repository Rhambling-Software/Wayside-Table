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
  DISCUSSIONS,
  HIGHLIGHTS,
  HANDOUTS,
  HOME,
  MEMBERS,
  NEEDS_YOU,
  NEW_CAMPAIGN,
  NOTIFICATIONS,
  PARTY,
  PEOPLE,
  PLACES,
  PLAN_AND_BILLING,
  PLANNING,
  PREP,
  PROFILE,
  QUESTS,
  THE_MAP,
  REVIEW,
  RULES_AND_BESTIARY,
  SEARCH,
  SESSIONS,
  SETTINGS,
  STORYLINE,
  SUGGESTED_WIKI_UPDATES,
  TABLE_MODE,
  TABLE_RULES,
  TALK,
  THE_GROUPS,
  THE_SHELF,
  THINGS,
  EVENTS,
  LORE_GROUP,
  THIS_WEEK,
  WIKI,
  WIKI_FRONT,
  WIKI_HEALTH,
  YOU,
  pageTitle,
  sessionLabel,
} from "../vocabulary.js";
import { settingsFor, settingsSection } from "./settingsSections.js";
import { BUILT_ADMIN_SECTIONS, adminSection } from "./adminSections.js";
import { addonHref, addonPageAt } from "../hooks/useAddon.js";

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

/**
 * Turn the flat definitions into the groups `Contents` draws.
 *
 * `inside` names an entry that is current whatever the address says: a
 * session's own pages live at `/sessions/:id`, under no campaign address, yet
 * you are inside that campaign's Sessions while you are on one (#760).
 */
function toGroups(defs, pathname, section, inside = null) {
  const here = inside
    ? defs.flatMap((g) => g.items).find((i) => i.id === inside)?.href
    : currentHref(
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
        ...(item.countTitle ? { countTitle: item.countTitle } : {}),
        href: item.href,
        current: item.href === here,
        // A page with sections hangs them under its own entry, and only while
        // you are on it — `Contents` draws `sub` for the current entry alone.
        sub: item.sub?.map((s) => ({ ...s, current: s.id === section })),
        // What the sub-list is *of* — "Session 14" under Sessions (#760).
        ...(item.subHead ? { subHead: item.subHead } : {}),
      })),
    }));
}

/* ── You ─────────────────────────────────────────────────────────────────── */

/**
 * Profile's sections, in the order the page draws them (HOME-5, D21).
 *
 * The same list as `pages/Profile.jsx`'s `PROFILE_SECTIONS` and deliberately
 * not imported from it: the Contents must not pull a lazily-loaded page's
 * chunk into the shell's, which is what an import here would do on every
 * screen. A test asserts the two are the same list.
 */
export const PROFILE_SUB = [
  { id: "p-you", label: "You" },
  { id: "p-when", label: "When you can play" },
  { id: "p-notify", label: NOTIFICATIONS },
  { id: "p-signin", label: "Signing in" },
  { id: "p-accounts", label: "Connected accounts" },
  { id: "p-cal", label: "Calendar" },
  { id: "p-data", label: "Your data and leaving" },
];

/**
 * Other names a fragment may arrive under.
 *
 * The bell's panel has linked to `/profile#notifications` since #655 and that
 * address is in people's history, so the page answers to it as well as to the
 * drawing's `p-notify` and the Contents follows suit.
 *
 * The session page has the second (#730): the vote email has linked to
 * `/sessions/:id#vote` since before the page had sections
 * (`notification_service.py`), and the section it means is now `times`, "Times
 * to vote on". Two, not a scheme — each is an address already in people's
 * inboxes, and a new section gets the id it is called by.
 */
export const SECTION_ALIASES = { notifications: "p-notify", vote: "times" };

/**
 * A page that *is* one of another page's sections, and which one.
 *
 * `/profile/notifications` renders Profile's Notifications section as a page
 * of its own (#655 puts delivery settings with the person). In the Contents it
 * is therefore where it reads as being: inside Profile, at Notifications —
 * which is also why Profile's entry is a `prefix`.
 */
export const SECTION_FOR_PATH = { "/profile/notifications": "p-notify" };

/**
 * The "You" group, which is there only while you are on one of its pages.
 *
 * Lane 1 kept the desktop Contents free of a You group on purpose — the
 * identity disc is two inches away on every screen, and a second copy is only
 * a second thing to keep in step. But a page you are *on* needs somewhere to
 * hang its sections from, so Profile and Plan & billing appear here while
 * open and nowhere else (lane 1b, "Decided while drawing").
 */
function youGroup({ pathname, billing, addonPages }) {
  const added = addonPages.filter((page) => page.slot === "account");
  if (!pathname.startsWith("/profile") && !addonPageAt(added, pathname)) return null;
  const items = [
    {
      id: "profile",
      label: PROFILE,
      href: "/profile",
      // Current for `/profile/notifications` as well, which is one of these
      // sections drawn as a page — but never for `/profile/plan`, which is a
      // page in its own right. On a hosted instance its own entry below is an
      // exact match and would win anyway; on a self-hosted one there is no
      // such entry, and without this Profile would light up instead.
      prefix: pathname !== "/profile/plan",
      sub: PROFILE_SUB.map((s) => ({ ...s, href: `/profile#${s.id}` })),
    },
  ];
  if (billing) {
    items.push({
      id: "billing",
      label: PLAN_AND_BILLING,
      icon: "owner",
      href: "/profile/plan",
    });
  }
  for (const page of added) {
    items.push({ id: `addon-${page.path}`, label: page.label, icon: "owner", href: addonHref(page), prefix: true });
  }
  return { label: YOU, items };
}

/** How the Contents knows an add-on's page in Admin's list. */
const addonSection = (page) => `addon-${page.path}`;

/* ── Home ────────────────────────────────────────────────────────────────── */

/**
 * "This instance", Admin's own group (D21, lane 9 page 4a). It holds the
 * server's Rules library for everyone (D305, #1241) and, for an administrator
 * alone, Admin under it: an administrator is also a player on their own
 * campaigns most of the time, and a permanent second cupboard in every
 * Contents would outweigh how rarely it is opened. `AppFrame.jsx` reads this
 * group's label to keep the phone sheet's account rows from naming Admin
 * twice, which still only ever happens for an administrator. Admin's sub-list is `adminSections.js`'s built sections, the same
 * list the index draws rows for, so the two can never disagree about what
 * exists yet.
 *
 * `hosted` is the same fact `billing` already is everywhere else in this file
 * (`GET /api/me/plan`, `AppFrame.jsx`'s `useHostedPlan`): Plans & entitlements
 * (`hostedOnly`, page 4d) is `built: true` but stays out of this sub-list on
 * every server that exists today, the same extra gate `AdminIndex.jsx`'s
 * `GROUPS` applies to the index itself, so the two can still never disagree.
 */
function adminGroup({ isAdmin, at, hosted, addonPages }) {
  // The server's rules library is for everyone signed in (D305, #1241), so the
  // group is too; Admin and its sub-list are still an administrator's alone.
  const items = [{ id: "library", label: "Rules library", icon: "rules", href: "/rules" }];
  if (isAdmin) {
    items.push({
      id: "admin",
      label: "Admin",
      icon: "settings",
      href: "/admin",
      // Current for every section under it (`IS-310`'s rule, as Settings'
      // own entry is), which is what puts the sub-list on screen.
      prefix: true,
      sub: [
        ...BUILT_ADMIN_SECTIONS.filter((s) => !s.hostedOnly || hosted).map((s) => ({
          id: s.id,
          label: s.label,
          href: at(`/admin/${s.id}`),
        })),
        ...addonPages
          .filter((page) => page.slot === "admin")
          .map((page) => ({ id: addonSection(page), label: page.label, href: at(addonHref(page)) })),
      ],
    });
  }
  return { label: "This instance", items };
}

/**
 * Home's Contents: where you are, what needs you, and every campaign you are
 * in — one campaign is still a row and none says so, never a dropdown that
 * hides the list until there are two (SH-018, SH-019).
 */
export function homeContents({ name, campaigns = [], needs, pathname, billing, section, isAdmin = false, addonPages = [] }) {
  const live = campaigns.filter((c) => !c.is_archived);
  const you = youGroup({ pathname, billing, addonPages });
  // Admin's sub-list holds absolute addresses already (unlike a campaign's
  // sections, there is no id to interpolate under), so `at` is the identity —
  // named to read the same way `campaignContents`' does at its call site.
  const admin = adminGroup({ isAdmin, at: (href) => href, hosted: billing, addonPages });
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
    ...(you ? [you] : []),
    ...(admin ? [admin] : []),
  ];

  const adminAddon = isAdmin && addonPageAt(addonPages.filter((page) => page.slot === "admin"), pathname);

  const metaLines =
    live.length === 0
      ? // The kit draws this as a faint line under an empty Campaigns group.
        // `Contents` has no slot for one — a group is a label and a list — so
        // it is said here, where there is a slot and where it reads as one
        // thought rather than a heading over an empty box.
        ["No campaigns yet", "Start one from Home, or open an invite link."]
      : [live.length === 1 ? "1 campaign" : `${live.length} campaigns`];

  return {
    title: name || "Wayside Table",
    metaLines,
    // An add-on's page in Admin's list isn't under `/admin`, so it says it is.
    groups: toGroups(defs, pathname, adminAddon ? addonSection(adminAddon) : section, adminAddon ? "admin" : null),
    defs,
  };
}

/* ── Inside a campaign ───────────────────────────────────────────────────── */

/**
 * A campaign's Contents.
 *
 * The campaign's own pages, the wiki's, and for a GM Running it. Discussions'
 * count comes from the frame's `talk` counts.
 *
 * `talk` is the frame's one read of `…/talk-counts`: Discussions' unread
 * count, and — for a GM only — how many wait in Table rules & safety
 * (IS-212). The server sends a player null there, and a player is never
 * shown a number on it.
 *
 * **Settings is the GM's and the owner's** and is absent for anybody else —
 * the whole cupboard, not a greyed row (D45 moved what a member reads of it to
 * This week). The owner may hold the Player role (#644) and Ownership and
 * Archive are still theirs, so an owner who only plays gets the door and
 * exactly those two sections behind it (D93); a GM who does not own the
 * campaign gets everything but Ownership. Which is `settingsFor`, the same
 * answer the Settings index draws its rows from, read off the list row's
 * `is_owner`.
 *
 * It is the one entry that opens into sections of its own (D21, `IS-310`): its
 * sections arrive as a sub-list under it, and `Contents` draws a `sub` only
 * while its entry is current, so the rail carries the extra rows only while
 * you are in Settings. `section` is which of them you are on, and it comes
 * from the address rather than from a scroll position — these are pages. Only
 * the sections that exist are listed, which is `settingsSections.js`'s `built`
 * flag.
 */
export function campaignContents({ campaign, campaignId, pathname, section, session = null, sheet = null, talk = null, wikiWaiting = null }) {
  const at = (suffix = "") => `/campaigns/${campaignId}${suffix}`;
  // On a character's sheet (lane 11 PR 9) the wiki group the person is in is
  // where the rail says you are, with the sheet's own pages under it.
  const onSheet = isSheetAddress(pathname, sheet, campaignId);
  const sheetGroup = onSheet ? (SHEET_GROUP_ENTRY[sheet.group] ?? "wiki") : null;
  const gm = campaign?.my_role === "gm";
  // On one of a session's own pages, Sessions is where you are, and the rail
  // names the session under it the way the drawing does: "Session 14" (D86).
  // Only for the session the page itself declared, so a stale declaration
  // can never put the wrong number there.
  const onSession = Boolean(session) && sessionIdOf(pathname) === session.id;
  const place = onSession ? SESSION_ADDRESS.exec(pathname)?.[2] : null;
  const onReview = place === "review";
  // A session's prep sheet is a session's page, but it is not in Sessions:
  // it is the GM's, under Running it, and that is where the rail says you are
  // (CA-183, lane 6).
  const onPrep = place === "prep";
  // The session the GM would prep next, from the campaign list (being played,
  // else the soonest coming): "Prep · Session 14" goes straight to its sheet.
  const prepSession = campaign?.prep_session ?? null;
  // The sections this reader may open, which is also whether Settings is
  // there at all: a GM's, an owner's, or both (D93). Nobody's is none.
  const mine = settingsFor({ gm, owner: Boolean(campaign?.is_owner) });

  const defs = [
    {
      label: "Contents",
      items: [
        { id: "thisweek", label: THIS_WEEK, href: at() },
        // Current for the new-session form under it too (CAMP-3): the form is
        // reached from this list and Cancel goes back to it, so it is the
        // entry a person is still inside while they fill it in.
        {
          id: "sessions",
          label: SESSIONS,
          href: at("/sessions"),
          prefix: true,
          ...(onSession && !onPrep ? { subHead: sessionLabel(session) } : {}),
          // And the session page's own headings under it, which the page says
          // because they differ by its state (#730): a vote is "Times to vote
          // on · Who is in · Notes", pencilled in is "When · Could you make
          // it? · Notes". Anchors, so `section` is a scroll position here.
          ...(onSession && !onPrep && session.sections?.length
            ? {
                sub: session.sections.map((s) => ({
                  id: s.id,
                  label: s.label,
                  // On the GM's Review tab (D27) its own headings are its
                  // own address's: "Still to do" is a place on Review, not a
                  // jump back to Read.
                  href: `/sessions/${session.id}${onReview ? "/review" : ""}#${s.id}`,
                })),
              }
            : {}),
        },
        // The board (CAMP-19, IS-157, lane 7). Current for a thread and the
        // new-thread form under it. Its count is how many threads have
        // something new for this reader, and none when there is nothing.
        {
          id: "discussions",
          label: DISCUSSIONS,
          icon: "discussions",
          href: at("/discussions"),
          prefix: true,
          count: talk?.discussions_unread || undefined,
        },
        { id: "highlights", label: HIGHLIGHTS, href: at("/highlights") },
        // The story and the timeline (D47, CAMP-6). Its own address since the
        // split: the wiki keeps `/wiki`.
        { id: "storyline", label: STORYLINE, href: at("/storyline") },
        // Who is at this table and who they play (CAMP-8). The key is not in
        // `CONTENTS_ICONS` — `members` there is the *person* icon Profile
        // uses — so the entry names its own, as the kit's own list does.
        { id: "members", label: MEMBERS, icon: "members", href: at("/members") },
        // Lines, veils and the anonymous queue (CAMP-18, IS-204). Every member
        // reads it; the count is the GM's alone — how many wait (IS-212) — and
        // a player sees no number at all, not even a zero (#121).
        {
          id: "safety",
          label: TABLE_RULES,
          icon: "safety",
          href: at("/safety"),
          count: (gm && talk?.safety_waiting) || undefined,
        },
        { id: "analytics", label: "Analytics", href: at("/analytics") },
        ...(mine.length
          ? [
              {
                id: "settings",
                label: SETTINGS,
                // Current for every section under it, which is what puts the
                // sub-list on screen while you are in one of them.
                href: at("/settings"),
                prefix: true,
                // No `subHead`: the row one line above already says Settings,
                // and a heading repeating the word under it is furniture.
                sub: mine.map((s) => ({
                  id: s.id,
                  label: s.label,
                  href: at(`/settings/${s.id}`),
                })),
              },
            ]
          : []),
      ],
    },
    {
      label: "The wiki",
      items: [
        // Current for everything under it — an article, a new entry, a draft.
        { id: "wiki", label: WIKI_FRONT, crumb: WIKI, href: at("/wiki"), prefix: true },
        // All six of the drawing's groups, in Browse by group's order (lane 8
        // PR P1, WIKI-2; Events and Lore joined the Contents with #1020 — the
        // owner could not find them). No `crumb` override,
        // unlike `wiki` above: each reads its own name in the breadcrumb
        // ("Campaign › People"), the same as every other flat entry here
        // (Members, Highlights) — a group page is not a child of the front
        // page's address the way an article is.
        { id: "w-People", label: PEOPLE, href: at("/wiki/g/People") },
        { id: "w-Places", label: PLACES, href: at("/wiki/g/Places") },
        { id: "w-Groups", label: THE_GROUPS, href: at("/wiki/g/Groups") },
        { id: "w-Things", label: THINGS, href: at("/wiki/g/Things") },
        { id: "w-Events", label: EVENTS, href: at("/wiki/g/Events") },
        { id: "w-Lore", label: LORE_GROUP, href: at("/wiki/g/Lore") },
        // WIKI-13 and WIKI-12 (lane 8 PR P5, #734), in the drawing's order:
        // the quest log and the party, both read by every member, replacing
        // the old campaign page's quest log and loot ledger.
        { id: "w-quests", label: QUESTS, href: at("/wiki/quests") },
        { id: "w-map", label: THE_MAP, href: at("/wiki/map") },
        { id: "w-party", label: PARTY, href: at("/wiki/party") },
        // Handouts and Rules & bestiary (lane 8 page P6, WIKI-14, WIKI-15),
        // after The party as the drawing has them; every member's.
        { id: "w-handouts", label: HANDOUTS, href: at("/wiki/handouts") },
        { id: "w-rules", label: RULES_AND_BESTIARY, href: at("/wiki/rules") },
        // WIKI-16 (lane 8 PR P4): the GM's, under The wiki where the drawing
        // puts it (6b:271-279), not under Running it.
        ...(gm ? [{ id: "w-health", label: WIKI_HEALTH, href: at("/wiki/health") }] : []),
      ],
    },
    {
      label: "Running it",
      // Empty for a player, and then dropped: every door in it is GM-gated on
      // the server too, so a player who followed one would only be bounced.
      items: gm
        ? [
            // D41: the campaign's own planning, above the next sheet (IS-346).
            // Current for its Generation history too.
            { id: "planning", label: PLANNING, icon: "map", href: at("/planning"), prefix: true },
            {
              id: "prep",
              label: prepSession ? `${PREP} · ${sessionLabel(prepSession)}` : PREP,
              // With nothing coming, "prep the next one" is its own address,
              // which says "No session to prep" (PR-026).
              href: prepSession ? `/sessions/${prepSession.id}/prep` : at("/prep"),
              // Current on every sheet (CA-183), with the sheet's own sections
              // under it (D21's sub-list); named when it is not the next one.
              ...(onPrep && prepSession?.id !== session.id ? { subHead: sessionLabel(session) } : {}),
              ...(onPrep && session.sections?.length
                ? {
                    sub: session.sections.map((s) => ({
                      id: s.id,
                      label: s.label,
                      href: `/sessions/${session.id}/prep#${s.id}`,
                    })),
                  }
                : {}),
            },
            // WK-005, CA-181: with how many wait — the same number the page's
            // own heading shows. `?` when it could not be counted (WK-017),
            // never a quiet nothing that reads as "none waiting".
            {
              id: "suggestions",
              label: SUGGESTED_WIKI_UPDATES,
              href: at("/wiki/proposals"),
              count: wikiWaiting === "failed" ? "?" : wikiWaiting || undefined,
              ...(wikiWaiting === "failed" ? { countTitle: "Wayside Table couldn’t count the suggestions. They’re still there." } : {}),
            },
          ]
        : [],
    },
  ];

  // A sheet with one page (the generic one) has no list of pages to draw.
  if (onSheet && sheet.pages.length > 1) {
    for (const g of defs) {
      for (const item of g.items) {
        if (item.id !== sheetGroup) continue;
        item.subHead = `${sheet.title} · Sheet`;
        item.sub = sheet.pages.map((p) => ({
          id: p.id,
          label: p.label,
          href: at(`/wiki/${sheet.entryId}/sheet?page=${p.id}`),
        }));
      }
    }
  }

  return {
    title: campaign?.name ?? "Campaign",
    // Two lines, as the rail draws it: what you are playing, then what you are
    // to it. The drawing's player line names their character ("You play
    // Ossian"); the frame reads `GET /api/campaigns`, which does not carry
    // one, so that would be a second request on every screen for one word. A
    // player is a player here, and Members & characters is where the answer
    // is (CAMP-8).
    //
    // A player who also owns the campaign (`is_owner`, #789, D93) is still
    // told so: ownership is what puts Ownership and Archive in their Settings
    // even though the rest of it is not theirs, and a line that only ever
    // said "You're a player" would leave that unexplained. A GM's line is
    // unchanged either way — it already says the fuller thing a GM is.
    metaLines: [
      campaign?.game_system,
      gm ? "You run it" : campaign?.is_owner ? "You’re a player, and you own this campaign." : "You’re a player",
    ].filter(Boolean),
    groups: toGroups(
      defs,
      pathname,
      onSheet ? sheet.page : section,
      onPrep ? "prep" : onSession ? "sessions" : sheetGroup,
    ),
    back: { label: ALL_CAMPAIGNS, href: "/dashboard" },
    defs,
  };
}

/* ── The bar above it ────────────────────────────────────────────────────── */

const SESSION_ADDRESS = /^\/sessions\/([^/]+)(?:\/(shelf|table|edit|review|talk|prep))?$/;

/** The Contents entry each wiki group is, for the group a sheet's page is in. */
const SHEET_GROUP_ENTRY = { People: "w-People", Places: "w-Places", Groups: "w-Groups", Things: "w-Things", Events: "w-Events", Lore: "w-Lore" };

/** Whether this is the address of the sheet the page on screen declared. */
function isSheetAddress(pathname, sheet, campaignId) {
  return Boolean(sheet) && pathname === `/campaigns/${campaignId}/wiki/${sheet.entryId}/sheet`;
}

/**
 * The trail a character's sheet gets — the wiki group, the person, then the
 * sheet — or null. The group is a place in the crumb and not a word in the
 * tab, as Sessions is above a session: "Ossian Vale · Sheet · The Amberwake
 * Accord · Wayside Table".
 */
function sheetTrail(pathname, sheet, campaignId) {
  if (!isSheetAddress(pathname, sheet, campaignId)) return null;
  const group = { label: sheet.group, href: `/campaigns/${campaignId}/wiki/g/${sheet.group}`, inTitle: false };
  // A page with no sheet has no "Sheet" to be on: the page is where the crumb ends.
  if (sheet.has === false) return [group, { label: sheet.title }];
  return [group, { label: sheet.title, href: `/campaigns/${campaignId}/wiki/${sheet.entryId}` }, { label: "Sheet" }];
}

/** The session id a session address is about, or null if it is not one. */
function sessionIdOf(pathname) {
  return SESSION_ADDRESS.exec(pathname)?.[1] ?? null;
}

/**
 * The trail a session address gets in the crumb, or null if it is not one.
 *
 * The session is named by its number — "Session 14" — once the page has said
 * which session it is (D86: a title is neither short nor stable, and the crumb
 * is the tightest place there is). Until then, and for a declaration left over
 * from another address, it is plain "Session".
 *
 * It sits under **Sessions**, a link to the campaign's list, because that is
 * where a session lives and where the Contents already says you are (#730):
 * "The Amberwake Accord › Sessions › Session 14". That step is left out of the
 * tab's title (`inTitle: false`) — "Session 14 · The Amberwake Accord" names
 * the page, and "Sessions · Session 14" would say the same word twice.
 */
function sessionTrail(pathname, session, campaignId) {
  const m = SESSION_ADDRESS.exec(pathname);
  if (!m) return null;
  const label = session?.id === m[1] ? sessionLabel(session) : "Session";
  const list = { label: SESSIONS, href: `/campaigns/${campaignId}/sessions`, inTitle: false };
  const here = { label, href: `/sessions/${m[1]}` };
  if (m[2] === "shelf") return [list, here, { label: THE_SHELF }];
  if (m[2] === "table") return [list, here, { label: TABLE_MODE }];
  // Editing one (CAMP-3) is a page of its own, so it is a step of its own.
  if (m[2] === "edit") return [list, here, { label: "Editing it" }];
  // So is a played session's Review tab (D27): its own address, the GM's.
  if (m[2] === "review") return [list, here, { label: REVIEW }];
  // And its Talk tab (SESS-6, lane 7), everybody's.
  if (m[2] === "talk") return [list, here, { label: TALK }];
  // And a session's prep sheet (PREP-1, P1): "Session 14 › Prep".
  if (m[2] === "prep") return [list, here, { label: PREP }];
  return [list, { label }];
}

/**
 * The trail a Settings address gets — "Settings", then the section — or null.
 *
 * Written out here rather than read off the current entry's `sub`, because
 * Profile's sub-list is a set of anchors whose "current" is decided by a
 * scroll position: appending *that* to a breadcrumb would make the crumb move
 * while the reader reads. A settings section is a page, so its crumb comes
 * from the address (`IS-310`).
 */
function settingsTrail(pathname, campaignId) {
  const m = /^\/campaigns\/[^/]+\/settings(?:\/([^/]+))?$/.exec(pathname);
  if (!m) return null;
  const here = { label: SETTINGS, href: `/campaigns/${campaignId}/settings` };
  const section = m[1] ? settingsSection(m[1]) : null;
  return section ? [here, { label: section.label }] : [{ label: SETTINGS }];
}

/** Planning's Generation history (PREP-3): "Planning › History". */
function planningTrail(pathname, campaignId) {
  if (!/^\/campaigns\/[^/]+\/planning\/history$/.test(pathname)) return null;
  return [{ label: PLANNING, href: `/campaigns/${campaignId}/planning` }, { label: "History" }];
}

/**
 * The page of search results (SH-9, #1033): "Search". It is nobody's entry in
 * the Contents — it is reached from the box, not from the rail — so without
 * this it would be named This week, the fallback, in the crumb and in the tab.
 */
function searchTrail(pathname) {
  return /^\/campaigns\/[^/]+\/search$/.test(pathname) ? [{ label: SEARCH }] : null;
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
 * The pages that are nobody's campaign, and the trail each one gets.
 *
 * `/campaigns/new` is one of them despite its address: starting a campaign
 * happens before there is one (HOME-2), so the crumb reads "Home › New
 * campaign" and the Contents stays Home's.
 *
 * The You pages read Home › You › <page>, with You as a place rather than a
 * door: there is no "You" index to go to, because Profile is it (D21).
 * Admin's own trail is `adminTrail` below, now lane 9 page 4a gives it
 * sections of its own — the index still reads Home › Admin, one step, same
 * as before.
 */
const OUTSIDE = {
  "/profile": [YOU, PROFILE],
  "/profile/notifications": [YOU, NOTIFICATIONS],
  "/profile/plan": [YOU, PLAN_AND_BILLING],
  "/campaigns/new": [NEW_CAMPAIGN],
  "/rules": ["Rules library"],
};

/**
 * The trail an Admin address gets — "Admin", then the section — or null.
 *
 * The same shape as `settingsTrail` below, for the same reason (`IS-310`): a
 * section is a page, not a scroll position, so its crumb comes from the
 * address rather than from `toGroups`' notion of "current".
 */
function adminTrail(pathname) {
  const m = /^\/admin(?:\/([^/]+)(?:\/.*)?)?$/.exec(pathname);
  if (!m) return null;
  const here = { label: "Admin", href: "/admin" };
  const section = m[1] ? adminSection(m[1]) : null;
  return m[1] ? [here, { label: section ? section.label : "Admin" }] : [here];
}

/**
 * The breadcrumb, the phone's title and its sub-line — one answer, because
 * they are the same fact in two shapes and the container query, not the
 * caller, decides which is drawn.
 */
export function barFor({ pathname, campaign, campaignId, defs, session = null, sheet = null, addonPages = [] }) {
  if (!campaignId) {
    const added = addonPageAt(addonPages, pathname);
    const admin = added?.slot === "admin" ? [{ label: "Admin", href: "/admin" }, { label: added.label }] : adminTrail(pathname);
    if (admin) {
      return {
        crumb: [{ label: HOME, href: "/dashboard" }, ...admin],
        title: admin[admin.length - 1].label,
        sub: admin.length > 1 ? admin[0].label : undefined,
      };
    }
    const outside = added ? [YOU, added.label] : OUTSIDE[pathname];
    if (outside) {
      const title = outside[outside.length - 1];
      return {
        crumb: [
          { label: HOME, href: "/dashboard" },
          ...outside.map((label) => ({ label })),
        ],
        title,
        sub: outside.length > 1 ? outside[0] : undefined,
      };
    }
    return { crumb: [{ label: HOME }], title: HOME };
  }

  const root = { label: campaign?.name ?? "Campaign", href: `/campaigns/${campaignId}` };
  // The fallback is the campaign's landing page, which is This week (lane 3):
  // an address inside a campaign that no entry claims is still somewhere in
  // this week's campaign rather than nowhere.
  const onSheet = sheetTrail(pathname, sheet, campaignId);
  const trail =
    sessionTrail(pathname, session, campaignId) ??
    onSheet ??
    settingsTrail(pathname, campaignId) ??
    planningTrail(pathname, campaignId) ??
    searchTrail(pathname) ?? [{ label: pageLabel(defs, pathname) ?? THIS_WEEK }];
  return {
    crumb: [root, ...trail],
    // A phone's one line reads "Ossian Vale · Sheet", the whole of where it is.
    title: onSheet ? `${sheet.title} · Sheet` : trail[trail.length - 1].label,
    sub: root.label,
  };
}

/**
 * The browser tab's title, from the bar's own crumb (#796, WCAG 2.4.2).
 *
 * The crumb reads root first — campaign (or Home), then the trail down to the
 * page you are on — because that is how a breadcrumb is read left to right.
 * A tab title wants the opposite emphasis: the page first, the site last. So
 * this keeps the trail in the crumb's own order (`Settings` before its
 * section reads the same way whichever end you start from) and only moves
 * the root past it, to sit just before the brand — "Settings · Invites &
 * joining · The Amberwake Accord · Wayside Table", "This week · The Amberwake
 * Accord · Wayside Table", "Home · Wayside Table" for the one-item crumb Home
 * itself gets, where there is no root to move.
 *
 * A step marked `inTitle: false` is a place in the crumb and not a word in the
 * tab: Sessions above a session (#730), whose tab reads "Session 14 · The
 * Amberwake Accord" rather than "Sessions · Session 14 · …".
 */
export function titleFor(crumb) {
  if (!crumb?.length) return pageTitle();
  const trail = crumb
    .slice(1)
    .filter((c) => c.inTitle !== false)
    .map((c) => c.label);
  const labels = crumb.length > 1 ? [...trail, crumb[0].label] : [crumb[0].label];
  return pageTitle(...labels);
}

const NO_PAGES = [];

/**
 * The Contents and the bar for wherever you are.
 *
 * One hook, so the two can never disagree about which entry is current: the
 * crumb's last item *is* the Contents entry that is current, and working them
 * out separately is how they drift apart.
 */
export function useShellPlace({
  pathname,
  user,
  campaigns,
  campaign,
  campaignId,
  needs,
  billing,
  section,
  session = null,
  sheet = null,
  talk = null,
  wikiWaiting = null,
  addonPages = NO_PAGES,
}) {
  return useMemo(() => {
    const { defs, ...contents } = campaignId
      ? campaignContents({ campaign, campaignId, pathname, section, session, sheet, talk, wikiWaiting })
      : homeContents({
          name: user?.effective_display_name ?? user?.display_name,
          campaigns,
          needs,
          pathname,
          billing,
          section,
          isAdmin: Boolean(user?.is_admin),
          addonPages,
        });
    return { contents, bar: barFor({ pathname, campaign, campaignId, defs, session, sheet, addonPages }) };
  }, [pathname, user, campaigns, campaign, campaignId, needs, billing, section, session, sheet, talk, wikiWaiting, addonPages]);
}
