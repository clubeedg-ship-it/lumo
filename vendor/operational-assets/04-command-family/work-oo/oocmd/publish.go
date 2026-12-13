package oocmd

import (
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"oo/core"
)

var nameRe = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$`)

func hostsFile(c *core.Ctx) string {
	if v := c.Env.Getenv("OO_OOPUO_HOSTS"); v != "" {
		return v
	}
	return filepath.Join(c.Env.Home, "srv", "oopuo", "hosts.json")
}

type PublishRow struct {
	Name     string `json:"name"`
	URL      string `json:"url"`
	Kind     string `json:"kind"` // static | service
	Target   string `json:"target"`
	Exposure string `json:"exposure"` // public (oopuo is a public Cloudflare tunnel)
	Noindex  bool   `json:"noindex"`
	Health   int    `json:"health_code"`
	Note     string `json:"health_note,omitempty"`
}

var lsLine = regexp.MustCompile(`^https://([a-z0-9.-]+?)\.oopuo\.nl/\s+(static|service):\s+(\S+)(\s+noindex)?`)

func publishList(c *core.Ctx, probe bool) ([]PublishRow, *core.Err) {
	op, e := tool(c, "oopuo")
	if e != nil {
		return nil, e
	}
	r := run(c, op, []string{"ls"}, timeout(c, 30*time.Second))
	if r.TimedOut || r.Exit != 0 {
		return nil, failFrom("oopuo ls", r)
	}
	var rows []PublishRow
	for _, ln := range bufLines(r.Stdout) {
		m := lsLine.FindStringSubmatch(strings.TrimSpace(ln))
		if m == nil {
			continue
		}
		rows = append(rows, PublishRow{Name: m[1], URL: "https://" + m[1] + ".oopuo.nl/", Kind: m[2], Target: m[3], Exposure: "public", Noindex: m[4] != ""})
	}
	if probe && c.Env.Getenv("OO_PROBE") != "off" {
		var wg sync.WaitGroup
		sem := make(chan struct{}, 6)
		for i := range rows {
			wg.Add(1)
			go func(i int) {
				defer wg.Done()
				sem <- struct{}{}
				defer func() { <-sem }()
				p := probeURL(rows[i].URL, 5*time.Second)
				rows[i].Health = p.Code
				switch {
				case p.Error != "":
					rows[i].Note = truncRunes(p.Error, 80)
				case p.Code == 401:
					rows[i].Note = "behind basic auth"
				case p.Code >= 500:
					rows[i].Note = "origin error"
				}
			}(i)
		}
		wg.Wait()
	}
	return rows, nil
}

type PublishLsOut struct {
	Sites []PublishRow `json:"sites"`
	Count int          `json:"count"`
	Down  int          `json:"unhealthy"`
}

type hostEntry struct {
	Dir     string `json:"dir"`
	Kind    string `json:"kind"`
	Noindex bool   `json:"noindex"`
	Service string `json:"service"`
}

func readHosts(path string) (map[string]hostEntry, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	m := map[string]hostEntry{}
	return m, json.Unmarshal(b, &m)
}

type PublishAddOut struct {
	Name     string `json:"name"`
	URL      string `json:"url"`
	Target   string `json:"target"`
	Previous string `json:"previous_target"`
	Snapshot string `json:"snapshot_of_previous"`
	Output   string `json:"oopuo_output"`
}

type PublishCheckOut struct {
	Name    string            `json:"name"`
	URL     string            `json:"url"`
	DNS     []string          `json:"dns"`
	DNSOK   bool              `json:"dns_ok"`
	TLS     *TLSInfo          `json:"tls,omitempty"`
	Code    int               `json:"http_code"`
	Headers map[string]string `json:"headers"`
	Robots  string            `json:"robots"`
	Issues  []string          `json:"issues"`
	OK      bool              `json:"ok"`
}

type PublishRmOut struct {
	Name     string `json:"name"`
	Snapshot string `json:"snapshot"`
	Output   string `json:"oopuo_output"`
}

func hostKey(name string) string { return name + ".oopuo.nl" }

func targetOf(e hostEntry) string {
	if e.Kind == "static" {
		return "dir:" + e.Dir
	}
	return "service:" + e.Service
}

