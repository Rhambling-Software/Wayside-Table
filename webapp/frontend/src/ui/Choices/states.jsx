import { useState } from "react";
import { Check, Choices } from "./index.jsx";

const START = [
  { value: "blank", title: "Start from nothing", description: "A name, a game, and you are in." },
  {
    value: "template",
    title: "From a template",
    description: "A campaign already set up for how your group plays.",
  },
  {
    value: "oneshot",
    title: "A one-shot",
    description: "One session, pencilled in, with lighter reminders and no arcs.",
  },
  {
    value: "import",
    title: "Import a file",
    description: "A campaign exported from this or another Wayside Table.",
  },
];

function LiveCheck({ hint }) {
  const [on, setOn] = useState(false);
  return <Check label="I have kept a copy somewhere safe" hint={hint} checked={on} onChange={setOn} />;
}

function Live({ side, options, legend }) {
  const [value, setValue] = useState(options[0].value);
  return (
    <Choices
      legend={legend}
      name={`states-${side ? "side" : "stack"}`}
      options={options}
      value={value}
      onChange={setValue}
      side={side}
    />
  );
}

export default {
  title: "Choices",
  blurb: "One of a short set, each with a sentence saying what it means.",
  states: [
    {
      name: "Side by side",
      note: "HOME-2's “How do you want to start?”",
      render: () => <Live side legend="How do you want to start?" options={START} />,
    },
    {
      name: "Stacked",
      note: "A longer sentence each, so they read down the page.",
      render: () => (
        <Live
          legend="Template"
          options={[
            {
              value: "weekly",
              title: "A weekly campaign",
              description:
                "The same night every week as a series, with reminders a day before and two hours before.",
            },
            {
              value: "biweekly",
              title: "Every other week, voted",
              description:
                "Each session starts as a vote on two to five times; reminders the day before.",
            },
          ]}
        />
      ),
    },
    {
      name: "Check",
      note: "PUB-8's one acknowledgement, on its own.",
      render: () => <LiveCheck />,
    },
    {
      name: "Check, with its consequence",
      render: () => (
        <LiveCheck hint="Not in the backup itself: a backup restored without the key cannot be read." />
      ),
    },
  ],
};
