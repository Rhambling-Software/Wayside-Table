import { Columns } from "./index.jsx";

function Side() {
  return (
    <div className="card">
      <span className="label">Chapters</span>
      <p className="muted">1 · The Salt Marshal</p>
    </div>
  );
}

function Page() {
  return (
    <p className="muted">
      The page. Under the side-column breakpoint the side column stacks above it; at 1800px and
      over it sits to the right and stays in view.
    </p>
  );
}

export default {
  title: "Columns",
  blurb: "A page and a side column beside it on a big screen (D110). The breakpoint is a token.",
  states: [
    {
      name: "Always there",
      note: "a strip above the page until there is room beside it",
      width: "full",
      render: () => (
        <Columns side={<Side />}>
          <Page />
        </Columns>
      ),
    },
    {
      name: "Only beside",
      note: "gone under the breakpoint",
      width: "full",
      render: () => (
        <Columns side={<Side />} sideWhen="beside">
          <Page />
        </Columns>
      ),
    },
  ],
};
