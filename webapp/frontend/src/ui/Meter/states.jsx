import { Meter } from "./index.jsx";

export default {
  title: "Meter",
  blurb: "Progress toward a cap — AI credits, storage, a plan's usage.",
  states: [
    {
      name: "Partway used",
      render: () => (
        <div className="stack-2">
          <span className="label">AI credits</span>
          <Meter value={812} max={1200} label="812 of 1200 AI credits used" />
        </div>
      ),
    },
    {
      name: "Nearly full",
      render: () => (
        <div className="stack-2">
          <span className="label">Recording storage</span>
          <Meter value={94} max={100} label="94 of 100 recording hours used" />
        </div>
      ),
    },
    {
      name: "Empty",
      render: () => (
        <div className="stack-2">
          <span className="label">Session 14 — usage so far</span>
          <Meter value={0} max={60} label="0 of 60 minutes used" />
        </div>
      ),
    },
  ],
};
