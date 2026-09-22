import { useState } from "react";
import { SectionBoundary } from "./index.jsx";
import { Button } from "../Button/index.jsx";

function Breaks({ broken }) {
  if (broken) throw new Error("The plan's data was not what it expected.");
  return <p style={{ margin: 0 }}>The plan, drawn as usual.</p>;
}

function Demo() {
  const [broken, setBroken] = useState(false);
  return (
    <div className="stack-2">
      <p style={{ margin: 0 }}>Where we left it: the party woke on the wrong side of the Drowned Halls.</p>
      <SectionBoundary name="The plan">
        <Breaks broken={broken} />
      </SectionBoundary>
      <p style={{ margin: 0 }}>Beats: the coast road is patrolled.</p>
      <div>
        <Button size="sm" onClick={() => setBroken(true)}>
          Break the plan section
        </Button>
      </div>
    </div>
  );
}

export default {
  title: "SectionBoundary",
  blurb: "An error never destroys rendered content: the failed section becomes a banner with Try again, the rest stays.",
  states: [{ name: "One section fails; the others stay", render: () => <Demo /> }],
};
