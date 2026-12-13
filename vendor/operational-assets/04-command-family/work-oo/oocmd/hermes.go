package oocmd

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"

	"oo/core"
)

var keyRe = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,120}$`)

// hermesArgs prefixes the profile selector.
func hermesArgs(profile string, a ...string) []string {
	if profile != "" && profile != "default" {
		return append([]string{"-p", profile}, a...)
	}
	return a
}

func hermesEnv(c *core.Ctx) []string {
	if v := c.Env.Getenv("OO_HERMES_HOME"); v != "" {
		return []string{"HERMES_HOME=" + v}
	}
	return nil
}

func profileNames(c *core.Ctx) []string {
	names := []string{"default"}
	ents, _ := os.ReadDir(filepath.Join(hermesHome(c, ""), "profiles"))
	for _, e := range ents {
		if e.IsDir() {
			names = append(names, e.Name())
		}
	}
	return names
}

type ConfigGetOut struct {
	Profile string `json:"profile"`
	Key     string `json:"key"`
	Value   string `json:"value"`
}

type ConfigSetOut struct {
	Profile  string `json:"profile"`
	Key      string `json:"key"`
	Old      string `json:"old"`
	Value    string `json:"value"`
	ReadBack string `json:"read_back"`
	Verified bool   `json:"verified"`
	Takes    string `json:"takes_effect"` // none | /new | gateway reload
	Basis    string `json:"effect_basis"`
	File     string `json:"file"`
}

func effectOf(key string) string {
	k := strings.ToLower(key)
	switch {
	case strings.HasPrefix(k, "gateway") || strings.HasPrefix(k, "platforms") || strings.HasPrefix(k, "telegram") || strings.HasPrefix(k, "api_server") || strings.HasPrefix(k, "cron") || strings.HasPrefix(k, "hooks"):
		return "gateway reload"
	case strings.HasPrefix(k, "display") || strings.HasPrefix(k, "skin") || strings.HasPrefix(k, "logging"):
		return "none"
	}
	return "/new"
}

func hermesGet(c *core.Ctx, h, profile, key string) (string, *core.Err) {
	r := core.Exec(core.ExecOpts{Name: h, Args: hermesArgs(profile, "config", "get", key), Timeout: timeout(c, 60*time.Second), Env: core.CleanEnv(hermesEnv(c)...)})
	if r.TimedOut {
		return "", core.E("TIMEOUT", "hermes config get timed out", "retry")
	}
	if r.Exit != 0 {
		return "", failFrom("hermes config get", r)
	}
	return strings.TrimSpace(string(r.Stdout)), nil
}

type ProfileRow struct {
	Name    string `json:"name"`
	Path    string `json:"path"`
	Model   string `json:"model"`
	Skills  int    `json:"skills"`
	Cron    int    `json:"cron_jobs"`
	StateDB bool   `json:"has_state_db"`
	Soul    bool   `json:"has_soul"`
}

type ProfileLsOut struct {
	Profiles []ProfileRow `json:"profiles"`
}

func readYAML(p string) map[string]any {
	b, err := os.ReadFile(p)
	if err != nil {
		return nil
	}
	var m map[string]any
	_ = yaml.Unmarshal(b, &m)
	return m
}

func modelOf(cfg map[string]any) string {
	switch m := cfg["model"].(type) {
	case string:
		return m
	case map[string]any:
		for _, k := range []string{"default", "name", "model"} {
			if s, ok := m[k].(string); ok {
				return s
			}
		}
	}
	return ""
}

func skillDirs(root string) map[string]string {
	out := map[string]string{}
	var walk func(dir string, depth int)
	walk = func(dir string, depth int) {
		if exists(filepath.Join(dir, "SKILL.md")) {
			rel, _ := filepath.Rel(root, dir)
			out[rel] = dir
			return
		}
		if depth > 3 {
			return
		}
		ents, _ := os.ReadDir(dir)
		for _, e := range ents {
			if e.IsDir() && !strings.HasPrefix(e.Name(), ".") {
				walk(filepath.Join(dir, e.Name()), depth+1)
			}
		}
	}
	walk(root, 0)
	return out
}

func profileRow(c *core.Ctx, name string) ProfileRow {
	p := hermesHome(c, name)
	row := ProfileRow{Name: name, Path: p, Model: modelOf(readYAML(filepath.Join(p, "config.yaml"))),
		Skills: len(skillDirs(filepath.Join(p, "skills"))), StateDB: exists(filepath.Join(p, "state.db")), Soul: exists(filepath.Join(p, "SOUL.md"))}
	row.Cron = len(readJobs(filepath.Join(p, "cron", "jobs.json")))
	return row
}

// ---------- cron ----------

type CronRow struct {
	Profile    string `json:"profile"`
	ID         string `json:"id"`
	Name       string `json:"name"`
	Schedule   string `json:"schedule"`
	Enabled    bool   `json:"enabled"`
	State      string `json:"state"`
	LastStatus string `json:"last_status"`
	LastRun    string `json:"last_run,omitempty"`
	NextRun    string `json:"next_run,omitempty"`
	Streak     int    `json:"failure_streak"`
	LastError  string `json:"last_error,omitempty"`
	Model      string `json:"model,omitempty"`
}

func readJobs(p string) []map[string]any {
	b, err := os.ReadFile(p)
	if err != nil {
		return nil
	}
	var f struct{ Jobs []map[string]any }
	if json.Unmarshal(b, &f) != nil {
		return nil
	}
	return f.Jobs
}

func str(m map[string]any, k string) string {
	if v, ok := m[k]; ok && v != nil {
		return fmt.Sprint(v)
	}
	return ""
}

func cronRows(c *core.Ctx) []CronRow {
	var out []CronRow
	for _, prof := range profileNames(c) {
		for _, j := range readJobs(filepath.Join(hermesHome(c, prof), "cron", "jobs.json")) {
			streak := 0
			fmt.Sscan(str(j, "failure_streak"), &streak)
			en := j["enabled"] == true
			out = append(out, CronRow{Profile: prof, ID: str(j, "id"), Name: str(j, "name"), Schedule: str(j, "schedule_display"), Enabled: en,
				State: str(j, "state"), LastStatus: str(j, "last_status"), LastRun: str(j, "last_run_at"), NextRun: str(j, "next_run_at"),
				Streak: streak, LastError: truncRunes(str(j, "last_error"), 200), Model: str(j, "model")})
		}
	}
	return out
}

func truncRunes(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		return string(r[:n]) + "…"
	}
	return s
}

type CronLsOut struct {
	Jobs  []CronRow `json:"jobs"`
	Count int       `json:"count"`
}

type CronIssue struct {
	Job    CronRow `json:"job"`
	Reason string  `json:"reason"`
	Fix    string  `json:"fix"`
}
type CronDoctorOut struct {
	Checked int         `json:"checked"`
	Issues  []CronIssue `json:"issues"`
	Healthy bool        `json:"healthy"`
}

type CronActOut struct {
	Profile string `json:"profile"`
	ID      string `json:"id"`
	Action  string `json:"action"`
	Before  string `json:"state_before"`
	After   string `json:"state_after"`
}

func diagnose(j CronRow, now time.Time) (string, string) {
	e := strings.ToLower(j.LastError)
	switch {
	case strings.Contains(e, "model") && (strings.Contains(e, "not supported") || strings.Contains(e, "not found") || strings.Contains(e, "unknown")):
		return fmt.Sprintf("the job's model %q is rejected by its provider (%d failures in a row): %s", j.Model, j.Streak, j.LastError),
			fmt.Sprintf("hermes -p %s cron edit %s --model <supported model> (or pause it: oo hermes cron pause %s)", j.Profile, j.ID, j.ID)
	case strings.Contains(e, "401") || strings.Contains(e, "auth") || strings.Contains(e, "api key"):
		return "authentication failure: " + j.LastError, "refresh the provider credential in the profile's .env/auth, then `hermes cron run " + j.ID + "`"
	case strings.Contains(e, "timeout") || strings.Contains(e, "timed out"):
		return "the run timed out: " + j.LastError, "raise the job timeout or shrink its prompt"
	case j.LastStatus != "" && j.LastStatus != "ok":
		return fmt.Sprintf("last run status %q (%d in a row): %s", j.LastStatus, j.Streak, j.LastError), "read the job output under the profile's cron/output, then fix or pause the job"
	}
	if j.Enabled && j.NextRun != "" {
		if t, err := time.Parse(time.RFC3339, j.NextRun); err == nil && now.Sub(t) > 15*time.Minute {
			return "next run is " + ago(t, now) + " overdue: no scheduler is serving this job", "start the host gateway (it multiplexes every profile): hermes --profile default gateway status"
		}
	}
	return "", ""
}

func findJob(c *core.Ctx, id string) (CronRow, *core.Err) {
	var hit []CronRow
	for _, r := range cronRows(c) {
		if r.ID == id || (len(id) >= 4 && strings.HasPrefix(r.ID, id)) {
			hit = append(hit, r)
		}
	}
	if len(hit) == 0 {
		return CronRow{}, core.NotFound("no cron job %q in any profile", id)
	}
	if len(hit) > 1 {
		return CronRow{}, core.Usage("job id %q is ambiguous", id)
	}
	return hit[0], nil
}

// ---------- skills ----------

type SkillCopy struct {
	Profile string `json:"profile"`
	Path    string `json:"path"`
	Hash    string `json:"hash"`
	Files   int    `json:"files"`
}
type SkillRow struct {
	Name   string      `json:"name"`
	Copies []SkillCopy `json:"copies"`
	Drift  bool        `json:"drift"`
}
type SkillLsOut struct {
	Skills  []SkillRow `json:"skills"`
	Count   int        `json:"count"`
	Drifted int        `json:"drifted"`
}
type SkillSyncOut struct {
	Name   string   `json:"name"`
	From   string   `json:"from"`
	To     []string `json:"to"`
	Copied int      `json:"files_copied"`
}

func dirHash(dir string) (string, int) {
	h := sha256.New()
	n := 0
	var files []string
	_ = filepath.WalkDir(dir, func(p string, d os.DirEntry, err error) error {
		if err == nil && !d.IsDir() {
			files = append(files, p)
		}
		return nil
	})
	sort.Strings(files)
	for _, f := range files {
		rel, _ := filepath.Rel(dir, f)
		b, _ := os.ReadFile(f)
		fmt.Fprintf(h, "%s\x00%d\x00", rel, len(b))
		h.Write(b)
		n++
	}
	return hex.EncodeToString(h.Sum(nil))[:10], n
}

func collectSkills(c *core.Ctx) map[string][]SkillCopy {
	all := map[string][]SkillCopy{}
	for _, prof := range profileNames(c) {
		root := filepath.Join(hermesHome(c, prof), "skills")
		for rel, dir := range skillDirs(root) {
			h, n := dirHash(dir)
			name := filepath.Base(rel)
			all[name] = append(all[name], SkillCopy{Profile: prof, Path: dir, Hash: h, Files: n})
		}
	}
	return all
}

func copyTree(src, dst string) (int, error) {
	n := 0
	err := filepath.WalkDir(src, func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(src, p)
		t := filepath.Join(dst, rel)
		if d.IsDir() {
			return os.MkdirAll(t, 0o755)
		}
		if !d.Type().IsRegular() {
			return nil
		}
		b, err := os.ReadFile(p)
		if err != nil {
			return err
		}
		n++
		return os.WriteFile(t, b, 0o644)
	})
	return n, err
}

type GatewayOut struct {
	Unit      string            `json:"unit"`
	Active    string            `json:"active"`
	Sub       string            `json:"sub"`
	PID       int               `json:"pid"`
	State     string            `json:"gateway_state"`
	Agents    int               `json:"active_agents"`
	Platforms map[string]string `json:"platforms"`
	Protected bool              `json:"protected"`
}
type GatewayReloadOut struct {
	Unit   string `json:"unit"`
	Action string `json:"action"`
	Warn   string `json:"warning"`
}

const gatewayUnit = "hermes-gateway.service"

func hermesCmds() []*core.Cmd {
	profFlag := core.FlagSpec{Name: "profile", Type: "string", Desc: "Hermes profile (default: the default profile)"}
	profile := func(c *core.Ctx) (string, *core.Err) {
		p := c.Str("profile")
		if p != "" && !keyRe.MatchString(p) {
			return "", core.Usage("bad profile name %q", p)
		}
		if p != "" && p != "default" && !exists(hermesHome(c, p)) {
			return "", core.NotFound("no profile %q", p)
		}
		return p, nil
	}
	cfgFile := func(c *core.Ctx) string {
		p, _ := profile(c)
		return filepath.Join(hermesHome(c, p), "config.yaml")
	}
	return []*core.Cmd{
		{
			Path: []string{"hermes", "config", "get"}, Tier: core.R, Summary: "Read a Hermes config value", Needs: []string{"hermes"},
			Args: []core.ArgSpec{{Name: "key", Type: "string", Required: true}}, Flags: []core.FlagSpec{profFlag}, Out: ConfigGetOut{},
			Run: func(c *core.Ctx) (any, error) {
				if !keyRe.MatchString(c.Arg(0)) {
					return nil, core.Usage("bad config key %q", c.Arg(0))
				}
				p, e := profile(c)
				if e != nil {
					return nil, e
				}
				h, _ := tool(c, "hermes")
				v, e := hermesGet(c, h, p, c.Arg(0))
				if e != nil {
					return nil, e
				}
				return ConfigGetOut{Profile: firstNonEmpty(p, "default"), Key: c.Arg(0), Value: v}, nil
			},
		},
		{
			Path: []string{"hermes", "config", "set"}, Tier: core.W, Summary: "Set a Hermes config value: backup, apply, read back; says what it takes to take effect (none | /new | gateway reload)", Needs: []string{"hermes"},
			Args: []core.ArgSpec{{Name: "key", Type: "string", Required: true}, {Name: "value", Type: "string", Required: true}}, Flags: []core.FlagSpec{profFlag}, Out: ConfigSetOut{},
			Touches: func(c *core.Ctx) []string { return []string{cfgFile(c)} },
			Precond: func(c *core.Ctx) (string, error) { return core.FileSHA(cfgFile(c)), nil },
			Preview: func(c *core.Ctx) (any, error) {
				p, e := profile(c)
				if e != nil {
					return nil, e
				}
				h, _ := tool(c, "hermes")
				old, _ := hermesGet(c, h, p, c.Arg(0))
				return map[string]any{"key": c.Arg(0), "old": old, "new": c.Arg(1), "takes_effect": effectOf(c.Arg(0)), "file": cfgFile(c)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				if !keyRe.MatchString(c.Arg(0)) {
					return nil, core.Usage("bad config key %q", c.Arg(0))
				}
				p, e := profile(c)
				if e != nil {
					return nil, e
				}
				h, _ := tool(c, "hermes")
				old, _ := hermesGet(c, h, p, c.Arg(0))
				r := core.Exec(core.ExecOpts{Name: h, Args: hermesArgs(p, "config", "set", c.Arg(0), c.Arg(1)), Timeout: timeout(c, 60*time.Second), Env: core.CleanEnv(hermesEnv(c)...)})
				if r.Exit != 0 {
					return nil, failFrom("hermes config set", r)
				}
				back, e := hermesGet(c, h, p, c.Arg(0))
				if e != nil {
					return nil, e
				}
				out := ConfigSetOut{Profile: firstNonEmpty(p, "default"), Key: c.Arg(0), Old: old, Value: c.Arg(1), ReadBack: back, Verified: strings.EqualFold(strings.Trim(back, `"' `), strings.Trim(c.Arg(1), `"' `)),
					Takes: effectOf(c.Arg(0)), Basis: "heuristic by key prefix", File: cfgFile(c)}
				if !out.Verified {
					return nil, &core.Err{Code: "FAILED", Reason: fmt.Sprintf("read-back %q differs from the value set %q", back, c.Arg(1)), Fix: "restore with `oo snap restore " + c.Snap + "`", Detail: out}
				}
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				return []string{"takes effect: " + d.(ConfigSetOut).Takes, "undo: oo snap restore " + c.Snap}
			},
		},
		{
			Path: []string{"hermes", "profile", "ls"}, Tier: core.R, Summary: "Hermes profiles with model, skills and cron counts", Out: ProfileLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := ProfileLsOut{Profiles: []ProfileRow{}}
				for _, n := range profileNames(c) {
					out.Profiles = append(out.Profiles, profileRow(c, n))
				}
				return out, nil
			},
		},
		{
			Path: []string{"hermes", "profile", "show"}, Tier: core.R, Summary: "One Hermes profile in detail",
			Args: []core.ArgSpec{{Name: "profile", Type: "string", Required: true}}, Out: ProfileShowOut{},
			Run: func(c *core.Ctx) (any, error) {
				n := c.Arg(0)
				if !keyRe.MatchString(n) || (n != "default" && !exists(hermesHome(c, n))) {
					return nil, core.NotFound("no profile %q", n)
				}
				row := profileRow(c, n)
				out := ProfileShowOut{ProfileRow: row, Skill: []string{}, Jobs: []CronRow{}}
				for rel := range skillDirs(filepath.Join(row.Path, "skills")) {
					out.Skill = append(out.Skill, rel)
				}
				sort.Strings(out.Skill)
				for _, j := range cronRows(c) {
					if j.Profile == n {
						out.Jobs = append(out.Jobs, j)
					}
				}
				cfg := readYAML(filepath.Join(row.Path, "config.yaml"))
				for k := range cfg {
					out.ConfigKeys = append(out.ConfigKeys, k)
				}
				sort.Strings(out.ConfigKeys)
				return out, nil
			},
		},
		{
			Path: []string{"hermes", "cron", "ls"}, Tier: core.R, Summary: "Cron jobs of every profile", Flags: []core.FlagSpec{{Name: "failing", Type: "bool", Desc: "only jobs whose last run failed"}}, Out: CronLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := CronLsOut{Jobs: []CronRow{}}
				for _, r := range cronRows(c) {
					if c.Bool("failing") && (r.LastStatus == "" || r.LastStatus == "ok") {
						continue
					}
					out.Jobs = append(out.Jobs, r)
				}
				out.Count = len(out.Jobs)
				return out, nil
			},
		},
		{
			Path: []string{"hermes", "cron", "doctor"}, Tier: core.R, Summary: "Failing or stuck cron jobs with the reason and a fix", Out: CronDoctorOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := CronDoctorOut{Issues: []CronIssue{}}
				for _, r := range cronRows(c) {
					out.Checked++
					if r.State == "paused" || !r.Enabled {
						continue
					}
					if reason, fix := diagnose(r, c.Env.Now()); reason != "" {
						out.Issues = append(out.Issues, CronIssue{Job: r, Reason: reason, Fix: fix})
					}
				}
				out.Healthy = len(out.Issues) == 0
				return out, nil
			},
		},
		cronAct("pause"), cronAct("resume"),
		{
			Path: []string{"hermes", "skill", "ls"}, Tier: core.R, Summary: "Skills across profiles; --drift lists copies that differ",
			Flags: []core.FlagSpec{{Name: "drift", Type: "bool", Desc: "only skills whose copies differ across profiles"}}, Out: SkillLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := SkillLsOut{Skills: []SkillRow{}}
				all := collectSkills(c)
				for _, n := range sortedKeys(all) {
					cp := all[n]
					hashes := map[string]bool{}
					for _, x := range cp {
						hashes[x.Hash] = true
					}
					row := SkillRow{Name: n, Copies: cp, Drift: len(hashes) > 1}
					if row.Drift {
						out.Drifted++
					}
					if c.Bool("drift") && !row.Drift {
						continue
					}
					out.Skills = append(out.Skills, row)
				}
				out.Count = len(out.Skills)
				return out, nil
			},
		},
		{
			Path: []string{"hermes", "skill", "sync"}, Tier: core.W, Summary: "Copy one skill from a profile to others (one source of truth)",
			Args:  []core.ArgSpec{{Name: "name", Type: "string", Required: true}},
			Flags: []core.FlagSpec{{Name: "from", Type: "string", Desc: "source profile"}, {Name: "to", Type: "list", Desc: "target profiles, comma separated"}},
			Out:   SkillSyncOut{},
			Touches: func(c *core.Ctx) []string {
				var ps []string
				for _, t := range c.List("to") {
					ps = append(ps, filepath.Join(hermesHome(c, t), "skills", skillRel(c, c.Str("from"), c.Arg(0))))
				}
				return ps
			},
			Precond: func(c *core.Ctx) (string, error) {
				src := skillSrc(c)
				h, _ := dirHash(src)
				return h, nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				if e := syncCheck(c); e != nil {
					return nil, e
				}
				var t []string
				for _, p := range c.List("to") {
					t = append(t, filepath.Join(hermesHome(c, p), "skills", skillRel(c, c.Str("from"), c.Arg(0))))
				}
				return map[string]any{"from": skillSrc(c), "to": t}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				if e := syncCheck(c); e != nil {
					return nil, e
				}
				src := skillSrc(c)
				rel := skillRel(c, c.Str("from"), c.Arg(0))
				out := SkillSyncOut{Name: c.Arg(0), From: c.Str("from"), To: c.List("to")}
				for _, t := range c.List("to") {
					dst := filepath.Join(hermesHome(c, t), "skills", rel)
					_ = os.RemoveAll(dst)
					n, err := copyTree(src, dst)
					if err != nil {
						return nil, core.E("IO", err.Error(), "restore with `oo snap restore "+c.Snap+"`")
					}
					out.Copied += n
				}
				return out, nil
			},
		},
		{
			Path: []string{"hermes", "gateway", "status"}, Tier: core.R, Summary: "Hermes gateway unit, pid, platforms and active agents", Out: GatewayOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := GatewayOut{Unit: gatewayUnit, Protected: true, Platforms: map[string]string{}}
				if p, scope, err := showUnit(c, gatewayUnit); err == nil {
					_ = scope
					out.Active, out.Sub = p["ActiveState"], p["SubState"]
					fmt.Sscan(p["MainPID"], &out.PID)
				} else if err.Code == "NOT_FOUND" {
					out.Active = "not-found"
				} else {
					return nil, err
				}
				if b, err := os.ReadFile(filepath.Join(hermesHome(c, ""), "gateway_state.json")); err == nil {
					var st struct {
						State     string `json:"gateway_state"`
						Agents    int    `json:"active_agents"`
						Platforms map[string]struct{ State string }
					}
					if json.Unmarshal(b, &st) == nil {
						out.State, out.Agents = st.State, st.Agents
						for k, v := range st.Platforms {
							out.Platforms[k] = v.State
						}
					}
				}
				return out, nil
			},
		},
		{
			Path: []string{"hermes", "gateway", "reload"}, Tier: core.D, Summary: "Reload the Hermes gateway (SIGUSR1 through systemd); drops queued messages; always needs approval", Needs: []string{"systemctl"},
			Out: GatewayReloadOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, _, err := showUnit(c, gatewayUnit)
				if err != nil {
					return "", err
				}
				return p["ActiveState"] + p["MainPID"], nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"would_run": "systemctl --user reload " + gatewayUnit, "warning": "queued messages are dropped; active agents may be interrupted"}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				r, e := sysctl(c, "user", "reload", gatewayUnit)
				if e != nil {
					return nil, e
				}
				if r.Exit != 0 {
					return nil, failFrom("systemctl reload", r)
				}
				return GatewayReloadOut{Unit: gatewayUnit, Action: "reload", Warn: "queued messages were dropped"}, nil
			},
		},
	}
}

