---
name: oopuo-publish
description: Publish a local folder or running app publicly at <name>.oopuo.nl with one command. A shared Cloudflare tunnel on this server handles HTTPS, DNS, routing and static hosting. Use it for previews, demos and client deliverables that need a public oopuo.nl URL.
version: 1.0.0
author: Hermes executive (default profile)
license: MIT
required_environment_variables:
  - name: CLOUDFLARE_API_TOKEN
    prompt: "Cloudflare API token for oopuo.nl (Zone: Zone Read + Zone: DNS Edit on oopuo.nl, Account: Cloudflare Tunnel Edit)"
    help: "dash.cloudflare.com > My Profile > API Tokens > Create Token > Custom token. Permissions: Zone | Zone | Read, Zone | DNS | Edit, Account | Cloudflare Tunnel | Edit (newer UI: 'Cloudflare One Connector: cloudflared'). Zone Resources: Include, Specific zone, oopuo.nl. Account Resources: the account that holds oopuo.nl."
    required_for: "creating the tunnel and <name>.oopuo.nl DNS records"
metadata:
  hermes:
    tags: [Cloudflare, tunnel, DNS, publish, subdomain, preview, hosting, oopuo.nl, deploy]
prerequisites:
  commands: [oopuo, cloudflared]
---

# Publish at <name>.oopuo.nl

`oopuo` (= `scripts/oopuo.py`, on PATH at `~/.local/bin/oopuo`) is the only supported way to put something on a public `*.oopuo.nl` URL from this server. A single command creates the DNS record, the tunnel route and (for folders) the static hosting. HTTPS is Cloudflare's. Nothing restarts, and other subdomains are unaffected.

```bash
oopuo add demo --dir ~/apps/x/dist --noindex       # static folder (previews: always --noindex)
oopuo add app  --port 3001                         # app already listening on 127.0.0.1:3001
oopuo add api  --url http://127.0.0.1:8080         # same, explicit URL
oopuo ls | oopuo status | oopuo rm demo            # list / health incl. public HTTP codes / unpublish
oopuo audit                                        # every tunnel + DNS record in the zone (who points where)
```

`add` prints `https://<name>.oopuo.nl/ -> <HTTP code>`. A code below 500 means it is live. Report that line as proof.

## Rules

- **One label only**: `demo`, not `a.demo`, because the free certificate covers `*.oopuo.nl` only. Use lowercase a-z, 0-9 and `-`.
- **Previews and client work are `--noindex`** unless nano says the site is the real public home of something.
- **Never expose internal services.** DBs, Langfuse, Hindsight, Caddy admin, metrics and similar are refused. `--allow-sensitive` exists only for an explicit OK from nano. Apps exposed with `--port` must have their own auth if they hold private data.
- **`--replace` takes over a name that already points somewhere else**, such as an old tunnel or an A record. Run `oopuo audit` first and say what you replaced. Never replace `oopuo.nl` or `www` without nano's explicit OK: that is the company homepage.
- **Static folders are served live from disk.** Rebuild or rsync into the same folder and the change is public immediately. HTML is `no-cache`; hashed asset folders (`_astro/`, `assets/`, `_next/static/`) are immutable; everything else is cached for 1 h.
- **Static means static.** No PHP or server code. If something needs a backend, run it on a port and use `--port`.
- **Leave the token alone.** Never print, log or copy `CLOUDFLARE_API_TOKEN` or `~/.cloudflared/oopuo-web.token`.

## How it works

- Desired state: `~/srv/oopuo/hosts.json`. `oopuo sync` makes Cloudflare match it and is idempotent. It only ever deletes CNAMEs that point at its own tunnel.
- Tunnel `oopuo-web` is remotely managed: ingress rules go in via the API and cloudflared applies them live. The connector runs as user unit `oopuo-tunnel.service` (token file `~/.cloudflared/oopuo-web.token`, 0600; metrics and `/ready` on 127.0.0.1:20251).
- Static sites are served by `oopuo-static.service` (`scripts/oopuo_static.py`, 127.0.0.1:8796), which routes by Host header using `~/srv/oopuo/sites.json`. `--headers-from <.htaccess>` copies that file's `Header always set` lines, so a preview gets the production security headers and CSP.
- Token: `CLOUDFLARE_API_TOKEN`, read from the environment or `~/.hermes/.env`. It needs three permissions: Zone > Zone > Read and Zone > DNS > Edit (zone oopuo.nl), plus Account > Cloudflare Tunnel > Edit. Cloudflare's `GET /zones` accepts only Zone Read, so DNS Edit alone leaves the zone invisible. `oopuo check` lists what the saved token can do. `oopuo token` saves any token Cloudflare accepts and names any missing permission; `oopuo-autoinit.timer` then re-checks every 2 minutes, so the site goes live by itself once the permission is added in Cloudflare (no re-paste). nano enters it through the Hermes CLI, which prompts securely when this skill loads. `oopuo token` is the alternative: a hidden prompt that validates the token, saves it and runs init. `oopuo-autoinit.path` watches `~/.hermes/.env` and runs init the moment the token appears; `oopuo-autoinit.timer` retries every 2 minutes while something is missing. It posts one note per distinct problem and the final ✅ to the Kira Group thread, then disables both.
- The CRM-Eva tunnel (`erp-tunnel.service`, user crm-eva) is separate. Never touch it.

## Troubleshooting

- `--port` behind a Caddy basic-auth gate: the site address must be `http://:PORT` plus `bind 127.0.0.1`, not `http://127.0.0.1:PORT`. The tunnel sends `Host: <name>.oopuo.nl`, an unmatched host gets an empty 200, and the auth is bypassed. The Caddy on this server spells the directive `basicauth`, not `basic_auth`. Prove it with the public URL: 401 without credentials, 200 with them.
- `oopuo status`, then `journalctl --user -u oopuo-tunnel -n 50` and `journalctl --user -u oopuo-static -n 50`.
- HTTP 530 or error 1033: the connector is down. Run `systemctl --user restart oopuo-tunnel`.
- A new name fails with curl on this server but `oopuo status` says 200: this server's resolver cached "no such name" from before the record existed (up to 30 min). Everyone else already sees the site. `oopuo add` and `oopuo status` probe through Cloudflare's edge directly, so trust them.
- "rejected the token": the token is expired or revoked, so nano needs to create a new one. Missing permissions: run `oopuo check`. Each ✗ line names the row to add. Editing a token in Cloudflare keeps its value, so nano re-runs `oopuo token` with the same token.
- Tests: `python3 tests/test_oopuo.py` uses a mock Cloudflare API plus the real static server on port 18796. Run it after every code change.
