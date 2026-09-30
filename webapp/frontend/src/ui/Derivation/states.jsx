import { Derivation } from "./index.jsx";

const AC = [
  { label: "", value: 10 },
  { label: "Dex", value: 4 },
  { label: "Prof", value: 8 },
  { label: "Item", value: 1 },
];

export default {
  title: "Derivation",
  blurb: "A computed value once, large, with its terms small beneath; on a phone the terms sit behind a button.",
  states: [
    {
      name: "Armor Class",
      render: () => (
        <div className="stat">
          <span>Armor Class</span>
          <Derivation total={23} terms={AC} />
        </div>
      ),
    },
    {
      name: "A constant labelled with its own figure",
      note: "The definitions label the base 10 as \"10\"; it is printed once.",
      render: () => (
        <Derivation
          total={23}
          terms={[
            { label: "10", value: 10 },
            { label: "Dex", value: 4 },
            { label: "Prof", value: 8 },
            { label: "Item", value: 1 },
          ]}
        />
      ),
    },
    {
      name: "One term",
      render: () => <Derivation total={2} terms={[{ label: "Level 3", value: 2 }]} />,
    },
    {
      name: "With a condition",
      render: () => (
        <Derivation total={21} terms={AC} modifiers={[{ label: "Frightened", value: -2 }]} />
      ),
    },
    {
      name: "Typed over",
      render: () => <Derivation total={25} terms={AC} override="Set by the GM" />,
    },
    {
      name: "On a phone",
      width: "phone",
      note: "The terms wait behind the button.",
      render: () => (
        <div className="stat">
          <span>Armor Class</span>
          <Derivation total={23} terms={AC} />
        </div>
      ),
    },
  ],
};