type ProfileShowOut struct {
	ProfileRow
	Skill      []string  `json:"skill_names"`
	Jobs       []CronRow `json:"cron"`
	ConfigKeys []string  `json:"config_keys"`
}

func firstNonEmpty(s ...string) string {
	for _, x := range s {
		if x != "" {
			return x
		}
	}
	return ""
}

func skillRel(c *core.Ctx, profile, name string) string {
	for rel := range skillDirs(filepath.Join(hermesHome(c, profile), "skills")) {
		if filepath.Base(rel) == name {
			return rel
		}
	}
	return name
}

func skillSrc(c *core.Ctx) string {
	return filepath.Join(hermesHome(c, c.Str("from")), "skills", skillRel(c, c.Str("from"), c.Arg(0)))
}

func syncCheck(c *core.Ctx) *core.Err {
	if !keyRe.MatchString(c.Arg(0)) || strings.Contains(c.Arg(0), "..") {
		return core.Usage("bad skill name")
	}
	if c.Str("from") == "" || len(c.List("to")) == 0 {
		return core.Usage("skill sync needs --from PROFILE and --to P1,P2")
	}
	for _, p := range append([]string{c.Str("from")}, c.List("to")...) {
		if !keyRe.MatchString(p) || (p != "default" && !exists(hermesHome(c, p))) {
			return core.NotFound("no profile %q", p)
		}
	}
	if !exists(filepath.Join(skillSrc(c), "SKILL.md")) {
		return core.NotFound("profile %s has no skill %q", c.Str("from"), c.Arg(0))
	}
	return nil
}

