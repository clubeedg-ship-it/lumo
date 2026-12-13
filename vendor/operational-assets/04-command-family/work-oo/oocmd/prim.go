package oocmd

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"time"

	_ "modernc.org/sqlite"
	_ "time/tzdata"

	"oo/core"
)

func jsonUnmarshal(b []byte, v any) error { return json.Unmarshal(b, v) }

// ---------- now ----------

type NowOut struct {
	UTC     string `json:"utc"`
	Local   string `json:"local"`
	TZ      string `json:"tz"`
	Weekday string `json:"weekday"`
	Date    string `json:"date"`
	Unix    int64  `json:"unix"`
	ISOWeek int    `json:"iso_week"`
}

func nowCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"now"}, Tier: core.R, Summary: "UTC time, local time, weekday",
		Flags: []core.FlagSpec{{Name: "tz", Type: "string", Desc: "IANA zone, e.g. Europe/Amsterdam"}},
		Out:   NowOut{},
		Run: func(c *core.Ctx) (any, error) {
			t := c.Env.Now()
			loc := t.Location()
			if z := c.Str("tz"); z != "" {
				l, err := time.LoadLocation(z)
				if err != nil {
					return nil, core.Usage("unknown time zone %q", z)
				}
				loc = l
			}
			lt := t.In(loc)
			_, wk := lt.ISOWeek()
			return NowOut{UTC: t.UTC().Format(time.RFC3339), Local: lt.Format(time.RFC3339), TZ: loc.String(), Weekday: lt.Weekday().String(),
				Date: lt.Format("2006-01-02"), Unix: t.Unix(), ISOWeek: wk}, nil
		},
	}
}

// ---------- status ----------

type DiskRow struct {
	Mount   string  `json:"mount"`
	TotalGB float64 `json:"total_gb"`
	FreeGB  float64 `json:"free_gb"`
	UsedPct float64 `json:"used_pct"`
}

type StatusOut struct {
	Time     string     `json:"time"`
	Sections []string   `json:"sections"`
	Hosts    []HostRow  `json:"hosts,omitempty"`
	Svc      *SvcBrief  `json:"svc,omitempty"`
	Repos    *RepoBrief `json:"repos,omitempty"`
	Cron     *CronBrief `json:"cron,omitempty"`
	Mac      *HostRow   `json:"mac,omitempty"`
	Disk     []DiskRow  `json:"disk,omitempty"`
	Problems []string   `json:"problems"`
}

type SvcBrief struct {
	Active int       `json:"active"`
	Failed []UnitRow `json:"failed"`
}
type RepoBrief struct {
	Scanned int       `json:"scanned"`
	Dirty   []RepoRow `json:"dirty"`
	Ahead   []RepoRow `json:"ahead"`
}
type CronBrief struct {
	Jobs    int       `json:"jobs"`
	Enabled int       `json:"enabled"`
	Failing []CronRow `json:"failing"`
}

func diskRows(paths []string) []DiskRow {
	var out []DiskRow
	seen := map[uint64]bool{}
	for _, p := range paths {
		var st syscall.Statfs_t
		if syscall.Statfs(p, &st) != nil {
			continue
		}
		key := uint64(st.Fsid.X__val[0])<<32 | uint64(uint32(st.Fsid.X__val[1]))
		if seen[key] {
			continue
		}
		seen[key] = true
		total := float64(st.Blocks) * float64(st.Bsize) / 1e9
		free := float64(st.Bavail) * float64(st.Bsize) / 1e9
		out = append(out, DiskRow{Mount: p, TotalGB: round1(total), FreeGB: round1(free), UsedPct: round1(100 * (1 - free/total))})
	}
	return out
}

func round1(f float64) float64 { return float64(int(f*10+0.5)) / 10 }

func statusCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"status"}, Tier: core.R, Summary: "Cold-start brief: hosts, services, dirty repos, failing cron, Mac, disk",
		Flags: []core.FlagSpec{{Name: "section", Type: "list", Desc: "hosts,svc,repos,cron,mac,disk (default: all)"}},
		Out:   StatusOut{},
		Run: func(c *core.Ctx) (any, error) {
			want := map[string]bool{}
			secs := c.List("section")
			if len(secs) == 0 {
				secs = []string{"hosts", "svc", "repos", "cron", "mac", "disk"}
			}
			for _, s := range secs {
				switch s {
				case "hosts", "svc", "repos", "cron", "mac", "disk":
					want[s] = true
				default:
					return nil, core.Usage("unknown section %q", s)
				}
			}
			out := StatusOut{Time: c.Env.Now().UTC().Format(time.RFC3339), Sections: secs, Problems: []string{}}
			if want["hosts"] || want["mac"] {
				rows := allHosts(c)
				for _, r := range rows {
					if r.Name == "mac" && want["mac"] {
						r := r
						out.Mac = &r
					}
					if r.State != "up" && r.Name != "mac" {
						out.Problems = append(out.Problems, fmt.Sprintf("host %s is %s", r.Name, r.State))
					}
				}
				if want["hosts"] {
					out.Hosts = rows
				}
				if out.Mac != nil && out.Mac.State != "up" {
					out.Problems = append(out.Problems, "mac is "+out.Mac.State+": "+out.Mac.Reason)
				}
			}
			if want["svc"] {
				b := &SvcBrief{Failed: []UnitRow{}}
				for _, sc := range []string{"user", "system"} {
					rows, err := listUnits(c, sc)
					if err != nil {
						if sc == "user" {
							out.Problems = append(out.Problems, "svc: "+err.Reason)
						}
						continue
					}
					for _, u := range rows {
						if u.Active == "active" {
							b.Active++
						}
						if u.Active == "failed" {
							b.Failed = append(b.Failed, u)
							out.Problems = append(out.Problems, "unit failed: "+u.Unit)
						}
					}
				}
				out.Svc = b
			}
			if want["repos"] {
				rows, _ := repoRows(c, c.Env.Expand(c.Env.Cfg.Roots.Repos))
				b := &RepoBrief{Scanned: len(rows), Dirty: []RepoRow{}, Ahead: []RepoRow{}}
				for _, r := range rows {
					if r.Dirty > 0 {
						b.Dirty = append(b.Dirty, r)
					}
					if r.Ahead > 0 {
						b.Ahead = append(b.Ahead, r)
					}
				}
				if len(b.Dirty) > 0 {
					out.Problems = append(out.Problems, fmt.Sprintf("%d dirty repos", len(b.Dirty)))
				}
				out.Repos = b
			}
			if want["cron"] {
				rows := cronRows(c)
				b := &CronBrief{Failing: []CronRow{}}
				for _, r := range rows {
					b.Jobs++
					if r.Enabled {
						b.Enabled++
					}
					if r.Enabled && r.LastStatus != "" && r.LastStatus != "ok" {
						b.Failing = append(b.Failing, r)
					}
				}
				if len(b.Failing) > 0 {
					out.Problems = append(out.Problems, fmt.Sprintf("%d failing cron jobs", len(b.Failing)))
				}
				out.Cron = b
			}
			if want["disk"] {
				out.Disk = diskRows([]string{"/", c.Env.Home})
				for _, d := range out.Disk {
					if d.UsedPct > 90 {
						out.Problems = append(out.Problems, fmt.Sprintf("disk %s %.0f%% used", d.Mount, d.UsedPct))
					}
				}
			}
			return out, nil
		},
		Next: func(c *core.Ctx, d any) []string {
			o := d.(StatusOut)
			var n []string
			if o.Svc != nil && len(o.Svc.Failed) > 0 {
				n = append(n, "oo svc ls --state failed")
			}
			if o.Cron != nil && len(o.Cron.Failing) > 0 {
				n = append(n, "oo hermes cron doctor")
			}
			if o.Repos != nil && len(o.Repos.Dirty) > 0 {
				n = append(n, "oo repo ls --dirty")
			}
			return n
		},
	}
}

