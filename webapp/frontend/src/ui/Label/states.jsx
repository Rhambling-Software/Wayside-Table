import { Label } from "./index.jsx";

export default {
  title: "Label",
  blurb: "The eyebrow over a section heading, and a field's name. Sentence case.",
  states: [
    {
      name: "As a span, the default",
      render: () => <Label>This week</Label>,
    },
    {
      name: "Above a heading",
      render: () => (
        <div>
          <Label>Campaign</Label>
          <h3 style={{ margin: 0 }}>The Amberwake Accord</h3>
        </div>
      ),
    },
    {
      name: "As a dt, inside a definition list",
      render: () => (
        <dl className="kv">
          <Label as="dt">GM</Label>
          <dd>Dana</dd>
        </dl>
      ),
    },
  ],
};
