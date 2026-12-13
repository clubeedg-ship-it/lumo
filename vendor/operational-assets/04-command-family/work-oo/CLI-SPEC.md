# oo + ce: command-line tool set, spec draft v0 (2026-11-18)

Built from WORKFLOW-MAP.md, which is derived from 44.9k real tool calls. This is a design draft: nothing is built yet.

## 1. Architecture

Two binaries share one core.

- `oo` covers host and agent operations: files, services, hosts, repos, Hermes, publishing, mail, audit.
  Only the executive and platform profiles get it.
- `ce` is Cutting Edge business only. It can be installed on the business agents (bouwer, partner)
  without giving them host operations. It calls into `oo` core for publish, shot, snapshots and mail.

Grammar: `<tool> <noun> <verb> [args] [--flags]`. The noun comes first; each noun has a small verb set.

Single source of truth: every command is declared once (name, args, types, tier, output schema).
The parser, `--help`, JSON Schema, shell completion, the SKILL.md for agents and the contract tests are all generated from that declaration.

Implementation: Go module `~/work/oo` (decided by nano 2026-11-19), building two static binaries `oo` and `ce` installed to `~/.local/bin`, so both are on PATH for every profile.
Existing scripts (oopuo, mailgate, wa, Playwright, Blender) are wrapped as subprocesses; the per-project copies are retired.

State:
- `~/.config/oo/config.toml`: hosts, accounts, venvs, protected units, approval policy
- `~/.local/state/oo/`: `handles/`, `plans/`, `snaps/`, `log.jsonl` (every non-read call)
- Cutting Edge data stays in `projects/<slug>/` (project.yaml + sources + generated outputs). No code lives there.

## 2. Contract shared by every command

### Output
JSON goes to stdout when stdout is not a TTY. Text is the default at a terminal. `-o json|text|yaml` forces a format.

```
{"ok": true, "cmd": "ce offer build", "tier": "W",
 "data": {...},
 "truncated": {"shown": 20, "total": 312, "handle": "h:9f3a1c07e2"},
 "next": ["ce offer diff --rev 3 --base 2", "oo shot h:9f3a1c07e2"],
 "log": "r:20261118-2231-4c1d"}

{"ok": false, "cmd": "oo host run mac", "error":
 {"code": "HOST_UNREACHABLE", "reason": "tailnet ok, port 22 filtered: Mullvad active",
  "fix": "turn Mullvad off on the Mac, or retry with --via ssh.oopuo.nl"}}
```

### Handles
Handles are content-addressed: the prefix is the first 10 hex characters of a sha256.
- `h:` artifact (any large output)
- `p:` plan (a staged mutation)
- `s:` snapshot
- `r:` logged run

Any argument that takes a file also accepts a handle.

### Effect tiers
| Tier | Meaning | Default policy |
|---|---|---|
| R read | no state change | free |
| W write | local change; a snapshot is taken first | free, undo with `oo snap restore` |
| S send | leaves the machine (mail, publish, push, order, portal upload) | person approves |
| D destroy | local change that can't be undone, or a protected unit (gateway) | person approves |

S and D commands run in two steps. `--dry-run` returns a plan `p:` with a preview and a precondition hash.
`oo plan apply p:…` asks you (TTY or Telegram) and refuses if the state has changed since the plan was made.
An agent can never approve its own plan.

### Global flags
```
-o, --output json|text|yaml   output format
    --limit N                 max items (default 20)
    --bytes N                 max bytes of inline content (default 4000)
    --fields a,b.c            keep only these fields (JMESPath)
    --dry-run                 plan only, never mutate (all W/S/D)
    --on HOST                 run on another host (host-aware commands)
    --timeout DUR             e.g. 30s, 5m
-p, --project SLUG            ce only; default: project of the cwd
-q, --quiet / -v, --verbose
    --version / -h, --help
```

### Exit codes
0 ok · 1 operation failed · 2 bad usage · 3 not found · 4 refused / needs approval · 5 timeout · 6 unreachable · 7 stale plan (precondition changed)

## 3. `oo` command reference

