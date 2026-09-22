import { useState } from "react";
import { DateTime } from "./index.jsx";

function Live() {
  const [v, setV] = useState("2026-09-22T20:00");
  return (
    <div className="stack-2">
      <DateTime label="When" value={v} onChange={setV} />
      <span className="faint">{v ?? "nothing chosen"}</span>
    </div>
  );
}

export default {
  title: "DateTime",
  blurb: "A day, then the hour, the minute and AM/PM, each its own control. A wall clock, in the campaign's own time.",
  states: [
    {
      name: "A time, set",
      render: () => <DateTime label="When" value="2026-09-22T20:00" />,
    },
    {
      name: "It moves",
      note: "Change any part; the value under it is what would be saved.",
      render: () => <Live />,
    },
    {
      name: "Nothing chosen yet",
      note: "The time waits on the day, and says so rather than sitting grey.",
      render: () => <DateTime label="When" value={null} />,
    },
    {
      name: "A minute off the quarter is kept",
      note: "CA-215: 8:07 was set before the picker offered quarter hours. It is not snapped.",
      render: () => (
        <DateTime
          label="When"
          value="2026-09-22T20:07"
          hint="Kept at 8:07 — it was set before the picker offered quarter hours. Choose another minute to change it."
        />
      ),
    },
    {
      name: "With a hint",
      render: () => (
        <DateTime
          label="When"
          value="2026-09-22T20:00"
          hint="America/Chicago, the campaign's own clock."
        />
      ),
    },
    {
      name: "With an error",
      render: () => (
        <DateTime label="When" value="2026-09-21T20:00" error="That is in the past — Session 13 was played on the 21st." />
      ),
    },
    {
      name: "On a phone",
      note: "The day takes its own line; the three small choices sit under it.",
      width: "phone",
      render: () => <DateTime label="When" value="2026-09-22T19:30" />,
    },
  ],
};
