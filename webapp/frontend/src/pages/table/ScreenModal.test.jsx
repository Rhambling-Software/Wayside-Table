import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ScreenModal } from "./ScreenModal.jsx";
import * as api from "../../api/screens.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/screens.js", () => ({ pairScreen: vi.fn(), unpairScreen: vi.fn() }));

const SCREEN_1 = { id: "sc-1", number: 1, paired_at: "2026-12-20T21:02:00Z", last_seen_at: null };

const open = (screens = []) => {
  const onChanged = vi.fn(() => Promise.resolve());
  render(<ScreenModal sessionId="s-14" screens={screens} timeZone="UTC" onChanged={onChanged} onClose={vi.fn()} />);
  return onChanged;
};

beforeEach(() => vi.clearAllMocks());

describe("Show on a screen", () => {
  it("won't pair until the code is whole, then sends it upper case without the dash", async () => {
    api.pairScreen.mockResolvedValue({ id: "sc-1" });
    const onChanged = open();
    expect(screen.getByRole("button", { name: "Pair" })).toHaveAttribute("aria-disabled", "true");
    const field = screen.getByLabelText(/Code on the screen/);
    expect(field).toHaveAttribute("autocomplete", "off");
    await userEvent.type(field, "k7q-4mx");
    expect(field).toHaveValue("K7Q-4MX");
    await userEvent.click(screen.getByRole("button", { name: "Pair" }));
    expect(api.pairScreen).toHaveBeenCalledWith("s-14", "K7Q4MX");
    expect(onChanged).toHaveBeenCalled();
  });

  it("says what the server said when the code is wrong", async () => {
    api.pairScreen.mockRejectedValue(
      new ApiError("Wayside Table can’t find a screen showing that code. Check the code on the screen.", 404),
    );
    open();
    await userEvent.type(screen.getByLabelText(/Code on the screen/), "AAAAAA");
    await userEvent.click(screen.getByRole("button", { name: "Pair" }));
    expect(await screen.findByText(/can’t find a screen showing that code/)).toBeInTheDocument();
  });

  it("lists paired screens with their time and zone, and unpairs one", async () => {
    api.unpairScreen.mockResolvedValue(null);
    const onChanged = open([SCREEN_1]);
    const list = screen.getByRole("list", { name: "Paired screens" });
    expect(within(list).getByText(/Screen 1, paired at/)).toHaveTextContent(/9:02\s?PM UTC/);
    await userEvent.click(within(list).getByRole("button", { name: "Unpair Screen 1" }));
    expect(api.unpairScreen).toHaveBeenCalledWith("s-14", "sc-1");
    expect(onChanged).toHaveBeenCalled();
  });
});
