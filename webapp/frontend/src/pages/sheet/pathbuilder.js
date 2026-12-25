/**
 * Fetching a character from Pathbuilder 2e (#958). Its server answers other servers
 * with a challenge page, so the person's own browser asks and Wayside Table's server
 * is only handed what came back. The code is a short run of digits (Pathbuilder →
 * Menu → Export → Export JSON).
 */

export const PATHBUILDER_ORIGIN = "https://pathbuilder2e.com";
export const FETCH_TIMEOUT_MS = 15000;

/** The code as digits, or null when it is not one (Pathbuilder gives six; a few more are tolerated). */
export function cleanCode(text) {
  const t = String(text ?? "").trim();
  return /^\d{1,12}$/.test(t) ? t : null;
}

export const pathbuilderUrl = (code) => `${PATHBUILDER_ORIGIN}/json.php?id=${encodeURIComponent(code)}`;

/**
 * The build behind a code: `{success: true, build: {...}}` as Pathbuilder sends it.
 * Throws an Error whose `message` is for a log, never shown as it is: any failure
 * (network, CORS, a challenge page that is HTML, `success: false`, a timeout) leads
 * to the same fallback, so the person is not asked to tell them apart.
 */
export async function fetchBuild(code, { signal, timeoutMs = FETCH_TIMEOUT_MS } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort, { once: true });
  try {
    const response = await fetch(pathbuilderUrl(code), { signal: controller.signal, credentials: "omit" });
    if (!response.ok) throw new Error(`Pathbuilder answered ${response.status}`);
    let data;
    try {
      data = JSON.parse(await response.text());
    } catch {
      throw new Error("Pathbuilder didn’t answer with JSON");
    }
    if (!data || typeof data !== "object" || data.success === false || !data.build) {
      throw new Error("Pathbuilder had no build for that code");
    }
    return data;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}
