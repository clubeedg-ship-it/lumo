package oocmd

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"oo/core"
)

// ---------- snapshots ----------

type SnapOut struct {
	ID      string   `json:"snapshot"`
	Label   string   `json:"label,omitempty"`
	Created string   `json:"created"`
	Paths   []string `json:"paths"`
	Files   int      `json:"files"`
	Bytes   int64    `json:"bytes"`
}

func snapOut(m *core.SnapManifest) SnapOut {
	o := SnapOut{ID: m.ID, Label: m.Label, Created: m.Created, Bytes: m.Bytes, Paths: []string{}}
	for _, e := range m.Entries {
		o.Paths = append(o.Paths, e.Path)
		if e.Kind == "file" {
			o.Files++
		}
		o.Files += len(e.Files) * btoi(e.Kind == "dir")
	}
	return o
}

type SnapLsOut struct {
	Snapshots []SnapOut `json:"snapshots"`
	Count     int       `json:"count"`
}
type SnapDiffOut struct {
	From    string            `json:"from"`
	To      string            `json:"to"`
	Changes []core.SnapChange `json:"changes"`
	Count   int               `json:"count"`
}
type SnapRestoreOut struct {
	Restored []string `json:"restored"`
	From     string   `json:"from"`
	PreSnap  string   `json:"pre_restore_snapshot"`
}

func snapManifestPaths(c *core.Ctx) []string {
	m, _, err := c.Env.LoadSnap(c.Arg(0))
	if err != nil {
		return nil
	}
	var ps []string
	for _, e := range m.Entries {
		ps = append(ps, e.Path)
	}
	return ps
}

func snapCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"snap", "create"}, Tier: core.W, Summary: "Snapshot a file or directory (skips .git, node_modules, .venv)",
			Args:  []core.ArgSpec{{Name: "path", Type: "path", Required: true, Variadic: true}},
			Flags: []core.FlagSpec{{Name: "label", Type: "string"}}, Out: SnapOut{},
			Preview: func(c *core.Ctx) (any, error) { return map[string]any{"paths": c.Pos, "label": c.Str("label")}, nil },
			Run: func(c *core.Ctx) (any, error) {
				m, err := c.Env.CreateSnap(c.Pos, c.Str("label"), "snap create")
				if err != nil {
					return nil, err
				}
				return snapOut(m), nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"oo snap restore " + d.(SnapOut).ID} },
		},
		{
			Path: []string{"snap", "ls"}, Tier: core.R, Summary: "List snapshots, optionally only those covering a path",
			Args: []core.ArgSpec{{Name: "path", Type: "path"}}, Out: SnapLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				all, _ := c.Env.ListSnaps()
				out := SnapLsOut{Snapshots: []SnapOut{}}
				want := ""
				if c.Arg(0) != "" {
					want, _ = filepath.Abs(c.Env.Expand(c.Arg(0)))
				}
				for i := range all {
					if want != "" {
						hit := false
						for _, e := range all[i].Entries {
							if e.Path == want || strings.HasPrefix(want, e.Path+"/") || strings.HasPrefix(e.Path, want+"/") {
								hit = true
							}
						}
						if !hit {
							continue
						}
					}
					out.Snapshots = append(out.Snapshots, snapOut(&all[i]))
				}
				out.Count = len(out.Snapshots)
				return out, nil
			},
		},
		{
			Path: []string{"snap", "diff"}, Tier: core.R, Summary: "What changed between two snapshots, or between a snapshot and the files now",
			Args: []core.ArgSpec{{Name: "from", Type: "handle", Required: true}, {Name: "to", Type: "handle"}}, Out: SnapDiffOut{},
			Run: func(c *core.Ctx) (any, error) {
				a, _, e := c.Env.LoadSnap(c.Arg(0))
				if e != nil {
					return nil, e
				}
				var b *core.SnapManifest
				to := "(files now)"
				if c.Arg(1) != "" {
					b, _, e = c.Env.LoadSnap(c.Arg(1))
					if e != nil {
						return nil, e
					}
					to = b.ID
				}
				ch := c.Env.SnapDiff(a, b)
				if ch == nil {
					ch = []core.SnapChange{}
				}
				return SnapDiffOut{From: a.ID, To: to, Changes: ch, Count: len(ch)}, nil
			},
		},
		{
			Path: []string{"snap", "restore"}, Tier: core.W, Summary: "Put a snapshot back (the current state is snapshotted first, so a restore can be undone)",
			Args: []core.ArgSpec{{Name: "snapshot", Type: "handle", Required: true}}, Out: SnapRestoreOut{},
			Touches: snapManifestPaths,
			Precond: func(c *core.Ctx) (string, error) { return core.TreeState(snapManifestPaths(c)...), nil },
			Preview: func(c *core.Ctx) (any, error) {
				m, _, e := c.Env.LoadSnap(c.Arg(0))
				if e != nil {
					return nil, e
				}
				return map[string]any{"snapshot": m.ID, "would_change": c.Env.SnapDiff(m, nil)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				m, root, e := c.Env.LoadSnap(c.Arg(0))
				if e != nil {
					return nil, e
				}
				done, err := c.Env.RestoreSnap(m, root)
				if err != nil {
					return nil, err
				}
				return SnapRestoreOut{Restored: done, From: m.ID, PreSnap: c.Snap}, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"undo this restore: oo snap restore " + c.Snap} },
		},
	}
}