### Primitives
```
oo now [--tz ZONE]                                         R  utc, local, weekday
oo status [--section hosts,svc,repos,cron,mac,disk]        R  cold-start brief
oo peek <path|h:|-- CMD…> [--head N|--tail N|--range A:B]  R  slice + total size + handle
        [--grep RE] [--bytes N]
oo pick <JMESPATH> [<file|h:|->]                           R  JSON extraction
oo wait <COND> [--timeout 5m] [--every 2s]                 R  COND: port:HOST:PORT · url:URL[=CODE]
                                                              unit:NAME=STATE · pid:N=gone
                                                              file:PATH · cmd:"…"=0
oo hist <query> [--since 7d] [--session ID] [--tool T]     R  search past sessions + tool calls
oo shot <url|html|pdf|glb> [--viewport WxH,…] [--pages A-B] R  PNGs + handles
        [--views front,iso,top] [--wait-for SEL] [--full]
oo py ls                                                   R  known venvs
oo py run <venv> <script|-c CODE> [-- ARGS]                W  runs with a clean env (no PYTHONPATH leak)
oo check [PATH] [--suite auto|pytest|go|npm]               R  pass/fail, delta vs last run,
         [--only-failed] [--since-last]                       repeat counter per failure
```

### Services
```
oo svc ls [--state failed|active|all] [--match RE]         R
oo svc show <unit|container> [--lines 30]                  R  state, since, pid, mem, ports, probe, log tail
oo svc logs <unit> [--since 1h] [--grep RE] [--lines N]    R
oo svc probe <unit|url>                                    R  http code, latency, tls
oo svc restart <unit> [--wait-healthy] [--timeout 60s]     W  returns logs on failure; D for protected units
oo svc start|stop|enable|disable <unit>                    W  D for protected units
```

### Hosts (local, mac, node2, … from config)
```
oo host ls                                                 R  reachability of all hosts
oo host ping <host>                                        R  up | asleep | mullvad | tailnet-down | auth
oo host run <host> -- CMD… [--cwd DIR] [--timeout]         W  capped stdout + handle + exit code
oo host copy <[host:]src> <[host:]dst> [--delete]          W  D with --delete
oo host sync <dir> <host:dir> [-- CMD…]                    W  rsync changed files, then run CMD
oo web fetch <url> [--via mac] [--text|--html|--shot]      R  --via mac uses Arc for BR-blocked sites
```

### Repos and GitHub
```
oo repo ls [--root ~/work] [--dirty] [--ahead]             R  one row per repo
oo repo show <path> [--log 10]                             R
oo repo diff <path> [--staged] [--stat] [--rev A..B]       R
oo repo commit <path> -m MSG [--all]                       W
oo repo push <path> [--remote R]                           S
oo gh read <owner/repo>[/path] [--ref R] [--tree] [--depth N]  R  without cloning
oo gh search <query> [--kind repo|code|issue]              R
```

### Hermes
```
oo hermes config get <key> [--profile P]                   R
oo hermes config set <key> <value> [--profile P]           W  backup, apply, read back;
                                                              says: none | /new | gateway reload
oo hermes profile ls | show <P>                            R
oo hermes cron ls [--failing]                              R
oo hermes cron doctor                                      R  failing jobs, reason, fix
oo hermes cron pause|resume <id>                           W
oo hermes skill ls [--drift]                               R  copies across profiles that differ
oo hermes skill sync <name> --from P --to P1,P2            W
oo hermes gateway status                                   R
oo hermes gateway reload                                   D  drops queued messages; always approved
```

### Publish (wraps oopuo)
```
oo publish ls                                              R  name, target, public|tailnet, health
oo publish add <name> (--dir PATH | --port N)              S  snapshot of the previous target kept
               [--public|--tailnet] [--noindex] [--auth none|device]
oo publish check <name>                                    R  dns, tls, http, headers, robots
oo publish rollback <name> [--to s:…]                      S
oo publish rm <name>                                       D
```

### Mail and messages (wrap mailgate, wa)
```
oo inbox [--since 1d] [--unread] [--account A|all]         R  mail + WhatsApp, merged
oo mail search <query> [--account A] [--from X] [--since D]  R
oo mail read <id> [--thread] [--attachments]               R  attachments as handles
oo mail draft (--reply ID | --to ADDR) --body FILE|h:      W
         [--attach FILE…]
oo mail send <draft-id>                                    S
oo wa search <query> [--chat C] | read <chat> [--since D]  R
```

### Snapshots, plans, log, audit
```
oo snap create <path> [--label L] | ls [<path>] | diff <s:> [<s:>]  W|R|R
oo snap restore <s:…>                                      W
oo plan show <p:…> | apply <p:…> | ls                      R|S/D|R
oo log [--since 1d] [--tier S,D] [--cmd RE]                R  everything that changed something
oo audit run [--scope host|net|secrets|all]                R  findings + diff vs last run
```

