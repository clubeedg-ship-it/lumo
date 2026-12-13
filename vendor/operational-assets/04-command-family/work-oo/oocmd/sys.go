package oocmd

import (
	"crypto/tls"
	"fmt"
	"net"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"oo/core"
)

type UnitRow struct {
	Unit   string `json:"unit"`
	Scope  string `json:"scope"`
	Active string `json:"active"`
	Sub    string `json:"sub"`
	Desc   string `json:"description"`
}

type SvcLsOut struct {
	Units  []UnitRow `json:"units"`
	Count  int       `json:"count"`
	Failed int       `json:"failed"`
}

func listUnits(c *core.Ctx, scope string) ([]UnitRow, *core.Err) {
	sc, e := tool(c, "systemctl")
	if e != nil {
		return nil, e
	}
	args := []string{"list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain"}
	if scope == "user" {
		args = append([]string{"--user"}, args...)
	}
	r := run(c, sc, args, timeout(c, 20*time.Second))
	if r.TimedOut || (r.Exit != 0 && len(r.Stdout) == 0) {
		return nil, failFrom("systemctl list-units", r)
	}
	var out []UnitRow
	for _, ln := range bufLines(r.Stdout) {
		ln = strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(ln), "●"))
		f := strings.Fields(ln)
		if len(f) < 4 {
			continue
		}
		out = append(out, UnitRow{Unit: f[0], Scope: scope, Active: f[2], Sub: f[3], Desc: strings.Join(f[4:], " ")})
	}
	return out, nil
}

type unitProps map[string]string

func showUnit(c *core.Ctx, name string) (unitProps, string, *core.Err) {
	sc, e := tool(c, "systemctl")
	if e != nil {
		return nil, "", e
	}
	if !strings.Contains(name, ".") {
		name += ".service"
	}
	for _, scope := range []string{"user", "system"} {
		args := []string{"show", name, "--no-pager", "-p", "Id,LoadState,ActiveState,SubState,MainPID,MemoryCurrent,ActiveEnterTimestamp,Description,FragmentPath,UnitFileState,Result,NRestarts"}
		if scope == "user" {
			args = append([]string{"--user"}, args...)
		}
		r := run(c, sc, args, 15*time.Second)
		if r.Exit != 0 {
			continue
		}
		p := unitProps{}
		for _, ln := range bufLines(r.Stdout) {
			if i := strings.Index(ln, "="); i > 0 {
				p[ln[:i]] = ln[i+1:]
			}
		}
		if p["LoadState"] == "not-found" || p["LoadState"] == "" {
			continue
		}
		return p, scope, nil
	}
	return nil, "", core.NotFound("no systemd unit %q (user or system)", name)
}

func sysctl(c *core.Ctx, scope string, args ...string) (core.ExecResult, *core.Err) {
	sc, e := tool(c, "systemctl")
	if e != nil {
		return core.ExecResult{}, e
	}
	if scope == "user" {
		args = append([]string{"--user"}, args...)
	}
	return run(c, sc, args, timeout(c, 60*time.Second)), nil
}

var portRe = regexp.MustCompile(`:(\d+)$`)

// listenPorts finds TCP ports a pid listens on (own processes only).
func listenPorts(c *core.Ctx, pid string) []int {
	if pid == "" || pid == "0" {
		return nil
	}
	ss, ok := c.Env.Tool("ss")
	if !ok {
		return nil
	}
	r := run(c, ss, []string{"-ltnpH"}, 8*time.Second)
	var ports []int
	seen := map[int]bool{}
	for _, ln := range bufLines(r.Stdout) {
		if !strings.Contains(ln, "pid="+pid+",") && !strings.Contains(ln, "pid="+pid+")") {
			continue
		}
		f := strings.Fields(ln)
		if len(f) < 4 {
			continue
		}
		if m := portRe.FindStringSubmatch(f[3]); m != nil {
			n, _ := strconv.Atoi(m[1])
			if !seen[n] {
				seen[n] = true
				ports = append(ports, n)
			}
		}
	}
	return ports
}

type ProbeOut struct {
	Target    string   `json:"target"`
	OK        bool     `json:"ok"`
	Code      int      `json:"http_code"`
	LatencyMS int64    `json:"latency_ms"`
	TLS       *TLSInfo `json:"tls,omitempty"`
	Error     string   `json:"error,omitempty"`
}
type TLSInfo struct {
	Issuer   string `json:"issuer"`
	Expires  string `json:"expires"`
	DaysLeft int    `json:"days_left"`
}

