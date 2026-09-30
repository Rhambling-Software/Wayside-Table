import { useState } from "react";
import { Track } from "./index.jsx";

function Live() {
  const [v, setV] = useState(1);
  return <Track label="Dying" size={4} value={v} onChange={setV} />;
}

export default {
  title: "Track",
  blurb: "N boxes, some filled: dying, wounded, hero points, death saves, a clock.",
  states: [
    { name: "Dying, none", render: () => <Track label="Dying" size={4} value={0} /> },
    { name: "Hero points, one of three", render: () => <Track label="Hero points" size={3} value={1} /> },
    {
      name: "Death saves",
      render: () => (
        <div className="stack-2">
          <Track label="Death save successes" size={3} value={2} />
          <Track label="Death save failures" size={3} value={1} />
        </div>
      ),
    },
    {
      name: "A clock, in segments",
      render: () => <Track label="Watch closes in" size={6} value={4} shape="segment" />,
    },
    {
      name: "Labelled boxes",
      render: () => <Track label="Wounded" size={3} value={1} labels={["Bruised", "Bleeding", "Broken"]} />,
    },
    {
      name: "Pressable",
      note: "Each box is a 44 px button; pressing the last filled one empties it.",
      render: () => <Live />,
    },
    {
      name: "Full",
      render: () => <Track label="Dying" size={4} value={4} />,
    },
  ],
};
