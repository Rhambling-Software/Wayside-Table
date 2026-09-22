import { SaveState } from "./index.jsx";

/* A fixed time, not the clock: a still has to draw the same thing every time
   it is drawn, and the component never reads the clock itself. */
const AT = new Date(2026, 8, 21, 21, 14);

export default {
  title: "SaveState",
  blurb:
    "A document that saves itself says which of four states it is in (D40). There is no Save button beside it; this line is how the header answers “did that land?”.",
  states: [
    {
      name: "Saved",
      note: "the usual state, and the quietest",
      render: () => <SaveState state="saved" at={AT} />,
    },
    {
      name: "Saving",
      note: "a second or so after typing stops",
      render: () => <SaveState state="saving" />,
    },
    {
      name: "Not saved",
      note: "the text stays where it is, and it keeps trying",
      render: () => <SaveState state="failed" onRetry={() => {}} />,
    },
    {
      name: "Changed elsewhere",
      note: "Dana had The Amberwake Accord open too; nothing is overwritten",
      render: () => <SaveState state="conflict" who="Dana" when="a minute ago" onSee={() => {}} />,
    },
    {
      name: "Saved, with no time to give",
      note: "a first save, before there is a landing time to name",
      render: () => <SaveState state="saved" />,
    },
  ],
};