func probeURL(url string, d time.Duration) ProbeOut {
	p := ProbeOut{Target: url}
	cl := &http.Client{Timeout: d, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{TLSClientConfig: &tls.Config{}}}
	start := time.Now()
	resp, err := cl.Get(url)
	p.LatencyMS = time.Since(start).Milliseconds()
	if err != nil {
		p.Error = err.Error()
		return p
	}
	defer resp.Body.Close()
	p.Code, p.OK = resp.StatusCode, resp.StatusCode < 500
	if resp.TLS != nil && len(resp.TLS.PeerCertificates) > 0 {
		cert := resp.TLS.PeerCertificates[0]
		p.TLS = &TLSInfo{Issuer: cert.Issuer.CommonName, Expires: cert.NotAfter.UTC().Format(time.RFC3339), DaysLeft: int(time.Until(cert.NotAfter).Hours() / 24)}
	}
	return p
}

type SvcShowOut struct {
	Unit      string    `json:"unit"`
	Kind      string    `json:"kind"`
	Scope     string    `json:"scope,omitempty"`
	Load      string    `json:"load,omitempty"`
	Active    string    `json:"active"`
	Sub       string    `json:"sub"`
	Since     string    `json:"since,omitempty"`
	PID       string    `json:"pid,omitempty"`
	MemoryMB  float64   `json:"memory_mb,omitempty"`
	Enabled   string    `json:"enabled,omitempty"`
	Restarts  string    `json:"restarts,omitempty"`
	Protected bool      `json:"protected"`
	Ports     []int     `json:"ports"`
	Probe     *ProbeOut `json:"probe,omitempty"`
	LogTail   string    `json:"log_tail"`
}

type SvcLogsOut struct {
	Unit  string   `json:"unit"`
	Lines []string `json:"lines"`
	Total int      `json:"total"`
}

type SvcActOut struct {
	Unit    string `json:"unit"`
	Action  string `json:"action"`
	Scope   string `json:"scope"`
	Active  string `json:"active_after"`
	Sub     string `json:"sub_after"`
	Healthy *bool  `json:"healthy,omitempty"`
	LogTail string `json:"log_tail,omitempty"`
}

func unitArg(name string) string {
	if !strings.Contains(name, ".") {
		return name + ".service"
	}
	return name
}

func logTail(c *core.Ctx, unit, scope string, n int, since, grep string) []string {
	jc, ok := c.Env.Tool("journalctl")
	if !ok {
		return nil
	}
	args := []string{"-u", unit, "--no-pager", "-o", "short-iso", "-n", strconv.Itoa(n)}
	if scope == "user" {
		args = append([]string{"--user"}, args...)
	}
	if since != "" {
		args = append(args, "--since", since)
	}
	if grep != "" {
		args = append(args, "--grep", grep)
	}
	r := run(c, jc, args, 20*time.Second)
	return bufLines(r.Stdout)
}

