package core

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"
)

// Registry holds the commands of one binary.
type Registry struct {
	Bin  string
	Cmds []*Cmd
}

func (r *Registry) Add(cs ...*Cmd) {
	for _, c := range cs {
		if len(c.Bins) > 0 {
			ok := false
			for _, b := range c.Bins {
				if b == r.Bin {
					ok = true
				}
			}
			if !ok {
				continue
			}
		}
		r.Cmds = append(r.Cmds, c)
	}
	sort.SliceStable(r.Cmds, func(i, j int) bool { return r.Cmds[i].Name() < r.Cmds[j].Name() })
}

// Find returns the command with the longest matching path prefix of tokens.
func (r *Registry) Find(tokens []string) (*Cmd, int) {
	var best *Cmd
	n := 0
	for _, c := range r.Cmds {
		if len(c.Path) > len(tokens) || len(c.Path) <= n {
			continue
		}
		ok := true
		for i, p := range c.Path {
			if tokens[i] != p {
				ok = false
				break
			}
		}
		if ok {
			best, n = c, len(c.Path)
		}
	}
	return best, n
}

// Children lists commands under a (possibly partial) path prefix.
func (r *Registry) Children(prefix []string) []*Cmd {
	var out []*Cmd
	for _, c := range r.Cmds {
		if len(c.Path) >= len(prefix) {
			ok := true
			for i, p := range prefix {
				if c.Path[i] != p {
					ok = false
				}
			}
			if ok {
				out = append(out, c)
			}
		}
	}
	return out
}

// GlobalFlags are accepted by every command.
func GlobalFlags(bin string) []FlagSpec {
	g := []FlagSpec{
		{Name: "output", Short: "o", Type: "string", Desc: "output format", Enum: []string{"json", "text", "yaml"}},
		{Name: "limit", Type: "int", Desc: "max items (default 20)"},
		{Name: "bytes", Type: "int", Desc: "max bytes of inline content (default 4000)"},
		{Name: "fields", Type: "string", Desc: "keep only these fields (JMESPath)"},
		{Name: "dry-run", Type: "bool", Desc: "plan only, never mutate (all W/S/D)"},
		{Name: "on", Type: "string", Desc: "run on another host (host-aware commands)"},
		{Name: "timeout", Type: "duration", Desc: "e.g. 30s, 5m"},
		{Name: "quiet", Short: "q", Type: "bool", Desc: "quiet"},
		{Name: "verbose", Short: "v", Type: "bool", Desc: "verbose"},
	}
	if bin == "ce" {
		g = append(g, FlagSpec{Name: "project", Short: "p", Type: "string", Desc: "project slug (default: project of the cwd)"})
	}
	return g
}

func lookupFlag(specs []FlagSpec, tok string) (*FlagSpec, string, bool) {
	var name, val string
	hasVal := false
	if strings.HasPrefix(tok, "--") {
		name = tok[2:]
		if i := strings.Index(name, "="); i >= 0 {
			name, val, hasVal = name[:i], name[i+1:], true
		}
		for i := range specs {
			if specs[i].Name == name {
				return &specs[i], val, hasVal
			}
		}
		return nil, "", false
	}
	if len(tok) >= 2 && tok[0] == '-' {
		sh := tok[1:2]
		rest := tok[2:]
		for i := range specs {
			if specs[i].Short == sh {
				if rest != "" {
					return &specs[i], strings.TrimPrefix(rest, "="), true
				}
				return &specs[i], "", false
			}
		}
	}
	return nil, "", false
}

func parseVal(f *FlagSpec, s string) (any, error) {
	switch f.Type {
	case "int":
		n, err := strconv.Atoi(s)
		if err != nil {
			return nil, fmt.Errorf("--%s expects an integer, got %q", f.Name, s)
		}
		return n, nil
	case "float":
		n, err := strconv.ParseFloat(s, 64)
		if err != nil {
			return nil, fmt.Errorf("--%s expects a number, got %q", f.Name, s)
		}
		return n, nil
	case "duration":
		d, err := ParseDuration(s)
		if err != nil {
			return nil, fmt.Errorf("--%s expects a duration like 30s or 5m, got %q", f.Name, s)
		}
		return d, nil
	case "bool":
		switch strings.ToLower(s) {
		case "", "1", "true", "yes":
			return true, nil
		case "0", "false", "no":
			return false, nil
		}
		return nil, fmt.Errorf("--%s expects true/false", f.Name)
	}
	if len(f.Enum) > 0 {
		ok := false
		for _, e := range f.Enum {
			if e == s {
				ok = true
			}
		}
		if !ok {
			return nil, fmt.Errorf("--%s must be one of %s, got %q", f.Name, strings.Join(f.Enum, "|"), s)
		}
	}
	return s, nil
}

