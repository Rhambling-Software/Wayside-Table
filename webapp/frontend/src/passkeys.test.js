/** Passkeys in the browser: the bytes both ways, and names for devices. */

import { canUsePasskeys, deviceName, makePasskey, readPasskey, whyNoPasskey } from "./passkeys.js";

const buffer = (...numbers) => new Uint8Array(numbers).buffer;
const credentials = { create: vi.fn(), get: vi.fn() };

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("navigator", { ...window.navigator, userAgent: "", maxTouchPoints: 0, credentials });
});
afterEach(() => vi.unstubAllGlobals());

it("gives the browser bytes and the server text", async () => {
  credentials.create.mockResolvedValue({
    id: "-_8",
    rawId: buffer(251, 255),
    type: "public-key",
    response: { clientDataJSON: buffer(1), attestationObject: buffer(255, 254) },
  });
  const made = await makePasskey({
    rp: { id: "table.example.com" },
    challenge: "-_8",
    user: { id: "AQ", name: "priya@example.com" },
    excludeCredentials: [{ id: "Ag", type: "public-key" }],
  });
  const { publicKey } = credentials.create.mock.calls[0][0];
  expect([...publicKey.challenge]).toEqual([251, 255]);
  expect([...publicKey.user.id]).toEqual([1]);
  expect([...publicKey.excludeCredentials[0].id]).toEqual([2]);
  expect(publicKey.rp.id).toBe("table.example.com");
  expect(made).toEqual({
    id: "-_8",
    rawId: "-_8",
    type: "public-key",
    response: { clientDataJSON: "AQ", attestationObject: "__4" },
  });
});

it("leaves out what the device didn't send", async () => {
  credentials.get.mockResolvedValue({
    id: "AQ",
    rawId: buffer(1),
    type: "public-key",
    response: { clientDataJSON: buffer(1), authenticatorData: buffer(2), signature: buffer(3), userHandle: null },
  });
  const { signal } = new AbortController();
  const used = await readPasskey({ challenge: "AQ" }, { signal, inField: true });
  expect(Object.keys(used.response)).toEqual(["clientDataJSON", "authenticatorData", "signature"]);
  expect(credentials.get.mock.calls[0][0]).toMatchObject({ signal, mediation: "conditional" });
});

it("has none without HTTPS", () => {
  vi.stubGlobal("PublicKeyCredential", class {});
  vi.stubGlobal("isSecureContext", false);
  expect(canUsePasskeys()).toBe(false);
  vi.stubGlobal("isSecureContext", true);
  expect(canUsePasskeys()).toBe(true);
});

it.each([
  ["Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X)", 5, "iPhone"],
  ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 5, "iPad"],
  ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 0, "Mac"],
  ["Mozilla/5.0 (Linux; Android 16; Pixel 10)", 5, "Android device"],
  ["Mozilla/5.0 (Windows NT 10.0; Win64; x64)", 0, "Windows computer"],
  ["Something else", 0, "Passkey"],
])("names %s", (userAgent, maxTouchPoints, name) => {
  vi.stubGlobal("navigator", { userAgent, maxTouchPoints });
  expect(deviceName()).toBe(name);
  expect(deviceName([name, `${name} 2`])).toBe(`${name} 3`);
});

it("says why there is none, and leaves the server's reasons alone", () => {
  expect(whyNoPasskey(new DOMException("", "InvalidStateError"))).toMatch(/already has a passkey/);
  expect(whyNoPasskey(new DOMException("", "NotAllowedError"))).toMatch(/wasn’t added/);
  expect(whyNoPasskey(new Error("no"))).toBeNull();
});
