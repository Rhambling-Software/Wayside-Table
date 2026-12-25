import { AppShell } from "../AppShell/index.jsx";
import { Contents, ContentsSheet } from "./index.jsx";

/* The fiction the prototype draws: Dana runs The Amberwake Accord, Priya plays
   Ossian Vale, Session 14 is Mon 22 Sep at 8:00 PM. Exported because the
   AppShell and AppBar stills need the same Contents to sit beside. */

export const CAMPAIGN_GROUPS = [
  {
    label: "Contents",
    items: [
      { id: "thisweek", label: "This week", href: "#", current: true },
      { id: "sessions", label: "Sessions", href: "#", count: 14 },
      { id: "discussions", label: "Discussions", icon: "discussions", href: "#", count: 4 },
      { id: "highlights", label: "Highlights", href: "#", count: 3 },
      { id: "storyline", label: "Storyline", href: "#" },
      { id: "members", label: "Members & characters", icon: "members", href: "#" },
      { id: "safety", label: "Table rules & safety", icon: "safety", href: "#" },
      { id: "analytics", label: "Analytics", href: "#" },
      { id: "settings", label: "Settings", href: "#" },
    ],
  },
  {
    label: "The wiki",
    items: [
      { id: "wiki", label: "Front page & search", href: "#" },
      { id: "w-People", label: "People", href: "#" },
      { id: "w-Places", label: "Places", href: "#" },
      { id: "w-Groups", label: "Groups", href: "#" },
      { id: "w-Things", label: "Things", href: "#" },
      { id: "w-Events", label: "Events", href: "#" },
      { id: "w-Lore", label: "Lore", href: "#" },
      { id: "w-quests", label: "Quests", href: "#" },
      { id: "w-map", label: "The map", href: "#" },
      { id: "w-party", label: "The party", href: "#" },
      { id: "w-handouts", label: "Handouts", href: "#" },
      { id: "w-rules", label: "Rules & bestiary", href: "#" },
      { id: "w-health", label: "Wiki health", href: "#" },
    ],
  },
  {
    label: "Running it",
    items: [
      { id: "prep", label: "Prep · Session 14", href: "#" },
      { id: "suggestions", label: "Suggested wiki updates", href: "#", count: 3 },
    ],
  },
];

export const HOME_GROUPS = [
  {
    label: "Contents",
    items: [
      { id: "home", label: "Home", href: "#", current: true },
      { id: "needs", label: "Needs you", href: "#", count: 3 },
    ],
  },
  {
    label: "Campaigns",
    items: [
      { id: "amberwake", label: "The Amberwake Accord", icon: "campaigns", href: "#" },
      { id: "hollow", label: "Hollow & Ash", icon: "campaigns", href: "#" },
    ],
  },
];

export const BACK = { label: "All campaigns", href: "#" };

export const YOU = {
  name: "Dana",
  pronouns: "she/her",
  initial: "D",
  gm: true,
  items: [
    { label: "Profile", icon: "members", href: "#" },
    { label: "Help", icon: "help", href: "#" },
  ],
  theme: { value: "auto", onChange: () => {} },
  onSignOut: () => {},
};

/* The same Contents as a player sees it: no Settings, and the rail says what
   they play rather than that they run it. */
const PLAYER_GROUPS = [
  { ...CAMPAIGN_GROUPS[0], items: CAMPAIGN_GROUPS[0].items.filter((i) => i.id !== "settings") },
  { ...CAMPAIGN_GROUPS[1], items: CAMPAIGN_GROUPS[1].items.filter((i) => i.id !== "w-health") },
];

const SESSIONS_OPEN = [
  {
    label: "Contents",
    items: [
      { id: "thisweek", label: "This week", href: "#" },
      {
        id: "sessions",
        label: "Sessions",
        href: "#",
        count: 14,
        current: true,
        subHead: "Session 14",
        sub: [
          { id: "when", label: "When", href: "#", current: true },
          { id: "who", label: "Who is coming", href: "#" },
          { id: "recap", label: "Last time", href: "#" },
        ],
      },
      { id: "highlights", label: "Highlights", href: "#", count: 3 },
    ],
  },
];

const rail = (props) => (
  <AppShell style={{ width: 260, height: 560 }}>
    {/* The rail is the shell's only child here, so it takes the column and
        scrolls itself rather than pushing the box open. */}
    <Contents style={{ flex: 1, minHeight: 0 }} {...props} />
  </AppShell>
);

const sheet = (props) => (
  <AppShell style={{ width: 390, height: 560 }}>
    <ContentsSheet open onClose={() => {}} {...props} />
  </AppShell>
);

export default {
  title: "Contents",
  blurb:
    "The campaign's chapters: a rail on a desktop, the same list as a bottom sheet on a phone. The phone's sheet carries the account menu too, because there is no disc in its bar.",
  states: [
    {
      name: "The rail, inside a campaign",
      note: "Dana runs it, so Settings and Running it are hers.",
      render: () =>
        rail({
          title: "The Amberwake Accord",
          meta: (
            <>
              Pathfinder 2e · 6 members
              <br />
              You run it
            </>
          ),
          groups: CAMPAIGN_GROUPS,
          back: BACK,
        }),
    },
    {
      name: "The same rail, as a player",
      note: "No Settings and no Wiki health: every door into either is GM-gated on the server too.",
      render: () =>
        rail({
          title: "The Amberwake Accord",
          meta: (
            <>
              Pathfinder 2e · 6 members
              <br />
              You play Ossian
            </>
          ),
          groups: PLAYER_GROUPS,
          back: BACK,
        }),
    },
    {
      name: "The rail, on Home",
      note: "One campaign is still a row, and none says so — never a dropdown that hides the list.",
      render: () => rail({ title: "Dana", meta: "2 campaigns", groups: HOME_GROUPS }),
    },
    {
      name: "The current chapter opens its own headings",
      note: "aria-current=\"page\" on the chapter, aria-current=\"location\" on the heading you are at.",
      render: () =>
        rail({ title: "The Amberwake Accord", meta: "Pathfinder 2e · 6 members", groups: SESSIONS_OPEN }),
    },
    {
      name: "The phone's Contents sheet",
      note: "Escape closes it; focus goes into the panel and back to the Contents button afterwards.",
      width: "phone",
      render: () => sheet({ title: "The Amberwake Accord", groups: CAMPAIGN_GROUPS, back: BACK }),
    },
    {
      name: "…and the account menu at its foot",
      note: "The same entries as the desktop disc's menu, under Dana's own name and pronouns.",
      width: "phone",
      render: () => sheet({ title: "Wayside Table", groups: HOME_GROUPS, you: YOU }),
    },
  ],
};
