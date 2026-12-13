package tests

import (
	"encoding/json"
	"flag"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"

	"oo/core"
)

var update = flag.Bool("update", false, "rewrite the golden contract files")
var nowFn = time.Now

// ---------- schema validation and shapes ----------

func validate(schema map[string]any, v any, path string) []string {
	var errs []string
	t, _ := schema["type"].(string)
	if t == "" {
		return nil
	}
	isNum := func(v any) bool {
		switch v.(type) {
		case json.Number, float64:
			return true
		}
		return false
	}
	switch t {
	case "object":
		m, ok := v.(map[string]any)
		if !ok {
			return []string{fmt.Sprintf("%s: want object, got %T", path, v)}
		}
		props, _ := schema["properties"].(map[string]any)
		if req, ok := schema["required"].([]string); ok {
			for _, r := range req {
				if _, has := m[r]; !has {
					errs = append(errs, fmt.Sprintf("%s: missing required %q", path, r))
				}
			}
		}
		for k, val := range m {
			if ps, ok := props[k].(map[string]any); ok {
				errs = append(errs, validate(ps, val, path+"."+k)...)
			} else if ap, ok := schema["additionalProperties"].(map[string]any); ok {
				errs = append(errs, validate(ap, val, path+"."+k)...)
			} else if props != nil && schema["additionalProperties"] == nil {
				errs = append(errs, fmt.Sprintf("%s: unexpected field %q (not in the schema)", path, k))
			}
		}
	case "array":
		if v == nil {
			return []string{path + ": null where an array is declared"}
		}
		a, ok := v.([]any)
		if !ok {
			return []string{fmt.Sprintf("%s: want array, got %T", path, v)}
		}
		if is, ok := schema["items"].(map[string]any); ok {
			for i, it := range a {
				errs = append(errs, validate(is, it, fmt.Sprintf("%s[%d]", path, i))...)
			}
		}
	case "string":
		if _, ok := v.(string); !ok {
			errs = append(errs, fmt.Sprintf("%s: want string, got %T", path, v))
		}
	case "integer", "number":
		if !isNum(v) {
			errs = append(errs, fmt.Sprintf("%s: want number, got %T", path, v))
		}
	case "boolean":
		if _, ok := v.(bool); !ok {
			errs = append(errs, fmt.Sprintf("%s: want bool, got %T", path, v))
		}
	}
	return errs
}

func shape(v any) any {
	switch x := v.(type) {
	case map[string]any:
		m := map[string]any{}
		for k, val := range x {
			m[k] = shape(val)
		}
		return m
	case []any:
		if len(x) == 0 {
			return "[]"
		}
		return []any{shape(x[0])}
	case string:
		return "string"
	case json.Number, float64:
		return "number"
	case bool:
		return "bool"
	case nil:
		return "null"
	}
	return fmt.Sprintf("%T", v)
}

type golden struct {
	Command string         `json:"command"`
	Tier    string         `json:"tier"`
	Desc    any            `json:"declaration"`
	Input   map[string]any `json:"input_schema"`
	Output  map[string]any `json:"output_schema"`
	Shape   any            `json:"data_shape,omitempty"`
	Code    string         `json:"error_code,omitempty"`
}

// testRoot is fixed at start: commands under test may change the working directory.
var testRoot = func() string { d, _ := os.Getwd(); return filepath.Dir(d) }()

func goldenPath(bin, cmd string) string {
	return filepath.Join(testRoot, "testdata", "golden", bin, strings.ReplaceAll(cmd, " ", "_")+".json")
}

// ---------- steps ----------

type step struct {
	bin   string
	args  []string
	code  string // expected error code, "" = success
	gate  bool   // S or D: dry-run gives a plan, a direct run exits 4, apply with an approver runs it
	skip  func(h *H) string
	check func(t *testing.T, h *H, r *core.Result)
	pre   func(t *testing.T, h *H)
	nogld bool
	run   func(t *testing.T, h *H) // custom body, replaces bin/args execution
}

func cmdName(r *core.Result) (string, string) {
	parts := strings.SplitN(r.Env.Cmd, " ", 2)
	return parts[0], r.Env.Cmd
}

