import { StepStrip } from "./index.jsx";

const NAMES = ["Class", "Origin", "Ability scores", "Alignment", "Details"];
const at = (on) => NAMES.map((label, i) => ({ id: label, label, state: i === on ? "on" : i < on ? "done" : "todo" }));

export default {
  title: "StepStrip",
  blurb: "The steps of a flow as pills: done, the one you are on, the ones to come.",
  states: [
    { name: "First step", render: () => <StepStrip label="Start a character" steps={at(0)} /> },
    { name: "Third step", render: () => <StepStrip label="Start a character" steps={at(2)} /> },
    { name: "Last step", render: () => <StepStrip label="Start a character" steps={at(4)} /> },
    {
      name: "Going back",
      note: "Done steps are buttons; the ones to come are not.",
      render: () => <StepStrip label="Start a character" steps={at(2)} onStep={() => {}} />,
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => <StepStrip label="Level up" steps={at(3)} />,
    },
  ],
};