// ---------- plans ----------

type PlanRow struct {
	ID      string `json:"plan"`
	Created string `json:"created"`
	Cmd     string `json:"cmd"`
	Tier    string `json:"tier"`
	Status  string `json:"status"`
}
type PlanLsOut struct {
	Plans []PlanRow `json:"plans"`
	Count int       `json:"count"`
}
type PlanShowOut struct {
	core.Plan
}
type PlanApplyOut struct {
	Plan     string `json:"plan"`
	Applied  bool   `json:"applied"`
	Cmd      string `json:"cmd"`
	Approver string `json:"approver"`
	Result   any    `json:"result"`
	Log      string `json:"result_log,omitempty"`
}

func planCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"plan", "show"}, Tier: core.R, Summary: "A staged mutation: command, preview and precondition hash",
			Args: []core.ArgSpec{{Name: "plan", Type: "handle", Required: true}}, Out: PlanShowOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := c.Env.LoadPlan(c.Arg(0))
				if e != nil {
					return nil, e
				}
				return PlanShowOut{*p}, nil
			},
		},
		{
			Path: []string{"plan", "ls"}, Tier: core.R, Summary: "Staged plans", Flags: []core.FlagSpec{{Name: "status", Type: "string", Enum: []string{"pending", "applied", "failed", "declined"}}}, Out: PlanLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				ps, _ := c.Env.ListPlans()
				out := PlanLsOut{Plans: []PlanRow{}}
				for _, p := range ps {
					if s := c.Str("status"); s != "" && p.Status != s {
						continue
					}
					out.Plans = append(out.Plans, PlanRow{ID: p.ID, Created: p.Created, Cmd: p.Cmd, Tier: p.Tier, Status: p.Status})
				}
				out.Count = len(out.Plans)
				return out, nil
			},
		},
		{
			Path: []string{"plan", "apply"}, Tier: core.S, Direct: true,
			Summary: "Approve and run a plan. Needs a person at an interactive terminal; refuses (exit 4) otherwise and exits 7 when the state changed since the plan",
			Args:    []core.ArgSpec{{Name: "plan", Type: "handle", Required: true}}, Out: PlanApplyOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := c.Env.LoadPlan(c.Arg(0))
				if e != nil {
					return nil, e
				}
				if c.G.DryRun {
					return PlanApplyOut{Plan: p.ID, Applied: false, Cmd: p.Cmd, Approver: "none (dry-run)", Result: p.Preview}, nil
				}
				if c.Env.Approver == nil {
					return nil, &core.Err{Code: "NO_TTY", Reason: "approving a plan needs a person at an interactive terminal; there is none here, so nothing was run",
						Fix: "run `oo plan apply " + p.ID + "` yourself in a terminal (a Telegram approver is not built yet)"}
				}
				if p.Status != "pending" {
					return nil, core.Ef("REFUSED", "make a new plan with --dry-run", "plan %s is %s and cannot be applied again", p.ID, p.Status)
				}
				bin, _, _ := strings.Cut(p.Cmd, " ")
				mk, ok := core.Registries[bin]
				if !ok {
					return nil, core.Ef("NOT_FOUND", "", "plan was made by %q which is not available here", bin)
				}
				reg := mk()
				now, rerr := core.Recheck(c.Env, reg, p.Argv)
				if rerr != nil {
					return nil, rerr
				}
				if now != p.Precondition {
					return nil, &core.Err{Code: "STALE_PLAN", Reason: "the state this plan was made against has changed (precondition hash differs)",
						Fix: "run the original command again with --dry-run to get a fresh plan", Detail: map[string]string{"planned": p.Precondition, "now": now}}
				}
				pv, _ := json.MarshalIndent(p.Preview, "", " ")
				prompt := fmt.Sprintf("\nPlan %s  tier %s\n  %s %s\n  preview:\n%s\n", p.ID, p.Tier, bin, strings.Join(core.RedactArgv(p.Argv), " "), indent(string(pv), "    "))
				ok2, err := c.Env.Approver.Approve(prompt)
				if err != nil {
					return nil, core.E("NO_TTY", "could not ask for approval: "+err.Error(), "run it from an interactive terminal")
				}
				if !ok2 {
					p.Status = "declined"
					_ = c.Env.SavePlan(p)
					return nil, core.E("REFUSED", "the approver declined plan "+p.ID, "")
				}
				saved := c.Env.Cwd
				c.Env.Cwd = p.Cwd
				_ = os.Chdir(p.Cwd)
				res := core.Execute(reg, c.Env, p.Argv, core.IO{In: c.Stdin, Out: c.Stdout, Err: c.Stderr}, p.ID)
				c.Env.Cwd = saved
				_ = os.Chdir(saved)
				if !res.Env.OK {
					p.Status = "failed"
					_ = c.Env.SavePlan(p)
					return nil, res.Env.Error
				}
				p.Status, p.AppliedAt = "applied", c.Env.Now().UTC().Format(time.RFC3339)
				_ = c.Env.SavePlan(p)
				return PlanApplyOut{Plan: p.ID, Applied: true, Cmd: p.Cmd, Approver: c.Env.Approver.Name(), Result: res.Env.Data, Log: res.Env.Log}, nil
			},
		},
	}
}

