# Quest Board redesign feedback site

A small, self-hosted site for the v4.4.0 design review (#361, #362, #535):
the players' and GMs' concept pages with a short form under each concept, an
admin readout, and a JSON-file store. It exists because the beta testers do
not have claude.ai accounts and so cannot open the review artifacts. It is not
part of Quest Board and shares nothing with it.

## Run it

```sh
cd tools/feedback-site
cp .env.example .env
# fill SHARE_KEY and ADMIN_KEY, each from: openssl rand -hex 16
docker compose up -d --build
curl -s http://localhost:18090/health   # → ok
```

Then send testers the link with the share key on it:

- players: `https://<host>/players?k=<SHARE_KEY>`
- GMs: `https://<host>/gms?k=<SHARE_KEY>`
- or the front page, which passes the key on: `https://<host>/?k=<SHARE_KEY>`

The page keeps the key on the tester's device after the first visit and strips
it from the address bar. Without a key the page still renders, but cannot save
and offers "Copy my answers" instead.

## Read the answers

- **In a browser:** `https://<host>/admin`, paste the admin key. Ratings by
  concept (count, average, distribution, top-two picks), a filter by audience,
  every response in full, and a CSV download.
- **From a shell on the host:** every response is one file in the volume.

  ```sh
  docker compose exec feedback sh -c 'cat /data/*.json'
  ```

- **Over the API:** `GET /api/responses` or `GET /api/export.csv` with the
  header `X-Admin-Key: <ADMIN_KEY>` (or `?key=` on the CSV link).

## What it stores

One JSON file per respondent, `<audience>-<id>.json`: the name they typed,
ratings 1–5 per concept, per-concept comments, up to two top picks, four
answers, and server timestamps. The id is minted by the browser and kept in
its localStorage so the same person can come back on the same device and edit.
No accounts, no cookies, no IP addresses. Writes are rate-limited per client
address, capped in size, and validated against the concept list.

## Exposing it

Today it is reached at **`https://questboard-dev.rhoving.com/feedback/`**: a
Caddy `handle_path /feedback/*` on the dev hostname strips the prefix and
proxies to this container, so the app itself serves at its root. The pages
derive their base path from the address they are served at, so the same build
works at a root or under a prefix.


The container listens on 8000 and publishes `FEEDBACK_PORT` (18090 by
default) on the host. Put it behind the usual reverse proxy with TLS; on this
project's infrastructure that is one entry in `caddy-ansible`'s site list
pointing a hostname at `<docker host>:18090`. The app sends a strict
Content-Security-Policy (self plus Google Fonts) and `X-Forwarded-*` headers
are honoured for the rate limit.

## Rebuilding the pages

`static/players.html` and `static/gms.html` are generated from the design
sources under `docs/design/v4.4.0-concepts/` by
`assemble_audience.py <players|gms> --target self`, which swaps in the
fetch-based save script. Do not edit the built pages by hand.
