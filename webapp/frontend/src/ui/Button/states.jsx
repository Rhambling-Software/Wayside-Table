import { Button } from "./index.jsx";
import { Icon } from "../Icon/index.jsx";

export default {
  title: "Button",
  blurb: "Four weights. A busy button says so and cannot fire twice; a disabled one says why.",
  states: [
    {
      name: "The four weights",
      render: () => (
        <div className="row-wrap">
          <Button variant="primary">Save the session</Button>
          <Button>Cancel</Button>
          <Button variant="ghost">Open the page</Button>
          <Button variant="danger">Delete the campaign…</Button>
        </div>
      ),
    },
    {
      name: "Sizes, and with an icon",
      render: () => (
        <div className="row-wrap">
          <Button size="lg" variant="primary">
            <Icon name="add" /> Start a campaign
          </Button>
          <Button>
            <Icon name="table" /> Open the table
          </Button>
          <Button size="sm">Try again</Button>
          <Button size="sm" variant="ghost">
            Put back
          </Button>
        </div>
      ),
    },
    {
      name: "Busy",
      note: "The label stays; the spinner joins it; a second click does nothing.",
      render: () => (
        <div className="row-wrap">
          <Button variant="primary" busy>
            Saving…
          </Button>
          <Button busy>Making it…</Button>
        </div>
      ),
    },
    {
      name: "Disabled, saying why",
      note: "Focusable, read out with its reason; the reason is visible beside it.",
      render: () => (
        <div className="row-wrap">
          <Button variant="primary" why="Assign the last roll first.">
            Next: alignment
          </Button>
          <Button why="Only the owner can do this.">Hand over ownership…</Button>
        </div>
      ),
    },
    {
      name: "Block, on a phone",
      width: "phone",
      render: () => (
        <div className="stack-2">
          <Button variant="primary" block size="lg">
            Yes, I am in
          </Button>
          <Button block>Maybe</Button>
        </div>
      ),
    },
    {
      name: "A link that looks like a button",
      render: () => (
        <Button href="/help" variant="ghost">
          Help
        </Button>
      ),
    },
  ],
};
