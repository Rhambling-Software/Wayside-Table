/**
 * A page with several boxes asks once before it is left, and names the box
 * when only one holds unsaved words (#1820).
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Link, RouterProvider } from "react-router";
import { useState } from "react";
import { UnsavedParts, useUnsavedPart } from "./UnsavedParts.jsx";
import { useUnsavedForm } from "./useUnsavedForm.js";
import { useLeaveGuard } from "../ui/useLeaveGuard.js";

function Box({ name }) {
  const [text, setText] = useState("");
  useUnsavedPart(Boolean(text), `your ${name}`);
  return <input aria-label={name} value={text} onChange={(e) => setText(e.target.value)} />;
}

const show = (element) => {
  const router = createMemoryRouter([
    { path: "/", element: <>{element}<Link to="/away">Leave</Link></> },
    { path: "/away", element: <p>Away</p> },
  ]);
  render(<RouterProvider router={router} />);
};

const leave = () => userEvent.click(screen.getByRole("link", { name: "Leave" }));

let ask;
beforeEach(() => {
  ask = vi.spyOn(window, "confirm").mockReturnValue(false);
});
afterEach(() => ask.mockRestore());

describe("several boxes on one page", () => {
  const page = <UnsavedParts><Box name="reply" /><Box name="post" /></UnsavedParts>;

  it("lets you go while they are empty", async () => {
    show(page);
    await leave();
    expect(await screen.findByText("Away")).toBeInTheDocument();
    expect(ask).not.toHaveBeenCalled();
  });

  it("names the one with unsaved words, whichever it is", async () => {
    show(page);
    await userEvent.type(screen.getByLabelText("reply"), "x");
    await leave();
    expect(ask).toHaveBeenLastCalledWith(expect.stringContaining("Your changes to your reply are not saved."));
    expect(screen.queryByText("Away")).not.toBeInTheDocument();
  });

  it("says this page when there is more than one, and stops once they are empty", async () => {
    show(page);
    await userEvent.type(screen.getByLabelText("reply"), "x");
    await userEvent.type(screen.getByLabelText("post"), "y");
    await leave();
    expect(ask).toHaveBeenLastCalledWith(expect.stringContaining("Your changes on this page are not saved."));
    await userEvent.clear(screen.getByLabelText("reply"));
    await userEvent.clear(screen.getByLabelText("post"));
    await leave();
    expect(await screen.findByText("Away")).toBeInTheDocument();
    expect(ask).toHaveBeenCalledTimes(1);
  });
});

describe("a form against its last save", () => {
  function Form() {
    const [form, setForm] = useState({ port: 587, host: "" });
    const [dirty, settle] = useUnsavedForm(form);
    useLeaveGuard(dirty, "Email");
    return (
      <>
        <input aria-label="port" value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} />
        <button onClick={() => settle(form)}>Save</button>
        <button onClick={() => settle({ ...form, port: "1" })}>Save an older one</button>
        <output>{dirty ? "unsaved" : "saved"}</output>
      </>
    );
  }

  it("counts a change until it is saved or typed back", async () => {
    show(<Form />);
    expect(screen.getByRole("status")).toHaveTextContent(/^saved$/);
    await userEvent.type(screen.getByLabelText("port"), "1");
    expect(screen.getByRole("status")).toHaveTextContent("unsaved");
    await userEvent.type(screen.getByLabelText("port"), "{Backspace}");
    expect(screen.getByRole("status")).toHaveTextContent(/^saved$/);
    await userEvent.type(screen.getByLabelText("port"), "1");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("status")).toHaveTextContent(/^saved$/);
  });

  it("still counts what was typed while the save was on its way", async () => {
    show(<Form />);
    await userEvent.click(screen.getByRole("button", { name: "Save an older one" }));
    expect(screen.getByRole("status")).toHaveTextContent("unsaved");
  });
});
