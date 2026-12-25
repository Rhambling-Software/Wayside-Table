import { Stop } from "./index.jsx";
import { Button } from "../Button/index.jsx";

export default {
  title: "Stop",
  blurb: "A full-page stop: one line in the game's voice, then the plain fact and the way out (D65, D66).",
  states: [
    {
      name: "Not found",
      render: () => (
        <Stop
          label="Not found"
          voice="There is no such place on the map."
          plain="Nothing lives at this address. It may have been renamed, or the link copied wrong."
          actions={
            <>
              <Button variant="primary" href="/">
                Home
              </Button>
              <Button variant="ghost">Back</Button>
            </>
          }
        />
      ),
    },
    {
      name: "Not for you",
      render: () => (
        <Stop
          label="Not for you"
          voice="The GM keeps this one behind the screen."
          plain="This page is for the GM of The Amberwake Accord. If you think you should see it, ask Dana."
          actions={<Button href="/">Back to the campaign</Button>}
        />
      ),
    },
    {
      name: "It would not load, with what the server said",
      render: () => (
        <Stop
          label="Something went wrong"
          voice="The messenger did not come back."
          plain="Wayside Table could not reach its server. Nothing you did is lost; try again in a moment."
          actions={<Button variant="primary">Try again</Button>}
          said={"GET /api/campaigns/12 → 502 Bad Gateway\nupstream timed out after 30s"}
        />
      ),
    },
  ],
};
