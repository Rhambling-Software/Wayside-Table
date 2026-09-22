import { useState } from "react";
import { Chip, ChipButton } from "./index.jsx";

function Picked() {
  const [on, setOn] = useState("The Drowned Bell");
  const chips = ["The Drowned Bell", "What the Tide Kept", "Nobody's Rope"];
  return (
    <div className="row-wrap">
      {chips.map((c) => (
        <ChipButton key={c} pressed={c === on} onClick={() => setOn(c)}>
          {c}
        </ChipButton>
      ))}
    </div>
  );
}

export default {
  title: "Chip",
  blurb: "A small standing fact, and the same shape as a choice. Five kinds, each a meaning and never a colour alone.",
  states: [
    {
      name: "The five kinds",
      render: () => (
        <div className="row-wrap">
          <Chip>Proposed</Chip>
          <Chip kind="on">Confirmed</Chip>
          <Chip kind="live" icon="live">
            Recording
          </Chip>
          <Chip kind="warn" icon="warning">
            Below quorum
          </Chip>
          <Chip kind="gm" icon="gm-only">
            GMs only
          </Chip>
        </div>
      ),
    },
    {
      name: "With an icon",
      render: () => (
        <div className="row-wrap">
          <Chip icon="clock">Every other Monday</Chip>
          <Chip icon="people">Six at the table</Chip>
          <Chip kind="on" icon="yes">
            You said yes
          </Chip>
        </div>
      ),
    },
    {
      name: "Buttons: one of them is the choice",
      render: () => <Picked />,
    },
    {
      name: "A GM chip as a button",
      note: "Chosen or not, it keeps the GM tint: it says who can see the thing.",
      render: () => (
        <div className="row-wrap">
          <ChipButton kind="gm" icon="gm" pressed>
            GMs only
          </ChipButton>
          <ChipButton kind="gm" icon="lock">
            Just you and the GM
          </ChipButton>
        </div>
      ),
    },
    {
      name: "In a sentence, on a phone",
      width: "phone",
      render: () => (
        <p className="muted">
          Session 14 <Chip kind="on">Confirmed</Chip> <Chip icon="clock">Mon 22 Sep, 8:00 PM</Chip>
        </p>
      ),
    },
  ],
};
