package core

import (
	"encoding/json"
	"fmt"
	"reflect"
	"sort"
	"strings"
	"time"
)

// SchemaOf derives a JSON Schema from a Go value's type.
func SchemaOf(v any) map[string]any {
	if v == nil {
		return map[string]any{}
	}
	return typeSchema(reflect.TypeOf(v), 0)
}

var timeType = reflect.TypeOf(time.Time{})
var rawType = reflect.TypeOf(json.RawMessage{})

func typeSchema(t reflect.Type, depth int) map[string]any {
	if depth > 8 {
		return map[string]any{}
	}
	for t.Kind() == reflect.Ptr {
		t = t.Elem()
	}
	if t == timeType {
		return map[string]any{"type": "string", "format": "date-time"}
	}
	if t == rawType {
		return map[string]any{}
	}
	switch t.Kind() {
	case reflect.String:
		return map[string]any{"type": "string"}
	case reflect.Bool:
		return map[string]any{"type": "boolean"}
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64, reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		return map[string]any{"type": "integer"}
	case reflect.Float32, reflect.Float64:
		return map[string]any{"type": "number"}
	case reflect.Slice, reflect.Array:
		return map[string]any{"type": "array", "items": typeSchema(t.Elem(), depth+1)}
	case reflect.Map:
		return map[string]any{"type": "object", "additionalProperties": typeSchema(t.Elem(), depth+1)}
	case reflect.Struct:
		props := map[string]any{}
		var req []string
		for i := 0; i < t.NumField(); i++ {
			f := t.Field(i)
			if !f.IsExported() {
				continue
			}
			name := f.Name
			omit := false
			if tag, ok := f.Tag.Lookup("json"); ok {
				parts := strings.Split(tag, ",")
				if parts[0] == "-" {
					continue
				}
				if parts[0] != "" {
					name = parts[0]
				}
				for _, p := range parts[1:] {
					if p == "omitempty" {
						omit = true
					}
				}
			}
			if f.Anonymous && f.Tag.Get("json") == "" {
				sub := typeSchema(f.Type, depth+1)
				if sp, ok := sub["properties"].(map[string]any); ok {
					for k, v := range sp {
						props[k] = v
					}
					if r, ok := sub["required"].([]string); ok {
						req = append(req, r...)
					}
				}
				continue
			}
			props[name] = typeSchema(f.Type, depth+1)
			if !omit {
				req = append(req, name)
			}
		}
		sort.Strings(req)
		s := map[string]any{"type": "object", "properties": props}
		if len(req) > 0 {
			s["required"] = req
		}
		return s
	}
	return map[string]any{}
}

// ArgSchema is the JSON Schema of a command's input.
func InputSchema(bin string, c *Cmd) map[string]any {
	props := map[string]any{}
	var req []string
	for _, a := range c.Args {
		s := map[string]any{"type": "string", "description": a.Desc}
		if a.Variadic {
			s = map[string]any{"type": "array", "items": map[string]any{"type": "string"}, "description": a.Desc}
		}
		if len(a.Enum) > 0 {
			s["enum"] = a.Enum
		}
		props[a.Name] = s
		if a.Required {
			req = append(req, a.Name)
		}
	}
	flags := map[string]any{}
	for _, f := range append(append([]FlagSpec{}, c.Flags...), GlobalFlags(bin)...) {
		flags[f.Name] = flagSchema(f)
	}
	sort.Strings(req)
	in := map[string]any{"type": "object", "properties": map[string]any{
		"args":  map[string]any{"type": "object", "properties": props, "required": req},
		"flags": map[string]any{"type": "object", "properties": flags},
	}}
	if c.Rest {
		in["properties"].(map[string]any)["rest"] = map[string]any{"type": "array", "items": map[string]any{"type": "string"}, "description": "arguments after --"}
	}
	return in
}

func flagSchema(f FlagSpec) map[string]any {
	s := map[string]any{"description": f.Desc}
	switch f.Type {
	case "int":
		s["type"] = "integer"
	case "float":
		s["type"] = "number"
	case "bool":
		s["type"] = "boolean"
	case "list":
		s["type"] = "array"
		s["items"] = map[string]any{"type": "string"}
	default:
		s["type"] = "string"
	}
	if f.Repeat {
		s = map[string]any{"type": "array", "items": map[string]any{"type": "string"}, "description": f.Desc}
	}
	if len(f.Enum) > 0 {
		s["enum"] = f.Enum
	}
	if f.Default != "" {
		s["default"] = f.Default
	}
	return s
}