// ---------- peek ----------

type PeekOut struct {
	Source     string `json:"source"`
	TotalBytes int    `json:"total_bytes"`
	TotalLines int    `json:"total_lines"`
	From       int    `json:"from_line"`
	To         int    `json:"to_line"`
	Matched    int    `json:"matched,omitempty"`
	Content    string `json:"content"`
	Handle     string `json:"handle"`
	Exit       *int   `json:"exit,omitempty"`
	More       bool   `json:"more"`
}

func peekCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"peek"}, Tier: core.R, Summary: "A bounded slice of a file, handle or read-only command output, with total size and a handle", Rest: true,
		Args: []core.ArgSpec{{Name: "source", Type: "path", Desc: "path or h: handle (or use `-- CMD…`)"}},
		Flags: []core.FlagSpec{
			{Name: "head", Type: "int", Desc: "first N lines"},
			{Name: "tail", Type: "int", Desc: "last N lines"},
			{Name: "range", Type: "string", Desc: "A:B line range, 1-based inclusive"},
			{Name: "grep", Type: "string", Desc: "only lines matching this regular expression"},
		},
		Out: PeekOut{},
		Run: func(c *core.Ctx) (any, error) {
			var data []byte
			out := PeekOut{}
			if len(c.Rest) > 0 {
				if e := readOnlyCmd(c.Rest); e != nil {
					return nil, e
				}
				r := core.Exec(core.ExecOpts{Name: c.Rest[0], Args: c.Rest[1:], Timeout: timeout(c, 30*time.Second), Env: core.CleanEnv()})
				if r.TimedOut {
					return nil, core.E("TIMEOUT", "command timed out", "raise --timeout")
				}
				if r.Err != nil {
					return nil, core.E("NOT_FOUND", r.Err.Error(), "")
				}
				data = append(r.Stdout, r.Stderr...)
				ex := r.Exit
				out.Exit = &ex
				out.Source = "cmd: " + joinQuoted(c.Rest)
			} else {
				if c.Arg(0) == "" {
					return nil, core.Usage("peek needs a path, an h: handle or `-- CMD…`")
				}
				b, e := c.Env.ReadArg(c.Arg(0))
				if e != nil {
					return nil, e
				}
				if st, err := os.Stat(c.Env.Expand(c.Arg(0))); err == nil && st.IsDir() {
					return nil, core.Usage("%s is a directory; use `-- ls %s`", c.Arg(0), c.Arg(0))
				}
				data, out.Source = b, c.Arg(0)
			}
			lines := bufLines(data)
			out.TotalBytes, out.TotalLines = len(data), len(lines)
			out.Handle = putHandle(c, data)
			sel := make([]int, 0, len(lines))
			re, e := compile(c.Str("grep"))
			if e != nil {
				return nil, e
			}
			for i, l := range lines {
				if re == nil || re.MatchString(l) {
					sel = append(sel, i)
				}
			}
			if re != nil {
				out.Matched = len(sel)
			}
			if rg := c.Str("range"); rg != "" {
				m := regexp.MustCompile(`^(\d*):(\d*)$`).FindStringSubmatch(rg)
				if m == nil {
					return nil, core.Usage("--range must look like 10:40")
				}
				a, b := 1, len(lines)
				if m[1] != "" {
					a, _ = strconv.Atoi(m[1])
				}
				if m[2] != "" {
					b, _ = strconv.Atoi(m[2])
				}
				var s2 []int
				for _, i := range sel {
					if i+1 >= a && i+1 <= b {
						s2 = append(s2, i)
					}
				}
				sel = s2
			}
			if n := c.Int("head"); n > 0 && len(sel) > n {
				sel = sel[:n]
			}
			if n := c.Int("tail"); n > 0 && len(sel) > n {
				sel = sel[len(sel)-n:]
			}
			// respect --bytes: stop adding lines past the cap
			var b strings.Builder
			used := 0
			for _, i := range sel {
				if b.Len()+len(lines[i])+1 > c.G.Bytes && used > 0 {
					out.More = true
					break
				}
				if used == 0 {
					out.From = i + 1
				}
				b.WriteString(lines[i] + "\n")
				out.To = i + 1
				used++
			}
			if used < len(sel) {
				out.More = true
			}
			out.Content = strings.TrimRight(b.String(), "\n")
			c.G.Bytes = max(c.G.Bytes, len(out.Content)+16)
			return out, nil
		},
		Next: func(c *core.Ctx, d any) []string {
			o := d.(PeekOut)
			if o.More {
				return []string{fmt.Sprintf("oo peek %s --range %d:%d", o.Handle, o.To+1, o.To+60)}
			}
			return nil
		},
	}
}

