package core

import (
	"bytes"
	"encoding/json"
	"fmt"
	"sort"
	"strings"

	jmespath "github.com/jmespath-community/go-jmespath"
	"gopkg.in/yaml.v3"
)

// Generalize round-trips v through JSON so it is plain maps/slices/scalars.
func Generalize(v any) (any, error) {
	b, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	var out any
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.UseNumber()
	if err := dec.Decode(&out); err != nil {
		return nil, err
	}
	return out, nil
}

// ApplyFields runs a JMESPath expression over generic data.
func ApplyFields(data any, expr string) (any, error) {
	if expr == "" {
		return data, nil
	}
	// accept the "a,b.c" shorthand from the spec: comma list of paths becomes a multiselect hash
	if !strings.ContainsAny(expr, "[]{}()|@*&'`\"") {
		parts := strings.Split(expr, ",")
		var items []string
		for _, p := range parts {
			p = strings.TrimSpace(p)
			if p == "" {
				continue
			}
			key := p[strings.LastIndex(p, ".")+1:]
			items = append(items, fmt.Sprintf("%s: %s", key, p))
		}
		if _, isList := data.([]any); isList {
			expr = "[].{" + strings.Join(items, ", ") + "}"
		} else {
			expr = "{" + strings.Join(items, ", ") + "}"
		}
	}
	return jmespath.Search(expr, data)
}

// Truncate caps lists and long strings. It returns the (possibly shortened) data and truncation info.
func Truncate(data any, limit, maxBytes int) (any, int, int, bool) {
	shown, total, cut := 0, 0, false
	var walk func(v any, depth int) any
	walk = func(v any, depth int) any {
		switch x := v.(type) {
		case []any:
			if len(x) > limit && depth <= 1 {
				cut = true
				if total == 0 || len(x) > total {
					shown, total = limit, len(x)
				}
				x = x[:limit]
			}
			out := make([]any, len(x))
			for i := range x {
				out[i] = walk(x[i], depth+1)
			}
			return out
		case map[string]any:
			out := make(map[string]any, len(x))
			for k, vv := range x {
				out[k] = walk(vv, depth+1)
			}
			return out
		case string:
			if len(x) > maxBytes {
				cut = true
				if total == 0 {
					shown, total = maxBytes, len(x)
				}
				s := x[:maxBytes]
				for len(s) > 0 && s[len(s)-1]&0xC0 == 0x80 { // do not split a UTF-8 rune
					s = s[:len(s)-1]
				}
				if len(s) > 0 && s[len(s)-1] >= 0xC0 {
					s = s[:len(s)-1]
				}
				return s + "…"
			}
		}
		return v
	}
	out := walk(data, 0)
	return out, shown, total, cut
}

// RenderText prints an envelope for a human.
func RenderText(env *Envelope) string {
	var b strings.Builder
	if !env.OK {
		fmt.Fprintf(&b, "error %s: %s\n", env.Error.Code, env.Error.Reason)
		if env.Error.Fix != "" {
			fmt.Fprintf(&b, "  fix: %s\n", env.Error.Fix)
		}
		return b.String()
	}
	if env.Tier != "" && env.Tier != "R" {
		fmt.Fprintf(&b, "%s [%s]\n", env.Cmd, env.Tier)
	}
	g, _ := Generalize(env.Data)
	if m, ok := g.(map[string]any); ok {
		if t, ok := m["text"].(string); ok && len(m) == 1 {
			b.WriteString(strings.TrimRight(t, "\n") + "\n")
			return b.String()
		}
	}
	renderValue(&b, g, 0, true)
	if env.Truncated != nil {
		fmt.Fprintf(&b, "… truncated: showing %d of %d (full: %s)\n", env.Truncated.Shown, env.Truncated.Total, env.Truncated.Handle)
	}
	if env.Snap != "" {
		fmt.Fprintf(&b, "snapshot: %s (undo: oo snap restore %s)\n", env.Snap, env.Snap)
	}
	if len(env.Next) > 0 {
		b.WriteString("next:\n")
		for _, n := range env.Next {
			fmt.Fprintf(&b, "  %s\n", n)
		}
	}
	return b.String()
}

