package core

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strings"
	"time"
)

const Version = "0.1.0"

type IO struct {
	In    io.Reader
	Out   io.Writer
	Err   io.Writer
	IsTTY bool // stdout is a terminal
	InTTY bool // stdin is a terminal (interactive approval possible)
}

// IsCharDevice reports whether f is a terminal.
func IsCharDevice(f *os.File) bool {
	st, err := f.Stat()
	return err == nil && st.Mode()&os.ModeCharDevice != 0
}

// Result is one finished command.
type Result struct {
	Env  Envelope
	Exit int
}

// splitGlobals separates leading global flags from the command words.
func splitGlobals(bin string, argv []string) (pre, rest []string, err *Err) {
	specs := GlobalFlags(bin)
	i := 0
	for i < len(argv) && strings.HasPrefix(argv[i], "-") && argv[i] != "--" {
		t := argv[i]
		if t == "-h" || t == "--help" || t == "--version" {
			pre = append(pre, t)
			i++
			continue
		}
		f, _, hasVal := lookupFlag(specs, t)
		if f == nil {
			return nil, nil, Usage("unknown flag %s before the command", t)
		}
		pre = append(pre, t)
		i++
		if f.Type != "bool" && !hasVal {
			if i >= len(argv) {
				return nil, nil, Usage("--%s needs a value", f.Name)
			}
			pre = append(pre, argv[i])
			i++
		}
	}
	return pre, argv[i:], nil
}

// Execute parses and runs one command line, returning its envelope. approved is the plan id
// when called from `plan apply`.
func Execute(reg *Registry, env *Env, argv []string, in IO, approved string) *Result {
	start := time.Now()
	pre, rest, perr := splitGlobals(reg.Bin, argv)
	if perr != nil {
		return failRes(reg.Bin, perr)
	}
	// command words are the leading tokens without a dash
	n := 0
	for n < len(rest) && !strings.HasPrefix(rest[n], "-") {
		n++
	}
	cmd, used := reg.Find(rest[:n])
	if cmd == nil {
		return &Result{Env: Envelope{OK: false, Cmd: reg.Bin + " " + strings.Join(rest[:n], " "),
			Error: &Err{Code: "USAGE", Reason: unknownMsg(reg, rest[:n]), Fix: reg.Bin + " commands --format tree"}}, Exit: 2}
	}
	tokens := append(append([]string{}, rest[used:]...), pre...)
	name := reg.Bin + " " + cmd.Name()
	ctx, uerr := ParseArgs(reg.Bin, cmd, tokens)
	if uerr != nil {
		return &Result{Env: Envelope{OK: false, Cmd: name, Error: uerr}, Exit: 2}
	}
	if ctx.Bool("help") {
		return &Result{Env: Envelope{OK: true, Cmd: name, Data: map[string]any{"help": HelpText(reg, cmd)}}, Exit: 0}
	}
	ctx.Env, ctx.Reg, ctx.Approved = env, reg, approved
	ctx.Stdin, ctx.Stdout, ctx.Stderr, ctx.TTY = in.In, in.Out, in.Err, in.IsTTY
	if ctx.G.Output == "" {
		ctx.G.Output = "json"
		if in.IsTTY {
			ctx.G.Output = "text"
		}
	}
	tier := cmd.Tier
	if cmd.TierFn != nil {
		tier = cmd.TierFn(ctx)
	}
	res := &Result{Env: Envelope{Cmd: name, Tier: string(tier)}}
	finish := func(planID string) *Result {
		if tier != R {
			le := &LogEntry{Cmd: name, Argv: RedactArgv(argv), Tier: string(tier), OK: res.Env.OK, Exit: res.Exit,
				DurMS: time.Since(start).Milliseconds(), Snap: res.Env.Snap, Plan: planID, DryRun: ctx.G.DryRun, Cwd: env.Cwd, Bin: reg.Bin}
			if res.Env.Error != nil {
				le.Code = res.Env.Error.Code
			}
			if err := env.AppendLog(le); err == nil {
				res.Env.Log = le.ID
			}
		}
		return res
	}
	fail := func(e *Err) *Result {
		res.Env.OK, res.Env.Error, res.Exit = false, e, ExitCode(e.Code)
		return finish(approved)
	}
	// input validation: typed paths against the allowlist
	for i, a := range cmd.Args {
		if a.Type == "path" {
			for j := i; j < len(ctx.Pos); j++ {
				if !a.Variadic && j > i {
					break
				}
				if e := env.CheckPath(ctx.Pos[j]); e != nil {
					return fail(e)
				}
			}
		}
	}
	for _, f := range cmd.Flags {
		if f.Type == "path" {
			for _, v := range append([]string{ctx.Str(f.Name)}, ctx.List(f.Name)...) {
				if e := env.CheckPath(v); e != nil {
					return fail(e)
				}
			}
		}
	}
	for _, dep := range cmd.Needs {
		if d := CheckDep(env, dep); !d.OK {
			return fail(&Err{Code: "DEPENDENCY_MISSING", Reason: dep + " is not available: " + d.Detail, Fix: d.Fix})
		}
	}
	if tier != R && ctx.G.DryRun && !cmd.Direct {
		pd, e := makePlan(ctx, tier, argv)
		if e != nil {
			return fail(e)
		}
		res.Env.OK, res.Env.Data = true, pd
		res.Env.Next = []string{"oo plan show " + pd.Plan, "oo plan apply " + pd.Plan + "   (needs a person at a terminal)"}
		return finish(pd.Plan)
	}
	if (tier == S || tier == D) && approved == "" && !cmd.Direct {
		return fail(&Err{Code: "NEEDS_APPROVAL", Reason: fmt.Sprintf("%s is tier %s: it needs a person's approval", name, tier),
			Fix: "run it again with --dry-run to get a plan p:…, then ask a person to run `oo plan apply p:…`"})
	}
	if tier == W && cmd.Touches != nil && !ctx.G.DryRun {
		if paths := cmd.Touches(ctx); len(paths) > 0 {
			m, e := env.CreateSnap(paths, "auto: "+name, name)
			if e != nil {
				if ee, ok := e.(*Err); ok {
					return fail(ee)
				}
				return fail(E("IO", e.Error(), ""))
			}
			ctx.Snap, res.Env.Snap = m.ID, m.ID
		}
	}
	data, runErr := safeRun(cmd, ctx)
	if runErr != nil {
		e, ok := runErr.(*Err)
		if !ok {
			e = E("FAILED", runErr.Error(), "")
		}
		return fail(e)
	}
	res.Env.OK = true
	if err := shape(ctx, env, &res.Env, data); err != nil {
		return fail(err)
	}
	if cmd.Next != nil {
		res.Env.Next = cmd.Next(ctx, data)
	}
	return finish(approved)
}

