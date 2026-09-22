import { Card, Panel } from "./index.jsx";

export default {
  title: "Card",
  blurb: "The raised surface everything else sits on. `lift` for a shadow, `as` for the element.",
  states: [
    {
      name: "Flat, the default",
      render: () => (
        <Card>
          <h3>The Amberwake Accord</h3>
          <p className="muted">Session 14 is confirmed for Monday.</p>
        </Card>
      ),
    },
    {
      name: "Lifted, sitting above the page",
      render: () => (
        <Card lift>
          <span className="label">This week</span>
          <h3>Session 14</h3>
          <p className="muted">Dana is running it; Priya's Ossian Vale is expected.</p>
        </Card>
      ),
    },
    {
      name: "As an article",
      note: "`as=\"article\"` keeps the card's look with the element the content actually is.",
      render: () => (
        <Card as="article">
          <h3>Ossian Vale</h3>
          <p className="muted">Priya's character, last seen at the Amberwake docks.</p>
        </Card>
      ),
    },
    {
      name: "Panel, the plainer surface",
      note: "No padding of its own — a frame other layout (a list, a table) fills.",
      render: () => (
        <Panel>
          <p style={{ padding: "var(--sp-4)", margin: 0 }}>A panel holds its own layout.</p>
        </Panel>
      ),
    },
  ],
};