func snapHosts(c *core.Ctx, name, why string) (string, *core.Err) {
	hf := hostsFile(c)
	if !exists(hf) {
		return "", nil
	}
	m, err := c.Env.CreateSnap([]string{hf}, "publish:"+name+":"+why, c.Cmd.Name())
	if err != nil {
		if ee, ok := err.(*core.Err); ok {
			return "", ee
		}
		return "", core.E("IO", err.Error(), "")
	}
	return m.ID, nil
}

func addArgs(c *core.Ctx, name string) ([]string, string, *core.Err) {
	if !nameRe.MatchString(name) {
		return nil, "", core.Usage("name must be lowercase letters, digits and dashes")
	}
	if c.Has("tailnet") {
		return nil, "", core.NotImplemented("--tailnet publishing", "use the public tunnel (oopuo) for now; tailnet-only serving is not wired")
	}
	if a := c.Str("auth"); a != "" && a != "none" {
		return nil, "", core.NotImplemented("--auth "+a, "device-gated publishing (ce-gate) is not wired into oo publish yet")
	}
	dir, port := c.Str("dir"), c.Int("port")
	if (dir == "") == (port == 0) {
		return nil, "", core.Usage("give exactly one of --dir PATH or --port N")
	}
	args := []string{"add", name}
	var target string
	if dir != "" {
		d := c.Env.Expand(dir)
		st, err := os.Stat(d)
		if err != nil || !st.IsDir() {
			return nil, "", core.NotFound("--dir %s is not a directory", dir)
		}
		args = append(args, "--dir", d)
		target = "dir:" + d
	} else {
		if port < 1 || port > 65535 {
			return nil, "", core.Usage("--port out of range")
		}
		args = append(args, "--port", strconv.Itoa(port))
		target = "service:" + fmt.Sprintf("http://127.0.0.1:%d", port)
	}
	if c.Bool("noindex") {
		args = append(args, "--noindex")
	}
	return args, target, nil
}