func indent(s, pre string) string {
	return pre + strings.ReplaceAll(s, "\n", "\n"+pre)
}

// ---------- log ----------

type LogOut struct {
	Entries []core.LogEntry `json:"entries"`
	Count   int             `json:"count"`
}

func logCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"log"}, Tier: core.R, Summary: "Everything that changed something (log.jsonl), newest first",
		Flags: []core.FlagSpec{
			{Name: "since", Type: "duration", Desc: "e.g. 1d", Default: "1d"},
			{Name: "tier", Type: "list", Desc: "S,D"}, {Name: "cmd", Type: "string", Desc: "regular expression on the command"},
		},
		Out: LogOut{},
		Run: func(c *core.Ctx) (any, error) {
			all, err := c.Env.ReadLog()
			if err != nil {
				return nil, core.E("IO", err.Error(), "")
			}
			re, e := compile(c.Str("cmd"))
			if e != nil {
				return nil, e
			}
			cut := c.Env.Now().Add(-c.Dur("since"))
			tiers := map[string]bool{}
			for _, t := range c.List("tier") {
				tiers[strings.ToUpper(t)] = true
			}
			out := LogOut{Entries: []core.LogEntry{}}
			for i := len(all) - 1; i >= 0; i-- {
				le := all[i]
				if t, err := time.Parse(time.RFC3339, le.TS); err == nil && t.Before(cut) {
					continue
				}
				if len(tiers) > 0 && !tiers[le.Tier] {
					continue
				}
				if re != nil && !re.MatchString(le.Cmd) {
					continue
				}
				out.Entries = append(out.Entries, le)
			}
			out.Count = len(out.Entries)
			return out, nil
		},
	}
}

