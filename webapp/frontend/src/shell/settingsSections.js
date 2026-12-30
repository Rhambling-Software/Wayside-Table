/**
 * The sections of a campaign's Settings, in one list (IS-199, IS-310).
 *
 * Settings is a cupboard with one door (D21): one Contents entry, the
 * sections behind it, each with its own address so Back works, a section can
 * be sent to someone, and D22's unsaved-changes prompt fires at all —
 * `SH-036` only triggers on a change of *pathname*, so sections built as
 * tabs of one page would lose an edit with the guard sitting right there.
 *
 * Two things are read from here and must not drift apart: the **index**
 * (`pages/CampaignSettings.jsx`) draws a row per section, and the **Contents**
 * (`useContents.js`) hangs the same list under its Settings entry. This file
 * has no JSX and imports nothing, so the shell can read it without pulling a
 * lazily-loaded page's chunk in behind it — the same rule `PROFILE_SUB`
 * records, kept here by construction rather than by a test.
 *
 * **`who` is the whole of `IS-199`.** Not every section is the table's
 * business: some are the GM's and some the owner's, and the index says so
 * *before* you press rather than after. A section the reader may not open is
 * **absent**, not disabled — the same rule as D57's step-down control on the
 * member page.
 *
 * **`built` is the rollout rule (build plan §2), not a feature flag.** The
 * sections are settled and written down here so the order, the summaries and the
 * `who` labels are reviewable as one thing; only the ones with a page are
 * listed and linked, because a Contents full of doors that lead nowhere is
 * worse than a short one. The PR that builds a section flips one word.
 *
 * `id` is the address segment *and* the Contents sub-list key. Paths are
 * contracts (build plan §2.4), so these names are settled: `/settings/wiki`,
 * not `/settings/cwiki` — the prototype's key had to dodge the Contents' own
 * wiki entry, and a sub-list id only has to be unique among its siblings.
 */

export const SETTINGS_SECTIONS = [
  {
    id: "general",
    label: "General",
    icon: "settings",
    summary: "The name, the system, the time zone, and when reminders go out.",
    who: "GM · members read it on This week",
    built: true,
  },
  {
    id: "invites",
    label: "Invites & joining",
    icon: "invite",
    summary: "Links people join by, and whether you approve them first.",
    who: "GM",
    built: true,
  },
  {
    id: "ownership",
    label: "Ownership",
    icon: "owner",
    summary: "Who owns the campaign, and who runs the table.",
    who: "Owner",
    // The owner's alone, so it is absent for a GM who does not own it.
    owner: true,
    built: true,
  },
  {
    id: "discord",
    label: "Discord",
    icon: "discussions",
    summary: "The channel, the bot, and what gets posted there.",
    who: "GM",
    built: true,
  },
  {
    id: "recording",
    label: "Recording, retention & AI",
    icon: "record",
    summary: "What’s recorded, how long it’s kept, and which models do the work.",
    who: "GM · owner turns AI on or off",
    // The switch for AI features is either's (#1857); the rest is the GM's.
    alsoOwner: true,
    built: true,
  },
  {
    id: "wiki",
    label: "Wiki",
    icon: "wiki",
    summary: "Who may edit the campaign’s pages, and how reputation is counted.",
    who: "GM",
    // Built in lane 8 PR P3 on PR 2a's server: Who may edit (`IS-053`), what
    // a new page starts with (`IS-046`) and the reputation levels (`IS-088`).
    built: true,
  },
  {
    id: "files",
    label: "Files",
    icon: "handouts",
    summary: "Every picture, map and file stored for the campaign, and what is using it.",
    who: "GM",
    // #1181: the one place that lists what a campaign has stored. GMs see
    // everything in their own campaign, previews included; nobody else does.
    built: true,
  },
  {
    id: "calendar",
    label: "Calendar",
    icon: "clock",
    summary: "The months, the week and the moons your story’s dates are counted in.",
    who: "GM",
    // The in-world calendar (#126): sessions and wiki timelines are dated in it.
    built: true,
  },
  {
    id: "packs",
    label: "Content packs",
    icon: "rules",
    summary: "Rules and bestiary content loaded for this campaign only.",
    who: "GM",
    built: true,
  },
  {
    id: "foundry",
    label: "Foundry",
    icon: "table",
    summary: "The Foundry world this campaign is paired with.",
    who: "GM",
    // Built in #5 and #6: the Wayside Table module and a pairing code (D333),
    // no address and no key.
    built: true,
  },
  {
    id: "archive",
    label: "Archive, export & delete",
    icon: "lock",
    summary: "Export it, archive it, or delete it.",
    who: "GM exports · owner archives and deletes",
    // Split down the middle, so it is open to either: a GM who is not the
    // owner finds the export, and an owner who is not a GM (#644) finds
    // archiving and deleting. Inside, each half is absent to whoever it is not
    // for — the endpoints' own guards (`require_gm`, `require_owner`).
    alsoOwner: true,
    built: true,
  },
];

/** The sections that have a page today. */
export const BUILT_SETTINGS_SECTIONS = SETTINGS_SECTIONS.filter((s) => s.built);

/** One section by its address segment, or undefined. */
export const settingsSection = (id) => SETTINGS_SECTIONS.find((s) => s.id === id);

/**
 * What this reader may open: built, and theirs (`IS-199`).
 *
 * The owner's sections are the owner's whether or not they run the table —
 * ownership and the GM role are orthogonal, and #644 lets the owner be a plain
 * player — so each row is filtered by the one answer that governs it rather
 * than by "is this person important". A row nobody here may open is **absent**,
 * never greyed.
 */
export const settingsFor = ({ gm = false, owner = false } = {}) =>
  BUILT_SETTINGS_SECTIONS.filter((s) => mayOpen(s, { gm, owner }));

/** Whether one section is this reader's: the owner's, the GM's, or either's. */
export const mayOpen = (s, { gm = false, owner = false } = {}) =>
  s.owner ? owner : s.alsoOwner ? gm || owner : gm;
