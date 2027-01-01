/**
 * Sign in (PUB-1, D421): why somebody is here, the ways in this server offers,
 * and the steps of an emailed code.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Login from "./Login.jsx";
import { ApiError } from "../api/client.js";
import { DELETED, EXPIRED, rememberSignInReason } from "../signInReason.js";

const mockNavigate = vi.fn();
let mockAuth = { user: null, loading: false };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => mockAuth }));

const api = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

const auth = vi.hoisted(() => ({
  fetchWays: vi.fn(),
  askForCode: vi.fn(),
  checkCode: vi.fn(),
  makeAccount: vi.fn(),
}));
vi.mock("../api/auth.js", () => auth);

const keys = vi.hoisted(() => ({
  signInWithPasskey: vi.fn(),
  addPasskey: vi.fn(),
  notePasskeyOffered: vi.fn(),
}));
vi.mock("../api/passkeys.js", () => keys);
const device = vi.hoisted(() => ({
  canUsePasskeys: vi.fn(),
  canOfferInField: vi.fn(),
  deviceHoldsPasskeys: vi.fn(),
}));
vi.mock("../passkeys.js", async () => ({ ...(await vi.importActual("../passkeys.js")), ...device }));

const PROVIDER = { email: false, provider: true, provider_name: "" };
const EMAIL = { email: true, provider: false, provider_name: "" };
const BOTH = { email: true, provider: true, provider_name: "Amberwake ID" };

const refusal = (status, message, retryAfter = null) =>
  Object.assign(new ApiError(message, status, {}), { retryAfter });

function draw(at = "/login") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Login />
    </MemoryRouter>,
  );
}

/** Drawn, and past asking the server how people sign in. */
async function renderLogin(at) {
  const page = draw(at);
  await screen.findByRole("heading", { level: 1 });
  return page;
}

beforeEach(() => {
  device.canUsePasskeys.mockReset().mockReturnValue(true);
  device.canOfferInField.mockReset().mockResolvedValue(false);
  device.deviceHoldsPasskeys.mockReset().mockResolvedValue(true);
  keys.signInWithPasskey.mockReset();
  keys.addPasskey.mockReset();
  keys.notePasskeyOffered.mockReset().mockResolvedValue(undefined);
  mockNavigate.mockReset();
  mockAuth = { user: null, loading: false };
  // The footer's version is the frame's business and is tested there; left
  // pending here so it cannot land in the middle of somebody else's
  // assertion.
  api.fetchMeta.mockReturnValue(new Promise(() => {}));
  auth.fetchWays.mockResolvedValue(PROVIDER);
  sessionStorage.clear();
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Sign in", () => {
  it("names itself in the tab (#796)", async () => {
    await renderLogin();
    expect(document.title).toBe("Sign in · Wayside Table");
  });

  it("is Wayside Table › Sign in, with one button (SH-075, SH-076)", async () => {
    await renderLogin();

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("Sign in");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();

    const link = screen.getByRole("link", { name: "Sign in" });
    expect(link).toHaveAttribute("href", "/auth/login");
    // "SSO" names the mechanism, not the act (#390).
    expect(screen.queryByText(/SSO/)).not.toBeInTheDocument();
  });

  it("leaves the tagline on the front page (IS-386)", async () => {
    await renderLogin();

    expect(screen.queryByText(/Scheduling, recording and summaries/)).not.toBeInTheDocument();
    expect(screen.queryByText(/for tabletop groups that play over Discord/)).not.toBeInTheDocument();
  });

  it("carries a next through to the provider, so an invitation comes back (SH-087)", async () => {
    await renderLogin("/login?next=%2Fjoin%2FABC123");

    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      `/auth/login?next=${encodeURIComponent("/join/ABC123")}`,
    );
  });

  it("says it is checking while the session probe runs, with no footer (SH-074)", async () => {
    mockAuth = { user: null, loading: true };
    draw();

    expect(screen.getByRole("status")).toHaveTextContent("Checking whether you’re signed in…");
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it("says so when a session ran out (SH-032)", async () => {
    await renderLogin(`/login?reason=${EXPIRED}`);

    const note = screen.getByRole("status");
    expect(note).toHaveTextContent("You were signed out");
    expect(note).toHaveTextContent("Your session ran out.");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("says nothing of the sort on a first visit", async () => {
    await renderLogin();

    expect(screen.queryByText("You were signed out")).not.toBeInTheDocument();
    expect(screen.queryByText("Your account is gone")).not.toBeInTheDocument();
  });

  it("says the account is gone after it was deleted (SH-152)", async () => {
    // Left behind by Profile, because the server's own sign-out redirect
    // lands here carrying nothing.
    rememberSignInReason(DELETED);
    await renderLogin();

    const note = screen.getByRole("status");
    expect(note).toHaveTextContent("Your account is gone");
    expect(note).toHaveTextContent("Wayside Table deleted everything of yours and kept nothing.");
  });

  it("says it once: a reload is a fresh visit", async () => {
    rememberSignInReason(DELETED);
    const { unmount } = await renderLogin();
    expect(screen.getByText("Your account is gone")).toBeInTheDocument();
    unmount();

    await renderLogin();
    expect(screen.queryByText("Your account is gone")).not.toBeInTheDocument();
  });

  it("sends a visitor who is already signed in to Home (SH-073)", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    draw();

    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true }),
    );
  });
});

