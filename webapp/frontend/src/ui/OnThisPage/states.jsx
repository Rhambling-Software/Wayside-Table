import { useRef } from "react";
import { OnThisPage } from "./index.jsx";

/* A still needs a page to read, so each one draws a short one beside the
   list — the list is built from it, exactly as on Privacy or Help. */
function Page({ headings }) {
  const body = useRef(null);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 14rem", gap: "2rem" }}>
      <div ref={body}>
        {headings.map((h) => (
          <section key={h}>
            <h2 style={{ fontSize: "var(--step-1)" }}>{h}</h2>
            <p className="muted">A paragraph of the section.</p>
          </section>
        ))}
      </div>
      <OnThisPage of={body} />
    </div>
  );
}

export default {
  title: "OnThisPage",
  blurb:
    "The sections of a word-heavy page as links, built from its h2s; beside the page on a big screen (D110).",
  states: [
    {
      name: "A policy page",
      width: "full",
      render: () => (
        <Page headings={["What is kept", "Who can see it", "How long it is kept", "Taking it back"]} />
      ),
    },
    {
      name: "One section",
      note: "draws nothing: there is nowhere to go",
      render: () => <Page headings={["Licences"]} />,
    },
  ],
};