func scalar(v any) (string, bool) {
	switch x := v.(type) {
	case nil:
		return "-", true
	case string:
		if strings.Contains(x, "\n") {
			return "", false
		}
		return x, true
	case json.Number:
		return x.String(), true
	case bool:
		return fmt.Sprint(x), true
	case float64:
		return fmt.Sprint(x), true
	}
	return "", false
}

func renderValue(b *strings.Builder, v any, ind int, top bool) {
	pad := strings.Repeat("  ", ind)
	switch x := v.(type) {
	case map[string]any:
		keys := make([]string, 0, len(x))
		for k := range x {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			if s, ok := scalar(x[k]); ok {
				fmt.Fprintf(b, "%s%s: %s\n", pad, k, s)
				continue
			}
			if str, ok := x[k].(string); ok {
				fmt.Fprintf(b, "%s%s: |\n", pad, k)
				for _, ln := range strings.Split(strings.TrimRight(str, "\n"), "\n") {
					fmt.Fprintf(b, "%s  %s\n", pad, ln)
				}
				continue
			}
			fmt.Fprintf(b, "%s%s:\n", pad, k)
			renderValue(b, x[k], ind+1, false)
		}
	case []any:
		if len(x) == 0 {
			fmt.Fprintf(b, "%s(none)\n", pad)
			return
		}
		if rows, cols, ok := tableOf(x); ok {
			renderTable(b, rows, cols, pad)
			return
		}
		for _, it := range x {
			if s, ok := scalar(it); ok {
				fmt.Fprintf(b, "%s- %s\n", pad, s)
			} else {
				fmt.Fprintf(b, "%s-\n", pad)
				renderValue(b, it, ind+1, false)
			}
		}
	default:
		if s, ok := scalar(v); ok {
			fmt.Fprintf(b, "%s%s\n", pad, s)
		} else if str, ok := v.(string); ok {
			fmt.Fprintf(b, "%s%s\n", pad, strings.TrimRight(str, "\n"))
		}
	}
}

func tableOf(x []any) ([]map[string]string, []string, bool) {
	var rows []map[string]string
	colset := map[string]bool{}
	for _, it := range x {
		m, ok := it.(map[string]any)
		if !ok {
			return nil, nil, false
		}
		row := map[string]string{}
		for k, v := range m {
			s, ok := scalar(v)
			if !ok {
				continue
			}
			row[k] = s
			colset[k] = true
		}
		rows = append(rows, row)
	}
	var cols []string
	for c := range colset {
		cols = append(cols, c)
	}
	sort.Strings(cols)
	if len(cols) == 0 || len(cols) > 9 {
		return nil, nil, false
	}
	return rows, cols, true
}

func renderTable(b *strings.Builder, rows []map[string]string, cols []string, pad string) {
	w := make([]int, len(cols))
	for i, c := range cols {
		w[i] = len(c)
	}
	for _, r := range rows {
		for i, c := range cols {
			if l := len([]rune(r[c])); l > w[i] {
				w[i] = min(l, 60)
			}
		}
	}
	line := func(get func(string) string) {
		b.WriteString(pad)
		for i, c := range cols {
			s := get(c)
			if r := []rune(s); len(r) > 60 {
				s = string(r[:59]) + "…"
			}
			fmt.Fprintf(b, "%-*s  ", w[i], s)
		}
		b.WriteString("\n")
	}
	line(func(c string) string { return strings.ToUpper(c) })
	for _, r := range rows {
		r := r
		line(func(c string) string { return r[c] })
	}
}

// RenderYAML renders the envelope as YAML.
func RenderYAML(env *Envelope) (string, error) {
	g, err := Generalize(env)
	if err != nil {
		return "", err
	}
	b, err := yaml.Marshal(g)
	return string(b), err
}
