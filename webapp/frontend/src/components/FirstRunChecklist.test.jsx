import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import FirstRunChecklist, { checklistItems } from "./FirstRunChecklist.jsx";

const campaign = (overrides = {}) => ({
  id: "campaign-1",
  timezone: null,
  guild_id: null,
  notification_channel_id: null,
  ...overrides,
});

function renderChecklist(props = {}) {
  return render(
    <FirstRunChecklist
      campaign={campaign(props.campaign)}
      memberCount={props.memberCount ?? 1}
      sessionCount={props.sessionCount ?? 0}
      onAction={props.onAction}
    />,
  );
}

describe("FirstRunChecklist", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  // ── Derivation ──────────────────────────────────────────────────────────────

  it("counts a brand-new campaign as four things to do", () => {
    const items = checklistItems({
      campaign: campaign(),
      memberCount: 1,
      sessionCount: 0,
    });
    expect(items.filter((i) => i.done)).toEqual([]);
  });

  it("marks the timezone done once the campaign has one", () => {
    const items = checklistItems({
      campaign: campaign({ timezone: "Europe/London" }),
      memberCount: 1,
      sessionCount: 0,
    });
    expect(items.find((i) => i.id === "timezone").done).toBe(true);
  });

  it("counts the GM alone as nobody invited yet", () => {
    const alone = checklistItems({ campaign: campaign(), memberCount: 1, sessionCount: 0 });
    const withPlayer = checklistItems({ campaign: campaign(), memberCount: 2, sessionCount: 0 });

    expect(alone.find((i) => i.id === "invite").done).toBe(false);
    expect(withPlayer.find((i) => i.id === "invite").done).toBe(true);
  });

  it("accepts either half of the Discord wiring as started", () => {
    const guildOnly = checklistItems({
      campaign: campaign({ guild_id: "1" }),
      memberCount: 1,
      sessionCount: 0,
    });
    const channelOnly = checklistItems({
      campaign: campaign({ notification_channel_id: "2" }),
      memberCount: 1,
      sessionCount: 0,
    });

    expect(guildOnly.find((i) => i.id === "discord").done).toBe(true);
    expect(channelOnly.find((i) => i.id === "discord").done).toBe(true);
  });

  it("marks the first session done once any session exists", () => {
    const items = checklistItems({ campaign: campaign(), memberCount: 1, sessionCount: 1 });
    expect(items.find((i) => i.id === "session").done).toBe(true);
  });

  // ── Rendering ───────────────────────────────────────────────────────────────

  it("shows the card while anything is outstanding", () => {
    renderChecklist();
    expect(screen.getByRole("heading", { name: "Getting this campaign going" })).toBeInTheDocument();
    expect(screen.getByText("4 of 4 still to do.")).toBeInTheDocument();
  });

  it("keeps a done item on the list but drops its action button", () => {
    renderChecklist({ campaign: { timezone: "UTC" } });

    expect(screen.getByText("3 of 4 still to do.")).toBeInTheDocument();
    expect(screen.getByText(/Set the campaign's timezone/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Set timezone" })).not.toBeInTheDocument();
  });

  it("renders nothing once all four are done", () => {
    const { container } = render(
      <FirstRunChecklist
        campaign={campaign({ timezone: "UTC", guild_id: "1" })}
        memberCount={3}
        sessionCount={2}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  // ── Actions and dismissal ───────────────────────────────────────────────────

  it("reports which item was clicked", async () => {
    const user = userEvent.setup();
    const onAction = vi.fn();
    renderChecklist({ onAction });

    await user.click(screen.getByRole("button", { name: "Get the invite link" }));

    expect(onAction).toHaveBeenCalledWith("invite");
  });

  it("stays dismissed for that campaign", async () => {
    const user = userEvent.setup();
    const { unmount } = renderChecklist();

    await user.click(screen.getByRole("button", { name: "Dismiss the setup checklist" }));
    expect(screen.queryByRole("heading", { name: "Getting this campaign going" })).not.toBeInTheDocument();

    unmount();
    renderChecklist();
    expect(screen.queryByRole("heading", { name: "Getting this campaign going" })).not.toBeInTheDocument();
  });

  it("is dismissed per campaign, not globally", async () => {
    const user = userEvent.setup();
    const { unmount } = renderChecklist();
    await user.click(screen.getByRole("button", { name: "Dismiss the setup checklist" }));
    unmount();

    render(
      <FirstRunChecklist
        campaign={campaign({ id: "campaign-2" })}
        memberCount={1}
        sessionCount={0}
      />,
    );

    expect(screen.getByRole("heading", { name: "Getting this campaign going" })).toBeInTheDocument();
  });

  it("still renders when localStorage throws", () => {
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    try {
      renderChecklist();
      expect(screen.getByRole("heading", { name: "Getting this campaign going" })).toBeInTheDocument();
    } finally {
      spy.mockRestore();
    }
  });
});
