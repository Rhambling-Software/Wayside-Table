import { useState } from "react";
import { Segmented } from "./index.jsx";

const MODES = [
  { value: "vote", label: "Let them vote" },
  { value: "direct", label: "I set the time" },
  { value: "tentative", label: "Pencilled in" },
];

function Live() {
  const [v, setV] = useState("vote");
  return (
    <div className="stack-2">
      <Segmented label="How the time is chosen" options={MODES} value={v} onChange={setV} />
      <span className="faint">Chosen: {v}</span>
    </div>
  );
}

export default {
  title: "Segmented",
  blurb: "Two to four choices, one of them the current one, in one strip. One tab stop; the arrows move the choice.",
  states: [
    {
      name: "Two",
      render: () => (
        <Segmented
          label="Choose by"
          value="players"
          options={[
            { value: "players", label: "Players" },
            { value: "characters", label: "Characters" },
          ]}
        />
      ),
    },
    {
      name: "Three",
      render: () => <Segmented label="How the time is chosen" value="direct" options={MODES} />,
    },
    {
      name: "It moves",
      note: "Click one, or focus the strip and use the arrow keys.",
      render: () => <Live />,
    },
    {
      name: "Inside a menu's width",
      render: () => (
        <div style={{ maxWidth: "16rem" }}>
          <Segmented
            label="Theme"
            value="auto"
            options={[
              { value: "auto", label: "Auto" },
              { value: "light", label: "Light" },
              { value: "dark", label: "Dark" },
            ]}
          />
        </div>
      ),
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => (
        <Segmented
          label="What to show"
          value="upcoming"
          options={[
            { value: "upcoming", label: "Upcoming" },
            { value: "played", label: "Played" },
          ]}
        />
      ),
    },
  ],
};
