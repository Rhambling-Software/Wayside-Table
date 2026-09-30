import { useState } from "react";
import { Button } from "../Button/index.jsx";
import { Picker } from "./index.jsx";

const RESULTS = [
  { id: "fleet", name: "Fleet", kind: "Feat", note: "Speed +5 feet" },
  { id: "init", name: "Incredible Initiative", kind: "Feat", note: "+2 to initiative" },
  { id: "feather", name: "Feather Step", kind: "Feat" },
  { id: "rapier", name: "Rapier", kind: "Weapon" },
];
const KINDS = [
  { value: "", label: "All" },
  { value: "Feat", label: "Feats" },
  { value: "Weapon", label: "Weapons" },
];

const card = (r) => (
  <div className="card">
    <h4>{r.name}</h4>
    <dl className="kv">
      <dt>Kind</dt>
      <dd>{r.kind}</dd>
    </dl>
  </div>
);

function Live() {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [sel, setSel] = useState("fleet");
  const shown = RESULTS.filter((r) => (!kind || r.kind === kind) && r.name.toLowerCase().includes(q.toLowerCase()));
  return (
    <Picker
      query={q}
      onQuery={setQ}
      kinds={KINDS}
      kind={kind}
      onKind={setKind}
      results={shown}
      selected={sel}
      onSelect={setSel}
      renderCard={card}
      footer={<Button variant="primary">Add to the sheet</Button>}
    />
  );
}

export default {
  title: "Picker",
  blurb: "Search, filter by kind, choose one; its card sits beside the list.",
  states: [
    { name: "One chosen", note: "Type to search; pick a kind.", render: () => <Live /> },
    {
      name: "Nothing chosen",
      render: () => <Picker query="" results={RESULTS} onSelect={() => {}} renderCard={card} footer={<Button variant="primary" why="Choose one first">Add to the sheet</Button>} />,
    },
    {
      name: "Nothing matches",
      render: () => <Picker query="zzz" results={[]} renderCard={card} />,
    },
    {
      name: "One result",
      render: () => <Picker query="fleet" results={RESULTS.slice(0, 1)} selected="fleet" renderCard={card} />,
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => <Picker query="" kinds={KINDS} kind="" results={RESULTS} selected="fleet" renderCard={card} footer={<Button variant="primary">Add to the sheet</Button>} />,
    },
  ],
};