func svcCmds() []*core.Cmd {
	act := func(verb string, summary string, wait bool) *core.Cmd {
		cmd := &core.Cmd{
			Path: []string{"svc", verb}, Summary: summary, Needs: []string{"systemctl"}, Tier: core.W,
			Args: []core.ArgSpec{{Name: "unit", Type: "string", Required: true, Desc: "systemd unit name"}},
			TierFn: func(c *core.Ctx) core.Tier {
				if c.Env.IsProtected(c.Arg(0)) {
					return core.D
				}
				return core.W
			},
			Out: SvcActOut{},
			Touches: func(c *core.Ctx) []string {
				p, scope, err := showUnit(c, c.Arg(0))
				if err != nil || scope != "user" {
					return nil
				}
				if fp := p["FragmentPath"]; fp != "" && strings.HasPrefix(fp, c.Env.Home) {
					return []string{fp}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, scope, err := showUnit(c, c.Arg(0))
				if err != nil {
					return "", err
				}
				return scope + "|" + p["ActiveState"] + "|" + p["SubState"] + "|" + p["UnitFileState"], nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, scope, err := showUnit(c, c.Arg(0))
				if err != nil {
					return nil, err
				}
				return map[string]any{"would_run": fmt.Sprintf("systemctl%s %s %s", map[bool]string{true: " --user", false: ""}[scope == "user"], verb, unitArg(c.Arg(0))),
					"current": p["ActiveState"] + "/" + p["SubState"], "protected": c.Env.IsProtected(c.Arg(0)), "scope": scope}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				u := unitArg(c.Arg(0))
				_, scope, err := showUnit(c, u)
				if err != nil {
					return nil, err
				}
				if scope == "system" {
					return nil, core.E("UNSUPPORTED", "system-scope units need root; oo only changes user units", "ask a person to run: sudo systemctl "+verb+" "+u)
				}
				r, e := sysctl(c, scope, verb, u)
				if e != nil {
					return nil, e
				}
				if r.Exit != 0 {
					return nil, failFrom("systemctl "+verb, r)
				}
				out := SvcActOut{Unit: u, Action: verb, Scope: scope}
				if wait && c.Bool("wait-healthy") {
					deadline := time.Now().Add(c.Dur("wait-timeout"))
					healthy := false
					for time.Now().Before(deadline) {
						p, _, _ := showUnit(c, u)
						if p["ActiveState"] == "active" && p["SubState"] == "running" {
							healthy = true
							break
						}
						if p["ActiveState"] == "failed" {
							break
						}
						time.Sleep(500 * time.Millisecond)
					}
					out.Healthy = &healthy
					if !healthy {
						p, _, _ := showUnit(c, u)
						return nil, &core.Err{Code: "FAILED", Reason: fmt.Sprintf("%s did not become healthy (%s/%s)", u, p["ActiveState"], p["SubState"]),
							Fix: "see detail.log_tail", Detail: map[string]any{"log_tail": strings.Join(logTail(c, u, scope, 30, "", ""), "\n")}}
					}
				}
				p, _, _ := showUnit(c, u)
				out.Active, out.Sub = p["ActiveState"], p["SubState"]
				if out.Active == "failed" {
					out.LogTail = strings.Join(logTail(c, u, scope, 20, "", ""), "\n")
				}
				return out, nil
			},
		}
		if wait {
			cmd.Flags = []core.FlagSpec{
				{Name: "wait-healthy", Type: "bool", Desc: "wait until the unit is active/running; returns logs on failure"},
				{Name: "wait-timeout", Type: "duration", Desc: "how long to wait for health", Default: "60s"},
			}
		}
		return cmd
	}
	cmds := []*core.Cmd{
		{
			Path: []string{"svc", "ls"}, Tier: core.R, Summary: "List services (user and system scope)", Needs: []string{"systemctl"},
			Flags: []core.FlagSpec{
				{Name: "state", Type: "string", Desc: "filter by state", Enum: []string{"failed", "active", "all"}, Default: "all"},
				{Name: "match", Type: "string", Desc: "regular expression on unit name or description"},
			},
			Out: SvcLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				re, e := compile(c.Str("match"))
				if e != nil {
					return nil, e
				}
				var all []UnitRow
				for _, sc := range []string{"user", "system"} {
					rows, err := listUnits(c, sc)
					if err != nil {
						if sc == "user" {
							return nil, err
						}
						continue
					}
					all = append(all, rows...)
				}
				out := SvcLsOut{Units: []UnitRow{}}
				for _, u := range all {
					if st := c.Str("state"); st == "failed" && u.Active != "failed" || st == "active" && u.Active != "active" {
						continue
					}
					if re != nil && !re.MatchString(u.Unit+" "+u.Desc) {
						continue
					}
					if u.Active == "failed" {
						out.Failed++
					}
					out.Units = append(out.Units, u)
				}
				out.Count = len(out.Units)
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				if o, ok := d.(SvcLsOut); ok && o.Failed > 0 {
					return []string{"oo svc ls --state failed", "oo svc show <unit>"}
				}
				return nil
			},
		},
		{
			Path: []string{"svc", "show"}, Tier: core.R, Summary: "State, since, pid, memory, ports, probe and log tail of a unit or container", Needs: []string{"systemctl"},
			Args:  []core.ArgSpec{{Name: "unit", Type: "string", Required: true, Desc: "unit or container name"}},
			Flags: []core.FlagSpec{{Name: "lines", Type: "int", Desc: "log lines", Default: "30"}},
			Out:   SvcShowOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, scope, err := showUnit(c, c.Arg(0))
				if err != nil {
					if dk, ok := c.Env.Tool("docker"); ok {
						r := run(c, dk, []string{"inspect", "--format", "{{.State.Status}}|{{.State.StartedAt}}|{{.State.Pid}}|{{.Name}}", c.Arg(0)}, 15*time.Second)
						if r.Exit == 0 {
							f := strings.Split(strings.TrimSpace(string(r.Stdout)), "|")
							lg := run(c, dk, []string{"logs", "--tail", strconv.Itoa(c.Int("lines")), c.Arg(0)}, 15*time.Second)
							st := f[0]
							out := SvcShowOut{Unit: strings.TrimPrefix(f[3], "/"), Kind: "container", Active: st, Sub: st, Since: f[1], PID: f[2], Ports: []int{},
								LogTail: tail(append(lg.Stdout, lg.Stderr...), c.Int("lines"))}
							return out, nil
						}
					}
					return nil, err
				}
				out := SvcShowOut{Unit: p["Id"], Kind: "unit", Scope: scope, Load: p["LoadState"], Active: p["ActiveState"], Sub: p["SubState"],
					Since: p["ActiveEnterTimestamp"], PID: p["MainPID"], Enabled: p["UnitFileState"], Restarts: p["NRestarts"], Protected: c.Env.IsProtected(c.Arg(0)), Ports: []int{}}
				if m, e := strconv.ParseFloat(p["MemoryCurrent"], 64); e == nil {
					out.MemoryMB = float64(int(m/1048576*10)) / 10
				}
				if ports := listenPorts(c, p["MainPID"]); len(ports) > 0 {
					out.Ports = ports
					pr := probeURL(fmt.Sprintf("http://127.0.0.1:%d/", ports[0]), 3*time.Second)
					out.Probe = &pr
				}
				out.LogTail = strings.Join(logTail(c, p["Id"], scope, c.Int("lines"), "", ""), "\n")
				return out, nil
			},
		},
		{
			Path: []string{"svc", "logs"}, Tier: core.R, Summary: "Journal lines of a unit", Needs: []string{"journalctl"},
			Args: []core.ArgSpec{{Name: "unit", Type: "string", Required: true}},
			Flags: []core.FlagSpec{
				{Name: "since", Type: "string", Desc: "e.g. 1h, 2d or a timestamp", Default: "1h"},
				{Name: "grep", Type: "string", Desc: "regular expression filter"},
				{Name: "lines", Type: "int", Desc: "max lines (newest)", Default: "100"},
			},
			Out: SvcLogsOut{},
			Run: func(c *core.Ctx) (any, error) {
				_, scope, err := showUnit(c, c.Arg(0))
				if err != nil {
					return nil, err
				}
				since := c.Str("since")
				if d, e := core.ParseDuration(since); e == nil {
					since = time.Now().Add(-d).Format("2006-01-02 15:04:05")
				}
				ls := logTail(c, unitArg(c.Arg(0)), scope, c.Int("lines"), since, c.Str("grep"))
				return SvcLogsOut{Unit: unitArg(c.Arg(0)), Lines: append([]string{}, ls...), Total: len(ls)}, nil
			},
		},
		{
			Path: []string{"svc", "probe"}, Tier: core.R, Summary: "HTTP code, latency and TLS of a unit's listening port or a URL",
			Args: []core.ArgSpec{{Name: "target", Type: "string", Required: true, Desc: "unit name or http(s) URL"}},
			Out:  ProbeOut{},
			Run: func(c *core.Ctx) (any, error) {
				t := c.Arg(0)
				if strings.HasPrefix(t, "http://") || strings.HasPrefix(t, "https://") {
					return probeURL(t, timeout(c, 10*time.Second)), nil
				}
				p, _, err := showUnit(c, t)
				if err != nil {
					return nil, err
				}
				ports := listenPorts(c, p["MainPID"])
				if len(ports) == 0 {
					return nil, core.E("NOT_FOUND", unitArg(t)+" has no listening TCP port (own processes only)", "pass a URL instead")
				}
				return probeURL(fmt.Sprintf("http://127.0.0.1:%d/", ports[0]), timeout(c, 10*time.Second)), nil
			},
		},
		act("restart", "Restart a unit (D for protected units such as the Hermes gateway)", true),
		act("start", "Start a unit (D for protected units)", false),
		act("stop", "Stop a unit (D for protected units)", false),
		act("enable", "Enable a unit (D for protected units)", false),
		act("disable", "Disable a unit (D for protected units)", false),
	}
	return cmds
}