// EnvelopeSchema wraps the data schema in the contract envelope.
func EnvelopeSchema(c *Cmd) map[string]any {
	return map[string]any{
		"type":     "object",
		"required": []string{"ok", "cmd"},
		"properties": map[string]any{
			"ok":   map[string]any{"type": "boolean"},
			"cmd":  map[string]any{"type": "string"},
			"tier": map[string]any{"enum": []string{"R", "W", "S", "D"}},
			"data": SchemaOf(c.Out),
			"truncated": map[string]any{"type": "object", "properties": map[string]any{
				"shown": map[string]any{"type": "integer"}, "total": map[string]any{"type": "integer"}, "handle": map[string]any{"type": "string"}}},
			"next": map[string]any{"type": "array", "items": map[string]any{"type": "string"}},
			"log":  map[string]any{"type": "string"},
			"snap": map[string]any{"type": "string"},
			"error": map[string]any{"type": "object", "required": []string{"code", "reason"}, "properties": map[string]any{
				"code": map[string]any{"type": "string"}, "reason": map[string]any{"type": "string"}, "fix": map[string]any{"type": "string"}}},
		},
	}
}

// Descriptor is one row of `commands --format json`.
type Descriptor struct {
	Name      string         `json:"name"`
	Tier      string         `json:"tier"`
	TierNote  string         `json:"tier_note,omitempty"`
	Summary   string         `json:"summary"`
	Args      []ArgSpec      `json:"args"`
	Flags     []FlagSpec     `json:"flags"`
	Rest      bool           `json:"rest,omitempty"`
	Needs     []string       `json:"needs,omitempty"`
	HostAware bool           `json:"host_aware,omitempty"`
	DryRun    bool           `json:"dry_run"`
	Example   string         `json:"example,omitempty"`
	Output    map[string]any `json:"output,omitempty"`
}

func Describe(c *Cmd, withSchema bool) Descriptor {
	d := Descriptor{Name: c.Name(), Tier: string(c.Tier), Summary: c.Summary, Args: nonNilArgs(c.Args), Flags: nonNilFlags(c.Flags),
		Rest: c.Rest, Needs: c.Needs, HostAware: c.HostAware, DryRun: c.Tier != R || c.TierFn != nil, Example: c.Example}
	if c.TierFn != nil {
		d.TierNote = "tier depends on arguments (see summary)"
	}
	if withSchema {
		d.Output = SchemaOf(c.Out)
	}
	return d
}

func nonNilArgs(a []ArgSpec) []ArgSpec {
	if a == nil {
		return []ArgSpec{}
	}
	return a
}
func nonNilFlags(a []FlagSpec) []FlagSpec {
	if a == nil {
		return []FlagSpec{}
	}
	return a
}

func (r *Registry) Describe(tier string, schema bool) []Descriptor {
	out := []Descriptor{}
	for _, c := range r.Cmds {
		if tier != "" && string(c.Tier) != tier && !(c.TierFn != nil && strings.Contains(tier, string(c.Tier))) {
			continue
		}
		out = append(out, Describe(c, schema))
	}
	return out
}

func usageLine(bin string, c *Cmd) string {
	var b strings.Builder
	b.WriteString(bin + " " + c.Name())
	for _, a := range c.Args {
		n := a.Name
		if a.Variadic {
			n += "..."
		}
		if a.Required {
			fmt.Fprintf(&b, " <%s>", n)
		} else {
			fmt.Fprintf(&b, " [%s]", n)
		}
	}
	if len(c.Flags) > 0 {
		b.WriteString(" [flags]")
	}
	if c.Rest {
		b.WriteString(" [-- CMD...]")
	}
	return b.String()
}

func flagLine(f FlagSpec) string {
	s := "  --" + f.Name
	if f.Short != "" {
		s = "  -" + f.Short + ", --" + f.Name
	}
	switch {
	case len(f.Enum) > 0:
		s += " " + strings.Join(f.Enum, "|")
	case f.Type != "bool":
		s += " " + strings.ToUpper(f.Type)
	}
	if f.Desc != "" {
		s += "   " + f.Desc
	}
	if f.Default != "" {
		s += " (default " + f.Default + ")"
	}
	return s
}

