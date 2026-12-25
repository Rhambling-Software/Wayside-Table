/**
 * What the installed app's service worker may cache or answer (#1763): an
 * API answer kept on a shared device would show one person's campaigns to the
 * next, and a server address answered with the app shell breaks sign-in and
 * downloads.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { workbox } from "../../workbox.config.js";

const nginx = readFileSync(resolve(process.cwd(), "nginx.conf"), "utf8").replace(/#.*$/gm, "");

/** An address inside every nginx location that proxies to the backend or serves stored files. */
const served = [...nginx.matchAll(/location\s+((?:=|~\*?|\^~)\s+)?(\S+)\s*\{([^}]*)\}/g)]
  .filter(([, , path, body]) => !/\binternal;/.test(body) && (/proxy_pass|alias /.test(body) || path.startsWith("/media/")))
  .map(([, , path]) => path.replace(/^\^|\/\?\$$|\$$/g, "").replaceAll("[^/]+", "x"));

describe("the service worker", () => {
  it.each(["/api/campaigns", "/auth/login", "/public/analytics/token"])("never caches %s", (path) => {
    const url = new URL(path, "https://quest.example");
    const rule = workbox.runtimeCaching.find((r) => r.urlPattern({ url }));
    expect(rule?.handler).toBe("NetworkOnly");
  });

  it("finds nginx's server locations to check", () => {
    expect(served).toEqual(
      expect.arrayContaining(["/api/", "/api/campaigns/import", "/auth/", "/public/", "/calendar/", "/media/"]),
    );
  });

  it.each(served)("does not answer %s with the app shell", (path) => {
    expect(workbox.navigateFallbackDenylist.some((re) => re.test(path))).toBe(true);
  });

  it("still answers the app's own pages with it", () => {
    expect(workbox.navigateFallbackDenylist.some((re) => re.test("/dashboard"))).toBe(false);
  });
});
