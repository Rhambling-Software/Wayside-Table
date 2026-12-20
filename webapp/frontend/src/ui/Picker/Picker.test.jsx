import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Picker } from "./index.jsx";

const RESULTS = [
  { id: "fleet", name: "Fleet", kind: "Feat", note: "Speed +5 feet" },
  { id: "rapier", name: "Rapier", kind: "Weapon" },
];
const card = (r) => <p>Card for {r.name}</p>;

function setup(props = {}) {
  const fns = { onQuery: vi.fn(), onKind: vi.fn(), onSelect: vi.fn() };
  render(
    <Picker
      query=""
      kinds={[
        { value: "", label: "All" },
        { value: "Feat", label: "Feats" },
      ]}
      kind=""
      results={RESULTS}
      selected="fleet"
      renderCard={card}
      footer={<button type="button">Add</button>}
      {...fns}
      {...props}
    />,
  );
  return fns;
}

describe("Picker", () => {
  it("has a labelled search box and kind filter", async () => {
    const { onQuery, onKind } = setup();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search" }), "f");
    expect(onQuery).toHaveBeenCalledWith("f");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "Feat");
    expect(onKind).toHaveBeenCalledWith("Feat");
  });

  it("lists the results as buttons, the chosen one pressed", () => {
    setup();
    expect(screen.getByRole("button", { name: /Fleet/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Rapier/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("selects on click and on the keyboard", async () => {
    const { onSelect } = setup();
    await userEvent.click(screen.getByRole("button", { name: /Rapier/ }));
    expect(onSelect).toHaveBeenLastCalledWith("rapier");
    screen.getByRole("button", { name: /Fleet/ }).focus();
    await userEvent.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith("fleet");
  });

  it("draws the chosen entry's card and the footer", () => {
    setup();
    expect(screen.getByText("Card for Fleet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add" })).toBeInTheDocument();
  });

  it("draws no card when nothing is chosen", () => {
    setup({ selected: undefined });
    expect(screen.queryByText(/Card for/)).toBeNull();
    expect(screen.getByText("Choose one to see it here..")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add" })).toBeInTheDocument();
  });

  it("announces the count, singular as well as plural", () => {
    const { unmount } = render(<Picker query="" results={RESULTS.slice(0, 1)} />);
    expect(screen.getByRole("status")).toHaveTextContent("1 result");
    unmount();
    render(<Picker query="" results={RESULTS} />);
    expect(screen.getByRole("status")).toHaveTextContent("2 results");
  });

  it("says it is searching, not that nothing matches, while the first answer comes", () => {
    setup({ results: [], pending: true });
    expect(screen.getByText("Searching…")).toBeInTheDocument();
    expect(screen.queryByText(/Nothing matches/)).toBeNull();
  });

  it("says so when nothing matches", () => {
    setup({ results: [] });
    expect(screen.getAllByText(/Nothing matches/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("list")).toBeNull();
  });
});
