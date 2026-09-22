import { Busy } from "./index.jsx";

export default {
  title: "Busy",
  blurb: "What is happening, while it happens. With the time so far and roughly how long it usually takes, when known.",
  states: [
    { name: "Plain", render: () => <Busy>Loading your campaigns…</Busy> },
    {
      name: "With the time so far, and the usual",
      render: () => (
        <Busy since={Date.now() - 24000} usually="usually under a minute">
          Drafting from the sheet above
        </Busy>
      ),
    },
    {
      name: "Taking longer than usual",
      render: () => (
        <Busy since={Date.now() - 95000} usually="still going; it appears here when it is done">
          Writing Chapter 5 from Session 13
        </Busy>
      ),
    },
  ],
};
