package oocmd

import (
	"bytes"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"oo/core"
)

type CheckFailure struct {
	ID      string `json:"id"`
	Message string `json:"message,omitempty"`
	Repeat  int    `json:"repeat"` // consecutive runs this failure has been seen
	New     bool   `json:"new"`
}

type CheckOut struct {
	Path     string         `json:"path"`
	Suite    string         `json:"suite"`
	Pass     bool           `json:"pass"`
	Passed   int            `json:"passed"`
	Failed   int            `json:"failed"`
	Skipped  int            `json:"skipped"`
	DurMS    int64          `json:"dur_ms"`
	Failures []CheckFailure `json:"failures"`
	NewFail  []string       `json:"new_failures"`
	Fixed    []string       `json:"fixed_since_last"`
	Still    []string       `json:"still_failing"`
	Last     string         `json:"last_run,omitempty"`
	Handle   string         `json:"output_handle"`
	Note     string         `json:"note,omitempty"`
}

type checkState struct {
	At       string         `json:"at"`
	Suite    string         `json:"suite"`
	Failures map[string]int `json:"failures"` // id -> consecutive count
}

func detectSuite(dir string) string {
	switch {
	case exists(filepath.Join(dir, "go.mod")):
		return "go"
	case exists(filepath.Join(dir, "pytest.ini")) || exists(filepath.Join(dir, "pyproject.toml")) || exists(filepath.Join(dir, "conftest.py")) || exists(filepath.Join(dir, "tests")) || exists(filepath.Join(dir, "setup.cfg")):
		return "pytest"
	case exists(filepath.Join(dir, "package.json")):
		return "npm"
	}
	return ""
}

type goEvent struct {
	Action  string
	Package string
	Test    string
	Output  string
}

func checkCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"check"}, Tier: core.R, Summary: "Run a project's tests: pass/fail, delta vs the last run and a repeat counter per failure (exit 0 even when tests fail: read data.pass)",
		Args: []core.ArgSpec{{Name: "path", Type: "path", Desc: "project directory (default: cwd)"}},
		Flags: []core.FlagSpec{
			{Name: "suite", Type: "string", Enum: []string{"auto", "pytest", "go", "npm"}, Default: "auto"},
			{Name: "only-failed", Type: "bool", Desc: "re-run only what failed last time"},
			{Name: "since-last", Type: "bool", Desc: "list only failures that are new since the last run"},
		},
		Out: CheckOut{},
		Run: func(c *core.Ctx) (any, error) {
			dir := c.Env.Cwd
			if c.Arg(0) != "" {
				dir = c.Env.Expand(c.Arg(0))
			}
			dir, _ = filepath.Abs(dir)
			if st, err := os.Stat(dir); err != nil || !st.IsDir() {
				return nil, core.NotFound("%s is not a directory", dir)
			}
			suite := c.Str("suite")
			if suite == "auto" {
				if suite = detectSuite(dir); suite == "" {
					return nil, core.Ef("NOT_FOUND", "pass --suite pytest|go|npm", "no go.mod, pytest config or package.json in %s", dir)
				}
			}
			stDir := filepath.Join(c.Env.StateDir, "check")
			_ = os.MkdirAll(stDir, 0o700)
			stFile := filepath.Join(stDir, core.Sha(dir + "|" + suite)[:16]+".json")
			var last checkState
			if b, err := os.ReadFile(stFile); err == nil {
				_ = json.Unmarshal(b, &last)
			}
			if last.Failures == nil {
				last.Failures = map[string]int{}
			}
			var only []string
			if c.Bool("only-failed") {
				only = sortedKeys(last.Failures)
				if len(only) == 0 {
					return CheckOut{Path: dir, Suite: suite, Pass: true, Failures: []CheckFailure{}, NewFail: []string{}, Fixed: []string{}, Still: []string{},
						Last: last.At, Note: "nothing failed last time; nothing re-run"}, nil
				}
			}
			start := time.Now()
			out := CheckOut{Path: dir, Suite: suite, Failures: []CheckFailure{}, NewFail: []string{}, Fixed: []string{}, Still: []string{}, Last: last.At}
			failed := map[string]string{}
			var raw []byte
			d := timeout(c, 15*time.Minute)
			switch suite {
			case "go":
				g, e := tool(c, "go")
				if e != nil {
					return nil, e
				}
				var runs [][]string
				if len(only) > 0 {
					byPkg := map[string][]string{}
					for _, id := range only {
						pkg, test, ok := strings.Cut(id, "#")
						if !ok || test == "" {
							continue
						}
						byPkg[pkg] = append(byPkg[pkg], "^"+strings.ReplaceAll(test, "/", "$/^")+"$")
					}
					for pkg, tests := range byPkg {
						runs = append(runs, []string{"test", "-json", "-count=1", pkg, "-run", strings.Join(tests, "|")})
					}
				} else {
					runs = [][]string{{"test", "-json", "-count=1", "./..."}}
				}
				for _, args := range runs {
					r := runIn(c, dir, g, args, d, "GOTOOLCHAIN=local", "CGO_ENABLED=0")
					if r.TimedOut {
						return nil, core.E("TIMEOUT", "tests did not finish", "raise --timeout")
					}
					raw = append(raw, r.Stdout...)
					raw = append(raw, r.Stderr...)
					outputs := map[string]*strings.Builder{}
					buildFail := false
					for _, ln := range bufLines(r.Stdout) {
						var ev goEvent
						if json.Unmarshal([]byte(ln), &ev) != nil {
							continue
						}
						key := ev.Package + "#" + ev.Test
						switch ev.Action {
						case "output":
							if outputs[key] == nil {
								outputs[key] = &strings.Builder{}
							}
							outputs[key].WriteString(ev.Output)
						case "pass":
							if ev.Test != "" {
								out.Passed++
							}
						case "skip":
							if ev.Test != "" {
								out.Skipped++
							}
						case "fail":
							if ev.Test != "" {
								failed[key] = lastMeaningful(outputs[key])
							} else if ev.Package != "" && !hasFailedTest(failed, ev.Package) {
								failed[ev.Package+"#"] = lastMeaningful(outputs[key]) // build failure or package-level failure
								buildFail = true
							}
						}
					}
					_ = buildFail
					if r.Exit != 0 && len(failed) == 0 && !strings.Contains(string(r.Stdout), `"Action":"pass"`) {
						failed["build#"] = tail(r.Stderr, 8)
					}
				}
			case "pytest":
				py := filepath.Join(dir, ".venv", "bin", "python")
				if !exists(py) {
					for _, n := range sortedKeys(c.Env.Cfg.Venvs) {
						if p := filepath.Join(c.Env.Expand(c.Env.Cfg.Venvs[n]), "bin", "python"); exists(p) && exists(filepath.Join(filepath.Dir(p), "pytest")) {
							py = p
							break
						}
					}
				}
				if !exists(py) {
					return nil, core.MissingDep("pytest", core.CheckDep(c.Env, "pytest").Fix)
				}
				xmlFile := filepath.Join(os.TempDir(), "oo-junit-"+core.Sha(dir)[:8]+".xml")
				defer os.Remove(xmlFile)
				args := []string{"-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", "--junitxml=" + xmlFile}
				if len(only) > 0 {
					var names []string
					for _, id := range only {
						names = append(names, id[strings.LastIndex(id, "::")+2:])
					}
					args = append(args, "-k", strings.Join(names, " or "))
				}
				r := runIn(c, dir, py, args, d, "PYTHONDONTWRITEBYTECODE=1")
				if r.TimedOut {
					return nil, core.E("TIMEOUT", "tests did not finish", "raise --timeout")
				}
				raw = append(r.Stdout, r.Stderr...)
				b, err := os.ReadFile(xmlFile)
				if err != nil {
					return nil, core.E("FAILED", "pytest produced no report: "+tail(raw, 6), "")
				}
				var js struct {
					Suites []struct {
						Cases []struct {
							Class   string `xml:"classname,attr"`
							Name    string `xml:"name,attr"`
							Failure *struct {
								Msg string `xml:"message,attr"`
							} `xml:"failure"`
							Error *struct {
								Msg string `xml:"message,attr"`
							} `xml:"error"`
							Skipped *struct{} `xml:"skipped"`
						} `xml:"testcase"`
					} `xml:"testsuite"`
				}
				if err := xml.Unmarshal(b, &js); err != nil {
					var one struct {
						Cases []struct {
							Class   string `xml:"classname,attr"`
							Name    string `xml:"name,attr"`
							Failure *struct {
								Msg string `xml:"message,attr"`
							} `xml:"failure"`
							Error *struct {
								Msg string `xml:"message,attr"`
							} `xml:"error"`
							Skipped *struct{} `xml:"skipped"`
						} `xml:"testcase"`
					}
					if err2 := xml.Unmarshal(b, &one); err2 != nil {
						return nil, core.E("FAILED", "cannot read junit report", "")
					}
					for _, tc := range one.Cases {
						switch {
						case tc.Failure != nil:
							failed[tc.Class+"::"+tc.Name] = truncRunes(tc.Failure.Msg, 200)
						case tc.Error != nil:
							failed[tc.Class+"::"+tc.Name] = truncRunes(tc.Error.Msg, 200)
						case tc.Skipped != nil:
							out.Skipped++
						default:
							out.Passed++
						}
					}
				}
				for _, s := range js.Suites {
					for _, tc := range s.Cases {
						switch {
						case tc.Failure != nil:
							failed[tc.Class+"::"+tc.Name] = truncRunes(tc.Failure.Msg, 200)
						case tc.Error != nil:
							failed[tc.Class+"::"+tc.Name] = truncRunes(tc.Error.Msg, 200)
						case tc.Skipped != nil:
							out.Skipped++
						default:
							out.Passed++
						}
					}
				}
			case "npm":
				npm, e := tool(c, "npm")
				if e != nil {
					return nil, e
				}
				r := runIn(c, dir, npm, []string{"test", "--silent"}, d)
				if r.TimedOut {
					return nil, core.E("TIMEOUT", "tests did not finish", "raise --timeout")
				}
				raw = append(r.Stdout, r.Stderr...)
				if r.Exit != 0 {
					failed["npm test"] = fmt.Sprintf("exit %d: %s", r.Exit, tail(raw, 3))
				} else {
					out.Passed = 1
					out.Note = "npm reports only pass/fail of the whole script"
				}
			}
			out.DurMS = time.Since(start).Milliseconds()
			out.Handle = putHandle(c, bytes.TrimSpace(raw))
			out.Failed = len(failed)
			out.Pass = out.Failed == 0
			cur := map[string]int{}
			for _, id := range sortedKeys(failed) {
				n := last.Failures[id] + 1
				cur[id] = n
				f := CheckFailure{ID: id, Message: truncRunes(strings.TrimSpace(failed[id]), 240), Repeat: n, New: last.Failures[id] == 0}
				if f.New {
					out.NewFail = append(out.NewFail, id)
				} else {
					out.Still = append(out.Still, id)
				}
				if c.Bool("since-last") && !f.New {
					continue
				}
				out.Failures = append(out.Failures, f)
			}
			for id := range last.Failures {
				if _, still := cur[id]; !still && (len(only) == 0 || contains(only, id)) {
					out.Fixed = append(out.Fixed, id)
				}
			}
			sort.Strings(out.Fixed)
			next := cur
			if len(only) > 0 { // keep failures we did not re-run
				for id, n := range last.Failures {
					if !contains(only, id) {
						next[id] = n
					}
				}
			}
			b, _ := json.Marshal(checkState{At: c.Env.Now().UTC().Format(time.RFC3339), Suite: suite, Failures: next})
			_ = os.WriteFile(stFile, b, 0o600)
			return out, nil
		},
		Next: func(c *core.Ctx, d any) []string {
			if o := d.(CheckOut); !o.Pass {
				return []string{"oo check --only-failed", "oo peek " + o.Handle + " --grep FAIL"}
			}
			return nil
		},
	}
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func hasFailedTest(failed map[string]string, pkg string) bool {
	for k := range failed {
		if strings.HasPrefix(k, pkg+"#") {
			return true
		}
	}
	return false
}

func lastMeaningful(b *strings.Builder) string {
	if b == nil {
		return ""
	}
	var keep []string
	for _, ln := range strings.Split(b.String(), "\n") {
		t := strings.TrimSpace(ln)
		if t == "" || strings.HasPrefix(t, "=== RUN") || strings.HasPrefix(t, "--- FAIL") || strings.HasPrefix(t, "--- PASS") || t == "FAIL" {
			continue
		}
		keep = append(keep, t)
	}
	if len(keep) > 3 {
		keep = keep[len(keep)-3:]
	}
	return strings.Join(keep, " | ")
}