// ---------- audit ----------

type Finding struct {
	ID       string `json:"id"`
	Scope    string `json:"scope"`
	Severity string `json:"severity"` // info | low | medium | high
	Subject  string `json:"subject"`
	Detail   string `json:"detail"`
}
type AuditOut struct {
	Scope    string    `json:"scope"`
	Findings []Finding `json:"findings"`
	New      []string  `json:"new_since_last"`
	Resolved []string  `json:"resolved_since_last"`
	LastRun  string    `json:"last_run,omitempty"`
	Checked  []string  `json:"checks_run"`
	Count    int       `json:"count"`
}

func auditCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"audit", "run"}, Tier: core.R, Summary: "Fixed checklist for host, net and secrets; findings plus diff against the last run",
		Flags: []core.FlagSpec{{Name: "scope", Type: "string", Enum: []string{"host", "net", "secrets", "all"}, Default: "all"}}, Out: AuditOut{},
		Run: func(c *core.Ctx) (any, error) {
			scope := c.Str("scope")
			out := AuditOut{Scope: scope, Findings: []Finding{}, New: []string{}, Resolved: []string{}, Checked: []string{}}
			add := func(sc, sev, id, subj, detail string) {
				out.Findings = append(out.Findings, Finding{ID: sc + ":" + id, Scope: sc, Severity: sev, Subject: subj, Detail: detail})
			}
			if scope == "host" || scope == "all" {
				auditHost(c, &out, add)
			}
			if scope == "net" || scope == "all" {
				auditNet(c, &out, add)
			}
			if scope == "secrets" || scope == "all" {
				auditSecrets(c, &out, add)
			}
			sort.Slice(out.Findings, func(i, j int) bool { return out.Findings[i].ID < out.Findings[j].ID })
			out.Count = len(out.Findings)
			// diff against the previous run of the same scope
			dir := filepath.Join(c.Env.StateDir, "audit")
			_ = os.MkdirAll(dir, 0o700)
			last := filepath.Join(dir, scope+".json")
			var prev struct {
				At  string
				IDs []string
			}
			if b, err := os.ReadFile(last); err == nil && json.Unmarshal(b, &prev) == nil {
				out.LastRun = prev.At
			}
			cur := map[string]bool{}
			var ids []string
			for _, f := range out.Findings {
				cur[f.ID] = true
				ids = append(ids, f.ID)
			}
			old := map[string]bool{}
			for _, id := range prev.IDs {
				old[id] = true
				if !cur[id] {
					out.Resolved = append(out.Resolved, id)
				}
			}
			if out.LastRun != "" {
				for id := range cur {
					if !old[id] {
						out.New = append(out.New, id)
					}
				}
				sort.Strings(out.New)
			}
			b, _ := json.Marshal(map[string]any{"At": c.Env.Now().UTC().Format(time.RFC3339), "IDs": ids})
			_ = os.WriteFile(last, b, 0o600)
			return out, nil
		},
	}
}

func auditHost(c *core.Ctx, out *AuditOut, add func(sc, sev, id, subj, detail string)) {
	out.Checked = append(out.Checked, "ssh-perms", "failed-units", "ssh-authorized-keys")
	sshDir := filepath.Join(c.Env.Home, ".ssh")
	if st, err := os.Stat(sshDir); err == nil && st.Mode().Perm()&0o077 != 0 {
		add("host", "high", "ssh-dir-perms", sshDir, fmt.Sprintf("mode %o allows group/other access", st.Mode().Perm()))
	}
	ents, _ := os.ReadDir(sshDir)
	for _, e := range ents {
		n := e.Name()
		if strings.HasPrefix(n, "id_") && !strings.HasSuffix(n, ".pub") {
			if st, err := e.Info(); err == nil && st.Mode().Perm()&0o077 != 0 {
				add("host", "high", "ssh-key-perms:"+n, filepath.Join(sshDir, n), fmt.Sprintf("private key mode %o", st.Mode().Perm()))
			}
		}
	}
	if b, err := os.ReadFile(filepath.Join(sshDir, "authorized_keys")); err == nil {
		n := 0
		for _, ln := range bufLines(b) {
			if t := strings.TrimSpace(ln); t != "" && !strings.HasPrefix(t, "#") {
				n++
			}
		}
		add("host", "info", "authorized-keys-count", "~/.ssh/authorized_keys", fmt.Sprintf("%d keys authorised", n))
	}
	for _, sc := range []string{"user", "system"} {
		if rows, err := listUnits(c, sc); err == nil {
			for _, u := range rows {
				if u.Active == "failed" {
					add("host", "medium", "unit-failed:"+u.Unit, u.Unit, sc+" unit is failed")
				}
			}
		}
	}
}

