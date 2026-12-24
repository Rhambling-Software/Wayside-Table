/**
 * Settings → Wiki → Made-up people (#1376): the pronoun mix, with the server
 * stubbed.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PeopleMix from "./PeopleMix.jsx";

const api = vi.hoisted(() => ({ updateCampaign: vi.fn() }));
vi.mock("../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const DEFAULT = { weights: { she: 40, he: 40, they: 20, more: 0 }, neopronouns: [], custom: [] };

beforeEach(() => vi.clearAllMocks());

function renderMix(initial = DEFAULT) {
  const onDirty = vi.fn();
  render(<PeopleMix campaignId="c1" initial={initial} onDirty={onDirty} />);
  return onDirty;
}

describe("Made-up people", () => {
  it("shows the default mix as shares, and nothing to save", () => {
    renderMix();
    expect(screen.getByLabelText("she/her")).toHaveValue(40);
    expect(screen.getByLabelText("they/them, she/they and he/they")).toHaveValue(20);
    expect(screen.getAllByText("40%")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Back to the default" })).toBeDisabled();
  });

  it("saves a changed weight, a neopronoun and a set typed in five forms", async () => {
    const sent = {
      weights: { she: 40, he: 40, they: 20, more: 10 },
      neopronouns: ["xe"],
      custom: [["ey", "em", "eir", "eirs", "emself"]],
    };
    api.updateCampaign.mockResolvedValue({ pronoun_mix: sent });
    renderMix();
    const more = screen.getByLabelText("The sets you switch on below");
    await userEvent.clear(more);
    await userEvent.type(more, "10");
    await userEvent.click(screen.getByRole("button", { name: "xe/xem/xyr/xyrs/xemself" }));
    const add = screen.getByRole("button", { name: "Add this set" });
    expect(add).toBeDisabled();
    for (const [label, form] of [
      ["They", "ey"],
      ["Them", "em"],
      ["Their", "eir"],
      ["Theirs", "eirs"],
      ["Themselves", "emself"],
    ]) {
      await userEvent.type(screen.getByLabelText(label), form);
    }
    await userEvent.click(add);
    expect(screen.getByText("ey/em/eir/eirs/emself")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalledWith("c1", { pronoun_mix: sent }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("keeps the keyboard in place as sets of your own come and go (#1686)", async () => {
    const user = userEvent.setup();
    renderMix({
      ...DEFAULT,
      custom: [
        ["ey", "em", "eir", "eirs", "emself"],
        ["ve", "ver", "vis", "vis", "verself"],
      ],
    });
    const sets = screen.getByRole("list", { name: "Sets of your own" });
    await user.click(within(sets).getAllByRole("button")[1]);
    await waitFor(() => expect(within(sets).getByRole("button")).toHaveFocus());
    await user.click(within(sets).getByRole("button"));
    await waitFor(() => expect(screen.getByLabelText("They")).toHaveFocus());

    for (const [label, form] of [
      ["They", "xy"],
      ["Them", "xym"],
      ["Their", "xyr"],
      ["Theirs", "xyrs"],
      ["Themselves", "xyself"],
    ]) {
      await user.type(screen.getByLabelText(label), form);
    }
    await user.click(screen.getByRole("button", { name: "Add this set" }));
    await waitFor(() => expect(screen.getByLabelText("They")).toHaveFocus());
  });

  it("goes back to the default by sending null", async () => {
    api.updateCampaign.mockResolvedValue({ pronoun_mix: DEFAULT });
    renderMix({ ...DEFAULT, neopronouns: ["fae"] });
    await userEvent.click(screen.getByRole("button", { name: "Back to the default" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalledWith("c1", { pronoun_mix: null }));
  });

  it("says what the server refused", async () => {
    api.updateCampaign.mockRejectedValue(Object.assign(new Error("At least one weight must be more than 0."), { status: 422 }));
    renderMix();
    for (const label of ["she/her", "he/him", "they/them, she/they and he/they"]) {
      await userEvent.clear(screen.getByLabelText(label));
    }
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("At least one weight must be more than 0.")).toBeInTheDocument();
  });
});

it("keeps a change made while the save was on its way (#1682)", async () => {
  let finish;
  api.updateCampaign.mockImplementation(
    (_id, body) =>
      new Promise((resolve) => {
        finish = () => resolve(body);
      }),
  );
  const user = userEvent.setup();
  renderMix();

  const box = await screen.findByLabelText("The sets you switch on below");
  await user.clear(box);
  await user.type(box, "4");
  await user.click(screen.getByRole("button", { name: /^Save/ }));
  await waitFor(() => expect(finish).toBeTruthy());
  await user.type(box, "2");
  finish();

  await waitFor(() => expect(screen.getByRole("button", { name: /^Save/ })).toBeEnabled());
  expect(box.value).toBe("42");
});
