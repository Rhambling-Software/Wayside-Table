import { Fold } from "./index.jsx";
import { List, ListRow } from "../List/index.jsx";

export default {
  title: "Fold",
  blurb: "A section folded away at the foot of a page: archived and deleted items.",
  states: [
    {
      name: "Closed",
      render: () => <Fold summary="1 archived · 1 in the trash" />,
    },
    {
      name: "Open",
      render: () => (
        <Fold summary="1 archived · 1 in the trash" open>
          <List>
            <ListRow title="Summer one-shot" sub="Archived · you ran it" />
            <ListRow title="Old test campaign" sub="Deleted a month ago · waiting for the next clear-out" />
          </List>
        </Fold>
      ),
    },
  ],
};
