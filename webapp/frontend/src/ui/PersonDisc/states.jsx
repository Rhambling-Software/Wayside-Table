import { PersonDisc, Person } from "./index.jsx";

export default {
  title: "PersonDisc",
  blurb: "The initial disc used in rosters and speaker lists, plus Person: the disc with a name beside it.",
  states: [
    {
      name: "The GM",
      render: () => <PersonDisc initial="D" gm name="Dana" />,
    },
    {
      name: "The party's colours",
      render: () => (
        <div className="row-wrap">
          <PersonDisc initial="P" pc={2} name="Priya" />
          <PersonDisc initial="T" pc={3} name="Tomás" />
          <PersonDisc initial="H" pc={4} name="Halvard" />
        </div>
      ),
    },
    {
      name: "A seat nobody occupies any more",
      render: () => <PersonDisc initial="H" off name="Halvard Crane, no longer in the campaign" />,
    },
    {
      name: "Person: the disc and the name",
      render: () => (
        <div className="stack-2">
          <Person initial="D" gm name="Dana" />
          <Person initial="P" pc={2} name="Priya" pronouns="she/her" />
          <Person initial="H" off name="Halvard Crane" />
        </div>
      ),
    },
  ],
};