func cronAct(verb string) *core.Cmd {
	return &core.Cmd{
		Path: []string{"hermes", "cron", verb}, Tier: core.W, Summary: strings.ToUpper(verb[:1]) + verb[1:] + " a cron job", Needs: []string{"hermes"},
		Args: []core.ArgSpec{{Name: "id", Type: "string", Required: true, Desc: "job id (prefix ok)"}}, Out: CronActOut{},
		Touches: func(c *core.Ctx) []string {
			j, err := findJob(c, c.Arg(0))
			if err != nil {
				return nil
			}
			return []string{filepath.Join(hermesHome(c, j.Profile), "cron", "jobs.json")}
		},
		Precond: func(c *core.Ctx) (string, error) {
			j, err := findJob(c, c.Arg(0))
			if err != nil {
				return "", err
			}
			return j.State + strings.Join([]string{j.NextRun}, ""), nil
		},
		Preview: func(c *core.Ctx) (any, error) {
			j, err := findJob(c, c.Arg(0))
			if err != nil {
				return nil, err
			}
			return map[string]any{"job": j.Name, "profile": j.Profile, "state_now": j.State, "would_run": "hermes cron " + verb + " " + j.ID}, nil
		},
		Run: func(c *core.Ctx) (any, error) {
			j, err := findJob(c, c.Arg(0))
			if err != nil {
				return nil, err
			}
			h, _ := tool(c, "hermes")
			r := core.Exec(core.ExecOpts{Name: h, Args: hermesArgs(j.Profile, "cron", verb, j.ID), Timeout: timeout(c, 60*time.Second), Env: core.CleanEnv(hermesEnv(c)...)})
			if r.Exit != 0 {
				return nil, failFrom("hermes cron "+verb, r)
			}
			after, _ := findJob(c, j.ID)
			return CronActOut{Profile: j.Profile, ID: j.ID, Action: verb, Before: j.State, After: after.State}, nil
		},
	}
}
