import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { SectionBoundary } from "./index.jsx";

function Breaks({ when }) {
  if (when) throw new Error("boom");
  return <p>fine now</p>;
}

describe("SectionBoundary", () => {
  it("replaces only the failed section, and can try again", async () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    function Page() {
      const [when, setWhen] = useState(true);
      return (
        <>
          <p>the rest</p>
          <SectionBoundary name="The plan">
            <Breaks when={when} />
          </SectionBoundary>
          <button type="button" onClick={() => setWhen(false)}>
            fix
          </button>
        </>
      );
    }
    render(<Page />);
    expect(screen.getByText("the rest")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Wayside Table couldn’t show The plan");
    await userEvent.click(screen.getByRole("button", { name: "fix" }));
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.getByText("fine now")).toBeInTheDocument();
    quiet.mockRestore();
  });
});
