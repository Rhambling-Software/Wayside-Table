import { useState } from "react";
import { Resource } from "./index.jsx";

function Live() {
  const [hp, setHp] = useState(44);
  return <Resource label="Hit points" current={hp} max={68} temp={5} onChange={setHp} />;
}

export default {
  title: "Resource",
  blurb: "Current, max and temp, with -5 / -1 / +1 / +5 to change it: hit points, focus, a spell slot.",
  states: [
    { name: "Hit points", note: "Press the buttons; they stop at 0 and at the maximum.", render: () => <Live /> },
    {
      name: "Read-only",
      render: () => <Resource label="Hit points" current={72} max={96} />,
    },
    {
      name: "Focus, with its reset",
      render: () => <Resource label="Focus points" current={1} max={2} steps={[-1, 1]} onChange={() => {}} resetLabel="Refocus: 10 minutes for 1" />,
    },
    {
      name: "With Full HP",
      note: "Shown below the maximum; sets the current value to it.",
      render: () => <Resource label="Hit points" current={44} max={68} onChange={() => {}} onFull={() => {}} />,
    },
    {
      name: "At zero",
      render: () => <Resource label="Hit points" current={0} max={31} onChange={() => {}} />,
    },
    {
      name: "Saving",
      render: () => <Resource label="Hit points" current={24} max={31} onChange={() => {}} busy />,
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => <Resource label="Hit points" current={44} max={68} temp={5} onChange={() => {}} />,
    },
  ],
};