func (h *H) gate(t *testing.T, s step) *core.Result {
	t.Helper()
	dry := h.Run(s.bin, append(append([]string{}, s.args...), "--dry-run")...)
	if !dry.Env.OK {
		t.Fatalf("dry-run of %v failed: %+v", s.args, dry.Env.Error)
	}
	pd := Data(t, dry)
	plan, _ := pd["plan"].(string)
	if !strings.HasPrefix(plan, "p:") || pd["precondition"] == "" {
		t.Fatalf("dry-run gave no plan: %v", pd)
	}
	direct := h.Run(s.bin, s.args...)
	if direct.Env.OK || direct.Exit != 4 || direct.Env.Error.Code != "NEEDS_APPROVAL" {
		t.Fatalf("running %v without approval must exit 4 NEEDS_APPROVAL, got ok=%v exit=%d %+v", s.args, direct.Env.OK, direct.Exit, direct.Env.Error)
	}
	// apply as the approver
	h.Appr.yes = true
	app := h.Run("oo", "plan", "apply", plan)
	if !app.Env.OK {
		t.Fatalf("apply of %v failed: %+v", s.args, app.Env.Error)
	}
	h.record(t, app, false, false)
	ad := Data(t, app)
	inner, _ := json.Marshal(ad["result"])
	g, _ := core.Generalize(json.RawMessage(inner))
	var rawAny any
	_ = json.Unmarshal(inner, &rawAny)
	_ = g
	return &core.Result{Env: core.Envelope{OK: true, Cmd: dry.Env.Cmd, Tier: dry.Env.Tier, Data: rawAny}, Exit: 0}
}

func TestContracts(t *testing.T) {
	h := NewH(t)
	goldSeen = map[string]bool{}
	goldTest, goldCode = map[string]string{}, map[string]string{}
	var specCmds []string
	for _, c := range h.OO.Cmds {
		specCmds = append(specCmds, "oo "+c.Name())
	}
	for _, c := range h.CE.Cmds {
		specCmds = append(specCmds, "ce "+c.Name())
	}
	var steps []step
	steps = append(steps, ceSteps(h)...)
	steps = append(steps, ooSteps(h)...)
	steps = append(steps, customSteps(h)...)
	for i, s := range steps {
		s := s
		name := fmt.Sprintf("%03d %s %s", i, s.bin, strings.Join(s.args, " "))
		t.Run(name, func(t *testing.T) {
			if s.skip != nil {
				if why := s.skip(h); why != "" {
					t.Skip(why)
				}
			}
			if s.run != nil {
				s.run(t, h)
				return
			}
			if s.pre != nil {
				s.pre(t, h)
			}
			var r *core.Result
			if s.gate {
				r = h.gate(t, s)
			} else {
				r = h.Run(s.bin, s.args...)
				if s.code == "" && !r.Env.OK {
					t.Fatalf("want ok, got %+v (exit %d)", r.Env.Error, r.Exit)
				}
				if s.code != "" {
					if r.Env.OK || r.Env.Error.Code != s.code {
						t.Fatalf("want error %s, got ok=%v %+v", s.code, r.Env.OK, r.Env.Error)
					}
					if r.Exit != core.ExitCode(s.code) {
						t.Fatalf("exit %d does not match code %s", r.Exit, s.code)
					}
				}
			}
			if r.Env.OK {
				if s.check != nil {
					s.check(t, h, r)
				}
			}
			h.record(t, r, s.gate, s.nogld)
		})
	}
	// every declared command must have been exercised by a step
	missing := []string{}
	for _, c := range specCmds {
		if !h.Covered[c] {
			missing = append(missing, c)
		}
	}
	sort.Strings(missing)
	if len(missing) > 0 && !t.Failed() {
		t.Errorf("commands without a contract step: %v", missing)
	}
	// every declared command must also have a golden contract file
	noGold := []string{}
	for _, c := range specCmds {
		bin, cmd, _ := strings.Cut(c, " ")
		if _, err := os.Stat(goldenPath(bin, cmd)); err != nil {
			noGold = append(noGold, c)
		}
	}
	sort.Strings(noGold)
	if len(noGold) > 0 && !t.Failed() {
		t.Errorf("commands without a golden contract: %v", noGold)
	}
	syncCoverage(t, h, specCmds)
}

