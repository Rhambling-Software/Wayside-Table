/**
 * Tests for the content-pack API client (#553).
 *
 * `request` itself is covered by client.test.js; what matters here is the wire
 * shape, because the import endpoint takes two of them and the backend tells
 * them apart by Content-Type. A file must go as multipart (with `affirmed` as
 * the string "true", since form fields are strings) and a URL must go as JSON.
 * Getting that backwards is a 400 or a 422 that reads like a broken affirmation
 * rather than a broken encoding.
 */

import { request, requestUpload } from "./client.js";
import {
  affirmationFromError,
  deletePack,
  disablePack,
  enablePack,
  exportPackUrl,
  fetchAffirmation,
  fetchFormats,
  getPack,
  importCampaignPack,
  importInstancePack,
  importStarter,
  listPacks,
  listStarters,
} from "./contentPacks.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
  requestList: vi.fn(),
  requestUpload: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

/** The form entries as a plain object, for readable assertions. */
function formEntries(form) {
  return Object.fromEntries(form.entries());
}

describe("reads", () => {
  it("fetches the affirmation and the formats from the shared routes", () => {
    fetchAffirmation();
    fetchFormats();
    expect(request).toHaveBeenCalledWith("/api/content-packs/affirmation", {});
    expect(request).toHaveBeenCalledWith("/api/content-packs/formats", {});
  });

  it("lists instance packs by default and campaign packs with the id", () => {
    listPacks();
    expect(request).toHaveBeenCalledWith("/api/content-packs?scope=instance", {});

    listPacks({ scope: "campaign", campaignId: "camp-1" });
    expect(request).toHaveBeenCalledWith(
      "/api/content-packs?scope=campaign&campaign_id=camp-1",
      {},
    );
  });

  it("reads one pack from the admin route, or the campaign's when scoped", () => {
    getPack("pack-1");
    // Uncached: this is the status poll, and a 15 s GET cache would answer
    // five polls in a row with the same stale "importing".
    expect(request).toHaveBeenCalledWith("/api/admin/content-packs/pack-1", {
      cache: false,
    });

    getPack("pack-1", { campaignId: "camp-1" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/camp-1/content-packs/pack-1",
      { cache: false },
    );
  });
});

describe("import", () => {
  const affirmation = { affirmed: true, affirmationVersion: "2026-09" };

  it("sends a file as multipart, carrying the affirmation version", () => {
    const file = new File(["{}"], "bestiary.qbpack");
    importInstancePack({ ...affirmation, file, systemKey: "dnd5e", format: "" });

    const [path, form, options] = requestUpload.mock.calls[0];
    expect(path).toBe("/api/admin/content-packs");
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("file").name).toBe("bestiary.qbpack");
    const fields = formEntries(form);
    delete fields.file;
    // An empty `format` is omitted rather than sent blank — absent is what
    // asks the backend to detect the format.
    expect(fields).toEqual({
      system_key: "dnd5e",
      affirmed: "true",
      affirmation_version: "2026-09",
    });
    expect(options.errorMessage).toBe("Import failed");
    expect(request).not.toHaveBeenCalled();
  });

  it("sends a URL as JSON, not as a form", () => {
    importInstancePack({
      ...affirmation,
      url: "https://example.com/pack.qbpack",
      defaultVisibility: "gm",
    });

    expect(requestUpload).not.toHaveBeenCalled();
    expect(request).toHaveBeenCalledWith("/api/admin/content-packs", {
      method: "POST",
      body: JSON.stringify({
        affirmed: true,
        url: "https://example.com/pack.qbpack",
        default_visibility: "gm",
        affirmation_version: "2026-09",
      }),
      errorMessage: "Import failed",
    });
  });

  it("posts a campaign import to that campaign's own route", () => {
    importCampaignPack("camp-1", { ...affirmation, url: "https://example.com/p" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/camp-1/content-packs",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("still sends the affirmation when adding a starter", () => {
    importStarter("pf2e core", affirmation);
    expect(request).toHaveBeenCalledWith(
      "/api/admin/content-packs/starters/pf2e%20core",
      expect.objectContaining({
        body: JSON.stringify({ affirmed: true, affirmation_version: "2026-09" }),
      }),
    );
  });
});

describe("pack actions", () => {
  it("removes through the scope's own route", () => {
    deletePack("pack-1");
    expect(request).toHaveBeenCalledWith("/api/admin/content-packs/pack-1", {
      method: "DELETE",
      responseType: "none",
    });

    deletePack("pack-1", { campaignId: "camp-1" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/camp-1/content-packs/pack-1",
      { method: "DELETE", responseType: "none" },
    );
  });

  it("disables with a reason and enables without one — admin routes both", () => {
    disablePack("pack-1", "Notice received.");
    expect(request).toHaveBeenCalledWith("/api/admin/content-packs/pack-1/disable", {
      method: "POST",
      body: JSON.stringify({ reason: "Notice received." }),
    });

    enablePack("pack-1");
    expect(request).toHaveBeenCalledWith("/api/admin/content-packs/pack-1/enable", {
      method: "POST",
    });
  });

  it("builds an export URL rather than fetching the zip", () => {
    expect(exportPackUrl("pack-1")).toBe("/api/admin/content-packs/pack-1/export");
    expect(exportPackUrl("pack-1", { campaignId: "camp-1" })).toBe(
      "/api/campaigns/camp-1/content-packs/pack-1/export",
    );
    expect(request).not.toHaveBeenCalled();
  });

  it("lists starters from the admin route", () => {
    listStarters();
    expect(request).toHaveBeenCalledWith("/api/admin/content-packs/starters", {});
  });
});

describe("affirmationFromError", () => {
  // The 422 keeps the project's one error shape — a string in `detail`, which
  // the shared client has already put in `err.message` — and carries the
  // wording to agree to beside it.
  it("pulls the new wording out of a 422", () => {
    const err = Object.assign(
      new Error("The affirmation has changed since this page was loaded."),
      {
        status: 422,
        body: {
          detail: "The affirmation has changed since this page was loaded.",
          affirmation: { version: "2027-01", text: "New wording." },
        },
      },
    );

    expect(affirmationFromError(err)).toEqual({
      version: "2027-01",
      text: "New wording.",
      message: "The affirmation has changed since this page was loaded.",
    });
  });

  it("is null for any other failure, including a 422 with no affirmation", () => {
    expect(affirmationFromError(new Error("network down"))).toBeNull();
    expect(
      affirmationFromError(
        Object.assign(new Error("nope"), { status: 422, body: { detail: "nope" } }),
      ),
    ).toBeNull();
    expect(
      affirmationFromError(
        Object.assign(new Error("too big"), {
          status: 413,
          body: { detail: "too big" },
        }),
      ),
    ).toBeNull();
  });
});
