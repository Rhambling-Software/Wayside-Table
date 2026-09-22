import { useState } from "react";
import { Toggle } from "./index.jsx";

function Live() {
  const [on, setOn] = useState(false);
  return (
    <Toggle
      label="Bring the same people"
      hint="Everyone who came last time is pencilled in for the next one."
      checked={on}
      onChange={setOn}
    />
  );
}

export default {
  title: "Toggle",
  blurb: "A setting that is on or off. A real switch, named by the row's own label; a disabled one says why.",
  states: [
    {
      name: "Off",
      render: () => <Toggle label="Make this a recurring series" checked={false} />,
    },
    {
      name: "On, with a helper",
      render: () => (
        <Toggle
          label="New members need my approval"
          hint="An invite link still works; you see the request before they are in."
          checked
        />
      ),
    },
    {
      name: "It moves",
      note: "Click it: the switch and its reading both change.",
      render: () => <Live />,
    },
    {
      name: "Disabled, saying why",
      render: () => (
        <Toggle
          label="Rewrite the summaries afterwards"
          hint="Four approved summaries name Ade."
          checked
          why="The erasure is running."
        />
      ),
    },
    {
      name: "A list of them",
      note: "Rows are ruled off from each other; the first has no rule.",
      render: () => (
        <div>
          <Toggle label="Remind me the day before" checked hint="At 6pm, in the campaign's clock." />
          <Toggle label="Remind me an hour before" checked />
          <Toggle label="Tell me when a vote lands" checked={false} />
        </div>
      ),
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => (
        <div>
          <Toggle
            label="Record this session"
            hint="The channel is told when recording starts."
            checked
          />
          <Toggle label="Post the summary to Discord" checked={false} />
        </div>
      ),
    },
  ],
};
