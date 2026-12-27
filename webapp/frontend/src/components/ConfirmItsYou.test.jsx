/**
 * "Confirm it's you" with the real API client: a change that the server
 * refuses for want of a recent code is asked about, then sent again.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfirmItsYou } from "./ConfirmItsYou.jsx";
import { NOT_CONFIRMED, request } from "../api/client.js";

const device = vi.hoisted(() => ({ canUsePasskeys: vi.fn(), readPasskey: vi.fn() }));
vi.mock("../passkeys.js", () => device);

const json = (status, body) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status });

let calls;
let proved;
let codeAnswer;
let ways;

beforeEach(() => {
  device.canUsePasskeys.mockReturnValue(true);
  device.readPasskey.mockReset().mockResolvedValue({ id: "AQ" });
  calls = [];
  ways = { ways: ["code"], provider_name: "" };
  proved = false;
  codeAnswer = () => {
    proved = true;
    return json(204);
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path, init) => {
      calls.push(`${init.method} ${path}`);
      if (path === "/auth/confirm/code") return json(200, { email: "priya@example.com", in_log: false });
      if (path === "/auth/confirm") return codeAnswer();
      if (path === "/auth/confirm/passkey/options") return json(200, { challenge: "AQ" });
      if (path === "/auth/confirm/passkey") return codeAnswer();
      return proved ? json(200, { done: true }) : json(403, { detail: "Confirm it's you first.", confirm: true, ...ways });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const change = () => request("/api/me", { method: "DELETE" });

it("asks for a code, then makes the change that was refused", async () => {
  render(<ConfirmItsYou />);
  const made = change();
  await screen.findByRole("dialog", { name: "Confirm it’s you" });
  await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
  await userEvent.type(await screen.findByLabelText("Code"), "48217703{Enter}");
  expect(await made).toEqual({ done: true });
  expect(calls).toEqual([
    "DELETE /api/me",
    "POST /auth/confirm/code",
    "POST /auth/confirm",
    "DELETE /api/me",
  ]);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("keeps asking after a wrong code", async () => {
  codeAnswer = () => json(400, { detail: "That code is wrong. You have 4 tries left." });
  render(<ConfirmItsYou />);
  change().catch(() => {});
  await userEvent.click(await screen.findByRole("button", { name: "Email me a code" }));
  await userEvent.type(await screen.findByLabelText("Code"), "1{Enter}");
  expect(await screen.findByText("That code is wrong. You have 4 tries left.")).toBeInTheDocument();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});

it("changes nothing, and says so, when it is closed", async () => {
  render(<ConfirmItsYou />);
  const refused = expect(change()).rejects.toMatchObject({ status: 403, message: NOT_CONFIRMED });
  await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  await refused;
  expect(calls).toEqual(["DELETE /api/me"]);
});

it("asks once for two changes refused together", async () => {
  render(<ConfirmItsYou />);
  const both = Promise.all([change(), change()]);
  await userEvent.click(await screen.findByRole("button", { name: "Email me a code" }));
  await userEvent.type(await screen.findByLabelText("Code"), "48217703{Enter}");
  expect(await both).toEqual([{ done: true }, { done: true }]);
  expect(calls.filter((c) => c === "POST /auth/confirm")).toHaveLength(1);
});

it("offers the identity provider to someone who has one", async () => {
  ways = { ways: ["code", "provider"], provider_name: "Amberwake ID" };
  history.replaceState(null, "", "/profile?section=signing-in");
  render(<ConfirmItsYou />);
  change().catch(() => {});
  expect(await screen.findByRole("link", { name: "sign in again with Amberwake ID" })).toHaveAttribute(
    "href",
    "/auth/login?next=%2Fprofile%3Fsection%3Dsigning-in&again=true",
  );
});

it("doesn't offer one to anyone else", async () => {
  render(<ConfirmItsYou />);
  change().catch(() => {});
  await screen.findByRole("dialog");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("takes a passkey instead of a code", async () => {
  ways = { ways: ["passkey", "code"], provider_name: "" };
  device.readPasskey.mockRejectedValueOnce(new DOMException("", "NotAllowedError"));
  render(<ConfirmItsYou />);
  const made = change();
  expect(await screen.findByText("This change needs a passkey or a new code.")).toBeInTheDocument();
  await userEvent.click(await screen.findByRole("button", { name: "Use a passkey" }));
  expect(await screen.findByText("The passkey wasn’t used. Try again.")).toBeInTheDocument();
  await userEvent.click(await screen.findByRole("button", { name: "Use a passkey" }));
  expect(await made).toEqual({ done: true });
  expect(calls).toContain("POST /auth/confirm/passkey");
});

it("offers no passkey in a browser without them", async () => {
  ways = { ways: ["passkey", "code"], provider_name: "" };
  device.canUsePasskeys.mockReturnValue(false);
  render(<ConfirmItsYou />);
  change().catch(() => {});
  expect(await screen.findByRole("button", { name: "Email me a code" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Use a passkey" })).not.toBeInTheDocument();
});