func publishCmds() []*core.Cmd {
	nameArg := core.ArgSpec{Name: "name", Type: "string", Required: true, Desc: "subdomain label, e.g. demo for demo.oopuo.nl"}
	return []*core.Cmd{
		{
			Path: []string{"publish", "ls"}, Tier: core.R, Summary: "Published sites: name, target, exposure, health", Needs: []string{"oopuo"}, Out: PublishLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				rows, e := publishList(c, true)
				if e != nil {
					return nil, e
				}
				out := PublishLsOut{Sites: rows, Count: len(rows)}
				for _, r := range rows {
					if r.Health == 0 || r.Health >= 500 {
						out.Down++
					}
				}
				if out.Sites == nil {
					out.Sites = []PublishRow{}
				}
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"oo publish check <name>"} },
		},
		{
			Path: []string{"publish", "add"}, Tier: core.S, Summary: "Publish a folder or local port at <name>.oopuo.nl through the shared tunnel (snapshot of the previous target is kept)", Needs: []string{"oopuo"},
			Args: []core.ArgSpec{nameArg},
			Flags: []core.FlagSpec{
				{Name: "dir", Type: "path", Desc: "static folder"}, {Name: "port", Type: "int", Desc: "local service port"},
				{Name: "public", Type: "bool", Desc: "public via the Cloudflare tunnel (the only mode that exists)"},
				{Name: "tailnet", Type: "bool", Desc: "tailnet-only (not implemented)"},
				{Name: "noindex", Type: "bool", Desc: "send X-Robots-Tag noindex"},
				{Name: "auth", Type: "string", Enum: []string{"none", "device"}, Desc: "access gate (device is not implemented)"},
			},
			Out: PublishAddOut{},
			Precond: func(c *core.Ctx) (string, error) {
				m, _ := readHosts(hostsFile(c))
				s := jsonCompact(m[hostKey(c.Arg(0))])
				if d := c.Str("dir"); d != "" {
					s += core.TreeState(c.Env.Expand(d))
				}
				return s, nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				_, target, e := addArgs(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				m, _ := readHosts(hostsFile(c))
				prev := "(new name)"
				if ent, ok := m[hostKey(c.Arg(0))]; ok {
					prev = targetOf(ent)
				}
				return map[string]any{"url": "https://" + hostKey(c.Arg(0)) + "/", "target": target, "previous_target": prev, "exposure": "public",
					"note": "the previous target is snapshotted so `oo publish rollback` can restore it"}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				args, target, e := addArgs(c, c.Arg(0))
				if e != nil {
					return nil, e
				}
				op, e := tool(c, "oopuo")
				if e != nil {
					return nil, e
				}
				m, _ := readHosts(hostsFile(c))
				prev := ""
				if ent, ok := m[hostKey(c.Arg(0))]; ok {
					prev = targetOf(ent)
					args = append(args, "--replace")
				}
				snap, e := snapHosts(c, c.Arg(0), "prev")
				if e != nil {
					return nil, e
				}
				r := run(c, op, args, timeout(c, 2*time.Minute))
				if r.TimedOut {
					return nil, core.E("TIMEOUT", "oopuo add timed out", "run `oo publish check "+c.Arg(0)+"`")
				}
				if r.Exit != 0 {
					return nil, failFrom("oopuo add", r)
				}
				return PublishAddOut{Name: c.Arg(0), URL: "https://" + hostKey(c.Arg(0)) + "/", Target: target, Previous: prev, Snapshot: snap, Output: tail(r.Stdout, 6)}, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"oo publish check " + c.Arg(0)} },
		},
		{
			Path: []string{"publish", "check"}, Tier: core.R, Summary: "DNS, TLS, HTTP, headers and robots of a published name", Args: []core.ArgSpec{nameArg}, Out: PublishCheckOut{},
			Run: func(c *core.Ctx) (any, error) {
				if !nameRe.MatchString(c.Arg(0)) {
					return nil, core.Usage("bad name")
				}
				host := hostKey(c.Arg(0))
				out := PublishCheckOut{Name: c.Arg(0), URL: "https://" + host + "/", Headers: map[string]string{}, Issues: []string{}}
				ips, err := net.LookupHost(host)
				out.DNS = append([]string{}, ips...)
				out.DNSOK = err == nil && len(ips) > 0
				if !out.DNSOK {
					out.Issues = append(out.Issues, "DNS does not resolve")
					return out, nil
				}
				cl := &http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
				resp, err := cl.Get(out.URL)
				if err != nil {
					out.Issues = append(out.Issues, "request failed: "+truncRunes(err.Error(), 120))
					return out, nil
				}
				resp.Body.Close()
				out.Code = resp.StatusCode
				if resp.TLS != nil && len(resp.TLS.PeerCertificates) > 0 {
					cert := resp.TLS.PeerCertificates[0]
					out.TLS = &TLSInfo{Issuer: cert.Issuer.CommonName, Expires: cert.NotAfter.UTC().Format(time.RFC3339), DaysLeft: int(time.Until(cert.NotAfter).Hours() / 24)}
					if out.TLS.DaysLeft < 14 {
						out.Issues = append(out.Issues, "certificate expires in under 14 days")
					}
				}
				for _, h := range []string{"Server", "X-Robots-Tag", "Strict-Transport-Security", "X-Content-Type-Options", "Content-Security-Policy", "Cf-Ray"} {
					if v := resp.Header.Get(h); v != "" {
						out.Headers[h] = truncRunes(v, 100)
					}
				}
				rb, err := cl.Get(out.URL + "robots.txt")
				if err == nil {
					buf := make([]byte, 400)
					n, _ := rb.Body.Read(buf)
					rb.Body.Close()
					out.Robots = fmt.Sprintf("HTTP %d: %s", rb.StatusCode, strings.TrimSpace(strings.ReplaceAll(string(buf[:n]), "\n", " | ")))
				}
				if out.Code >= 500 {
					out.Issues = append(out.Issues, fmt.Sprintf("origin returns HTTP %d", out.Code))
				}
				out.OK = len(out.Issues) == 0 && out.Code > 0 && out.Code < 500
				return out, nil
			},
		},
		{
			Path: []string{"publish", "rollback"}, Tier: core.S, Summary: "Restore the previous target of a name from the snapshot kept by publish add/rm", Needs: []string{"oopuo"},
			Args: []core.ArgSpec{nameArg}, Flags: []core.FlagSpec{{Name: "to", Type: "string", Desc: "snapshot handle s:… (default: the latest for this name)"}},
			Out: PublishAddOut{},
			Preview: func(c *core.Ctx) (any, error) {
				prev, sid, e := rollbackTarget(c)
				if e != nil {
					return nil, e
				}
				return map[string]any{"snapshot": sid, "restore_target": prev, "name": c.Arg(0)}, nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				m, _ := readHosts(hostsFile(c))
				return jsonCompact(m[hostKey(c.Arg(0))]), nil
			},
			Run: func(c *core.Ctx) (any, error) {
				prev, sid, e := rollbackTarget(c)
				if e != nil {
					return nil, e
				}
				op, e := tool(c, "oopuo")
				if e != nil {
					return nil, e
				}
				cur, _ := readHosts(hostsFile(c))
				snap, e := snapHosts(c, c.Arg(0), "pre-rollback")
				if e != nil {
					return nil, e
				}
				var args []string
				switch {
				case prev == "":
					args = []string{"rm", c.Arg(0)}
				case strings.HasPrefix(prev, "dir:"):
					args = []string{"add", c.Arg(0), "--dir", strings.TrimPrefix(prev, "dir:"), "--replace"}
				default:
					args = []string{"add", c.Arg(0), "--url", strings.TrimPrefix(prev, "service:"), "--replace"}
				}
				r := run(c, op, args, timeout(c, 2*time.Minute))
				if r.Exit != 0 {
					return nil, failFrom("oopuo "+args[0], r)
				}
				return PublishAddOut{Name: c.Arg(0), URL: "https://" + hostKey(c.Arg(0)) + "/", Target: prev, Previous: targetOf(cur[hostKey(c.Arg(0))]), Snapshot: snap + " (state before rollback; restored from " + sid + ")", Output: tail(r.Stdout, 6)}, nil
			},
		},
		{
			Path: []string{"publish", "rm"}, Tier: core.D, Summary: "Unpublish a name (snapshot of the target is kept for rollback)", Needs: []string{"oopuo"},
			Args: []core.ArgSpec{nameArg}, Out: PublishRmOut{},
			Precond: func(c *core.Ctx) (string, error) {
				m, _ := readHosts(hostsFile(c))
				return jsonCompact(m[hostKey(c.Arg(0))]), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				m, _ := readHosts(hostsFile(c))
				ent, ok := m[hostKey(c.Arg(0))]
				if !ok {
					return nil, core.NotFound("%s is not published", hostKey(c.Arg(0)))
				}
				return map[string]any{"name": c.Arg(0), "url": "https://" + hostKey(c.Arg(0)) + "/", "target": targetOf(ent), "undo": "oo publish rollback " + c.Arg(0)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				op, e := tool(c, "oopuo")
				if e != nil {
					return nil, e
				}
				snap, e := snapHosts(c, c.Arg(0), "prev")
				if e != nil {
					return nil, e
				}
				r := run(c, op, []string{"rm", c.Arg(0)}, timeout(c, 2*time.Minute))
				if r.Exit != 0 {
					return nil, failFrom("oopuo rm", r)
				}
				return PublishRmOut{Name: c.Arg(0), Snapshot: snap, Output: tail(r.Stdout, 6)}, nil
			},
		},
	}
}

