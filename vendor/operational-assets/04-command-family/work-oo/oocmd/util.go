// Package oocmd declares the oo command set.
package oocmd

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"oo/core"
)

// tool resolves a wrapped tool or returns the structured missing-dependency error.
func tool(c *core.Ctx, name string) (string, *core.Err) {
	p, ok := c.Env.Tool(name)
	if !ok {
		d := core.CheckDep(c.Env, name)
		return "", core.MissingDep(name, d.Fix)
	}
	return p, nil
}

func timeout(c *core.Ctx, def time.Duration) time.Duration {
	if c.G.Timeout > 0 {
		return c.G.Timeout
	}
	return def
}

// run executes a wrapped tool with the clean environment.
func run(c *core.Ctx, name string, args []string, d time.Duration, extraEnv ...string) core.ExecResult {
	return core.Exec(core.ExecOpts{Name: name, Args: args, Timeout: d, Env: core.CleanEnv(extraEnv...)})
}

func runIn(c *core.Ctx, dir, name string, args []string, d time.Duration, extraEnv ...string) core.ExecResult {
	return core.Exec(core.ExecOpts{Name: name, Args: args, Dir: dir, Timeout: d, Env: core.CleanEnv(extraEnv...)})
}

func failFrom(what string, r core.ExecResult) *core.Err {
	if r.TimedOut {
		return core.E("TIMEOUT", what+" timed out", "retry with a longer --timeout")
	}
	msg := strings.TrimSpace(string(r.Stderr))
	if msg == "" {
		msg = strings.TrimSpace(string(r.Stdout))
	}
	if r.Err != nil && msg == "" {
		msg = r.Err.Error()
	}
	if len(msg) > 600 {
		msg = msg[:600] + "…"
	}
	return core.E("FAILED", fmt.Sprintf("%s exited %d: %s", what, r.Exit, msg), "")
}

func tail(b []byte, n int) string {
	s := strings.TrimRight(string(b), "\n")
	lines := strings.Split(s, "\n")
	if len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	return strings.Join(lines, "\n")
}

func head(b []byte, n int) string {
	lines := strings.Split(strings.TrimRight(string(b), "\n"), "\n")
	if len(lines) > n {
		lines = lines[:n]
	}
	return strings.Join(lines, "\n")
}

func compile(re string) (*regexp.Regexp, *core.Err) {
	if re == "" {
		return nil, nil
	}
	r, err := regexp.Compile(re)
	if err != nil {
		return nil, core.Usage("bad regular expression %q: %v", re, err)
	}
	return r, nil
}

var plainWord = regexp.MustCompile(`^[A-Za-z0-9_@%+=:,./-]+$`)

func shellQuote(s string) string {
	if s == "" {
		return "''"
	}
	if plainWord.MatchString(s) {
		return s
	}
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

func joinQuoted(args []string) string {
	q := make([]string, len(args))
	for i, a := range args {
		q[i] = shellQuote(a)
	}
	return strings.Join(q, " ")
}

// hermesHome resolves the Hermes home of a profile ("" = default).
func hermesHome(c *core.Ctx, profile string) string {
	h := c.Env.Expand(c.Env.Cfg.Hermes.Home)
	if v := c.Env.Getenv("OO_HERMES_HOME"); v != "" {
		h = v
	}
	if profile == "" || profile == "default" {
		return h
	}
	return filepath.Join(h, "profiles", profile)
}

// readOnlyCmd decides whether a command may run under a read-tier command (peek, wait).
func readOnlyCmd(args []string) *core.Err {
	if len(args) == 0 {
		return core.Usage("empty command")
	}
	name := filepath.Base(args[0])
	deny := core.Ef("REFUSED", "use `oo host run local -- …` (tier W) for commands that may change state", "%q is not on the read-only command list", name)
	has := func(flags ...string) bool {
		for _, a := range args[1:] {
			for _, f := range flags {
				if a == f || strings.HasPrefix(a, f+"=") {
					return true
				}
			}
		}
		return false
	}
	switch name {
	case "ls", "cat", "head", "tail", "wc", "stat", "file", "date", "uname", "which", "df", "du", "ps", "ss", "free", "uptime", "id", "whoami", "pwd",
		"echo", "grep", "rg", "tree", "readlink", "realpath", "basename", "dirname", "sha256sum", "md5sum", "sort", "uniq", "cut", "test", "[", "true", "false", "hostname", "nproc", "lsblk", "ip", "env", "printenv", "journalctl", "jq", "column", "nl", "tac":
		if name == "env" || name == "printenv" {
			return core.Ef("REFUSED", "read specific variables through your own config", "%s could print secrets", name)
		}
		if name == "ip" && len(args) > 1 && !(args[1] == "addr" || args[1] == "a" || args[1] == "route" || args[1] == "link" || args[1] == "r") {
			return deny
		}
		if name == "journalctl" && has("--rotate", "--vacuum-size", "--vacuum-time", "--flush") {
			return deny
		}
		return nil
	case "find":
		if has("-exec", "-execdir", "-delete", "-ok", "-fprint", "-fls") {
			return deny
		}
		return nil
	case "git":
		for _, a := range args[1:] {
			if strings.HasPrefix(a, "-") {
				continue
			}
			switch a {
			case "log", "show", "diff", "status", "ls-files", "rev-parse", "branch", "remote", "describe", "blame", "shortlog", "rev-list", "cat-file", "ls-tree", "config":
				if a == "config" && !has("--get", "--list", "-l") {
					return deny
				}
				if a == "branch" && (has("-d", "-D", "-m", "-M", "-c", "-C") || len(args) > 3) {
					return deny
				}
				return nil
			}
			return deny
		}
		return deny
	case "systemctl":
		for _, a := range args[1:] {
			if strings.HasPrefix(a, "-") {
				continue
			}
			switch a {
			case "status", "show", "list-units", "list-unit-files", "list-timers", "is-active", "is-enabled", "is-failed", "cat":
				return nil
			}
			return deny
		}
		return deny
	case "curl":
		if has("-X", "--request", "-d", "--data", "--data-raw", "--data-binary", "-F", "--form", "-T", "--upload-file", "-o", "--output", "-O") {
			return deny
		}
		return nil
	case "sed":
		if has("-i", "--in-place") {
			return deny
		}
		return nil
	}
	return deny
}

func putHandle(c *core.Ctx, b []byte) string {
	h, _, err := c.Env.PutHandle(b)
	if err != nil {
		return ""
	}
	return h
}

func jsonCompact(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func sortedKeys[V any](m map[string]V) []string {
	ks := make([]string, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	return ks
}

func bufLines(b []byte) []string {
	s := strings.TrimRight(string(bytes.ReplaceAll(b, []byte("\r\n"), []byte("\n"))), "\n")
	if s == "" {
		return nil
	}
	return strings.Split(s, "\n")
}

func exists(p string) bool { _, err := os.Stat(p); return err == nil }

func ago(t time.Time, now time.Time) string {
	d := now.Sub(t)
	switch {
	case d < time.Minute:
		return fmt.Sprintf("%ds", int(d.Seconds()))
	case d < time.Hour:
		return fmt.Sprintf("%dm", int(d.Minutes()))
	case d < 48*time.Hour:
		return fmt.Sprintf("%dh", int(d.Hours()))
	}
	return fmt.Sprintf("%dd", int(d.Hours()/24))
}