// HelpText is the --help of a command, derived from its declaration.
func HelpText(reg *Registry, c *Cmd) string {
	var b strings.Builder
	fmt.Fprintf(&b, "%s\n\n%s\n\ntier: %s", usageLine(reg.Bin, c), c.Summary, c.Tier)
	if c.TierFn != nil {
		b.WriteString(" (can be raised depending on arguments; see summary)")
	}
	if c.Tier != R || c.TierFn != nil {
		b.WriteString("   --dry-run supported")
	}
	b.WriteString("\n")
	if len(c.Args) > 0 {
		b.WriteString("\narguments:\n")
		for _, a := range c.Args {
			fmt.Fprintf(&b, "  %s   %s\n", a.Name, a.Desc)
		}
	}
	if len(c.Flags) > 0 {
		b.WriteString("\nflags:\n")
		for _, f := range c.Flags {
			b.WriteString(flagLine(f) + "\n")
		}
	}
	b.WriteString("\nglobal flags: -o json|text|yaml  --limit N  --bytes N  --fields EXPR  --dry-run  --timeout DUR")
	if c.HostAware {
		b.WriteString("  --on HOST")
	}
	if reg.Bin == "ce" {
		b.WriteString("  -p SLUG")
	}
	b.WriteString("\n")
	if c.Example != "" {
		fmt.Fprintf(&b, "\nexample: %s\n", c.Example)
	}
	return b.String()
}

func TopHelp(reg *Registry) string {
	var b strings.Builder
	fmt.Fprintf(&b, "%s %s: <noun> <verb> [args] [flags]\n\n", reg.Bin, Version)
	nouns := map[string][]string{}
	var order []string
	for _, c := range reg.Cmds {
		n := c.Path[0]
		if _, ok := nouns[n]; !ok {
			order = append(order, n)
		}
		nouns[n] = append(nouns[n], c.Name())
	}
	sort.Strings(order)
	for _, n := range order {
		fmt.Fprintf(&b, "  %-10s %s\n", n, strings.Join(nouns[n], " | "))
	}
	fmt.Fprintf(&b, "\n%s commands --format tree   all commands\n%s <noun> <verb> --help   one command\n", reg.Bin, reg.Bin)
	return b.String()
}

// Tree renders the command tree.
func (r *Registry) Tree() string {
	var b strings.Builder
	for _, c := range r.Cmds {
		tier := string(c.Tier)
		if c.TierFn != nil {
			tier += "*"
		}
		fmt.Fprintf(&b, "%-3s %-34s %s\n", tier, r.Bin+" "+c.Name(), c.Summary)
	}
	return b.String()
}

// Skill generates the SKILL.md that is the only agent documentation.
func (r *Registry) Skill() string {
	var b strings.Builder
	desc := "Host and agent operations CLI (files, services, hosts, repos, Hermes, publishing, mail, audit)."
	if r.Bin == "ce" {
		desc = "Cutting Edge business CLI: projects, 3D model, drawings, cost, offers, sourcing, client pages."
	}
	fmt.Fprintf(&b, "---\nname: %s\ndescription: %s Generated from the command declarations; do not edit by hand.\n---\n\n", r.Bin, desc)
	fmt.Fprintf(&b, "# %s\n\nGenerated by `%s commands --format skill`. Every command prints a JSON envelope when stdout is not a terminal.\n\n", r.Bin, r.Bin)
	b.WriteString("## Contract\n\n")
	b.WriteString("- Envelope: `{ok, cmd, tier, data, truncated?, next?, log?, snap?}` or `{ok:false, cmd, error:{code, reason, fix}}`.\n")
	b.WriteString("- Exit codes: 0 ok, 1 failed, 2 bad usage, 3 not found, 4 refused or needs approval, 5 timeout, 6 unreachable, 7 stale plan.\n")
	b.WriteString("- Handles: `h:` artifact, `p:` plan, `s:` snapshot, `r:` logged run. Any file argument also accepts an `h:` handle.\n")
	b.WriteString("- Tiers: R read (free), W write (automatic snapshot, undo with `oo snap restore s:…`), S send and D destroy (need a person's approval).\n")
	b.WriteString("- S and D: run with `--dry-run` to get a plan `p:…`, then a PERSON runs `oo plan apply p:…` at a terminal. You cannot approve your own plan; without a TTY it exits 4.\n")
	b.WriteString("- Global flags: `-o json|text|yaml`, `--limit N`, `--bytes N`, `--fields EXPR` (JMESPath), `--dry-run`, `--on HOST` (host-aware), `--timeout DUR`")
	if r.Bin == "ce" {
		b.WriteString(", `-p SLUG` (default: project of the cwd)")
	}
	b.WriteString(".\n- A missing dependency returns `DEPENDENCY_MISSING` with a `fix`; an unbuilt command returns `NOT_IMPLEMENTED`. Never treat either as success.\n\n## Commands\n\n")
	last := ""
	for _, c := range r.Cmds {
		if c.Path[0] != last {
			last = c.Path[0]
			fmt.Fprintf(&b, "### %s\n\n", last)
		}
		tier := string(c.Tier)
		if c.TierFn != nil {
			tier += " (can rise)"
		}
		fmt.Fprintf(&b, "- `%s` [%s]: %s\n", usageLine(r.Bin, c), tier, c.Summary)
		for _, f := range c.Flags {
			fmt.Fprintf(&b, "  - `--%s` %s\n", f.Name, strings.TrimSpace(f.Desc))
		}
		if len(c.Needs) > 0 {
			fmt.Fprintf(&b, "  - needs: %s\n", strings.Join(c.Needs, ", "))
		}
	}
	return b.String()
}

