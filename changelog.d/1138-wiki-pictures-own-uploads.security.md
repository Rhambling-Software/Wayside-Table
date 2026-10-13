- **[webapp] A wiki page now shows pictures from this app's own uploads only (#1138, D297).**
  A picture in a page's text from an outside address (`![](https://…)`, `//host`,
  or any path that is not an upload) shows as a link to it, named by its alt text
  or the address, and the reader's browser makes no request to that server, so a
  page can no longer tell an outside server who opened it. The same rule covers the
  editor preview, suggestions and drafts, and a page's own picture; the editor's
  picture button now uploads a file. The server refuses to store an outside address
  as a page's picture and drops one from an imported campaign, imported rules text
  turns a picture into a link, and the Content Security Policy allows images from
  the app itself only (`img-src 'self'`). A page that already holds an outside
  picture shows a link in its place.