// ParseDuration extends time.ParseDuration with d (days) and w (weeks).
func ParseDuration(s string) (time.Duration, error) {
	if strings.HasSuffix(s, "d") || strings.HasSuffix(s, "w") {
		n, err := strconv.ParseFloat(s[:len(s)-1], 64)
		if err != nil {
			return 0, err
		}
		unit := 24 * time.Hour
		if strings.HasSuffix(s, "w") {
			unit = 7 * 24 * time.Hour
		}
		return time.Duration(n * float64(unit)), nil
	}
	return time.ParseDuration(s)
}

func hasControl(s string) bool {
	for _, r := range s {
		if unicode.IsControl(r) && r != '\t' {
			return true
		}
	}
	return false
}

// ParseArgs fills a Ctx for cmd from tokens (the part after the command path).
func ParseArgs(bin string, cmd *Cmd, tokens []string) (*Ctx, *Err) {
	ctx := &Ctx{Cmd: cmd, Bin: bin, flags: map[string]any{}}
	ctx.G = Globals{Limit: 20, Bytes: 4000}
	specs := append(append([]FlagSpec{}, cmd.Flags...), GlobalFlags(bin)...)
	var pos []string
	for i := 0; i < len(tokens); i++ {
		t := tokens[i]
		if t == "--" {
			if !cmd.Rest {
				return nil, Usage("%s takes no `--` remainder", cmd.Name())
			}
			ctx.Rest = append(ctx.Rest, tokens[i+1:]...)
			break
		}
		if strings.HasPrefix(t, "-") && len(t) > 1 && !isNumber(t) {
			if t == "-h" || t == "--help" {
				ctx.flags["help"] = true
				continue
			}
			f, val, hasVal := lookupFlag(specs, t)
			if f == nil {
				return nil, Usage("unknown flag %s for %s", t, cmd.Name())
			}
			if f.Type == "bool" {
				v, err := parseVal(f, val)
				if err != nil {
					return nil, Usage("%v", err)
				}
				ctx.flags[f.Name] = v
				continue
			}
			if !hasVal {
				if i+1 >= len(tokens) {
					return nil, Usage("--%s needs a value", f.Name)
				}
				i++
				val = tokens[i]
			}
			if hasControl(val) {
				return nil, Usage("--%s contains control characters", f.Name)
			}
			v, err := parseVal(f, val)
			if err != nil {
				return nil, Usage("%v", err)
			}
			if f.Repeat || f.Type == "list" {
				var cur []string
				if old, ok := ctx.flags[f.Name].([]string); ok {
					cur = old
				}
				if f.Type == "list" && !f.Repeat {
					for _, p := range strings.Split(val, ",") {
						if p = strings.TrimSpace(p); p != "" {
							cur = append(cur, p)
						}
					}
				} else {
					cur = append(cur, val)
				}
				ctx.flags[f.Name] = cur
				continue
			}
			ctx.flags[f.Name] = v
			continue
		}
		pos = append(pos, t)
	}
	if ctx.Bool("help") {
		return ctx, nil
	}
	// globals
	if v := ctx.Str("output"); v != "" {
		ctx.G.Output = v
	}
	if ctx.Has("limit") {
		ctx.G.Limit = ctx.Int("limit")
		if ctx.G.Limit < 1 {
			return nil, Usage("--limit must be >= 1")
		}
	}
	if ctx.Has("bytes") {
		ctx.G.Bytes = ctx.Int("bytes")
		if ctx.G.Bytes < 1 {
			return nil, Usage("--bytes must be >= 1")
		}
	}
	ctx.G.Fields = ctx.Str("fields")
	ctx.G.DryRun = ctx.Bool("dry-run")
	ctx.G.On = ctx.Str("on")
	ctx.G.Timeout = ctx.Dur("timeout")
	ctx.G.Project = ctx.Str("project")
	ctx.G.Quiet = ctx.Bool("quiet")
	ctx.G.Verbose = ctx.Bool("verbose")
	if ctx.G.On != "" && !cmd.HostAware {
		return nil, Usage("%s is not host-aware; --on is not accepted", cmd.Name())
	}
	// defaults
	for _, f := range cmd.Flags {
		if _, ok := ctx.flags[f.Name]; !ok && f.Default != "" {
			if v, err := parseVal(&f, f.Default); err == nil {
				if f.Type == "list" || f.Repeat {
					ctx.flags[f.Name] = []string{f.Default}
				} else {
					ctx.flags[f.Name] = v
				}
			}
		}
	}
	// positional
	for i, a := range cmd.Args {
		if a.Variadic {
			if a.Required && len(pos) <= i {
				return nil, Usage("%s needs <%s>", cmd.Name(), a.Name)
			}
			break
		}
		if a.Required && len(pos) <= i {
			// `--` remainder can stand in for the last required positional of Rest commands
			if cmd.Rest && len(ctx.Rest) > 0 && i == len(cmd.Args)-1 {
				continue
			}
			return nil, Usage("%s needs <%s>", cmd.Name(), a.Name)
		}
	}
	last := len(cmd.Args)
	variadic := last > 0 && cmd.Args[last-1].Variadic
	if !variadic && len(pos) > last {
		return nil, Usage("%s: unexpected argument %q", cmd.Name(), pos[last])
	}
	for i, p := range pos {
		if hasControl(p) {
			return nil, Usage("argument %d contains control characters", i+1)
		}
		spec := cmd.Args[min(i, last-1)]
		if len(cmd.Args) > 0 && len(spec.Enum) > 0 {
			ok := false
			for _, e := range spec.Enum {
				ok = ok || e == p
			}
			if !ok {
				return nil, Usage("<%s> must be one of %s", spec.Name, strings.Join(spec.Enum, "|"))
			}
		}
	}
	for _, r := range ctx.Rest {
		if strings.ContainsRune(r, 0) {
			return nil, Usage("NUL byte in command remainder")
		}
	}
	ctx.Pos = pos
	return ctx, nil
}

