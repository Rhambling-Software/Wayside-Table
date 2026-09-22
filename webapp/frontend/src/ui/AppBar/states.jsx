import { AppBar } from "./index.jsx";
import { AppShell } from "../AppShell/index.jsx";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";
import { PersonDisc } from "../PersonDisc/index.jsx";
import { Search } from "../Search/index.jsx";
import { Bell } from "../Bell/index.jsx";
import { AccountMenu } from "../AccountMenu/index.jsx";

/* `bell` and `me` are slots; Bell and AccountMenu are their own components.
   These stand-ins are here so the bar can be seen with something in them. */
const bell = (
  <Button size="sm" variant="ghost" aria-label="Notifications, 3 unread">
    <Icon name="bell" />
  </Button>
);
const me = <PersonDisc initial="D" gm name="Dana — account menu" />;

const CRUMB = [{ label: "The Amberwake Accord", href: "#" }, { label: "This week" }];

/* The real three, composed: what a campaign page's bar is. */
const NOTES = [
  { id: "n1", kind: "transcript", what: "A transcript to review", meta: "Session 13 · 2 hours ago", href: "#", unread: true },
  { id: "n2", kind: "vote", what: "Priya voted on Session 14", meta: "10 minutes ago", href: "#", unread: true },
  { id: "n3", kind: "question", what: "Marcus asked about the ferry", meta: "Yesterday", href: "#", unread: false },
];
const DANA = { name: "Dana Whitlock", pronouns: "she/her", initial: "D", gm: true };
const real = {
  search: <Search value="" onChange={() => {}} />,
  bell: <Bell items={NOTES} />,
  me: <AccountMenu me={DANA} theme={{ value: "auto", onChange: () => {} }} onSignOut={() => {}} />,
};

const desk = (props) => (
  <div style={{ overflowX: "auto" }}>
    <AppShell style={{ width: "100%", minWidth: 720, height: 96 }}>
      <AppBar {...props} />
    </AppShell>
  </div>
);

const phone = (props) => (
  <AppShell style={{ width: 390, height: 96 }}>
    <AppBar {...props} />
  </AppShell>
);

export default {
  title: "AppBar",
  blurb:
    "The bar along the top. One markup; the container query on the shell decides whether it is the desktop bar or the phone one — there is no `phone` prop.",
  states: [
    {
      name: "Inside a campaign",
      note: "The wordmark, where you are, then the bell and the identity disc.",
      width: "full",
      render: () => desk({ crumb: CRUMB, title: "This week", sub: "The Amberwake Accord", bell, me, onContents: () => {} }),
    },
    {
      name: "The same bar, on a phone",
      note: "Identical props. The wordmark becomes its mark, the crumb becomes the title and its campaign, the disc goes and Contents arrives.",
      width: "phone",
      render: () => phone({ crumb: CRUMB, title: "This week", sub: "The Amberwake Accord", bell, me, onContents: () => {} }),
    },
    {
      name: "Inside a campaign, with the search box",
      note: "The real three composed: Search, Bell and AccountMenu in their slots.",
      width: "full",
      render: () => desk({ crumb: CRUMB, title: "This week", sub: "The Amberwake Accord", ...real, onContents: () => {} }),
    },
    {
      name: "The same bar, on a phone: the box costs the wordmark and the title",
      note: "SH-1, settled 15 September — the page's own heading says where you are, and the Contents says it again.",
      width: "phone",
      render: () => phone({ crumb: CRUMB, title: "This week", sub: "The Amberwake Accord", ...real, onContents: () => {} }),
    },
    {
      name: "On Home",
      note: "One crumb, and nothing under it: there is no campaign to name.",
      width: "full",
      render: () => desk({ crumb: [{ label: "Home" }], title: "Home", bell, me, onContents: () => {} }),
    },
    {
      name: "Home, on a phone",
      width: "phone",
      render: () => phone({ crumb: [{ label: "Home" }], title: "Home", bell, me, onContents: () => {} }),
    },
    {
      name: "A deeper crumb",
      note: "The last one is where you are, and is not a link.",
      width: "full",
      render: () =>
        desk({
          crumb: [
            { label: "The Amberwake Accord", href: "#" },
            { label: "Wiki", href: "#" },
            { label: "Odile Marsh" },
          ],
          title: "Odile Marsh",
          sub: "The Amberwake Accord",
          bell,
          me,
          onContents: () => {},
        }),
    },
  ],
};
