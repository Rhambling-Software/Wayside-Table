import { Dice } from "./index.jsx";

export default {
  title: "Dice",
  blurb: "A creation or levelling roll: the dice, a dropped one struck through, the total. Display only.",
  states: [
    {
      name: "4d6, drop lowest",
      render: () => (
        <Dice
          dice={[
            { sides: 6, value: 5 },
            { sides: 6, value: 3 },
            { sides: 6, value: 1, dropped: true },
            { sides: 6, value: 4 },
          ]}
          total={12}
          expression="4d6, drop lowest"
        />
      ),
    },
    {
      name: "A hit-point roll",
      render: () => <Dice dice={[{ sides: 10, value: 6 }]} total={6} expression="1d10" />,
    },
    {
      name: "Dice only",
      render: () => (
        <Dice
          dice={[
            { sides: 6, value: 2 },
            { sides: 6, value: 6 },
          ]}
        />
      ),
    },
  ],
};