func unknownMsg(reg *Registry, words []string) string {
	if len(words) == 0 {
		return "no command given"
	}
	if ch := reg.Children(words[:1]); len(ch) > 0 {
		var subs []string
		for _, c := range ch {
			subs = append(subs, c.Name())
		}
		return fmt.Sprintf("incomplete or unknown command %q; known: %s", strings.Join(words, " "), strings.Join(subs, ", "))
	}
	return fmt.Sprintf("unknown command %q", strings.Join(words, " "))
}

func failRes(bin string, e *Err) *Result {
	return &Result{Env: Envelope{OK: false, Cmd: bin, Error: e}, Exit: ExitCode(e.Code)}
}

func safeRun(cmd *Cmd, ctx *Ctx) (data any, err error) {
	defer func() {
		if r := recover(); r != nil {
			err = E("INTERNAL", fmt.Sprint("panic: ", r), "this is a bug in "+cmd.Name())
		}
	}()
	if cmd.Run == nil {
		return nil, NotImplemented(cmd.Name(), "")
	}
	return cmd.Run(ctx)
}

// shape applies --fields, truncation and handle storage.
func shape(ctx *Ctx, env *Env, out *Envelope, data any) *Err {
	g, err := Generalize(data)
	if err != nil {
		return E("INTERNAL", "cannot encode output: "+err.Error(), "")
	}
	if g == nil {
		g = map[string]any{}
	}
	if ctx.G.Fields != "" {
		g, err = ApplyFields(g, ctx.G.Fields)
		if err != nil {
			return Usage("--fields: %v", err)
		}
	}
	full, _ := json.Marshal(g)
	g2, shown, total, cut := Truncate(g, ctx.G.Limit, ctx.G.Bytes)
	if cut {
		h, _, herr := env.PutHandle(full)
		if herr != nil {
			return E("IO", herr.Error(), "")
		}
		out.Truncated = &Trunc{Shown: shown, Total: total, Handle: h}
	}
	out.Data = g2
	return nil
}