### Introspection
```
oo commands [--tier R] [--format tree|json|skill]          R  the whole tree; `skill` writes SKILL.md
oo schema <cmd…>                                           R  JSON Schema for args and output
oo doctor                                                  R  dependencies: chromium libs, blender,
                                                              mailgate, oopuo, tailscale, venvs
oo completion bash|zsh|fish                                R
```

## 4. `ce` command reference

The project comes from `-p SLUG` or from the cwd. Outputs go to fixed paths, for example `02-offer/rev-003/offer.pdf`.

### Projects
```
ce project ls [--status lead|design|quoted|won|build|done|lost]  R
ce project show [SLUG]                                     R  client, site, phase, money, next steps
ce project new <slug> --client NAME [--site ADDR]          W  folders + project.yaml
ce project log [--add TEXT] [--since D]                    R|W  journal.md
ce project set <field> <value>                             W  e.g. status won
ce status [--all]                                          R  phase, open items, overdue, money
ce canvas build [--publish]                                W  (S with --publish)
```

### Design and 3D
```
ce model import <plan.pdf|scan|file.dxf>                   W  room/site model
ce model build [--part P] [--quality preview|final]        W  .blend + .glb + stats
ce model verify                                            R  dims vs spec, overlaps, coplanar faces, scale
ce model diff --rev A --rev B                              R  changed parts and dimensions
ce model export --format glb|stl|step|obj [--part P]       W
ce view build [--rev R] [--features measure,explode,labels,materials]  W  site from the one shared viewer
ce view serve [--port N]                                   R  local preview URL
ce view publish [--name SUB] [--auth none|device]          S  -> oo publish add
ce page build --kind status|timeline|offer                 W  client pages
ce page publish [--name SUB]                               S
```

### CAD, drawings, parts
```
ce parts ls [--material M]                                 R  piece list from the model
ce draw [--sheet plan|elevation|section|detail]            W  pdf/svg/dxf
        [--format pdf|svg|dxf] [--scale 1:20]
ce cut [--material PLY18] [--sheet 2500x1250] [--kerf 4]   W  nesting + cut list (csv/pdf/dxf)
```

### Cost, budget, profit
```
ce takeoff                                                 W  quantities from parts/model
ce price ls [--item RE] | set <item> <price> [--supplier S] [--valid-until D]  R|W  price book
ce cost [--scenario base|lean|premium] [--margin 0.30]     W  materials, labour, subcontract,
        [--hours N] [--rate N]                                transport, contingency -> cost, price, margin
ce cost compare --scenario A,B                             R
ce actuals add <amount> --cat C [--supplier S] [--invoice FILE]  W
ce profit [SLUG|--all]                                     R  budget vs actual, realised margin
```

### Offer
```
ce offer build [--new-rev] [--lang nl|en] [--template T]   W  PDF + HTML from scope + cost
ce offer ls | show [--rev N]                               R
ce offer diff --rev A --rev B                              R  lines and totals
ce offer send --rev N --to ADDR [--cover FILE]             S  via mailgate
ce offer status --rev N accepted|rejected|revised [--note T]  W
```

### Sourcing and procurement
```
ce source <part-spec> [--region NL,EU] [--limit N]         R  vendor candidates, saved to the project
ce quotes import <mail-id|pdf>                             W  extracts quote lines
ce quotes ls | compare [--item RE]                         R  side-by-side table
ce rfq draft --supplier S (--parts SEL | --file parts.csv) W  email or portal pack
ce rfq send <rfq-id> [--portal NAME]                       S  email, or Playwright portal upload
ce mail [--since D] | link <mail-id>                       R|W  mail threads tied to the project
```

## 5. Data contracts (versioned JSON Schema, checked on every read)
- `project.yaml`: slug, client, site, status, dates, contacts, scope, margin defaults
- `model.yaml`: parameters and parts that drive geometry, drawings, parts and takeoff
- `pricebook.yaml`: item, unit, price, supplier, valid-until
- `cost/<scenario>.json`, `offer/rev-NNN/{offer.json,offer.pdf}`, `quotes/*.json`, `actuals.jsonl`

## 6. Quality bar
- Contract tests: golden JSON output per command; a change to the output schema fails CI.
- `--dry-run` works on every W/S/D command.
- Input validation: no control characters, paths checked against an allowlist, typed args.
- `oo doctor` passes on a clean install. The generated SKILL.md is the only agent documentation.

## 7. Open decisions (my defaults in brackets)
1. Names [`oo` + `ce`].
2. Tier policy [W free with automatic snapshot; S and D need approval].
3. Language: DECIDED 2026-11-19, Go. Scope: the full command set in sections 3 and 4, not a reduced subset.
