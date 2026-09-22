import { useState } from "react";
import { Tabs, TabPanel } from "./index.jsx";

const TABS = [
  { id: "upcoming", label: "Upcoming", count: 3 },
  { id: "completed", label: "Completed", count: 41 },
  { id: "cancelled", label: "Cancelled", count: 2 },
];

function Live() {
  const [active, setActive] = useState("upcoming");
  return (
    <div>
      <Tabs idPrefix="ref-" label="Sessions" tabs={TABS} active={active} onChange={setActive} />
      {TABS.map((t) => (
        <TabPanel key={t.id} idPrefix="ref-" id={t.id} active={t.id === active}>
          <p className="muted">{t.count} sessions {t.label.toLowerCase()}.</p>
        </TabPanel>
      ))}
    </div>
  );
}

export default {
  title: "Tabs",
  blurb: "One list of sections, one of them showing. One tab stop; the arrows move along it and the panel follows.",
  states: [
    {
      name: "With counts",
      render: () => <Tabs label="Sessions" tabs={TABS} active="upcoming" />,
    },
    {
      name: "Without them",
      render: () => (
        <Tabs
          label="The wiki"
          active="people"
          tabs={[
            { id: "people", label: "People" },
            { id: "places", label: "Places" },
            { id: "things", label: "Things" },
          ]}
        />
      ),
    },
    {
      name: "It moves, with its panel",
      note: "Click a tab, or focus the row and use the arrows.",
      render: () => <Live />,
    },
    {
      name: "On a phone",
      note: "Too many to fit: they wrap rather than scroll out of reach.",
      width: "phone",
      render: () => (
        <Tabs
          label="The wiki"
          active="groups"
          tabs={[
            { id: "people", label: "People", count: 24 },
            { id: "places", label: "Places", count: 11 },
            { id: "groups", label: "Groups", count: 6 },
            { id: "things", label: "Things", count: 19 },
            { id: "events", label: "Events", count: 8 },
          ]}
        />
      ),
    },
  ],
};
