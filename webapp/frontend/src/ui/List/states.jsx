import { List, ListRow } from "./index.jsx";
import { PersonDisc } from "../PersonDisc/index.jsx";

export default {
  title: "List",
  blurb: "A roster or row list. A row's title becomes a button when `onClick` is given — never the row itself.",
  states: [
    {
      name: "A plain roster",
      render: () => (
        <List>
          <ListRow leading={<PersonDisc initial="D" gm />} title="Dana" sub="Runs the table" />
          <ListRow leading={<PersonDisc initial="P" pc={2} />} title="Priya" sub="Plays Ossian Vale" />
        </List>
      ),
    },
    {
      name: "With end content",
      render: () => (
        <List>
          <ListRow title="The Amberwake Accord" sub="14 sessions" end={<span className="chip chip--on">Active</span>} />
          <ListRow title="Old test campaign" sub="Deleted a month ago" end={<span className="chip">In the trash</span>} />
        </List>
      ),
    },
    {
      name: "A clickable title",
      note: "The title is a button; the row itself is not.",
      render: () => (
        <List>
          <ListRow title="Session 14" sub="Mon 22 Sep, 8:00 PM" onClick={() => {}} end={<span className="chip chip--on">Confirmed</span>} />
        </List>
      ),
    },
  ],
};