func isNumber(s string) bool {
	_, err := strconv.ParseFloat(s, 64)
	return err == nil
}

// secretDeny are path prefixes (relative to home) that are never readable or writable.
var secretDeny = []string{".ssh", ".gnupg", ".hermes/.env", ".hermes/secrets", ".hermes/auth.json", ".config/gh", ".aws", ".netrc"}

// CheckPath validates a path against the allowlist: inside home, /tmp, /var/tmp, TMPDIR, cwd or config allow_roots,
// and never inside a secret location.
func (e *Env) CheckPath(p string) *Err {
	if p == "" || strings.HasPrefix(p, "h:") {
		return nil
	}
	if hasControl(p) {
		return Usage("path contains control characters")
	}
	abs, err := filepath.Abs(e.Expand(p))
	if err != nil {
		return Usage("bad path %q", p)
	}
	if r, err := filepath.EvalSymlinks(abs); err == nil {
		abs = r
	} else if r, err := filepath.EvalSymlinks(filepath.Dir(abs)); err == nil {
		abs = filepath.Join(r, filepath.Base(abs))
	}
	homeReal := e.Home
	if r, err := filepath.EvalSymlinks(e.Home); err == nil {
		homeReal = r
	}
	for _, d := range secretDeny {
		for _, h := range []string{e.Home, homeReal} {
			full := filepath.Join(h, d)
			if abs == full || strings.HasPrefix(abs, full+"/") {
				return Ef("PATH_DENIED", "use a path outside secret locations", "%s is a secret location", p)
			}
		}
	}
	roots := []string{e.Home, homeReal, "/tmp", "/var/tmp", os.TempDir(), e.Cwd}
	roots = append(roots, e.Cfg.Allow...)
	for _, r := range roots {
		if r == "" {
			continue
		}
		r = e.Expand(r)
		if abs == r || strings.HasPrefix(abs, strings.TrimSuffix(r, "/")+"/") {
			return nil
		}
		if rr, err := filepath.EvalSymlinks(r); err == nil && (abs == rr || strings.HasPrefix(abs, rr+"/")) {
			return nil
		}
	}
	return Ef("PATH_DENIED", "add the root to allow_roots in ~/.config/oo/config.toml", "%s is outside the allowed roots", p)
}
