/**
 * What `WikiText` asks of each `[[name]]`, answered from the `links` a page
 * (or an old version of one) came with: the server's word on what each name
 * means to this reader.
 */
export function linkResolver(campaignId, links) {
  return (title) => {
    const l = (links ?? []).find((x) => x.title.toLowerCase() === title.toLowerCase());
    if (!l) return null;
    if (l.state === "page") return { kind: "page", href: `/campaigns/${campaignId}/wiki/${l.entry_id}` };
    if (l.state === "wanted") return { kind: "wanted", title: l.title };
    // D72: a name two pages share opens the page that lists both.
    if (l.state === "name") return { kind: "page", href: `/campaigns/${campaignId}/wiki/name/${encodeURIComponent(l.title)}` };
    return null; // "plain": text
  };
}