var goldSeen = map[string]bool{}

// record validates a result against its declared schema and compares it with the golden contract.
func (h *H) record(t *testing.T, r *core.Result, gate, nogld bool) {
	t.Helper()
	seen := goldSeen
	bin, cmd := cmdName(r)
	full := cmd
	reg := h.OO
	if bin == "ce" {
		reg = h.CE
	}
	command, n := reg.Find(strings.Fields(strings.TrimPrefix(full, bin+" ")))
	if command == nil || n == 0 {
		t.Fatalf("result names an unknown command %q", full)
	}
	if nogld || seen[full] {
		return
	}
	seen[full] = true
	goldTest[full] = t.Name()
	if !r.Env.OK {
		goldCode[full] = r.Env.Error.Code
	}
	// output must conform to the declared schema
	g := golden{Command: full, Tier: string(command.Tier), Desc: core.Describe(command, false), Input: core.InputSchema(bin, command), Output: core.SchemaOf(command.Out)}
	if r.Env.OK {
		gen, _ := core.Generalize(r.Env.Data)
		if errs := validate(core.SchemaOf(command.Out), gen, "data"); len(errs) > 0 && !(gate) {
			t.Errorf("output does not match the declared schema:\n%s", strings.Join(errs, "\n"))
		} else if len(errs) > 0 {
			t.Errorf("applied output does not match the declared schema:\n%s", strings.Join(errs, "\n"))
		}
		g.Shape = shape(gen)
	} else {
		g.Code = r.Env.Error.Code
	}
	b, _ := json.MarshalIndent(g, "", " ")
	b = append(b, '\n')
	p := goldenPath(bin, full[len(bin)+1:])
	if *update {
		_ = os.MkdirAll(filepath.Dir(p), 0o755)
		if err := os.WriteFile(p, b, 0o644); err != nil {
			t.Fatal(err)
		}
		return
	}
	want, err := os.ReadFile(p)
	if err != nil {
		t.Fatalf("no golden file %s: run `go test ./tests -run TestContracts -update` and review the diff", p)
	}
	if string(want) != string(b) {
		t.Errorf("the contract of %q changed (golden %s):\n--- want\n%s\n--- got\n%s\nIf this is intended: go test ./tests -run TestContracts -update", full, p, want, b)
	}
}

// ---------- the ce flow (order matters) ----------

func chromiumSkip(h *H) string {
	if _, ok := h.Env.Chromium(); !ok {
		return "chromium not available"
	}
	if !exists(h.Env.Cfg.CE.ChromiumLibs) {
		return "chromium libs not available"
	}
	return ""
}