// ---------- hosts ----------

type HostRow struct {
	Name      string `json:"name"`
	Kind      string `json:"kind"`
	State     string `json:"state"` // up | asleep | mullvad | tailnet-down | auth | unknown
	Reason    string `json:"reason"`
	LatencyMS int64  `json:"latency_ms"`
	Route     string `json:"route,omitempty"`
}

type tsPeer struct {
	Online bool
	Seen   string
}

func tailscalePeers(c *core.Ctx) (map[string]tsPeer, bool) {
	ts, ok := c.Env.Tool("tailscale")
	if !ok {
		return nil, false
	}
	r := run(c, ts, []string{"status", "--json"}, 8*time.Second)
	if r.Exit != 0 {
		return nil, false
	}
	var st struct {
		Peer map[string]struct {
			HostName string
			Online   bool
			LastSeen string
		}
	}
	if err := jsonUnmarshal(r.Stdout, &st); err != nil {
		return nil, false
	}
	out := map[string]tsPeer{}
	for _, p := range st.Peer {
		out[strings.ToLower(p.HostName)] = tsPeer{Online: p.Online, Seen: p.LastSeen}
	}
	return out, true
}

func pingHost(c *core.Ctx, name string, h core.Host, peers map[string]tsPeer, havePeers bool) HostRow {
	row := HostRow{Name: name, Kind: h.Kind}
	if h.Kind == "local" || h.Kind == "" {
		row.State, row.Reason = "up", "this machine"
		return row
	}
	start := time.Now()
	probeOK := true
	var dialErr error
	if h.Addr != "" {
		conn, err := net.DialTimeout("tcp", h.Addr, 3*time.Second)
		if err != nil {
			probeOK, dialErr = false, err
		} else {
			conn.Close()
		}
	}
	if !probeOK {
		row.LatencyMS = time.Since(start).Milliseconds()
		peer, known := peers[strings.ToLower(h.Peer)]
		msg := dialErr.Error()
		switch {
		case strings.Contains(msg, "refused"):
			row.State, row.Reason = "asleep", fmt.Sprintf("nothing listens on %s (connection refused): host asleep, offline or its tunnel is not running", h.Addr)
		case havePeers && known && !peer.Online:
			row.State, row.Reason = "tailnet-down", fmt.Sprintf("tailscale shows %s offline (last seen %s)", h.Peer, peer.Seen)
		case havePeers && known && peer.Online:
			row.State, row.Reason = "mullvad", fmt.Sprintf("tailnet shows %s online but %s times out: a VPN (Mullvad) or firewall is probably filtering the port", h.Peer, h.Addr)
		default:
			row.State, row.Reason = "tailnet-down", fmt.Sprintf("%s unreachable: %s", h.Addr, msg)
		}
		return row
	}
	ssh, ok := c.Env.Tool("ssh")
	if !ok {
		row.State, row.Reason = "unknown", "ssh not installed"
		return row
	}
	for _, alias := range append([]string{h.SSH}, h.Via...) {
		r := run(c, ssh, []string{"-o", "BatchMode=yes", "-o", "ConnectTimeout=6", alias, "true"}, 15*time.Second)
		row.LatencyMS = time.Since(start).Milliseconds()
		if r.Exit == 0 {
			row.State, row.Reason, row.Route = "up", "ssh ok", alias
			return row
		}
		se := string(r.Stderr)
		if strings.Contains(se, "Permission denied") || strings.Contains(se, "Host key verification failed") {
			row.State, row.Reason, row.Route = "auth", "ssh reached the host but authentication failed: "+firstLine(se), alias
			return row
		}
		row.Reason = firstLine(se)
	}
	row.State = "asleep"
	if row.Reason == "" {
		row.Reason = "ssh did not answer"
	}
	return row
}

