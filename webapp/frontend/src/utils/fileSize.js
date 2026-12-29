/** "1.1 MB". Decimal units, because that is what a disk reports. */
export function fileSize(n) {
  if (!Number.isFinite(n)) return "";
  const units = ["bytes", "kB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i += 1;
  }
  if (i === 0) return `${v} ${v === 1 ? "byte" : "bytes"}`;
  return `${v >= 100 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, "")} ${units[i]}`;
}
