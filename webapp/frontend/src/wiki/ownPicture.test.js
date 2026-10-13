import { describe, expect, it } from "vitest";
import { isOwnPicture, outsidePictureHref } from "./ownPicture.js";

const CID = "3f1c2d4e-5a6b-4c7d-8e9f-0a1b2c3d4e5f";

describe("isOwnPicture (#1138, D297)", () => {
  it("allows the app's own upload and page-picture routes", () => {
    expect(isOwnPicture(`/api/campaigns/${CID}/files/${CID}`)).toBe(true);
    expect(isOwnPicture("/api/campaigns/c-1/files/f-1")).toBe(true);
    expect(isOwnPicture(`/api/campaigns/${CID}/lore/${CID}/image`)).toBe(true);
    expect(isOwnPicture(`/api/campaigns/${CID}/lore/${CID}/image?v=1`)).toBe(true);
  });

  it.each([
    ["an https address", "https://x"],
    ["an http address", "http://x/p.png"],
    ["a mixed-case scheme", "HtTpS://x/p.png"],
    ["a protocol-relative address", "//x/p.png"],
    ["a logout", "/api/auth/logout"],
    ["any other api path", "/api/anything"],
    ["a map route", `/api/campaigns/${CID}/maps/${CID}/image`],
    ["a data address", "data:image/png;base64,AAAA"],
    ["a javascript address", "javascript:alert(1)"],
    ["a path with a space", "/api/campaigns/c-1/files/f 1"],
    ["a path with a newline", "/api/campaigns/c-1/files/f-1\n"],
    ["a leading space", " /api/campaigns/c-1/files/f-1"],
    ["an upper-case path", "/API/campaigns/c-1/files/f-1"],
    ["a traversal", "/api/campaigns/c-1/files/../../auth/logout"],
    ["an encoded traversal", "/api/campaigns/c-1/files/%2e%2e/x"],
    ["a traversal in the campaign", "/api/campaigns/../files/f-1"],
    ["a trailing path", "/api/campaigns/c-1/files/f-1/x"],
    ["a query on an upload", "/api/campaigns/c-1/files/f-1?x=1"],
    ["a fragment", "/api/campaigns/c-1/files/f-1#x"],
    ["a backslash", "/api/campaigns/c-1/files/f\\1"],
    ["the public media alias", "/media/p.png"],
    ["nothing", ""],
    ["a non-string", null],
  ])("refuses %s", (_name, src) => {
    expect(isOwnPicture(src)).toBe(false);
  });
});

describe("outsidePictureHref", () => {
  it("follows an http(s) address as typed and reads // as https", () => {
    expect(outsidePictureHref("https://x.invalid/p.png")).toBe("https://x.invalid/p.png");
    expect(outsidePictureHref("HTTP://x.invalid/p.png")).toBe("HTTP://x.invalid/p.png");
    expect(outsidePictureHref("//x.invalid/p.png")).toBe("https://x.invalid/p.png");
  });

  it.each(["/api/auth/logout", "data:image/png;base64,AAAA", "javascript:alert(1)", "https://", "///x", "https://a b", ""])(
    "gives no link for %s",
    (src) => {
      expect(outsidePictureHref(src)).toBeNull();
    },
  );
});