func firstLine(s string) string {
	s = strings.TrimSpace(s)
	if i := strings.Index(s, "\n"); i >= 0 {
		return s[:i]
	}
	return s
}

func allHosts(c *core.Ctx) []HostRow {
	peers, have := tailscalePeers(c)
	names := sortedKeys(c.Env.Cfg.Hosts)
	rows := make([]HostRow, len(names))
	done := make(chan int, len(names))
	for i, n := range names {
		go func(i int, n string) {
			rows[i] = pingHost(c, n, c.Env.Cfg.Hosts[n], peers, have)
			done <- i
		}(i, n)
	}
	for range names {
		<-done
	}
	return rows
}

type HostLsOut struct {
	Hosts []HostRow `json:"hosts"`
}

type HostRunOut struct {
	Host    string `json:"host"`
	Command string `json:"command"`
	Exit    int    `json:"exit"`
	Stdout  string `json:"stdout"`
	Stderr  string `json:"stderr"`
	Handle  string `json:"handle,omitempty"`
	Route   string `json:"route,omitempty"`
	DurMS   int64  `json:"dur_ms"`
	Capped  bool   `json:"capped"`
}

func hostOf(c *core.Ctx, name string) (core.Host, *core.Err) {
	h, ok := c.Env.Cfg.Hosts[name]
	if !ok {
		return h, core.Ef("NOT_FOUND", "known hosts: "+strings.Join(sortedKeys(c.Env.Cfg.Hosts), ", "), "unknown host %q", name)
	}
	return h, nil
}