// Completion renders a static shell completion script.
func (r *Registry) Completion(shell string) (string, error) {
	var words []string
	flagSet := map[string]bool{}
	for _, c := range r.Cmds {
		words = append(words, c.Name())
		for _, f := range c.Flags {
			flagSet["--"+f.Name] = true
		}
	}
	for _, f := range GlobalFlags(r.Bin) {
		flagSet["--"+f.Name] = true
	}
	var flags []string
	for f := range flagSet {
		flags = append(flags, f)
	}
	sort.Strings(flags)
	nouns := map[string]bool{}
	var nounList []string
	for _, c := range r.Cmds {
		if !nouns[c.Path[0]] {
			nouns[c.Path[0]] = true
			nounList = append(nounList, c.Path[0])
		}
	}
	bin := r.Bin
	switch shell {
	case "bash":
		var b strings.Builder
		fmt.Fprintf(&b, "# bash completion for %s (generated)\n_%s() {\n  local cur=\"${COMP_WORDS[COMP_CWORD]}\" prev=\"${COMP_WORDS[COMP_CWORD-1]}\"\n", bin, bin)
		b.WriteString("  if [[ \"$cur\" == -* ]]; then COMPREPLY=($(compgen -W \"" + strings.Join(flags, " ") + "\" -- \"$cur\")); return; fi\n")
		b.WriteString("  case \"${COMP_WORDS[1]}\" in\n")
		for _, n := range nounList {
			var verbs []string
			for _, c := range r.Cmds {
				if c.Path[0] == n && len(c.Path) > 1 {
					verbs = append(verbs, strings.Join(c.Path[1:], " "))
				}
			}
			if len(verbs) > 0 {
				fmt.Fprintf(&b, "    %s) COMPREPLY=($(compgen -W \"%s\" -- \"$cur\")) ;;\n", n, strings.Join(firstWords(verbs), " "))
			}
		}
		fmt.Fprintf(&b, "    *) COMPREPLY=($(compgen -W \"%s\" -- \"$cur\")) ;;\n  esac\n}\ncomplete -F _%s %s\n", strings.Join(nounList, " "), bin, bin)
		return b.String(), nil
	case "zsh":
		var b strings.Builder
		fmt.Fprintf(&b, "#compdef %s\n_%s() {\n  local -a nouns flags\n  nouns=(%s)\n  flags=(%s)\n  if [[ $words[CURRENT] == -* ]]; then compadd -- $flags; else compadd -- $nouns; fi\n}\n_%s \"$@\"\n",
			bin, bin, strings.Join(nounList, " "), strings.Join(flags, " "), bin)
		return b.String(), nil
	case "fish":
		var b strings.Builder
		fmt.Fprintf(&b, "# fish completion for %s (generated)\n", bin)
		for _, n := range nounList {
			fmt.Fprintf(&b, "complete -c %s -n '__fish_use_subcommand' -a %s\n", bin, n)
		}
		for _, f := range flags {
			fmt.Fprintf(&b, "complete -c %s -l %s\n", bin, strings.TrimPrefix(f, "--"))
		}
		return b.String(), nil
	}
	return "", Usage("shell must be bash, zsh or fish")
}

func firstWords(vs []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, v := range vs {
		w := strings.Fields(v)[0]
		if !seen[w] {
			seen[w] = true
			out = append(out, w)
		}
	}
	return out
}
