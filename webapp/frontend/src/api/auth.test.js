/**
 * Tests for the auth/account API client (#117).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method.
 */

import { request } from "./client.js";
import { adminDeleteUser, deleteMe } from "./auth.js";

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

  it("deletes another user's account as admin", () => {
    adminDeleteUser("user-1");
    expect(request).toHaveBeenCalledWith("/api/admin/users/user-1", {
      method: "DELETE",
      responseType: "none",
      errorMessage: "Failed to delete user",
    });
  });
});