// remote runs a shell command line on a host (or locally) with fallback routes.
func remote(c *core.Ctx, host string, h core.Host, cmdline string, d time.Duration) (core.ExecResult, string, *core.Err) {
	if h.Kind == "local" || h.Kind == "" {
		sh, _ := c.Env.Tool("bash")
		if sh == "" {
			sh = "/bin/sh"
		}
		return core.Exec(core.ExecOpts{Name: sh, Args: []string{"-c", cmdline}, Timeout: d, Env: core.CleanEnv()}), "local", nil
	}
	ssh, e := tool(c, "ssh")
	if e != nil {
		return core.ExecResult{}, "", e
	}
	var last core.ExecResult
	for _, alias := range append([]string{h.SSH}, h.Via...) {
		r := core.Exec(core.ExecOpts{Name: ssh, Args: []string{"-o", "BatchMode=yes", "-o", "ConnectTimeout=8", alias, cmdline}, Timeout: d, Env: core.CleanEnv()})
		last = r
		if r.Exit != 255 {
			return r, alias, nil
		}
	}
	se := firstLine(string(last.Stderr))
	peers, have := tailscalePeers(c)
	row := pingHost(c, host, h, peers, have)
	return last, "", &core.Err{Code: "HOST_UNREACHABLE", Reason: fmt.Sprintf("%s is %s: %s (ssh: %s)", host, row.State, row.Reason, se), Fix: hostFix(row.State)}
}

func hostFix(state string) string {
	switch state {
	case "asleep":
		return "wake the host or start its tunnel, then retry; `oo host ping <host>` re-checks"
	case "mullvad":
		return "turn Mullvad off on the target, or retry with the direct route (--via alias)"
	case "tailnet-down":
		return "bring the host back onto the tailnet (tailscale up), then retry"
	case "auth":
		return "check the ssh key for this host in ~/.ssh/config"
	}
	return "run `oo host ping <host>`"
}

func hostCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"host", "ls"}, Tier: core.R, Summary: "Hosts from config.toml and their reachability",
			Out: HostLsOut{},
			Run: func(c *core.Ctx) (any, error) { return HostLsOut{Hosts: allHosts(c)}, nil },
		},
		{
			Path: []string{"host", "ping"}, Tier: core.R, Summary: "Reachability of one host: up | asleep | mullvad | tailnet-down | auth",
			Args: []core.ArgSpec{{Name: "host", Type: "string", Required: true}},
			Out:  HostRow{},
			Run: func(c *core.Ctx) (any, error) {
				h, e := hostOf(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				peers, have := tailscalePeers(c)
				row := pingHost(c, c.Arg(0), h, peers, have)
				if row.State != "up" {
					return nil, &core.Err{Code: "HOST_UNREACHABLE", Reason: c.Arg(0) + " is " + row.State + ": " + row.Reason, Fix: hostFix(row.State), Detail: row}
				}
				return row, nil
			},
		},
		{
			Path: []string{"host", "run"}, Tier: core.W, Summary: "Run a command on a host: capped stdout, handle and exit code", Rest: true, HostAware: false,
			Args:  []core.ArgSpec{{Name: "host", Type: "string", Required: true}},
			Flags: []core.FlagSpec{{Name: "cwd", Type: "string", Desc: "working directory on the host"}},
			Out:   HostRunOut{},
			Preview: func(c *core.Ctx) (any, error) {
				h, e := hostOf(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				return map[string]any{"host": c.Arg(0), "kind": h.Kind, "would_run": joinQuoted(c.Rest), "cwd": c.Str("cwd")}, nil
			},
			Precond: func(c *core.Ctx) (string, error) { return c.Arg(0) + "|" + joinQuoted(c.Rest), nil },
			Run: func(c *core.Ctx) (any, error) {
				if len(c.Rest) == 0 {
					return nil, core.Usage("host run needs `-- CMD…`")
				}
				h, e := hostOf(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				line := joinQuoted(c.Rest)
				if d := c.Str("cwd"); d != "" {
					line = "cd " + shellQuote(d) + " && " + line
				}
				r, route, e := remote(c, c.Arg(0), h, line, timeout(c, 60*time.Second))
				if e != nil {
					return nil, e
				}
				if r.TimedOut {
					return nil, core.E("TIMEOUT", fmt.Sprintf("%s did not finish in %s", c.Arg(0), timeout(c, 60*time.Second)), "raise --timeout")
				}
				all := append(append([]byte{}, r.Stdout...), r.Stderr...)
				return HostRunOut{Host: c.Arg(0), Command: joinQuoted(c.Rest), Exit: r.Exit, Stdout: string(r.Stdout), Stderr: string(r.Stderr),
					Handle: putHandle(c, all), Route: route, DurMS: r.Dur.Milliseconds(), Capped: r.Cut}, nil
			},
		},
		{
			Path: []string{"host", "copy"}, Tier: core.W, Summary: "Copy files between hosts with rsync; tier D with --delete",
			Needs: []string{"rsync"},
			Args:  []core.ArgSpec{{Name: "src", Type: "string", Required: true, Desc: "[host:]path"}, {Name: "dst", Type: "string", Required: true, Desc: "[host:]path"}},
			Flags: []core.FlagSpec{{Name: "delete", Type: "bool", Desc: "delete files at the destination that are not in the source (tier D)"}},
			TierFn: func(c *core.Ctx) core.Tier {
				if c.Bool("delete") {
					return core.D
				}
				return core.W
			},
			Out: HostCopyOut{},
			Touches: func(c *core.Ctx) []string {
				if _, p := splitHostPath(c, c.Arg(1)); p != "" && !isRemote(c, c.Arg(1)) {
					return []string{p}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				if !isRemote(c, c.Arg(0)) {
					_, p := splitHostPath(c, c.Arg(0))
					return core.TreeState(p), nil
				}
				return c.Arg(0), nil
			},
			Preview: func(c *core.Ctx) (any, error) { return rsyncCopy(c, true) },
			Run:     func(c *core.Ctx) (any, error) { return rsyncCopy(c, false) },
		},
		{
			Path: []string{"host", "sync"}, Tier: core.W, Summary: "rsync changed files to a host, then run a command there", Rest: true, Needs: []string{"rsync"},
			Args: []core.ArgSpec{{Name: "dir", Type: "path", Required: true}, {Name: "target", Type: "string", Required: true, Desc: "host:dir"}},
			Out:  HostSyncOut{},
			Preview: func(c *core.Ctx) (any, error) {
				return rsyncSync(c, true)
			},
			Precond: func(c *core.Ctx) (string, error) { return core.TreeState(c.Env.Expand(c.Arg(0))), nil },
			Run:     func(c *core.Ctx) (any, error) { return rsyncSync(c, false) },
		},
		{
			Path: []string{"web", "fetch"}, Tier: core.R, Summary: "Fetch a URL (text, html or screenshot); --via mac uses the Mac for blocked sites",
			Args: []core.ArgSpec{{Name: "url", Type: "string", Required: true}},
			Flags: []core.FlagSpec{
				{Name: "via", Type: "string", Desc: "fetch from another host (e.g. mac)"},
				{Name: "text", Type: "bool", Desc: "readable text (default)"},
				{Name: "html", Type: "bool", Desc: "raw html"},
				{Name: "shot", Type: "bool", Desc: "screenshot handle"},
			},
			Out: WebFetchOut{},
			Run: webFetch,
		},
	}
}

func isRemote(c *core.Ctx, s string) bool {
	h, _ := splitHostPath(c, s)
	return h != ""
}

// splitHostPath understands host:path where host is a configured host name.
func splitHostPath(c *core.Ctx, s string) (string, string) {
	if i := strings.Index(s, ":"); i > 0 && !strings.Contains(s[:i], "/") {
		if _, ok := c.Env.Cfg.Hosts[s[:i]]; ok {
			return s[:i], s[i+1:]
		}
	}
	return "", c.Env.Expand(s)
}

type HostCopyOut struct {
	Src     string   `json:"src"`
	Dst     string   `json:"dst"`
	Delete  bool     `json:"delete"`
	Changes []string `json:"changes"`
	Count   int      `json:"count"`
	DryRun  bool     `json:"dry_run"`
}

type HostSyncOut struct {
	Target  string      `json:"target"`
	Changes []string    `json:"changes"`
	Count   int         `json:"count"`
	Ran     *HostRunOut `json:"ran,omitempty"`
}

func rsyncEndpoint(c *core.Ctx, s string) (string, *core.Err) {
	h, p := splitHostPath(c, s)
	if h == "" {
		return p, nil
	}
	cfg := c.Env.Cfg.Hosts[h]
	if cfg.Kind == "local" {
		return p, nil
	}
	return cfg.SSH + ":" + p, nil
}

func rsyncCopy(c *core.Ctx, dry bool) (any, error) {
	rs, e := tool(c, "rsync")
	if e != nil {
		return nil, e
	}
	src, e := rsyncEndpoint(c, c.Arg(0))
	if e != nil {
		return nil, e
	}
	dst, e := rsyncEndpoint(c, c.Arg(1))
	if e != nil {
		return nil, e
	}
	args := []string{"-a", "--itemize-changes", "-e", "ssh -o BatchMode=yes -o ConnectTimeout=8"}
	if c.Bool("delete") {
		args = append(args, "--delete")
	}
	if dry {
		args = append(args, "--dry-run")
	}
	args = append(args, src, dst)
	r := run(c, rs, args, timeout(c, 5*time.Minute))
	if r.TimedOut {
		return nil, core.E("TIMEOUT", "rsync timed out", "raise --timeout")
	}
	if r.Exit != 0 {
		if r.Exit == 255 || strings.Contains(string(r.Stderr), "ssh:") {
			return nil, core.E("HOST_UNREACHABLE", firstLine(string(r.Stderr)), "run `oo host ping <host>`")
		}
		return nil, failFrom("rsync", r)
	}
	ch := bufLines(r.Stdout)
	return HostCopyOut{Src: c.Arg(0), Dst: c.Arg(1), Delete: c.Bool("delete"), Changes: append([]string{}, ch...), Count: len(ch), DryRun: dry}, nil
}

func rsyncSync(c *core.Ctx, dry bool) (any, error) {
	rs, e := tool(c, "rsync")
	if e != nil {
		return nil, e
	}
	hostName, p := splitHostPath(c, c.Arg(1))
	if hostName == "" {
		return nil, core.Usage("target must be host:dir with a configured host")
	}
	h := c.Env.Cfg.Hosts[hostName]
	src := strings.TrimSuffix(c.Env.Expand(c.Arg(0)), "/") + "/"
	dst := p
	if h.Kind != "local" {
		dst = h.SSH + ":" + p
	}
	args := []string{"-a", "--itemize-changes", "--exclude=.git", "--exclude=node_modules", "--exclude=.venv", "-e", "ssh -o BatchMode=yes -o ConnectTimeout=8"}
	if dry {
		args = append(args, "--dry-run")
	}
	r := run(c, rs, append(args, src, dst), timeout(c, 5*time.Minute))
	if r.TimedOut {
		return nil, core.E("TIMEOUT", "rsync timed out", "raise --timeout")
	}
	if r.Exit != 0 {
		return nil, failFrom("rsync", r)
	}
	ch := bufLines(r.Stdout)
	out := HostSyncOut{Target: c.Arg(1), Changes: append([]string{}, ch...), Count: len(ch)}
	if !dry && len(c.Rest) > 0 {
		rr, route, e := remote(c, hostName, h, "cd "+shellQuote(p)+" && "+joinQuoted(c.Rest), timeout(c, 60*time.Second))
		if e != nil {
			return nil, e
		}
		out.Ran = &HostRunOut{Host: hostName, Command: joinQuoted(c.Rest), Exit: rr.Exit, Stdout: string(rr.Stdout), Stderr: string(rr.Stderr), Route: route, DurMS: rr.Dur.Milliseconds()}
		out.Ran.Handle = putHandle(c, append(rr.Stdout, rr.Stderr...))
	}
	return out, nil
}

type WebFetchOut struct {
	URL    string `json:"url"`
	Via    string `json:"via"`
	Code   int    `json:"http_code"`
	Kind   string `json:"kind"`
	Title  string `json:"title,omitempty"`
	Text   string `json:"text,omitempty"`
	Handle string `json:"handle"`
	Bytes  int    `json:"bytes"`
}

var _ = os.Getenv
