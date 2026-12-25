/**
 * The button under a list `useShowMore` reads: gone once everything is shown.
 * The last press takes the button away, so the keyboard goes to the list
 * itself (`focusList`) rather than to the top of the page.
 */

import { Button } from "../ui/index.js";
import { focusSoon } from "../utils/focusSoon.js";

export default function ShowMore({ list, focusList }) {
  if (!list.more) return null;
  const press = async () => {
    const read = await list.showMore();
    if (read && !read.more) focusSoon(focusList);
  };
  return (
    <Button size="sm" busy={list.busy} onClick={press}>
      Show more
    </Button>
  );
}
