import { Doc, Section, KV, StatRow } from "./index.jsx";
import { Button } from "../Button/index.jsx";

export default {
  title: "Doc",
  blurb: "The document frame every page in the book is built from: Doc, Section, KV and StatRow.",
  states: [
    {
      name: "A whole page",
      render: () => (
        <Doc
          label="This week"
          title="Session 14"
          lead="Dana is running it; four are expected at the Amberwake docks."
          meta={
            <>
              <span className="chip chip--on">Confirmed</span>
              <span>in 3 days</span>
            </>
          }
        >
          <Section first title="The table">
            <KV
              rows={[
                ["GM", "Dana"],
                ["Playing", "Priya as Ossian Vale"],
                ["Where", "The Amberwake docks"],
              ]}
            />
          </Section>
          <Section title="This campaign">
            <StatRow
              stats={[
                { value: 14, label: "sessions" },
                { value: 11, label: "played" },
                { value: 2, label: "cancelled" },
              ]}
            />
          </Section>
        </Doc>
      ),
    },
    {
      name: "A section with extra head content",
      render: () => (
        <Section first title="The story" head={<Button size="sm" variant="ghost">Add a chapter</Button>}>
          <p className="muted">The Amberwake Accord opens on a fog-bound harbour.</p>
        </Section>
      ),
    },
    {
      name: "KV alone",
      render: () => (
        <KV
          rows={[
            ["Campaign", "The Amberwake Accord"],
            ["System", "Pathfinder 2e"],
            ["Members", "4"],
          ]}
        />
      ),
    },
    {
      name: "StatRow alone",
      render: () => (
        <StatRow
          stats={[
            { value: "14 days", label: "between sessions, on average" },
            { value: "3 h 38 m", label: "a session, on average" },
          ]}
        />
      ),
    },
  ],
};
