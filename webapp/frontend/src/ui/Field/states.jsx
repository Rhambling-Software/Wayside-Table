import { useState } from "react";
import { Field, Select, Textarea } from "./index.jsx";

function TypedIn() {
  const [v, setV] = useState("The Amberwake Accord");
  return <Field label="Campaign name" value={v} onChange={(e) => setV(e.target.value)} />;
}

export default {
  title: "Field",
  blurb: "A labelled control, its hint and its error. The same row around an input, a select and a textarea.",
  states: [
    {
      name: "Plain",
      render: () => <Field label="Campaign name" placeholder="The Amberwake Accord" />,
    },
    {
      name: "Typed in",
      render: () => <TypedIn />,
    },
    {
      name: "With a hint",
      note: "The hint is read when focus lands, not left beside the field.",
      render: () => (
        <Field
          label="Session title"
          hint="Left empty, the session is named after the number it is."
          placeholder="The Drowned Bell"
        />
      ),
    },
    {
      name: "Required",
      render: () => <Field label="Why it is being turned off" required placeholder="Say what happened" />,
    },
    {
      name: "With an error",
      note: "aria-invalid on the control; the line under it carries the warning icon.",
      render: () => (
        <Field label="Discord channel id" defaultValue="general" error="That is a name, not a channel id." />
      ),
    },
    {
      name: "A hint and an error together",
      render: () => (
        <Field
          label="Whisper endpoint"
          hint="The GPU box, not this one."
          error="Nothing answered at that address."
          defaultValue="http://10.3.0.28:9000"
        />
      ),
    },
    {
      name: "Select",
      render: () => (
        <Select
          label="Scheduling"
          hint="Vote mode asks the table; direct sets the time."
          defaultValue="vote"
          options={[
            { value: "vote", label: "Let the table vote" },
            { value: "direct", label: "I will set the time" },
            { value: "tentative", label: "Pencilled in" },
          ]}
        />
      ),
    },
    {
      name: "Textarea",
      render: () => (
        <Textarea
          label="What happened"
          rows={4}
          hint="The players read this one."
          defaultValue="The bell rang under the water, and nobody would say who pulled the rope."
        />
      ),
    },
    {
      name: "Disabled",
      render: () => <Field label="Instance name" defaultValue="questboard.example" disabled />,
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => (
        <div className="stack">
          <Field label="Session title" placeholder="The Drowned Bell" />
          <Select label="Scheduling" options={[{ value: "vote", label: "Let the table vote" }]} />
          <Textarea label="What happened" rows={3} error="Say something before you save it." />
        </div>
      ),
    },
  ],
};