func ceSteps(h *H) []step {
	P := "demo-wall"
	root := h.path("projects", P)
	copyModel := func(t *testing.T, h *H) {
		b, err := os.ReadFile(filepath.Join(testRoot, "testdata", "fixture", "model.yaml"))
		if err != nil {
			t.Fatal(err)
		}
		write(t, filepath.Join(root, "01-design", "model.yaml"), string(b), 0o644)
	}
	ce := func(args ...string) []string { return append([]string{"-p", P}, args...) }
	dxf := "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n0\nLWPOLYLINE\n90\n4\n70\n1\n10\n0\n20\n0\n10\n4000\n20\n0\n10\n4000\n20\n3000\n10\n0\n20\n3000\n0\nENDSEC\n0\nEOF\n"
	return []step{
		{bin: "ce", args: []string{"project", "new", P, "--client", "Demo BV", "--site", "Straat 1, Utrecht"}, check: func(t *testing.T, h *H, r *core.Result) {
			if !exists(filepath.Join(root, "project.yaml")) || r.Env.Snap == "" {
				t.Fatal("project.yaml missing or no snapshot taken")
			}
		}},
		{bin: "ce", args: []string{"project", "new", P, "--client", "Again"}, code: "REFUSED", nogld: true},
		{bin: "ce", args: []string{"project", "ls"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != "1" {
				t.Fatal("expected one project")
			}
		}},
		{bin: "ce", args: []string{"project", "show", P}},
		{bin: "ce", args: ce("project", "log", "--add", "first note")},
		{bin: "ce", args: ce("project", "log", "--since", "1d"), check: func(t *testing.T, h *H, r *core.Result) {
			if len(Data(t, r)["entries"].([]any)) < 2 {
				t.Fatal("journal entries missing")
			}
		}},
		{bin: "ce", args: ce("project", "set", "status", "design")},
		{bin: "ce", args: ce("project", "set", "margin.default", "2"), code: "INVALID_DATA", nogld: true},
		{bin: "ce", args: ce("project", "set", "estimates.labour_hours", "38"), nogld: true},
		{bin: "ce", args: ce("project", "set", "estimates.transport", "120"), nogld: true},
		{bin: "ce", args: ce("model", "verify"), code: "NOT_FOUND", nogld: true},
		{bin: "ce", args: ce("model", "import", filepath.Join(h.Home, "room.dxf")), code: "NOT_FOUND", nogld: true},
		{bin: "ce", args: ce("model", "import", filepath.Join(h.Home, "room.dxf")), pre: func(t *testing.T, h *H) { copyModel(t, h); write(t, filepath.Join(h.Home, "room.dxf"), dxf, 0o644) }, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["room_area_m2"].(json.Number).String() != "12" {
				t.Fatalf("room area: %v", d["room_area_m2"])
			}
		}},
		{bin: "ce", args: ce("model", "import", filepath.Join(h.Home, "scan.ply")), code: "NOT_IMPLEMENTED", pre: func(t *testing.T, h *H) { write(t, filepath.Join(h.Home, "scan.ply"), "ply", 0o644) }, nogld: true},
		{bin: "ce", args: ce("model", "verify"), check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["pass"] != true {
				t.Fatalf("fixture model must verify: %v", Data(t, r)["findings"])
			}
		}},
		{bin: "ce", args: ce("model", "build", "--quality", "final"), check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if !exists(d["files"].(map[string]any)["glb"].(string)) || d["blend"].(map[string]any)["status"] != "blocked" {
				t.Fatalf("glb missing or blend should be blocked without blender: %v", d)
			}
			if d["site_walls"].(json.Number).String() != "4" {
				t.Fatalf("site shell walls: %v", d["site_walls"])
			}
		}},
		{bin: "ce", args: ce("model", "build"), nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["new_rev"] != false {
				t.Fatal("an unchanged model must not create a new revision")
			}
		}},
		{bin: "ce", args: ce("model", "build"), pre: func(t *testing.T, h *H) {
			b, _ := os.ReadFile(filepath.Join(root, "01-design", "model.yaml"))
			write(t, filepath.Join(root, "01-design", "model.yaml"), strings.Replace(string(b), "plinth: 80", "plinth: 100", 1), 0o644)
		}, nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["rev"].(json.Number).String() != "2" {
				t.Fatal("a changed model must create rev 2")
			}
		}},
		{bin: "ce", args: ce("model", "diff", "--rev", "1", "--rev", "2"), check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["identical"] != false || len(d["param_changes"].([]any)) != 1 {
				t.Fatalf("diff should show the plinth parameter: %v", d)
			}
		}},
		{bin: "ce", args: ce("model", "export", "--format", "obj")},
		{bin: "ce", args: ce("model", "export", "--format", "stl", "--part", "door"), nogld: true},
		{bin: "ce", args: ce("model", "export", "--format", "step"), code: "NOT_IMPLEMENTED", nogld: true},
		{bin: "ce", args: ce("parts", "ls", "--material", "PLY18"), check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != "9" {
				t.Fatalf("PLY18 pieces: %v", Data(t, r)["count"])
			}
		}},
		{bin: "ce", args: ce("draw", "--sheet", "elevation", "--format", "svg")},
		{bin: "ce", args: ce("draw", "--sheet", "section", "--format", "dxf"), nogld: true},
		{bin: "ce", args: ce("draw", "--sheet", "detail", "--format", "svg"), nogld: true},
		{bin: "ce", args: ce("draw", "--sheet", "plan", "--format", "pdf"), skip: chromiumSkip, nogld: true},
		{bin: "ce", args: ce("draw", "--sheet", "plan", "--scale", "1:2"), code: "USAGE", nogld: true},
		{bin: "ce", args: ce("cut", "--material", "PLY18", "--kerf", "3"), check: func(t *testing.T, h *H, r *core.Result) {
			m := Data(t, r)["materials"].([]any)[0].(map[string]any)
			if m["sheets"].(json.Number).String() == "0" {
				t.Fatal("no sheets nested")
			}
		}},
		{bin: "ce", args: ce("cost"), code: "NOT_FOUND", nogld: true},
		{bin: "ce", args: ce("takeoff"), check: func(t *testing.T, h *H, r *core.Result) {
			if len(Data(t, r)["lines"].([]any)) != 5 {
				t.Fatalf("takeoff lines: %v", Data(t, r)["lines"])
			}
		}},
		{bin: "ce", args: ce("price", "ls", "--item", "PLY")},
		{bin: "ce", args: ce("price", "set", "PLY18-2500x1250", "70", "--unit", "sheet", "--supplier", "Alt BV")},
		{bin: "ce", args: ce("price", "set", "NEWITEM", "1"), code: "USAGE", nogld: true},
		{bin: "ce", args: ce("cost"), check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			cost, _ := d["cost"].(json.Number).Float64()
			price, _ := d["price"].(json.Number).Float64()
			if cost <= 0 || price <= cost || d["subtotals"].(map[string]any)["materials"] == nil {
				t.Fatalf("cost/price: %v %v", cost, price)
			}
			if got := price / (1 - 0.30); got-price < 0 { // margin default 0.30
				t.Fatal("unreachable")
			}
		}},
		{bin: "ce", args: ce("cost", "--scenario", "lean", "--margin", "0.25"), nogld: true},
		{bin: "ce", args: ce("cost", "--margin", "0.05"), code: "BELOW_MIN_MARGIN", nogld: true},
		{bin: "ce", args: ce("cost", "compare", "--scenario", "base,lean")},
		{bin: "ce", args: ce("actuals", "add", "412.50", "--cat", "materials", "--supplier", "Houthandel")},
		{bin: "ce", args: ce("profit")},
		{bin: "ce", args: ce("offer", "build", "--lang", "en")},
		{bin: "ce", args: ce("offer", "ls")},
		{bin: "ce", args: ce("offer", "show", "--rev", "1")},
		{bin: "ce", args: ce("offer", "build"), code: "", nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["new_rev"] != false {
				t.Fatal("a draft offer is rebuilt in place")
			}
		}},
		{bin: "ce", args: ce("cost", "--margin", "0.40"), nogld: true},
		{bin: "ce", args: ce("offer", "build", "--new-rev"), nogld: true},
		{bin: "ce", args: ce("offer", "diff", "--rev", "1", "--rev", "2"), check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["identical"] != false || len(d["lines"].([]any)) == 0 {
				t.Fatalf("offer diff: %v", d)
			}
		}},
		{bin: "ce", args: ce("offer", "send", "--rev", "2", "--to", "client@example.com", "--account", "me@x.test"), gate: true, skip: func(h *H) string {
			if !exists(filepath.Join(root, "02-offer", "rev-002", "offer.pdf")) {
				return "no offer.pdf (chromium missing)"
			}
			return ""
		}},
		{bin: "ce", args: ce("offer", "status", "accepted", "--rev", "2", "--note", "phone call")},
		{bin: "ce", args: ce("view", "build"), check: func(t *testing.T, h *H, r *core.Result) {
			b, _ := os.ReadFile(filepath.Join(root, "01-design", "view", "viewer.js"))
			if len(b) < 1000 {
				t.Fatal("shared viewer.js missing")
			}
		}},
		{bin: "ce", args: ce("view", "serve", "--timeout", "1s"), check: func(t *testing.T, h *H, r *core.Result) {
			if !strings.HasPrefix(Data(t, r)["url"].(string), "http://127.0.0.1:") {
				t.Fatal("no preview url")
			}
		}},
		{bin: "ce", args: ce("view", "publish", "--name", "demo-view"), gate: true},
		{bin: "ce", args: ce("page", "build", "--kind", "status")},
		{bin: "ce", args: ce("page", "build", "--kind", "timeline"), nogld: true},
		{bin: "ce", args: ce("page", "build", "--kind", "offer"), nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			for _, k := range []string{"status", "timeline", "offer"} {
				b, _ := os.ReadFile(filepath.Join(root, "05-pages", k, "index.html"))
				for _, secret := range []string{"marge", "markup", "Houthandel", "labour_hours", "contingency"} {
					if strings.Contains(strings.ToLower(string(b)), strings.ToLower(secret)) {
						t.Fatalf("client page %s leaks %q", k, secret)
					}
				}
			}
		}},
		{bin: "ce", args: ce("page", "publish", "--kind", "status"), gate: true},
		{bin: "ce", args: ce("canvas", "build")},
		{bin: "ce", args: ce("canvas", "build", "--publish"), gate: true, nogld: true},
		{bin: "ce", args: ce("source", "birch plywood 18mm", "--region", "NL"), check: func(t *testing.T, h *H, r *core.Result) {
			v := Data(t, r)["vendors"].([]any)
			if len(v) != 2 || v[0].(map[string]any)["domain"] != "houthandel.nl" {
				t.Fatalf("vendors should rank the .nl supplier first: %v", v)
			}
		}},
		{bin: "ce", args: ce("quotes", "import", "me@x.test/INBOX/7"), check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["lines"].(json.Number).String() != "2" {
				t.Fatalf("quote lines: %v", Data(t, r))
			}
		}},
		{bin: "ce", args: ce("quotes", "ls")},
		{bin: "ce", args: ce("quotes", "compare")},
		{bin: "ce", args: ce("rfq", "draft", "--supplier", "Houthandel", "--parts", "material:PLY18"), code: "NOT_FOUND", nogld: true},
		{bin: "ce", args: ce("rfq", "draft", "--supplier", "Houthandel", "--parts", "material:PLY18"), pre: func(t *testing.T, h *H) {
			write(t, filepath.Join(root, "03-procurement", "suppliers.yaml"), fmt.Sprintf("schema: 1\nsuppliers:\n  - {name: Houthandel, email: sales@houthandel.test}\n  - {name: PortalCo, portal: portalco}\nportals:\n  portalco:\n    url: %s/portal\n    steps:\n      - {goto: url}\n      - {fill: '#email', value: buyer@x.test}\n      - {upload: '#file', file: parts_csv}\n      - {click: '#go'}\n      - {wait: 'body[data-sent]'}\n", h.Srv.URL), 0o644)
		}},
		{bin: "ce", args: ce("rfq", "send", "rfq-001"), gate: true, pre: func(t *testing.T, h *H) {
			// give the project a sending account
			if r := h.Run("ce", ce("project", "set", "mail_account", "me@x.test")...); !r.Env.OK {
				t.Fatal(r.Env.Error)
			}
		}},
		{bin: "ce", args: ce("rfq", "draft", "--supplier", "PortalCo", "--parts", "door"), nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["channel"] != "portal" {
				t.Fatal("portal supplier must give a portal pack")
			}
		}},
		{bin: "ce", args: ce("rfq", "send", "rfq-002", "--portal", "portalco"), gate: true, nogld: true, skip: chromiumSkip},
		{bin: "ce", args: ce("mail", "--since", "30d")},
		{bin: "ce", args: ce("mail", "link", "me@x.test/INBOX/7")},
		{bin: "ce", args: ce("status")},
		{bin: "ce", args: []string{"status", "--all"}, nogld: true},
		{bin: "ce", args: []string{"commands", "--format", "json"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != fmt.Sprint(len(h.CE.Cmds)) {
				t.Fatal("ce commands count differs from the registry")
			}
		}},
		{bin: "ce", args: []string{"schema", "offer", "build"}},
		{bin: "ce", args: []string{"completion", "bash"}},
		{bin: "ce", args: []string{"doctor"}},
		{bin: "ce", args: ce("project", "ls", "--status", "won"), nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != "1" {
				t.Fatal("accepting the offer must make the project won")
			}
		}},
	}
}

var _ = http.StatusOK
