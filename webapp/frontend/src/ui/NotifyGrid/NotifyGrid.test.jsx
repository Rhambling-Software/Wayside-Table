import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NotifyGrid } from "./index.jsx";

const ROWS = [
  {
    id: "sessions",
    title: "Sessions",
    sub: "times, votes, reminders, changes",
    email: "each",
    dm: true,
  },
  {
    id: "calendar_invites",
    title: "Calendar invites",
    sub: "a calendar file that updates itself when a session moves",
    inApp: false,
    email: "each",
    dm: null,
  },
];

describe("NotifyGrid", () => {
  it("draws a column only where it can work", () => {
    const { rerender } = render(<NotifyGrid rows={ROWS} />);

    // Neither channel: one column of news and the in-app one, and a line
    // saying where Discord is turned on.
    expect(screen.queryByRole("columnheader", { name: "Email" })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Discord DM" })).toBeNull();
    expect(screen.getByText(/once your Discord is linked/)).toBeInTheDocument();

    rerender(<NotifyGrid email dm rows={ROWS} />);
    expect(screen.getByRole("columnheader", { name: "Email" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Discord DM" })).toBeInTheDocument();
    // The hint goes with the column it was standing in for.
    expect(screen.queryByText(/once your Discord is linked/)).toBeNull();
  });

  it("says in-app is always on rather than offering a switch", () => {
    render(<NotifyGrid email dm rows={ROWS} />);

    const sessions = screen.getByRole("row", { name: /Sessions/ });
    expect(within(sessions).getByText("Always")).toBeInTheDocument();
  });

  it("names each control by its row and its column", () => {
    // Five selects all called "Email" is five controls a screen-reader user
    // cannot tell apart; the two headings it sits under are the name.
    render(<NotifyGrid email dm rows={ROWS} />);

    expect(screen.getByRole("combobox", { name: "Sessions Email" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Sessions Discord DM" })).toBeInTheDocument();
  });

  it("draws a dash where a row has no such channel", () => {
    render(<NotifyGrid email dm rows={ROWS} />);

    // Calendar invites is email's alone (SH-133): no bell row behind it, and
    // no Discord form of it.
    const calendar = screen.getByRole("row", { name: /Calendar invites/ });
    expect(within(calendar).getByRole("combobox")).toBeInTheDocument();
    expect(within(calendar).queryByRole("switch")).toBeNull();
    expect(within(calendar).getAllByLabelText("not available")).toHaveLength(2);
  });

  it("draws a sub-row indented, with a custom in-app label (D232, D225)", () => {
    const rows = [
      ...ROWS,
      {
        id: "session_feedback",
        title: "One star, one wish",
        inApp: "On Home",
        email: "off",
        dm: false,
        indent: true,
      },
    ];
    render(<NotifyGrid email dm rows={rows} />);

    const feedback = screen.getByRole("row", { name: /One star, one wish/ });
    expect(within(feedback).getByText("On Home")).toBeInTheDocument();
    expect(within(feedback).queryByText("Always")).toBeNull();
  });

  it("amends the narrow-screen note for a row whose in-app column is not \"Always\" (D232)", () => {
    // The hidden-on-phone "In Wayside Table" column says "Always" for every
    // ordinary row and "On Home" for the star-and-wish one; the note that
    // stands in for that column on a narrow screen has to say so too, or a
    // phone reads "always" for a row that plainly is not.
    const { rerender } = render(<NotifyGrid rows={ROWS} />);
    expect(
      screen.getByText("Everything also comes to the bell in Wayside Table, always."),
    ).toBeInTheDocument();

    const rows = [
      ...ROWS,
      {
        id: "session_feedback",
        title: "One star, one wish",
        inApp: "On Home",
        email: "off",
        dm: false,
        indent: true,
      },
    ];
    rerender(<NotifyGrid rows={rows} />);
    expect(
      screen.getByText("Everything also comes to the bell in Wayside Table, except One star, one wish (On Home)."),
    ).toBeInTheDocument();

    // An explicit `note` always wins.
    rerender(<NotifyGrid rows={rows} note="Custom." />);
    expect(screen.getByText("Custom.")).toBeInTheDocument();
  });

  it("reports a changed email choice and a flipped switch", async () => {
    const onEmail = vi.fn();
    const onDm = vi.fn();
    const user = userEvent.setup();
    render(<NotifyGrid email dm rows={ROWS} onEmail={onEmail} onDm={onDm} />);

    await user.selectOptions(screen.getByRole("combobox", { name: "Sessions Email" }), "off");
    expect(onEmail).toHaveBeenCalledWith("sessions", "off");

    await user.click(screen.getByRole("switch", { name: "Sessions Discord DM" }));
    expect(onDm).toHaveBeenCalledWith("sessions", false);
  });
});
