import { Button } from "../Button/index.jsx";
import { Saved } from "./index.jsx";

export default {
  title: "Saved",
  blurb:
    "Beside a form’s Save button. It is on the page from the start, and empty, so a screen reader hears the word when it arrives.",
  states: [
    {
      name: "Saved",
      note: "after the save lands, until something changes",
      render: () => (
        <span className="row-wrap">
          <Button variant="primary" disabled>
            Save setting
          </Button>
          <Saved show />
        </span>
      ),
    },
  ],
};
