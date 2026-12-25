import { Footer } from "./index.jsx";
import { AppShell } from "../AppShell/index.jsx";

const LINKS = [
  { label: "The project", href: "#" },
  { label: "Help", href: "#" },
  { label: "Accessibility", href: "#" },
  { label: "Privacy", href: "#" },
  { label: "Licenses & notices", href: "#" },
];

export default {
  title: "Footer",
  blurb:
    "The two pages with no other door — the accessibility statement and the licences — and the version, because “what are you running?” is the first question a bug report needs answered.",
  states: [
    {
      name: "The footer",
      note: "The project sits beside the version: whoever reads either is on their way to filing a bug.",
      width: "full",
      render: () => (
        <div style={{ overflowX: "auto" }}>
          <AppShell style={{ width: "100%", minWidth: 720 }}>
            <Footer version="4.5.0" links={LINKS} />
          </AppShell>
        </div>
      ),
    },
    {
      name: "On a phone",
      note: "It wraps rather than scrolls, and loses the wide gutters.",
      width: "phone",
      render: () => (
        <AppShell style={{ width: 390 }}>
          <Footer version="4.5.0" links={LINKS} />
        </AppShell>
      ),
    },
    {
      name: "In Table mode: nothing",
      note: "The screen is furniture at a table. Switch Table mode on above and this box empties.",
      width: "full",
      render: () => (
        <AppShell>
          <Footer version="4.5.0" links={LINKS} />
        </AppShell>
      ),
    },
  ],
};
