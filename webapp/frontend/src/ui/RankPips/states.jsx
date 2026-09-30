import { RankPips } from "./index.jsx";

const PF2E = ["untrained", "trained", "expert", "master", "legendary"];
const FIVE_E = ["none", "proficient", "expertise"];

export default {
  title: "RankPips",
  blurb: "A proficiency rank on a named scale: pips, and the rank as a word.",
  states: [
    {
      name: "Pathfinder 2e, every rank",
      render: () => (
        <div className="stack-2">
          {PF2E.map((_, i) => (
            <RankPips key={i} value={i} scale={PF2E} />
          ))}
        </div>
      ),
    },
    {
      name: "5e, every rank",
      render: () => (
        <div className="stack-2">
          {FIVE_E.map((_, i) => (
            <RankPips key={i} value={i} scale={FIVE_E} />
          ))}
        </div>
      ),
    },
  ],
};