func makePlan(ctx *Ctx, tier Tier, argv []string) (*PlanData, *Err) {
	cmd := ctx.Cmd
	var prev any
	if cmd.Preview != nil {
		p, err := cmd.Preview(ctx)
		if err != nil {
			if e, ok := err.(*Err); ok {
				return nil, e
			}
			return nil, E("FAILED", err.Error(), "")
		}
		prev = p
	} else {
		prev = map[string]any{"would_run": ctx.Cmd.Name(), "args": ctx.Pos, "rest": ctx.Rest}
	}
	pre := "none"
	if cmd.Precond != nil {
		p, err := cmd.Precond(ctx)
		if err != nil {
			if e, ok := err.(*Err); ok {
				return nil, e
			}
			return nil, E("FAILED", err.Error(), "")
		}
		pre = p
	}
	var clean []string
	for _, a := range argv {
		if a != "--dry-run" {
			clean = append(clean, a)
		}
	}
	p := &Plan{Cmd: ctx.Bin + " " + cmd.Name(), Tier: string(tier), Argv: clean, Cwd: ctx.Env.Cwd, Preview: prev, Precondition: Sha(pre)}
	pv, _ := Generalize(prev)
	p.Preview = pv
	if err := ctx.Env.SavePlan(p); err != nil {
		return nil, E("IO", err.Error(), "")
	}
	return &PlanData{Plan: p.ID, Tier: string(tier), Cmd: p.Cmd, Argv: clean, Preview: pv, Precondition: p.Precondition,
		Apply: "oo plan apply " + p.ID}, nil
}

// Emit writes the result in the requested format and returns the exit code.
func Emit(res *Result, format string, in IO) int {
	switch format {
	case "text":
		s := RenderText(&res.Env)
		if res.Env.OK {
			fmt.Fprint(in.Out, s)
		} else {
			fmt.Fprint(in.Err, s)
		}
	case "yaml":
		s, err := RenderYAML(&res.Env)
		if err != nil {
			fmt.Fprintln(in.Err, err)
			return 1
		}
		fmt.Fprint(in.Out, s)
	default:
		var jb bytes.Buffer
		enc := json.NewEncoder(&jb)
		enc.SetEscapeHTML(false)
		_ = enc.Encode(&res.Env)
		fmt.Fprint(in.Out, jb.String())
	}
	return res.Exit
}

// Main is the entry point shared by both binaries.
func Main(reg *Registry, env *Env, argv []string, in IO) int {
	for _, a := range argv {
		if a == "--" {
			break
		}
		if a == "--version" {
			fmt.Fprintf(in.Out, "%s %s\n", reg.Bin, Version)
			return 0
		}
	}
	format := in.formatFromArgs(argv)
	if len(argv) == 0 || (len(argv) == 1 && (argv[0] == "-h" || argv[0] == "--help")) {
		fmt.Fprint(in.Out, TopHelp(reg))
		return 0
	}
	res := Execute(reg, env, argv, in, "")
	if res.Env.OK {
		if h, ok := res.Env.Data.(map[string]any); ok && len(h) == 1 {
			if s, ok := h["help"].(string); ok {
				fmt.Fprint(in.Out, s)
				return 0
			}
		}
	}
	return Emit(res, format, in)
}

func (in IO) formatFromArgs(argv []string) string {
	for i, a := range argv {
		if a == "--" {
			break
		}
		if (a == "-o" || a == "--output") && i+1 < len(argv) {
			return argv[i+1]
		}
		if strings.HasPrefix(a, "--output=") {
			return a[len("--output="):]
		}
		if strings.HasPrefix(a, "-o") && len(a) > 2 && !strings.HasPrefix(a, "--") {
			return strings.TrimPrefix(a[2:], "=")
		}
	}
	if in.IsTTY {
		return "text"
	}
	return "json"
}