func auditNet(c *core.Ctx, out *AuditOut, add func(sc, sev, id, subj, detail string)) {
	out.Checked = append(out.Checked, "listening-sockets", "tailscale", "published-sites")
	if ss, ok := c.Env.Tool("ss"); ok {
		r := run(c, ss, []string{"-ltnH"}, 10*time.Second)
		for _, ln := range bufLines(r.Stdout) {
			f := strings.Fields(ln)
			if len(f) < 4 {
				continue
			}
			addr := f[3]
			if strings.HasPrefix(addr, "127.") || strings.HasPrefix(addr, "[::1]") || strings.HasPrefix(addr, "localhost") {
				continue
			}
			sev := "medium"
			if strings.HasPrefix(addr, "100.") {
				sev = "info"
			}
			add("net", sev, "listen:"+addr, addr, "TCP socket listens beyond loopback")
		}
	}
	if ts, ok := c.Env.Tool("tailscale"); ok {
		r := run(c, ts, []string{"status", "--json"}, 8*time.Second)
		var st struct{ BackendState string }
		if json.Unmarshal(r.Stdout, &st) == nil && st.BackendState != "Running" {
			add("net", "high", "tailscale-state", "tailscale", "backend state is "+st.BackendState)
		}
	} else {
		add("net", "low", "tailscale-missing", "tailscale", "tailscale not installed")
	}
	if rows, err := publishList(c, true); err == nil {
		for _, r := range rows {
			if r.Health == 0 || r.Health >= 500 {
				add("net", "low", "site-unhealthy:"+r.Name, r.URL, fmt.Sprintf("published site answers %d %s", r.Health, r.Note))
			}
			if r.Kind == "static" && !r.Noindex {
				add("net", "info", "site-indexable:"+r.Name, r.URL, "public static site without noindex")
			}
		}
	}
}

func auditSecrets(c *core.Ctx, out *AuditOut, add func(sc, sev, id, subj, detail string)) {
	out.Checked = append(out.Checked, "secret-file-perms", "tracked-secrets")
	for _, rel := range []string{".hermes/.env", ".hermes/auth.json", ".config/gh/hosts.yml", ".netrc"} {
		p := filepath.Join(c.Env.Home, rel)
		if st, err := os.Stat(p); err == nil && st.Mode().Perm()&0o077 != 0 {
			add("secrets", "high", "perm:"+rel, p, fmt.Sprintf("secret file mode %o is readable beyond the owner", st.Mode().Perm()))
		}
	}
	if g, ok := c.Env.Tool("git"); ok {
		for _, repo := range findRepos(c.Env.Expand(c.Env.Cfg.Roots.Repos), 2) {
			r := runIn(c, repo, g, []string{"ls-files"}, 20*time.Second, "GIT_OPTIONAL_LOCKS=0")
			for _, f := range bufLines(r.Stdout) {
				b := filepath.Base(f)
				if b == ".env" || strings.HasSuffix(b, ".pem") || strings.HasPrefix(b, "id_rsa") || strings.HasPrefix(b, "id_ed25519") || b == "credentials.json" {
					add("secrets", "high", "tracked:"+repo+"/"+f, repo+"/"+f, "secret-looking file is tracked by git (contents not read)")
				}
			}
		}
	}
}
