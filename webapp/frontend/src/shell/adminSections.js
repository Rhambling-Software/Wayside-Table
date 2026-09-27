/**
 * Admin's sections (ADMIN-1 to ADMIN-15, #735, lane 9 page 4a).
 *
 * The same shape and the same reason as `settingsSections.js`: Admin becomes a
 * place with sections (D21) instead of a page of ten tabs, so this file has no
 * JSX and imports nothing — the index (`pages/admin/AdminIndex.jsx`) draws a
 * row per section and the Contents (`useContents.js`) hangs the same list
 * under "This instance", and the two must not drift apart.
 *
 * `id` is the address segment: `/admin/<id>`. Paths are contracts (build plan
 * §2.4) — these are the ones the survey settled (§2.1) — so `?tab=<old>`
 * redirects here rather than the reverse.
 *
 * **`built` is the rollout rule, not a feature flag** (same convention as
 * `settingsSections.js`'s `wiki`/`foundry`). Two sections have never had a
 * screen at all — not even the old page's tab bar — so there is nothing to
 * mount as an interim: **Content notices** waits for page 4d, and **Plans &
 * entitlements** (hosted only) waits for 4d's A7. A section a reader may not
 * open yet is absent from the index and the Contents, never a dead link
 * (D36).
 *
 * Every other section already had a legacy component (`pages/Admin.jsx`'s
 * exported section functions) — page 4a mounted each one at its own new
 * address, inside the new frame, with the old tab bar gone, until 4b/4c/4d
 * rebuilt each in turn. **AI models, AI usage & speed and Discord** are page
 * 4c's own work (#735): the old `BotSettings` tab's forty-nine fields split
 * three ways by address, `AdminHardwareProfile`/`AdminAiUsage` (never mounted
 * anywhere but inside that tab) get the address of their own the survey found
 * they never had, and **Instance health** gets a screen for the first time.
 */

export const ADMIN_SECTIONS = [
  {
    id: "about",
    label: "About this server",
    icon: "home",
    summary: "Its name, who runs it and how to reach them, the privacy policy, and what the front door shows.",
    oldTabs: [],
    built: true,
  },
  {
    id: "users",
    label: "Users",
    icon: "members",
    summary: "Everyone with an account here, and who is an administrator.",
    oldTabs: ["users"],
    built: true,
  },
  {
    id: "campaigns",
    label: "Campaigns",
    icon: "campaigns",
    summary: "Every campaign on the instance: who owns it, who runs it, and whether its posts arrive.",
    oldTabs: [],
    built: true,
  },
  {
    id: "recording",
    label: "Recording & retention",
    icon: "record",
    summary: "How long audio and transcripts are kept, and every recording on disk.",
    oldTabs: ["retention", "recordings"],
    built: true,
  },
  {
    id: "backup",
    label: "Backup",
    icon: "lock",
    summary: "When the instance backs itself up, where to, and how the last runs went.",
    oldTabs: ["backup"],
    built: true,
  },
  {
    id: "packs",
    label: "Content packs",
    icon: "rules",
    summary: "Rules and bestiary content every campaign here can look things up in.",
    oldTabs: ["packs"],
    built: true,
  },
  {
    id: "notices",
    label: "Content notices",
    icon: "safety",
    summary: "Rightsholder notices, and what was done about each.",
    oldTabs: [],
    // No legacy component ever drew this (survey §1, ADMIN-13: "There is no
    // UI"). Page 4d builds it.
    built: false,
  },
  {
    id: "ai",
    label: "AI models",
    icon: "settings",
    summary: "The transcriber and the summariser, what they can do, and whether campaigns may bring their own.",
    oldTabs: ["bot", "lore"],
    built: true,
  },
  {
    id: "usage",
    label: "AI usage & speed",
    icon: "analytics",
    summary: "What the pipeline has used, and how long a session takes on this hardware.",
    oldTabs: [],
    built: true,
  },
  {
    id: "discord",
    label: "Discord",
    icon: "discussions",
    // D139: no token field — the bot signs in with its own DISCORD_BOT_TOKEN,
    // never one typed here, so this names what the page actually asks for.
    summary: "The bot: where it runs, and its key.",
    oldTabs: [],
    built: true,
  },
  {
    id: "email",
    label: "Email",
    icon: "invite",
    summary: "The mail server the instance sends from.",
    oldTabs: ["settings"],
    built: true,
  },
  {
    id: "health",
    label: "Instance health",
    icon: "live",
    summary: "Whether anything is stuck, and whether the instance can read its own secrets.",
    oldTabs: [],
    built: true,
  },
  {
    id: "audit",
    label: "Audit log",
    icon: "recap",
    summary: "Who did what, and when.",
    oldTabs: ["auditlog"],
    built: true,
  },
  {
    id: "import",
    label: "Import a campaign",
    icon: "add",
    summary: "Bring in a Quest Board export as a new campaign.",
    oldTabs: ["import"],
    built: true,
  },
  {
    id: "plans",
    label: "Plans & entitlements",
    icon: "owner",
    summary: "The slot, the credits, and what each AI feature costs.",
    oldTabs: [],
    // Hosted only (D144/A7), and its build is page 4d's. Absent from the
    // index and the Contents on every instance until then.
    built: false,
    hostedOnly: true,
  },
];

/** The sections that have a page today. */
export const BUILT_ADMIN_SECTIONS = ADMIN_SECTIONS.filter((s) => s.built);

/** One section by its address segment, or undefined. */
export const adminSection = (id) => ADMIN_SECTIONS.find((s) => s.id === id);

/**
 * Where an old `?tab=` value goes now (R1-8's addresses stay contracts).
 *
 * `bot` is ambiguous — it was both AI models and Discord — and goes to AI
 * models, per the survey (§2.1): Discord had no tab of its own to be
 * ambiguous *with*. An unknown or missing tab goes to the index rather than
 * guessing, which is also what a bookmark to a tab this lane retired (there
 * are none) would get.
 */
export const adminSectionForTab = (tab) =>
  ADMIN_SECTIONS.find((s) => s.oldTabs.includes(tab));
