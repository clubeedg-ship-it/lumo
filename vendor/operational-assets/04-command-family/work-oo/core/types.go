// Package core is the shared engine behind the oo and ce binaries: one command
// declaration drives the parser, help, JSON Schema, completion, SKILL.md and tests.
package core

import (
	"fmt"
	"io"
	"strings"
	"time"
)

type Tier string

const (
	R Tier = "R" // read
	W Tier = "W" // write, local, snapshot first
	S Tier = "S" // send, leaves the machine
	D Tier = "D" // destroy / protected
)

// ArgSpec is a positional argument.
type ArgSpec struct {
	Name     string   `json:"name"`
	Type     string   `json:"type"` // string|int|path|handle|list
	Desc     string   `json:"desc,omitempty"`
	Required bool     `json:"required,omitempty"`
	Variadic bool     `json:"variadic,omitempty"`
	Enum     []string `json:"enum,omitempty"`
}

// FlagSpec is a --flag.
type FlagSpec struct {
	Name    string   `json:"name"`
	Short   string   `json:"short,omitempty"`
	Type    string   `json:"type"` // string|int|float|bool|duration|path|list
	Desc    string   `json:"desc,omitempty"`
	Default string   `json:"default,omitempty"`
	Enum    []string `json:"enum,omitempty"`
	Repeat  bool     `json:"repeat,omitempty"` // may be given several times (collected as list)
}

// Cmd is the single declaration of one command.
type Cmd struct {
	Path      []string
	Summary   string
	Tier      Tier
	TierFn    func(*Ctx) Tier // dynamic tier (protected units, --delete, --publish)
	Args      []ArgSpec
	Flags     []FlagSpec
	Rest      bool // accepts a `-- CMD...` remainder
	Out       any  // zero value of the data type, used to derive the output schema
	Needs     []string
	Bins      []string // which binaries expose it; empty = both
	Touches   func(*Ctx) []string
	Precond   func(*Ctx) (string, error)
	Preview   func(*Ctx) (any, error)
	Run       func(*Ctx) (any, error)
	Next      func(*Ctx, any) []string
	HostAware bool
	Direct    bool // executes without the plan protocol (plan apply itself)
	Example   string
}

func (c *Cmd) Name() string { return strings.Join(c.Path, " ") }

// Err is a structured failure.
type Err struct {
	Code   string `json:"code"`
	Reason string `json:"reason"`
	Fix    string `json:"fix,omitempty"`
	Detail any    `json:"detail,omitempty"`
}

func (e *Err) Error() string { return e.Code + ": " + e.Reason }

func E(code, reason, fix string) *Err { return &Err{Code: code, Reason: reason, Fix: fix} }
func Ef(code, fix, format string, a ...any) *Err {
	return &Err{Code: code, Reason: fmt.Sprintf(format, a...), Fix: fix}
}
func Usage(format string, a ...any) *Err {
	return &Err{Code: "USAGE", Reason: fmt.Sprintf(format, a...), Fix: "see --help for this command"}
}
func NotFound(format string, a ...any) *Err {
	return &Err{Code: "NOT_FOUND", Reason: fmt.Sprintf(format, a...)}
}
func NotImplemented(what, fix string) *Err {
	return &Err{Code: "NOT_IMPLEMENTED", Reason: what + " is not implemented", Fix: fix}
}
func MissingDep(dep, fix string) *Err {
	return &Err{Code: "DEPENDENCY_MISSING", Reason: dep + " is not available on this host", Fix: fix}
}

// ExitCode maps an error code to the contract's exit codes.
func ExitCode(code string) int {
	switch code {
	case "":
		return 0
	case "USAGE":
		return 2
	case "NOT_FOUND":
		return 3
	case "REFUSED", "NEEDS_APPROVAL", "NO_TTY", "PROTECTED":
		return 4
	case "TIMEOUT":
		return 5
	case "HOST_UNREACHABLE", "UNREACHABLE":
		return 6
	case "STALE_PLAN":
		return 7
	}
	return 1
}

// Globals are the flags every command accepts.
type Globals struct {
	Output  string
	Limit   int
	Bytes   int
	Fields  string
	DryRun  bool
	On      string
	Timeout time.Duration
	Project string
	Quiet   bool
	Verbose bool
}

// Ctx is what a handler sees.
type Ctx struct {
	Cmd      *Cmd
	Bin      string
	Pos      []string
	Rest     []string
	flags    map[string]any
	G        Globals
	Env      *Env
	Stdin    io.Reader
	Stdout   io.Writer
	Stderr   io.Writer
	Approved string // plan id that authorised this S/D run
	TTY      bool
	Snap     string // snapshot taken by the executor for W commands
	Reg      *Registry
}

func (c *Ctx) Arg(i int) string {
	if i < len(c.Pos) {
		return c.Pos[i]
	}
	return ""
}
func (c *Ctx) Has(name string) bool { _, ok := c.flags[name]; return ok }
func (c *Ctx) Str(name string) string {
	if v, ok := c.flags[name]; ok {
		if s, ok := v.(string); ok {
			return s
		}
	}
	return ""
}
func (c *Ctx) Int(name string) int {
	if v, ok := c.flags[name]; ok {
		if n, ok := v.(int); ok {
			return n
		}
	}
	return 0
}
func (c *Ctx) Float(name string) float64 {
	if v, ok := c.flags[name]; ok {
		if n, ok := v.(float64); ok {
			return n
		}
	}
	return 0
}
func (c *Ctx) Bool(name string) bool {
	if v, ok := c.flags[name]; ok {
		if n, ok := v.(bool); ok {
			return n
		}
	}
	return false
}
func (c *Ctx) Dur(name string) time.Duration {
	if v, ok := c.flags[name]; ok {
		if n, ok := v.(time.Duration); ok {
			return n
		}
	}
	return 0
}
func (c *Ctx) List(name string) []string {
	if v, ok := c.flags[name]; ok {
		if n, ok := v.([]string); ok {
			return n
		}
	}
	return nil
}

// SetFlag lets tests and the plan applier inject flag values.
func (c *Ctx) SetFlag(name string, v any) {
	if c.flags == nil {
		c.flags = map[string]any{}
	}
	c.flags[name] = v
}

// Envelope is the stdout contract.
type Envelope struct {
	OK        bool     `json:"ok"`
	Cmd       string   `json:"cmd"`
	Tier      string   `json:"tier,omitempty"`
	Data      any      `json:"data,omitempty"`
	Truncated *Trunc   `json:"truncated,omitempty"`
	Next      []string `json:"next,omitempty"`
	Log       string   `json:"log,omitempty"`
	Snap      string   `json:"snap,omitempty"`
	Error     *Err     `json:"error,omitempty"`
}

type Trunc struct {
	Shown  int    `json:"shown"`
	Total  int    `json:"total"`
	Handle string `json:"handle"`
}

// PlanData is the data of a --dry-run result.
type PlanData struct {
	Plan         string   `json:"plan"`
	Tier         string   `json:"tier"`
	Cmd          string   `json:"cmd"`
	Argv         []string `json:"argv"`
	Preview      any      `json:"preview"`
	Precondition string   `json:"precondition"`
	Apply        string   `json:"apply"`
}
