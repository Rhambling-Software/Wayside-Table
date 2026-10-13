/**
 * Tests for the auth/account API client (#117).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method.
 */

import { request } from "./client.js";
import { adminDeleteUser, deleteMe, logout, signOutAndLeave } from "./auth.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("auth API client", () => {
  it("deletes the caller's own account", () => {
    deleteMe();
    expect(request).toHaveBeenCalledWith("/api/me", {
      method: "DELETE",
      responseType: "none",
      errorMessage: "Failed to delete account",
    });
  });

  it("ends the session with a POST, not a GET (#1163)", () => {
    logout();
    expect(request).toHaveBeenCalledWith("/auth/logout", {
      method: "POST",
      handleUnauthorized: false,
      cache: false,
      errorMessage: "Failed to sign out",
    });
  });

  describe("signOutAndLeave", () => {
    const original = window.location;
    let assign;
    beforeEach(() => {
      assign = vi.fn();
      Object.defineProperty(window, "location", { configurable: true, value: { assign } });
    });
    afterEach(() => {
      Object.defineProperty(window, "location", { configurable: true, value: original });
    });

    it("goes where the server says", async () => {
      request.mockResolvedValue({ redirect: "https://qb.example/login" });
      await signOutAndLeave();
      expect(assign).toHaveBeenCalledWith("https://qb.example/login");
    });

    it.each([
      ["rejects (offline)", new Error("offline")],
      ["is refused (403)", Object.assign(new Error("Forbidden"), { status: 403 })],
      ["fails (500)", Object.assign(new Error("Failed to sign out"), { status: 500 })],
    ])("rejects and does not navigate when the request %s", async (_name, error) => {
      request.mockRejectedValue(error);
      await expect(signOutAndLeave()).rejects.toBe(error);
      expect(assign).not.toHaveBeenCalled();
      expect(request).toHaveBeenCalledTimes(1);
      expect(request.mock.calls[0][1].method).toBe("POST");
    });
  });

  it("deletes another user's account as admin", () => {
    adminDeleteUser("user-1");
    expect(request).toHaveBeenCalledWith("/api/admin/users/user-1", {
      method: "DELETE",
      responseType: "none",
      errorMessage: "Failed to delete user",
    });
  });
});
