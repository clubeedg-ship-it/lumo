package core

import (
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type CommandsOut struct {
	Bin      string       `json:"bin"`
	Version  string       `json:"version"`
	Format   string       `json:"format"`
	Count    int          `json:"count"`
	Commands []Descriptor `json:"commands,omitempty"`
	Text     string       `json:"text,omitempty"`
	Wrote    string       `json:"wrote,omitempty"`
}

type SchemaOut struct {
	Command string         `json:"command"`
	Input   map[string]any `json:"input"`
	Output  map[string]any `json:"output"`
}

type TextOut struct {
	Text string `json:"text"`
}

type VenvStatus struct {
	Name   string `json:"name"`
	Path   string `json:"path"`
	OK     bool   `json:"ok"`
	Python string `json:"python,omitempty"`
}

type DoctorOut struct {
	AllOK      bool         `json:"all_ok"`
	Missing    []string     `json:"missing"`
	Deps       []DepStatus  `json:"deps"`
	Venvs      []VenvStatus `json:"venvs"`
	ConfigDir  string       `json:"config_dir"`
	ConfigFile bool         `json:"config_file_present"`
	StateDir   string       `json:"state_dir"`
	StateOK    bool         `json:"state_writable"`
	Protected  []string     `json:"protected_units"`
	Approval   string       `json:"approval_policy"`
	Telegram   string       `json:"telegram_approver"`
}

// IntroCmds are the introspection commands shared by both binaries.
func IntroCmds() []*Cmd {
	return []*Cmd{
		{
			Path: []string{"commands"}, Tier: R, Summary: "The whole command tree; --format skill writes the generated SKILL.md",
			Flags: []FlagSpec{
				{Name: "tier", Type: "string", Desc: "only commands of this tier", Enum: []string{"R", "W", "S", "D"}},
				{Name: "format", Type: "string", Desc: "output form", Enum: []string{"tree", "json", "skill"}, Default: "tree"},
				{Name: "write", Type: "path", Desc: "with --format skill: write the SKILL.md to this path (tier W)"},
			},
			TierFn: func(c *Ctx) Tier {
				if c.Str("write") != "" {
					return W
				}
				return R
			},
			Touches: func(c *Ctx) []string { return []string{c.Str("write")} },
			Out:     CommandsOut{},
			Run: func(c *Ctx) (any, error) {
				out := CommandsOut{Bin: c.Reg.Bin, Version: Version, Format: c.Str("format")}
				cmds := c.Reg.Describe(c.Str("tier"), false)
				out.Count = len(cmds)
				switch out.Format {
				case "json":
					out.Commands = cmds
					c.G.Limit = 100000
					c.G.Bytes = 1 << 30
				case "skill":
					out.Text = c.Reg.Skill()
					c.G.Bytes = 1 << 30
					if w := c.Str("write"); w != "" {
						if err := os.MkdirAll(filepath.Dir(w), 0o755); err != nil {
							return nil, E("IO", err.Error(), "")
						}
						if err := os.WriteFile(w, []byte(out.Text), 0o644); err != nil {
							return nil, E("IO", err.Error(), "")
						}
						out.Wrote = w
						out.Text = ""
					}
				default:
					out.Text = c.Reg.Tree()
					c.G.Bytes = 1 << 30
				}
				return out, nil
			},
		},
		{
			Path: []string{"schema"}, Tier: R, Summary: "JSON Schema for a command's arguments and output",
			Args: []ArgSpec{{Name: "cmd", Type: "string", Desc: "command words, e.g. svc restart", Required: true, Variadic: true}},
			Out:  SchemaOut{},
			Run: func(c *Ctx) (any, error) {
				cmd, n := c.Reg.Find(c.Pos)
				if cmd == nil || n != len(c.Pos) {
					return nil, NotFound("no command %q", strings.Join(c.Pos, " "))
				}
				c.G.Limit, c.G.Bytes = 100000, 1<<30
				return SchemaOut{Command: cmd.Name(), Input: InputSchema(c.Reg.Bin, cmd), Output: EnvelopeSchema(cmd)}, nil
			},
		},
		{
			Path: []string{"completion"}, Tier: R, Summary: "Shell completion script",
			Args: []ArgSpec{{Name: "shell", Type: "string", Required: true, Enum: []string{"bash", "zsh", "fish"}}},
			Out:  TextOut{},
			Run: func(c *Ctx) (any, error) {
				s, err := c.Reg.Completion(c.Arg(0))
				if err != nil {
					return nil, err
				}
				c.G.Bytes = 1 << 30
				return TextOut{Text: s}, nil
			},
		},
		{
			Path: []string{"doctor"}, Tier: R, Summary: "Dependencies and configuration of this host: what works, what is missing and the fix",
			Out: DoctorOut{},
			Run: func(c *Ctx) (any, error) {
				e := c.Env
				out := DoctorOut{Missing: []string{}, ConfigDir: e.ConfigDir, StateDir: e.StateDir, Protected: e.Cfg.ProtectedUnits,
					Approval: e.Cfg.Approval.Policy, Telegram: "not implemented (interface core.Approver reserved)"}
				for _, n := range DepNames() {
					d := CheckDep(e, n)
					out.Deps = append(out.Deps, d)
					if !d.OK {
						out.Missing = append(out.Missing, n)
					}
				}
				var names []string
				for n := range e.Cfg.Venvs {
					names = append(names, n)
				}
				sort.Strings(names)
				for _, n := range names {
					p := e.Expand(e.Cfg.Venvs[n])
					py := filepath.Join(p, "bin", "python")
					v := VenvStatus{Name: n, Path: p}
					if fileExec(py) {
						v.OK, v.Python = true, py
					}
					out.Venvs = append(out.Venvs, v)
				}
				_, err := os.Stat(filepath.Join(e.ConfigDir, "config.toml"))
				out.ConfigFile = err == nil
				if err := os.MkdirAll(e.StateDir, 0o700); err == nil {
					f := filepath.Join(e.StateDir, ".doctor")
					if os.WriteFile(f, []byte("x"), 0o600) == nil {
						out.StateOK = true
						os.Remove(f)
					}
				}
				out.AllOK = len(out.Missing) == 0 && out.StateOK
				c.G.Limit = 100
				return out, nil
			},
			Next: func(c *Ctx, d any) []string {
				if o, ok := d.(DoctorOut); ok && len(o.Missing) > 0 {
					return []string{"fix the missing dependencies, then run `" + c.Reg.Bin + " doctor` again"}
				}
				return nil
			},
		},
	}
}