// ---------- pick ----------

func pickCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"pick"}, Tier: core.R, Summary: "Extract JSON with a JMESPath expression from a file, handle or stdin (-)",
		Args: []core.ArgSpec{{Name: "expr", Type: "string", Required: true, Desc: "JMESPath expression"}, {Name: "source", Type: "path", Desc: "file, h: handle or - for stdin"}},
		Out:  PickOut{},
		Run: func(c *core.Ctx) (any, error) {
			var b []byte
			if src := c.Arg(1); src == "" || src == "-" {
				bb, err := io.ReadAll(io.LimitReader(c.Stdin, 32<<20))
				if err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				b = bb
			} else {
				bb, e := c.Env.ReadArg(src)
				if e != nil {
					return nil, e
				}
				b = bb
			}
			var v any
			if err := json.Unmarshal(b, &v); err != nil {
				return nil, core.Usage("input is not JSON: %v", err)
			}
			g, err := core.Generalize(v)
			if err != nil {
				return nil, core.E("INTERNAL", err.Error(), "")
			}
			res, err := core.ApplyFields(g, c.Arg(0))
			if err != nil {
				return nil, core.Usage("bad JMESPath: %v", err)
			}
			return PickOut{Expr: c.Arg(0), Result: res}, nil
		},
	}
}

type PickOut struct {
	Expr   string `json:"expr"`
	Result any    `json:"result"`
}

// ---------- wait ----------

type WaitOut struct {
	Cond     string `json:"cond"`
	Met      bool   `json:"met"`
	WaitedMS int64  `json:"waited_ms"`
	Checks   int    `json:"checks"`
	Detail   string `json:"detail"`
}

func evalCond(c *core.Ctx, cond string) (bool, string, *core.Err) {
	kind, rest, ok := strings.Cut(cond, ":")
	if !ok {
		return false, "", core.Usage("condition must look like port:HOST:PORT, url:URL[=CODE], unit:NAME=STATE, pid:N=gone, file:PATH or cmd:\"…\"=0")
	}
	switch kind {
	case "port":
		hp := rest
		if !strings.Contains(hp, ":") {
			return false, "", core.Usage("port:HOST:PORT")
		}
		conn, err := net.DialTimeout("tcp", hp, 2*time.Second)
		if err != nil {
			return false, err.Error(), nil
		}
		conn.Close()
		return true, "connected to " + hp, nil
	case "url":
		want := 0
		u := rest
		if i := strings.LastIndex(rest, "="); i > 0 {
			if n, err := strconv.Atoi(rest[i+1:]); err == nil {
				want, u = n, rest[:i]
			}
		}
		cl := &http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		resp, err := cl.Get(u)
		if err != nil {
			return false, err.Error(), nil
		}
		resp.Body.Close()
		if want == 0 {
			return resp.StatusCode < 400, fmt.Sprintf("HTTP %d", resp.StatusCode), nil
		}
		return resp.StatusCode == want, fmt.Sprintf("HTTP %d (want %d)", resp.StatusCode, want), nil
	case "unit":
		name, state, ok := strings.Cut(rest, "=")
		if !ok {
			return false, "", core.Usage("unit:NAME=STATE")
		}
		p, _, err := showUnit(c, name)
		if err != nil {
			return false, err.Reason, nil
		}
		have := p["ActiveState"]
		return have == state || p["SubState"] == state, fmt.Sprintf("%s is %s/%s", name, have, p["SubState"]), nil
	case "pid":
		ps, _, _ := strings.Cut(rest, "=")
		n, err := strconv.Atoi(ps)
		if err != nil {
			return false, "", core.Usage("pid:N=gone")
		}
		err = syscall.Kill(n, 0)
		if err == syscall.ESRCH {
			return true, fmt.Sprintf("pid %d is gone", n), nil
		}
		return false, fmt.Sprintf("pid %d is alive", n), nil
	case "file":
		if e := c.Env.CheckPath(rest); e != nil {
			return false, "", e
		}
		_, err := os.Stat(c.Env.Expand(rest))
		return err == nil, rest, nil
	case "cmd":
		line, code := rest, 0
		if i := strings.LastIndex(rest, "="); i > 0 {
			if n, err := strconv.Atoi(rest[i+1:]); err == nil {
				line, code = rest[:i], n
			}
		}
		line = strings.Trim(line, "\"'")
		args := strings.Fields(line)
		if e := readOnlyCmd(args); e != nil {
			return false, "", e
		}
		r := core.Exec(core.ExecOpts{Name: args[0], Args: args[1:], Timeout: 20 * time.Second, Env: core.CleanEnv()})
		return r.Exit == code, fmt.Sprintf("exit %d (want %d)", r.Exit, code), nil
	}
	return false, "", core.Usage("unknown condition kind %q", kind)
}

func waitCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"wait"}, Tier: core.R, Summary: "Wait for a condition: port:HOST:PORT · url:URL[=CODE] · unit:NAME=STATE · pid:N=gone · file:PATH · cmd:\"…\"=0",
		Args: []core.ArgSpec{{Name: "cond", Type: "string", Required: true}},
		Flags: []core.FlagSpec{
			{Name: "every", Type: "duration", Desc: "poll interval", Default: "2s"},
		},
		Out: WaitOut{},
		Run: func(c *core.Ctx) (any, error) {
			limit := timeout(c, 5*time.Minute)
			start := time.Now()
			every := c.Dur("every")
			if every <= 0 {
				every = 2 * time.Second
			}
			out := WaitOut{Cond: c.Arg(0)}
			for {
				ok, detail, e := evalCond(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				out.Checks++
				out.Detail = detail
				if ok {
					out.Met, out.WaitedMS = true, time.Since(start).Milliseconds()
					return out, nil
				}
				if time.Since(start)+every > limit {
					return nil, &core.Err{Code: "TIMEOUT", Reason: fmt.Sprintf("condition %q not met within %s (last: %s)", c.Arg(0), limit, detail), Fix: "raise --timeout, or inspect with `oo svc show`", Detail: out}
				}
				time.Sleep(every)
			}
		},
	}
}

// ---------- hist ----------

type HistHit struct {
	Profile string `json:"profile"`
	Session string `json:"session"`
	Title   string `json:"title,omitempty"`
	When    string `json:"when"`
	Role    string `json:"role"`
	Tool    string `json:"tool,omitempty"`
	Snippet string `json:"snippet"`
}
type HistOut struct {
	Query string    `json:"query"`
	DBs   []string  `json:"databases"`
	Hits  []HistHit `json:"hits"`
	Count int       `json:"count"`
}

func histCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"hist"}, Tier: core.R, Summary: "Search past Hermes sessions and tool calls (all profiles' state.db, read-only)",
		Args: []core.ArgSpec{{Name: "query", Type: "string", Required: true, Desc: "text to find"}},
		Flags: []core.FlagSpec{
			{Name: "since", Type: "duration", Desc: "only newer than this, e.g. 7d", Default: "7d"},
			{Name: "session", Type: "string", Desc: "session id prefix"},
			{Name: "tool", Type: "string", Desc: "tool name"},
		},
		Out: HistOut{},
		Run: func(c *core.Ctx) (any, error) {
			home := hermesHome(c, "")
			dbs := []string{filepath.Join(home, "state.db")}
			ps, _ := filepath.Glob(filepath.Join(home, "profiles", "*", "state.db"))
			dbs = append(dbs, ps...)
			out := HistOut{Query: c.Arg(0), DBs: []string{}, Hits: []HistHit{}}
			cut := float64(c.Env.Now().Add(-c.Dur("since")).Unix())
			like := "%" + strings.NewReplacer("%", `\%`, "_", `\_`).Replace(c.Arg(0)) + "%"
			for _, p := range dbs {
				if !exists(p) {
					continue
				}
				prof := "default"
				if strings.Contains(p, "/profiles/") {
					prof = filepath.Base(filepath.Dir(p))
				}
				db, err := sql.Open("sqlite", "file:"+p+"?mode=ro&_pragma=busy_timeout(3000)")
				if err != nil {
					continue
				}
				q := `SELECT m.session_id, COALESCE(s.title,''), m.timestamp, m.role, COALESCE(m.tool_name,''), COALESCE(m.content,''), COALESCE(m.tool_calls,'')
				      FROM messages m LEFT JOIN sessions s ON s.id=m.session_id
				      WHERE m.timestamp >= ? AND (m.content LIKE ? ESCAPE '\' OR m.tool_calls LIKE ? ESCAPE '\')`
				args := []any{cut, like, like}
				if s := c.Str("session"); s != "" {
					q += " AND m.session_id LIKE ?"
					args = append(args, s+"%")
				}
				if t := c.Str("tool"); t != "" {
					q += " AND (m.tool_name = ? OR m.tool_calls LIKE ?)"
					args = append(args, t, `%"name": "`+t+`"%`)
				}
				q += " ORDER BY m.timestamp DESC LIMIT 200"
				rows, err := db.Query(q, args...)
				if err != nil {
					db.Close()
					continue
				}
				out.DBs = append(out.DBs, p)
				for rows.Next() {
					var sid, title, role, tn, content, calls string
					var ts float64
					if rows.Scan(&sid, &title, &ts, &role, &tn, &content, &calls) != nil {
						continue
					}
					hay := content
					if !strings.Contains(strings.ToLower(content), strings.ToLower(c.Arg(0))) {
						hay = calls
					}
					out.Hits = append(out.Hits, HistHit{Profile: prof, Session: sid, Title: title, When: time.Unix(int64(ts), 0).UTC().Format(time.RFC3339),
						Role: role, Tool: tn, Snippet: snippetAround(hay, c.Arg(0), 160)})
				}
				rows.Close()
				db.Close()
			}
			sort.Slice(out.Hits, func(i, j int) bool { return out.Hits[i].When > out.Hits[j].When })
			out.Count = len(out.Hits)
			return out, nil
		},
	}
}

func snippetAround(s, q string, n int) string {
	i := strings.Index(strings.ToLower(s), strings.ToLower(q))
	if i < 0 {
		i = 0
	}
	a := max(0, i-n/2)
	b := min(len(s), i+len(q)+n/2)
	for a > 0 && s[a]&0xC0 == 0x80 {
		a--
	}
	for b < len(s) && s[b]&0xC0 == 0x80 {
		b++
	}
	return strings.ReplaceAll(s[a:b], "\n", " ")
}

// ---------- py ----------

type VenvRow struct {
	Name    string `json:"name"`
	Path    string `json:"path"`
	OK      bool   `json:"ok"`
	Version string `json:"python_version,omitempty"`
}
type PyLsOut struct {
	Venvs []VenvRow `json:"venvs"`
}
type PyRunOut struct {
	Venv   string   `json:"venv"`
	Exit   int      `json:"exit"`
	Stdout string   `json:"stdout"`
	Stderr string   `json:"stderr"`
	Handle string   `json:"handle"`
	DurMS  int64    `json:"dur_ms"`
	Env    []string `json:"env_passed"`
}

