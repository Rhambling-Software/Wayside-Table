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
 * `settingsSections.js`'s `wiki`/`foundry`). Three sections have never had a
 * screen at all — not even the old page's tab bar — so there is nothing to
 * mount as an interim: **Content notices** and **Instance health** wait for
 * page 4c/4d, and **Plans & entitlements** (hosted only) waits for 4d's A7.
 * A section a reader may not open yet is absent from the index and the
 * Contents, never a dead link (D36).
 *
 * Every other section already has a legacy component (`pages/Admin.jsx`'s
 * exported section functions) — page 4a mounts each one at its own new
 * address, inside the new frame, with the old tab bar gone. The content does
 * not change until 4b/4c/4d rebuild it. **AI models and Discord share one
 * interim mount**: the legacy `BotSettings` component has always drawn both
 * (the old "bot" tab), and it does not split along the new addresses until
 * page 4c does the real ADMIN-4 work — see that page's own note.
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
    // `AdminHardwareProfile`/`AdminAiUsage` are real, tested components, but
    // they have only ever been mounted *inside* `BotSettings` (#353, #357) —
    // there was never a tab of their own to give this address an interim.
    // Page 4c (ADMIN-4) gives it one rather than this lane reaching into
    // another section's component to duplicate it here.
    built: false,
  },
  {
    id: "discord",
    label: "Discord",
    icon: "discussions",
    summary: "The bot: where it runs, its token, and its key.",
    oldTabs: [],
    // See the file note above: shares the AI models section's interim mount
    // until page 4c splits `BotSettings` along the new addresses.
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
    // No legacy component ever drew this either (survey §1, ADMIN-14: "The UI
    // is N"). Page 4c builds it.
    built: false,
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
