/**
 * Loading an add-on's script and stylesheet (#1143). They come from this
 * server, so the content security policy allows them as it is.
 */

/** The module, or a rejection. A browser remembers a failed address, so each new try has its own. */
export function loadScript(url, attempt = 0) {
  const from = new URL(url, window.location.origin);
  if (from.origin !== window.location.origin) return Promise.reject(new Error("Not from this server"));
  if (attempt) from.searchParams.set("try", attempt);
  return import(/* @vite-ignore */ from.href);
}

/** Added once, and left: another of its pages is likely to be next. */
export function addStyle(url) {
  if (!url || document.querySelector(`link[data-addon="${CSS.escape(url)}"]`)) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = url;
  link.dataset.addon = url;
  document.head.append(link);
}