func venvPath(c *core.Ctx, name string) (string, *core.Err) {
	p, ok := c.Env.Cfg.Venvs[name]
	if !ok {
		return "", core.Ef("NOT_FOUND", "oo py ls lists known venvs; add one under [venvs] in config.toml", "unknown venv %q", name)
	}
	p = c.Env.Expand(p)
	if !exists(filepath.Join(p, "bin", "python")) {
		return "", core.Ef("DEPENDENCY_MISSING", "recreate it: python -m venv "+p, "venv %q has no bin/python at %s", name, p)
	}
	return p, nil
}

func pyCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"py", "ls"}, Tier: core.R, Summary: "Known python virtual environments", Out: PyLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := PyLsOut{Venvs: []VenvRow{}}
				for _, n := range sortedKeys(c.Env.Cfg.Venvs) {
					p := c.Env.Expand(c.Env.Cfg.Venvs[n])
					row := VenvRow{Name: n, Path: p}
					py := filepath.Join(p, "bin", "python")
					if exists(py) {
						r := core.Exec(core.ExecOpts{Name: py, Args: []string{"--version"}, Timeout: 10 * time.Second, Env: core.CleanEnv()})
						row.OK = r.Exit == 0
						row.Version = strings.TrimSpace(string(append(r.Stdout, r.Stderr...)))
					}
					out.Venvs = append(out.Venvs, row)
				}
				return out, nil
			},
		},
		{
			Path: []string{"py", "run"}, Tier: core.W, Summary: "Run a script or -c code in a venv with a clean environment (no PYTHONPATH leak)", Rest: true,
			Args:  []core.ArgSpec{{Name: "venv", Type: "string", Required: true}, {Name: "script", Type: "path", Desc: "script file or h: handle"}},
			Flags: []core.FlagSpec{{Name: "code", Short: "c", Type: "string", Desc: "inline code"}},
			Out:   PyRunOut{},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := venvPath(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				return map[string]any{"python": filepath.Join(p, "bin", "python"), "script": c.Arg(1), "inline": c.Str("code") != "", "args": c.Rest,
					"env": "clean: PATH, HOME, LANG, VIRTUAL_ENV only; PYTHONPATH never passed"}, nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				if s := c.Arg(1); s != "" {
					return c.Arg(0) + core.FileSHA(c.Env.Expand(s)), nil
				}
				return c.Arg(0) + c.Str("code"), nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := venvPath(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				args := []string{}
				if code := c.Str("code"); code != "" {
					args = append(args, "-c", code)
				} else if c.Arg(1) != "" {
					f, e := c.Env.ResolveFile(c.Arg(1))
					if e != nil {
						return nil, e
					}
					if !exists(f) {
						return nil, core.NotFound("script %s does not exist", c.Arg(1))
					}
					args = append(args, f)
				} else {
					return nil, core.Usage("py run needs a script or -c CODE")
				}
				args = append(args, c.Rest...)
				env := core.CleanEnv("VIRTUAL_ENV="+p, "PYTHONNOUSERSITE=1", "PYTHONDONTWRITEBYTECODE=1")
				for i, kv := range env {
					if strings.HasPrefix(kv, "PATH=") {
						env[i] = "PATH=" + filepath.Join(p, "bin") + ":" + strings.TrimPrefix(kv, "PATH=")
					}
				}
				r := core.Exec(core.ExecOpts{Name: filepath.Join(p, "bin", "python"), Args: args, Dir: c.Env.Cwd, Env: env, Timeout: timeout(c, 5*time.Minute)})
				if r.TimedOut {
					return nil, core.E("TIMEOUT", "script timed out", "raise --timeout")
				}
				keys := []string{}
				for _, kv := range env {
					keys = append(keys, strings.SplitN(kv, "=", 2)[0])
				}
				return PyRunOut{Venv: c.Arg(0), Exit: r.Exit, Stdout: string(r.Stdout), Stderr: string(r.Stderr), Handle: putHandle(c, append(r.Stdout, r.Stderr...)), DurMS: r.Dur.Milliseconds(), Env: keys}, nil
			},
		},
	}
}
