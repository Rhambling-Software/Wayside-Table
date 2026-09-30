import { WhatChanges } from "./index.jsx";

const ROWS = [
  { label: "Hit points", before: "68", after: "78", why: "Level 7: 10 (class) + Con 2 x 3" },
  { label: "Armor Class", before: "22", after: "23", why: "Proficiency rises with level" },
  { label: "Speed", before: "25 ft", after: "30 ft", why: "Fleet" },
];

export default {
  title: "WhatChanges",
  blurb: "Every number that moves at a level-up, and why.",
  states: [
    {
      name: "Level 6 to 7",
      render: () => <WhatChanges rows={ROWS} beforeLabel="Level 6" afterLabel="Level 7" />,
    },
    {
      name: "One change",
      render: () => <WhatChanges rows={ROWS.slice(0, 1)} beforeLabel="Level 1" afterLabel="Level 2" />,
    },
  ],
};
