import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { List, ListRow } from "./index.jsx";

describe("List", () => {
  it("renders a ul of list rows with title and sub", () => {
    render(
      <List>
        <ListRow title="Session 14" sub="Mon 22 Sep, 8:00 PM" />
      </List>,
    );
    expect(screen.getByRole("list")).toBeInTheDocument();
    expect(screen.getByText("Session 14")).toBeInTheDocument();
    expect(screen.getByText("Mon 22 Sep, 8:00 PM")).toBeInTheDocument();
  });

  it("puts end content after the main block", () => {
    render(
      <List>
        <ListRow title="The Amberwake Accord" end={<span>Active</span>} />
      </List>,
    );
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  it("makes the title a button when onClick is given, not the row", () => {
    const onClick = vi.fn();
    render(
      <List>
        <ListRow title="Session 14" onClick={onClick} />
      </List>,
    );
    const btn = screen.getByRole("button", { name: "Session 14" });
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    return userEvent.click(btn).then(() => expect(onClick).toHaveBeenCalledTimes(1));
  });

  it("plain title is not a button", () => {
    render(
      <List>
        <ListRow title="Priya" />
      </List>,
    );
    expect(screen.queryByRole("button")).toBeNull();
  });
});
