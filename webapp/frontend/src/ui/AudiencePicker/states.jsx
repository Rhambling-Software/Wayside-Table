import { useState } from "react";
import { AudiencePicker, audienceLabel } from "./index.jsx";

function Live() {
  const [v, setV] = useState("mine");
  return (
    <div className="stack-2">
      <AudiencePicker value={v} onChange={setV} />
      <span className="faint">{audienceLabel(v)} — and the GM, always.</span>
    </div>
  );
}

export default {
  title: "AudiencePicker",
  blurb: "Who can see something. Five audiences, the GM inside every one; anything narrower than the table reads in the GM tint.",
  states: [
    {
      name: "All five",
      render: () => <AudiencePicker value="table" />,
    },
    {
      name: "The narrow ones are tinted",
      note: "Chosen or not: the tint says who can see it, not which one is picked.",
      render: () => <AudiencePicker value="gm" />,
    },
    {
      name: "It moves",
      note: "Click one, or focus the row and use the arrow keys.",
      render: () => <Live />,
    },
    {
      name: "A player's four",
      note: "No GMs-only for a player; their own default is the narrow one.",
      render: () => <AudiencePicker value="mine" options={["table", "party", "mine", "chosen"]} />,
    },
    {
      name: "A GM looking at someone else's",
      note: "viewerName names whose it is, so the GM does not read it as their own.",
      render: () => <AudiencePicker value="mine" viewerName="Priya" options={["table", "party", "mine", "gm"]} />,
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => <AudiencePicker value="party" />,
    },
  ],
};
