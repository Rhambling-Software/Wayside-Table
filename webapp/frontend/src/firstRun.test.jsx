/**
 * The first-run offer (PUB-8, D70).
 *
 * The thing worth testing is the line between "this server has never been set
 * up" and "somebody chose to leave a step": the first is sent to the wizard
 * once, and the second is never sent at all. A redirect that got that wrong
 * would either hide the wizard from the one person who needs it, or nag every
 * administrator of every server that upgraded.
 */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { isPristine, namesOf, setupStepHref, useFirstRunOffer } from "./firstRun.js";

const api = vi.hoisted(() => ({ fetchSetupState: vi.fn() }));
vi.mock("./api/setup.js", () => ({ fetchSetupState: api.fetchSetupState }));

const state = (over = {}) => ({ done: [], skipped: [], completed_at: null, ...over });

function Probe({ enabled }) {
  useFirstRunOffer(enabled);
  return <p>Home</p>;
}

function renderProbe(enabled) {
  return render(
    <MemoryRouter initialEntries={["/dashboard"]}>
      <Routes>
        <Route path="/dashboard" element={<Probe enabled={enabled} />} />
        <Route path="/setup" element={<p>Setting up this server</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.sessionStorage.clear();
  api.fetchSetupState.mockResolvedValue(state());
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("pristine", () => {
  it("is nothing done, nothing skipped and never finished", () => {
    expect(isPristine(state())).toBe(true);
    expect(isPristine(state({ done: ["you"] }))).toBe(false);
    expect(isPristine(state({ skipped: ["backups"] }))).toBe(false);
    expect(isPristine(state({ completed_at: "2026-09-22T12:00:00Z" }))).toBe(false);
    expect(isPristine(null)).toBe(false);
  });
});

describe("naming what is waiting", () => {
  it("reads as a sentence, however many there are", () => {
    expect(namesOf(["backups"])).toBe("backups");
    expect(namesOf(["backups", "ai"])).toBe("backups and the models");
    expect(namesOf(["backups", "ai", "discord"])).toBe("backups, the models and Discord");
    expect(namesOf([])).toBe("");
  });

  it("points at the step rather than at the wizard's front", () => {
    expect(setupStepHref("backups")).toBe("/setup?step=backups");
  });
});

describe("the offer", () => {
  it("sends an administrator on an untouched server to the wizard", async () => {
    renderProbe(true);
    expect(await screen.findByText("Setting up this server")).toBeInTheDocument();
  });

  it("is made once, so it is an offer and not a trap (D70)", async () => {
    const first = renderProbe(true);
    await screen.findByText("Setting up this server");
    first.unmount();

    // Back on Home a second time in the same session — and left there.
    renderProbe(true);
    await waitFor(() => expect(api.fetchSetupState).toHaveBeenCalledTimes(1));
    expect(screen.getByText("Home")).toBeInTheDocument();
  });

  it("leaves alone a server where a step was deliberately skipped", async () => {
    api.fetchSetupState.mockResolvedValue(state({ skipped: ["backups"] }));
    renderProbe(true);
    await waitFor(() => expect(api.fetchSetupState).toHaveBeenCalled());
    expect(screen.getByText("Home")).toBeInTheDocument();
  });

  it("leaves alone a server that has already been through it", async () => {
    api.fetchSetupState.mockResolvedValue(
      state({ done: ["you"], completed_at: "2026-09-22T12:00:00Z" }),
    );
    renderProbe(true);
    await waitFor(() => expect(api.fetchSetupState).toHaveBeenCalled());
    expect(screen.getByText("Home")).toBeInTheDocument();
  });

  it("does not ask at all about somebody who is not an administrator, or who has campaigns", async () => {
    renderProbe(false);
    await waitFor(() => expect(screen.getByText("Home")).toBeInTheDocument());
    expect(api.fetchSetupState).not.toHaveBeenCalled();
  });

  it("says nothing when the server will not answer", async () => {
    api.fetchSetupState.mockRejectedValue(new Error("Not Found"));
    renderProbe(true);
    await waitFor(() => expect(api.fetchSetupState).toHaveBeenCalled());
    expect(screen.getByText("Home")).toBeInTheDocument();
  });
});
