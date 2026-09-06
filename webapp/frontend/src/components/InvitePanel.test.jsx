import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import InvitePanel, { inviteUrl } from "./InvitePanel.jsx";

function installClipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined);
  // Install AFTER userEvent.setup(), which attaches its own clipboard stub to
  // the jsdom view and would otherwise shadow this one. jsdom exposes
  // navigator.clipboard as a getter-only property, hence defineProperty.
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText },
    configurable: true,
  });
  return writeText;
}

describe("InvitePanel", () => {
  it("builds an absolute join URL from the code", () => {
    expect(inviteUrl("ABC123")).toBe(`${window.location.origin}/join/ABC123`);
  });

  it("shows the shareable link, with the raw code as the fallback", () => {
    render(<InvitePanel code="ABC123" />);

    expect(screen.getByTestId("invite-link")).toHaveTextContent(
      `${window.location.origin}/join/ABC123`,
    );
    expect(screen.getByText("ABC123")).toBeInTheDocument();
  });

  it("copies the link, not the bare code, from the primary button", async () => {
    const user = userEvent.setup();
    const writeText = installClipboard();
    render(<InvitePanel code="ABC123" />);

    await user.click(screen.getByRole("button", { name: "Copy link" }));

    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/join/ABC123`);
    expect(await screen.findByText("Copied!")).toBeInTheDocument();
  });

  it("copies the bare code from the secondary button", async () => {
    const user = userEvent.setup();
    const writeText = installClipboard();
    render(<InvitePanel code="ABC123" />);

    await user.click(screen.getByRole("button", { name: "Copy code" }));

    expect(writeText).toHaveBeenCalledWith("ABC123");
  });

  it("survives a browser that refuses the clipboard", async () => {
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
      configurable: true,
    });
    render(<InvitePanel code="ABC123" />);

    await user.click(screen.getByRole("button", { name: "Copy link" }));

    expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument();
  });

  it("only offers Regenerate when a handler is given", () => {
    const { rerender } = render(<InvitePanel code="ABC123" />);
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();

    rerender(<InvitePanel code="ABC123" onRegenerate={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeInTheDocument();
  });

  it("drops the explanatory line in compact mode", () => {
    const { rerender } = render(<InvitePanel code="ABC123" />);
    expect(screen.getByText(/Send this link to your players/)).toBeInTheDocument();

    rerender(<InvitePanel code="ABC123" compact />);
    expect(screen.queryByText(/Send this link to your players/)).not.toBeInTheDocument();
    expect(screen.getByTestId("invite-link")).toBeInTheDocument();
  });

  it("renders nothing without a code", () => {
    const { container } = render(<InvitePanel code={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