describe("The ways in (D421)", () => {
  it("names the provider's button when the operator has named it", async () => {
    auth.fetchWays.mockResolvedValue({ ...PROVIDER, provider_name: "Amberwake ID" });
    await renderLogin();
    expect(screen.getByRole("link", { name: "Sign in with Amberwake ID" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Email address")).not.toBeInTheDocument();
  });

  it("offers a code alone, or a code and the provider", async () => {
    auth.fetchWays.mockResolvedValue(EMAIL);
    const { unmount } = await renderLogin();
    expect(screen.getByRole("button", { name: "Email me a code" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Sign in/ })).not.toBeInTheDocument();
    unmount();

    auth.fetchWays.mockResolvedValue(BOTH);
    await renderLogin("/login?next=%2Fjoin%2FABC&invite_code=let-me-in");
    expect(screen.getByRole("button", { name: "Email me a code" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in with Amberwake ID" })).toHaveAttribute(
      "href",
      "/auth/login?next=%2Fjoin%2FABC&invite_code=let-me-in",
    );
  });

  it("says so, and tries again, when the server didn't answer", async () => {
    auth.fetchWays.mockRejectedValueOnce(new Error("no"));
    await renderLogin();
    expect(screen.getByRole("alert")).toHaveTextContent("Wayside Table didn’t answer");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });
});

describe("Signing in with a code (D421)", () => {
  const ADDRESS = "priya@example.com";
  const assign = vi.fn();

  beforeEach(() => {
    auth.fetchWays.mockResolvedValue(BOTH);
    auth.askForCode.mockResolvedValue({ email: ADDRESS, in_log: false });
    assign.mockReset();
    vi.stubGlobal("location", { ...window.location, assign });
  });
  afterEach(() => vi.unstubAllGlobals());

  async function askFor(at) {
    await renderLogin(at);
    await userEvent.type(screen.getByLabelText("Email address"), `${ADDRESS}{Enter}`);
  }
  async function enter(code = "48217703") {
    await userEvent.type(await screen.findByLabelText("Code"), `${code}{Enter}`);
  }

  it("asks for the code, then goes where the server says", async () => {
    auth.checkCode.mockResolvedValue({ state: "signed_in", redirect: "/join/ABC" });
    await askFor("/login?next=%2Fjoin%2FABC&invite_code=let-me-in");
    expect(auth.askForCode).toHaveBeenCalledWith({
      email: ADDRESS,
      next: "/join/ABC",
      invite_code: "let-me-in",
    });
    const field = await screen.findByLabelText("Code");
    expect(field).toHaveFocus();
    expect(field).toHaveAccessibleDescription(
      `Wayside Table emailed it to ${ADDRESS}. It works for 10 minutes in this browser.`,
    );
    await enter("4821 7703");
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/join/ABC"));
    expect(auth.checkCode).toHaveBeenCalledWith("4821 7703");
  });

  it("says where the code is when the server can't send email yet", async () => {
    auth.askForCode.mockResolvedValue({ email: ADDRESS, in_log: true });
    await askFor();
    expect(await screen.findByText(/is in its log/)).toHaveTextContent(ADDRESS);
  });

  it("puts a bad address on the field", async () => {
    auth.askForCode.mockRejectedValue(refusal(400, "That address isn't complete."));
    await askFor();
    await waitFor(() =>
      expect(screen.getByLabelText("Email address")).toHaveAccessibleDescription(
        "That address isn't complete.",
      ),
    );
  });

  it("gives a wait as a time on the reader's clock", async () => {
    auth.askForCode.mockRejectedValue(
      refusal(429, "Too many codes. Try again in 12 minutes.", 720),
    );
    await askFor();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/^Too many codes\. Try again at .*\d:\d\d.*\.$/);
    expect(alert).not.toHaveTextContent("12 minutes");
  });

  it("says the email didn't go, and keeps the address", async () => {
    auth.askForCode.mockRejectedValue(refusal(502, "Wayside Table couldn't send the email."));
    await askFor();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Wayside Table couldn’t send the email",
    );
    expect(screen.getByLabelText("Email address")).toHaveValue(ADDRESS);
  });

  it("puts a wrong code on the field, and lets it be corrected", async () => {
    auth.checkCode.mockRejectedValue(refusal(400, "That code is wrong. You have 4 tries left."));
    await askFor();
    await enter();
    await waitFor(() =>
      expect(screen.getByLabelText("Code")).toHaveAccessibleDescription(
        "That code is wrong. You have 4 tries left.",
      ),
    );
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("offers only a new code once this one is used up", async () => {
    auth.checkCode.mockRejectedValue(refusal(410, "You've used all 5 tries. Ask for a new code."));
    await askFor();
    await enter();
    await screen.findByText("You've used all 5 tries. Ask for a new code.");
    expect(screen.queryByRole("button", { name: "Sign in" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Email me a new code" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Wayside Table made a new code");
    expect(screen.getByLabelText("Code")).toHaveValue("");
    expect(screen.getByLabelText("Code")).toHaveFocus();
    expect(auth.askForCode).toHaveBeenLastCalledWith(expect.objectContaining({ email: ADDRESS }));
  });

  it("goes back for another address, keeping what was typed", async () => {
    await askFor();
    await userEvent.click(await screen.findByRole("button", { name: "Use another address" }));
    expect(screen.getByLabelText("Email address")).toHaveValue(ADDRESS);
    expect(screen.getByLabelText("Email address")).toHaveFocus();
  });

  it("asks a new person for their name, then makes the account", async () => {
    auth.checkCode.mockResolvedValue({ state: "name", redirect: null });
    auth.makeAccount
      .mockRejectedValueOnce(refusal(400, "Enter a name."))
      .mockResolvedValueOnce({ state: "signed_in", redirect: "/dashboard" });
    await askFor();
    await enter();
    expect(await screen.findByRole("heading", { name: "Make your account" })).toBeInTheDocument();
    expect(document.title).toBe("New account · Wayside Table");
    await userEvent.click(screen.getByRole("button", { name: "Make your account" }));
    await screen.findByText("Enter a name.");
    await userEvent.type(screen.getByLabelText("Name other people see"), "Priya{Enter}");
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/dashboard"));
    expect(auth.makeAccount).toHaveBeenLastCalledWith("Priya");
  });

  it("says what making an account agrees to, where the server has terms (#1871)", async () => {
    const TERMS = "https://amberwake.example/terms";
    auth.fetchWays.mockResolvedValue({ ...EMAIL, terms_url: TERMS, privacy_url: null });
    auth.checkCode.mockResolvedValue({ state: "name", redirect: null });
    await askFor();
    await enter();
    await screen.findByRole("heading", { name: "Make your account" });
    expect(screen.getByText(/By making an account, you agree to this server’s/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "terms" })).toHaveAttribute("href", TERMS);
    // No policy of its own: the page that says what this server keeps.
    expect(screen.getByRole("link", { name: "privacy policy" })).toHaveAttribute("href", "/privacy");
  });

  it("says it beside the provider's button, which makes the account (#1871)", async () => {
    auth.fetchWays.mockResolvedValue({
      ...PROVIDER,
      terms_url: "https://amberwake.example/terms",
      privacy_url: "https://amberwake.example/privacy",
    });
    const { unmount } = await renderLogin();
    expect(screen.getByText(/Signing in for the first time makes your account, and you agree/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "privacy policy" })).toHaveAttribute(
      "href",
      "https://amberwake.example/privacy",
    );
    unmount();

    auth.fetchWays.mockResolvedValue(PROVIDER);
    await renderLogin();
    expect(screen.queryByText(/you agree to/)).not.toBeInTheDocument();
  });

  it("starts again when the account can't be made any more", async () => {
    auth.checkCode.mockResolvedValue({ state: "name", redirect: null });
    auth.makeAccount.mockRejectedValue(refusal(410, "That code has expired. Ask for a new one."));
    await askFor();
    await enter();
    await userEvent.type(await screen.findByLabelText("Name other people see"), "Priya{Enter}");
    await screen.findByText("That code has expired. Ask for a new one.");
    await userEvent.click(screen.getByRole("button", { name: "Start again" }));
    expect(screen.getByLabelText("Email address")).toBeInTheDocument();
  });

  it("tells a new person that this server needs an invite", async () => {
    auth.checkCode.mockResolvedValue({ state: "invite", redirect: null });
    await askFor();
    await enter();
    expect(await screen.findByRole("heading", { name: "You need an invite" })).toHaveFocus();
  });

  it("tells a new person that new accounts are paused", async () => {
    auth.checkCode.mockResolvedValue({ state: "paused", redirect: null });
    await askFor();
    await enter();
    expect(await screen.findByRole("heading", { name: "New accounts are paused" })).toHaveFocus();
    expect(screen.getByText(/If a GM sent you an invite link/)).toBeInTheDocument();
  });

  it("sends an account from the provider back to it", async () => {
    auth.checkCode.mockResolvedValue({ state: "provider", redirect: null });
    await askFor("/login?next=%2Fjoin%2FABC");
    await enter();
    expect(
      await screen.findByRole("heading", { name: "Sign in with Amberwake ID" }),
    ).toHaveFocus();
    expect(screen.getByRole("link", { name: "Sign in with Amberwake ID" })).toHaveAttribute(
      "href",
      "/auth/login?next=%2Fjoin%2FABC",
    );
  });

  it("doesn't offer a provider the server no longer has", async () => {
    auth.fetchWays.mockResolvedValue(EMAIL);
    auth.checkCode.mockResolvedValue({ state: "provider", redirect: null });
    await askFor();
    await enter();
    await screen.findByRole("heading", { name: "This account can’t use codes yet" });
    expect(screen.queryByRole("link", { name: /^Sign in/ })).not.toBeInTheDocument();
  });
});

describe("passkeys (#1148)", () => {
  const WITH = { ...EMAIL, passkeys: true };
  const DONE = { state: "signed_in", redirect: "/campaigns/7", offer_passkey: false };
  const cancelled = () => new DOMException("", "NotAllowedError");
  const assign = vi.fn();

  beforeEach(() => {
    assign.mockReset();
    auth.fetchWays.mockResolvedValue(WITH);
    vi.stubGlobal("location", { ...window.location, assign });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("signs in with one", async () => {
    keys.signInWithPasskey.mockRejectedValueOnce(cancelled()).mockResolvedValueOnce(DONE);
    await renderLogin("/login?next=/campaigns/7");
    await userEvent.click(screen.getByRole("button", { name: "Use a passkey" }));
    expect(await screen.findByText("The passkey didn’t sign you in")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use a passkey" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/campaigns/7"));
    expect(keys.signInWithPasskey.mock.calls[1][0]).toBe("/campaigns/7");
  });

  it("offers the browser's own in the address box, until the button is used", async () => {
    device.canOfferInField.mockResolvedValue(true);
    keys.signInWithPasskey.mockReturnValueOnce(new Promise(() => {})).mockResolvedValue(DONE);
    await renderLogin();
    await waitFor(() => expect(keys.signInWithPasskey).toHaveBeenCalledTimes(1));
    expect(screen.getByLabelText("Email address")).toHaveAttribute("autocomplete", "email webauthn");
    const [, box] = keys.signInWithPasskey.mock.calls[0];
    expect(box.inField).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Use a passkey" }));
    expect(box.signal.aborted).toBe(true);
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/campaigns/7"));
  });

  it("says when the one picked there is refused", async () => {
    device.canOfferInField.mockResolvedValue(true);
    keys.signInWithPasskey.mockRejectedValueOnce(refusal(400, "The passkey didn't sign you in."));
    await renderLogin();
    expect(await screen.findByText("The passkey didn’t sign you in")).toBeInTheDocument();
  });

  it.each([
    ["the server has none", { ...EMAIL, passkeys: false }, true],
    ["the browser has none", WITH, false],
  ])("isn't there when %s", async (_why, ways, can) => {
    auth.fetchWays.mockResolvedValue(ways);
    device.canUsePasskeys.mockReturnValue(can);
    await renderLogin();
    expect(screen.queryByRole("button", { name: "Use a passkey" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toHaveAttribute("autocomplete", "email");
  });

  async function byCode() {
    auth.askForCode.mockResolvedValue({ email: "priya@example.com", in_log: false });
    auth.checkCode.mockResolvedValue({ ...DONE, offer_passkey: true });
    await renderLogin();
    await userEvent.type(screen.getByLabelText("Email address"), "priya@example.com{Enter}");
    await userEvent.type(await screen.findByLabelText("Code"), "48217703{Enter}");
  }

  it("is offered after a code, and can be put off", async () => {
    await byCode();
    expect(await screen.findByRole("heading", { name: "Add a passkey" })).toHaveFocus();
    expect(keys.notePasskeyOffered).toHaveBeenCalledTimes(1);
    expect(assign).not.toHaveBeenCalled();
    keys.addPasskey.mockRejectedValueOnce(cancelled());
    await userEvent.click(screen.getByRole("button", { name: "Add a passkey" }));
    expect(await screen.findByText("The passkey wasn’t added. Try again.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(assign).toHaveBeenCalledWith("/campaigns/7");
  });

  it("is not offered on a device that can't hold one", async () => {
    device.deviceHoldsPasskeys.mockResolvedValue(false);
    await byCode();
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/campaigns/7"));
    expect(keys.notePasskeyOffered).not.toHaveBeenCalled();
  });
});