// rollbackTarget finds the previous target of a name in a publish snapshot ("" = did not exist).
func rollbackTarget(c *core.Ctx) (string, string, *core.Err) {
	name := c.Arg(0)
	if !nameRe.MatchString(name) {
		return "", "", core.Usage("bad name")
	}
	var m *core.SnapManifest
	var root string
	if t := c.Str("to"); t != "" {
		mm, r, err := c.Env.LoadSnap(t)
		if err != nil {
			return "", "", err.(*core.Err)
		}
		m, root = mm, r
	} else {
		all, _ := c.Env.ListSnaps()
		for i := range all {
			if strings.HasPrefix(all[i].Label, "publish:"+name+":prev") {
				mm, r, err := c.Env.LoadSnap(all[i].ID)
				if err == nil {
					m, root = mm, r
					break
				}
			}
		}
		if m == nil {
			return "", "", core.NotFound("no publish snapshot for %q; nothing to roll back to", name)
		}
	}
	if len(m.Entries) == 0 || m.Entries[0].Kind != "file" {
		return "", "", core.Usage("snapshot %s is not a publish snapshot", m.ID)
	}
	b, err := os.ReadFile(filepath.Join(root, "0"))
	if err != nil {
		return "", "", core.E("IO", err.Error(), "")
	}
	hosts := map[string]hostEntry{}
	if err := json.Unmarshal(b, &hosts); err != nil {
		return "", "", core.E("IO", "snapshot is not a hosts file: "+err.Error(), "")
	}
	ent, ok := hosts[hostKey(name)]
	if !ok {
		return "", m.ID, nil
	}
	return targetOf(ent), m.ID, nil
}
