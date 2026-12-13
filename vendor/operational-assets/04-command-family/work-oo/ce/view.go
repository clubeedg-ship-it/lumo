package ce

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"fmt"
	"html/template"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync/atomic"
	"time"

	"oo/core"
)

//go:embed viewer.js
var viewerJS []byte

const viewIndexHTML = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{{.Name}}</title>
<style>
html,body{margin:0;height:100%;font:14px/1.4 Helvetica,Arial,sans-serif;background:#f4f2ee;color:#222}
#stage{position:absolute;inset:0;width:100%;height:100%;cursor:grab}
#ui{position:absolute;left:12px;top:12px;background:#fffd;padding:8px 12px;border-radius:6px;box-shadow:0 1px 4px #0003;max-width:340px}
.dim{color:#777}.sw{margin-right:8px;white-space:nowrap}.sw i{display:inline-block;width:10px;height:10px;margin:0 4px;border:1px solid #0004}
button{font:inherit}
</style></head><body>
<canvas id="stage"></canvas><div id="ui"></div>
<script>window.VIEW_FEATURES={{.Features}};</script>
<script src="data.js"></script><script src="viewer.js"></script>
</body></html>`

type ViewPiece struct {
	ID       string     `json:"id"`
	Name     string     `json:"name"`
	Material string     `json:"material"`
	Color    string     `json:"color"`
	Min      [3]float64 `json:"min"`
	Size     [3]float64 `json:"size"`
}

type ViewData struct {
	Name    string      `json:"name"`
	Rev     int         `json:"rev"`
	Pieces  []ViewPiece `json:"pieces"`
	BBoxMin [3]float64  `json:"bbox_min"`
	BBoxMax [3]float64  `json:"bbox_max"`
}

type ViewBuildOut struct {
	Rev       int      `json:"model_rev"`
	Dir       string   `json:"dir"`
	Index     string   `json:"index"`
	Features  []string `json:"features"`
	Pieces    int      `json:"pieces"`
	Files     []string `json:"files"`
	ViewerSHA string   `json:"viewer_sha"`
}

type ViewServeOut struct {
	URL      string `json:"url"`
	Dir      string `json:"dir"`
	Requests int64  `json:"requests"`
	Served   string `json:"served_for"`
}

type PublishOut struct {
	Name     string `json:"name"`
	URL      string `json:"url"`
	Dir      string `json:"dir"`
	Snapshot string `json:"snapshot_of_previous,omitempty"`
}

var allFeatures = []string{"measure", "explode", "labels", "materials"}

func (p *Proj) viewDir() string { return p.Path("01-design", "view") }

func publishArgs(c *core.Ctx, defName, dir string) []string {
	name := firstNonEmpty(c.Str("name"), defName)
	args := []string{"publish", "add", name, "--dir", dir, "--noindex"}
	if a := c.Str("auth"); a != "" {
		args = append(args, "--auth", a)
	}
	return args
}

func viewCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"view", "build"}, Tier: core.W, Summary: "Build the interactive 3D viewer site (the one shared viewer.js plus this project's data)",
			Flags: []core.FlagSpec{
				{Name: "rev", Type: "int", Desc: "built model revision (default: latest)"},
				{Name: "features", Type: "list", Desc: "measure,explode,labels,materials (default: all)"},
			},
			Out: ViewBuildOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.viewDir()}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return p.modelSHA(), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				return map[string]any{"dir": p.viewDir(), "features": viewFeatures(c)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				feats := viewFeatures(c)
				for _, f := range feats {
					if !contains(allFeatures, f) {
						return nil, core.Usage("unknown feature %q (use %s)", f, strings.Join(allFeatures, ","))
					}
				}
				revs := p.revDirs(filepath.Join("01-design", "build"))
				if len(revs) == 0 {
					return nil, &core.Err{Code: "NOT_FOUND", Reason: "no built model yet", Fix: "run `ce model build` first"}
				}
				rev := c.Int("rev")
				if rev == 0 {
					rev = revs[len(revs)-1]
				}
				m, ps, e := p.revModel(rev)
				if e != nil {
					return nil, e
				}
				lo, hi := bbox(ps)
				vd := ViewData{Name: firstNonEmpty(m.Name, p.Slug), Rev: rev, BBoxMin: lo, BBoxMax: hi}
				for _, pc := range ps {
					vd.Pieces = append(vd.Pieces, ViewPiece{ID: pc.ID, Name: pc.Name, Material: pc.Material, Color: pc.Color, Min: pc.Min, Size: pc.Size})
				}
				dir := p.viewDir()
				if err := os.MkdirAll(dir, 0o755); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				jd, _ := json.Marshal(vd)
				var idx bytes.Buffer
				fj, _ := json.Marshal(feats)
				t := template.Must(template.New("v").Parse(viewIndexHTML))
				if err := t.Execute(&idx, map[string]any{"Name": vd.Name, "Features": template.JS(fj)}); err != nil {
					return nil, core.E("INTERNAL", err.Error(), "")
				}
				out := ViewBuildOut{Rev: rev, Dir: dir, Index: filepath.Join(dir, "index.html"), Features: feats, Pieces: len(ps), ViewerSHA: sha(viewerJS)[:10], Files: []string{}}
				files := map[string][]byte{"index.html": idx.Bytes(), "viewer.js": viewerJS, "data.js": append(append([]byte("window.PARTS="), jd...), ';', '\n'),
					"model.glb": mustRead(p.Path("01-design", "build", revName(rev), "model.glb"))}
				if len(files["model.glb"]) == 0 {
					delete(files, "model.glb")
				}
				for _, n := range sortedKeys(files) {
					if err := os.WriteFile(filepath.Join(dir, n), files[n], 0o644); err != nil {
						return nil, core.E("IO", err.Error(), "")
					}
					out.Files = append(out.Files, filepath.Join(dir, n))
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("view built from model rev %d", rev))
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				o := d.(ViewBuildOut)
				return []string{"oo shot " + o.Index + " --wait-for body[data-ready]", "ce view serve", "ce view publish --dry-run"}
			},
		},
		{
			Path: []string{"view", "serve"}, Tier: core.R, Summary: "Serve the built viewer on 127.0.0.1 for a while (--timeout, default 60s) and print the preview URL",
			Flags: []core.FlagSpec{{Name: "port", Type: "int", Desc: "port (default: a free one)"}}, Out: ViewServeOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				if !fileExists(filepath.Join(p.viewDir(), "index.html")) {
					return nil, &core.Err{Code: "NOT_FOUND", Reason: "the viewer is not built", Fix: "run `ce view build`"}
				}
				ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", c.Int("port")))
				if err != nil {
					return nil, core.E("FAILED", err.Error(), "pick another --port")
				}
				var n int64
				h := http.FileServer(http.Dir(p.viewDir()))
				srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { atomic.AddInt64(&n, 1); h.ServeHTTP(w, r) })}
				d := timeout(c)
				url := "http://" + ln.Addr().String() + "/"
				fmt.Fprintf(c.Stderr, "serving %s for %s (ctrl-c to stop)\n", url, d)
				go srv.Serve(ln)
				time.Sleep(d)
				_ = srv.Close()
				return ViewServeOut{URL: url, Dir: p.viewDir(), Requests: atomic.LoadInt64(&n), Served: d.String()}, nil
			},
		},
		{
			Path: []string{"view", "publish"}, Tier: core.S, Summary: "Publish the built viewer at <name>.oopuo.nl through `oo publish add` (needs approval)", Needs: []string{"oopuo"},
			Flags: []core.FlagSpec{{Name: "name", Type: "string", Desc: "subdomain (default <slug>-view)"}, {Name: "auth", Type: "string", Enum: []string{"none", "device"}}}, Out: PublishOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.TreeState(p.viewDir()), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				if !fileExists(filepath.Join(p.viewDir(), "index.html")) {
					return nil, &core.Err{Code: "NOT_FOUND", Reason: "the viewer is not built", Fix: "run `ce view build`"}
				}
				a := publishArgs(c, p.Slug+"-view", p.viewDir())
				res, err := callOO(c, append(a, "--dry-run")...)
				if err != nil {
					return nil, err
				}
				return res.Env.Data, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				return runPublish(c, p, p.Slug+"-view", p.viewDir())
			},
		},
	}
}

func timeout(c *core.Ctx) time.Duration {
	if c.G.Timeout > 0 {
		return c.G.Timeout
	}
	return 60 * time.Second
}

func viewFeatures(c *core.Ctx) []string {
	f := c.List("features")
	if len(f) == 0 {
		return append([]string{}, allFeatures...)
	}
	return f
}

func runPublish(c *core.Ctx, p *Proj, defName, dir string) (any, error) {
	if !fileExists(filepath.Join(dir, "index.html")) {
		return nil, &core.Err{Code: "NOT_FOUND", Reason: dir + " has no index.html", Fix: "build it first"}
	}
	res, err := callOO(c, publishArgs(c, defName, dir)...)
	if err != nil {
		return nil, err
	}
	b, _ := json.Marshal(res.Env.Data)
	var d struct {
		Name, URL, Snapshot string
		SnapshotOfPrevious  string `json:"snapshot_of_previous"`
	}
	_ = json.Unmarshal(b, &d)
	_ = p.journalAdd(c.Env.Now(), "published "+d.URL)
	return PublishOut{Name: firstNonEmpty(c.Str("name"), defName), URL: d.URL, Dir: dir, Snapshot: d.SnapshotOfPrevious}, nil
}

// ---------- client pages ----------

var pageCSS = `body{font:16px/1.5 Helvetica,Arial,sans-serif;max-width:760px;margin:0 auto;padding:24px;color:#1d1d1f}
h1{margin:0 0 4px}.sub{color:#666;margin-bottom:24px}
.steps{display:flex;gap:6px;margin:16px 0 28px;flex-wrap:wrap}.steps span{padding:6px 12px;border-radius:14px;background:#eee;color:#777}
.steps span.on{background:#1d1d1f;color:#fff}.steps span.done{background:#cfe8d5;color:#245}
table{border-collapse:collapse;width:100%}th,td{padding:8px;border-bottom:1px solid #ddd;text-align:left}td.n,th.n{text-align:right}
.box{background:#f6f4ef;border-radius:8px;padding:14px 18px;margin:18px 0}`

const pageStatusTpl = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{{.Title}}</title><style>{{.CSS}}</style></head><body>
<h1>{{.Title}}</h1><div class="sub">{{.Client}}{{if .Site}} · {{.Site}}{{end}}</div>
<div class="steps">{{range .Steps}}<span class="{{.Class}}">{{.Name}}</span>{{end}}</div>
<div class="box"><b>Where we are</b><br>{{.Message}}</div>
{{if .Offer}}<div class="box"><b>Offer {{.Offer.Number}}</b> ({{.Offer.Status}})<br>Total incl. VAT: € {{printf "%.2f" .Offer.Total}} · valid until {{.Offer.ValidUntil}}</div>{{end}}
{{if .Scope}}<h3>Scope</h3><ul>{{range .Scope}}<li>{{.}}</li>{{end}}</ul>{{end}}
<p class="sub">Updated {{.Updated}}</p></body></html>`

const pageTimelineTpl = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{{.Title}} timeline</title><style>{{.CSS}}</style></head><body>
<h1>{{.Title}}</h1><div class="sub">Timeline</div>
<table><thead><tr><th>Date</th><th>Milestone</th></tr></thead><tbody>{{range .Events}}<tr><td>{{.Date}}</td><td>{{.Name}}</td></tr>{{else}}<tr><td colspan="2">No dates recorded yet.</td></tr>{{end}}</tbody></table>
<p class="sub">Updated {{.Updated}}</p></body></html>`

const pageOfferTpl = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Offer {{.Offer.Number}}</title><style>{{.CSS}}</style></head><body>
<h1>Offer {{.Offer.Number}}</h1><div class="sub">{{.Offer.Client}} · {{.Offer.Site}} · valid until {{.Offer.ValidUntil}} · status {{.Offer.Status}}</div>
<table><thead><tr><th>Description</th><th class="n">Qty</th><th>Unit</th><th class="n">Amount (EUR)</th></tr></thead><tbody>
{{range .Offer.Lines}}<tr><td>{{.Desc}}</td><td class="n">{{printf "%.2f" .Qty}}</td><td>{{.Unit}}</td><td class="n">{{printf "%.2f" .Amount}}</td></tr>{{end}}
<tr><td colspan="3">Total excl. VAT</td><td class="n">{{printf "%.2f" .Offer.Subtotal}}</td></tr>
<tr><td colspan="3">VAT</td><td class="n">{{printf "%.2f" .Offer.VAT}}</td></tr>
<tr><td colspan="3"><b>Total incl. VAT</b></td><td class="n"><b>{{printf "%.2f" .Offer.Total}}</b></td></tr></tbody></table>
<p class="sub">Updated {{.Updated}}</p></body></html>`

type step struct{ Name, Class string }

func phaseMessage(status string) string {
	switch status {
	case "lead":
		return "We have your request and are preparing the first design and measurements."
	case "design":
		return "We are working on the design. We will share drawings for your review."
	case "quoted":
		return "Our offer is with you. Tell us if you would like changes or want to go ahead."
	case "won":
		return "Thank you, the offer is accepted. We are planning materials and the build."
	case "build":
		return "Your project is in production."
	case "done":
		return "The project is complete."
	case "lost":
		return "This project is closed."
	}
	return ""
}

func buildPage(c *core.Ctx, p *Proj, kind string) (string, *core.Err) {
	var tpl string
	data := map[string]any{"CSS": template.CSS(pageCSS), "Title": firstNonEmpty(p.P.Summary, p.Slug), "Client": p.P.Client.Name, "Site": p.P.Site.Address, "Scope": p.P.Scope,
		"Updated": c.Env.Now().UTC().Format("2006-01-02 15:04 UTC")}
	offs := p.offers()
	switch kind {
	case "status":
		tpl = pageStatusTpl
		var steps []step
		reached := true
		for _, s := range []string{"lead", "design", "quoted", "won", "build", "done"} {
			cls := ""
			switch {
			case s == p.P.Status:
				cls, reached = "on", false
			case reached:
				cls = "done"
			}
			steps = append(steps, step{Name: strings.Title(s), Class: cls}) //nolint:staticcheck
		}
		data["Steps"], data["Message"] = steps, phaseMessage(p.P.Status)
		if len(offs) > 0 && offs[len(offs)-1].Status != "draft" {
			data["Offer"] = offs[len(offs)-1]
		}
	case "timeline":
		tpl = pageTimelineTpl
		type ev struct{ Date, Name string }
		var evs []ev
		for k, v := range p.P.Dates {
			evs = append(evs, ev{v, strings.ReplaceAll(strings.Title(strings.ReplaceAll(k, "_", " ")), "  ", " ")}) //nolint:staticcheck
		}
		evs = append(evs, ev{p.P.Created, "Project started"})
		sort.Slice(evs, func(i, j int) bool { return evs[i].Date < evs[j].Date })
		data["Events"] = evs
	case "offer":
		tpl = pageOfferTpl
		if len(offs) == 0 {
			return "", core.Ef("NOT_FOUND", "run `ce offer build`", "no offer to show")
		}
		data["Offer"] = offs[len(offs)-1]
	default:
		return "", core.Usage("unknown page kind %q", kind)
	}
	t := template.Must(template.New("p").Parse(tpl))
	var buf bytes.Buffer
	if err := t.Execute(&buf, data); err != nil {
		return "", core.E("INTERNAL", err.Error(), "")
	}
	dir := p.Path("05-pages", kind)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", core.E("IO", err.Error(), "")
	}
	f := filepath.Join(dir, "index.html")
	if err := os.WriteFile(f, buf.Bytes(), 0o644); err != nil {
		return "", core.E("IO", err.Error(), "")
	}
	return f, nil
}

type PageBuildOut struct {
	Kind  string `json:"kind"`
	File  string `json:"file"`
	Bytes int    `json:"bytes"`
	Shown string `json:"visible_to_client"`
}

func pageCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"page", "build"}, Tier: core.W, Summary: "Build a client page (status, timeline or offer); internal costs and margins never appear on it",
			Flags: []core.FlagSpec{{Name: "kind", Type: "string", Enum: []string{"status", "timeline", "offer"}, Default: "status"}}, Out: PageBuildOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("05-pages", c.Str("kind"))}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(p.Path("project.yaml")), nil
			},
			Preview: func(c *core.Ctx) (any, error) { return map[string]any{"kind": c.Str("kind")}, nil },
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				f, e := buildPage(c, p, c.Str("kind"))
				if e != nil {
					return nil, e
				}
				st, _ := os.Stat(f)
				return PageBuildOut{Kind: c.Str("kind"), File: f, Bytes: int(st.Size()), Shown: "client name, site, phase, dates, scope and the sent offer; no costs, margins or journal"}, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				return []string{"oo shot " + d.(PageBuildOut).File, "ce page publish --dry-run"}
			},
		},
		{
			Path: []string{"page", "publish"}, Tier: core.S, Summary: "Publish the built client page at <name>.oopuo.nl through `oo publish add` (needs approval)", Needs: []string{"oopuo"},
			Flags: []core.FlagSpec{{Name: "kind", Type: "string", Enum: []string{"status", "timeline", "offer"}, Default: "status"}, {Name: "name", Type: "string", Desc: "subdomain (default <slug>-<kind>)"}}, Out: PublishOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.TreeState(p.Path("05-pages", c.Str("kind"))), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				dir := p.Path("05-pages", c.Str("kind"))
				if !fileExists(filepath.Join(dir, "index.html")) {
					return nil, &core.Err{Code: "NOT_FOUND", Reason: "the page is not built", Fix: "run `ce page build --kind " + c.Str("kind") + "`"}
				}
				res, err := callOO(c, append(publishArgs(c, p.Slug+"-"+c.Str("kind"), dir), "--dry-run")...)
				if err != nil {
					return nil, err
				}
				return res.Env.Data, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				return runPublish(c, p, p.Slug+"-"+c.Str("kind"), p.Path("05-pages", c.Str("kind")))
			},
		},
	}
}

// ---------- canvas ----------

type CanvasOut struct {
	File   string      `json:"file"`
	Stages []CanvasRow `json:"stages"`
	Pub    *PublishOut `json:"published,omitempty"`
}
type CanvasRow struct {
	Stage string `json:"stage"`
	State string `json:"state"` // done | todo
	Note  string `json:"note"`
}

const canvasTpl = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex"><title>{{.Title}}: canvas</title><style>{{.CSS}}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}.card{background:#f6f4ef;border-radius:8px;padding:12px}.card.done{background:#dcefe0}</style></head><body>
<h1>{{.Title}}</h1><div class="sub">{{.Status}} · {{.Client}}</div>
<div class="grid">{{range .Stages}}<div class="card {{.State}}"><b>{{.Stage}}</b><br>{{.State}}<br><small>{{.Note}}</small></div>{{end}}</div>
<p class="sub">Updated {{.Updated}}</p></body></html>`

func canvasStages(p *Proj) []CanvasRow {
	st := func(ok bool) string {
		if ok {
			return "done"
		}
		return "todo"
	}
	offs := p.offers()
	sent := false
	for _, o := range offs {
		sent = sent || o.Status != "draft"
	}
	revs := p.revDirs(filepath.Join("01-design", "build"))
	return []CanvasRow{
		{"Brief and project file", "done", "project.yaml"},
		{"Model", st(fileExists(p.Path("01-design", "model.yaml"))), "01-design/model.yaml"},
		{"3D build", st(len(revs) > 0), fmt.Sprintf("%d revision(s)", len(revs))},
		{"Viewer", st(fileExists(filepath.Join(p.viewDir(), "index.html"))), "01-design/view"},
		{"Takeoff", st(fileExists(p.Path("cost", "takeoff.json"))), "cost/takeoff.json"},
		{"Cost", st(fileExists(p.Path("cost", "base.json"))), "cost/base.json"},
		{"Offer built", st(len(offs) > 0), fmt.Sprintf("%d revision(s)", len(offs))},
		{"Offer sent", st(sent), ""},
		{"Won", st(p.P.Status == "won" || p.P.Status == "build" || p.P.Status == "done"), p.P.Status},
		{"Procurement", st(fileExists(p.Path("03-procurement", "rfq")) || fileExists(p.Path("03-procurement", "quotes"))), "03-procurement"},
		{"Actual costs", st(fileExists(p.Path("actuals.jsonl"))), "actuals.jsonl"},
	}
}

func canvasCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"canvas", "build"}, Tier: core.W, Summary: "Build the project canvas page (pipeline stages and what is done); --publish also publishes it (tier S)", Needs: nil,
		Flags: []core.FlagSpec{{Name: "publish", Type: "bool", Desc: "publish at <slug>-canvas.oopuo.nl"}},
		TierFn: func(c *core.Ctx) core.Tier {
			if c.Bool("publish") {
				return core.S
			}
			return core.W
		},
		Out: CanvasOut{},
		Touches: func(c *core.Ctx) []string {
			if p, e := project(c); e == nil {
				return []string{p.Path("06-canvas")}
			}
			return nil
		},
		Precond: func(c *core.Ctx) (string, error) {
			p, e := project(c)
			if e != nil {
				return "", e
			}
			return fmt.Sprint(canvasStages(p)), nil
		},
		Preview: func(c *core.Ctx) (any, error) {
			p, e := project(c)
			if e != nil {
				return nil, e
			}
			prev := map[string]any{"stages": canvasStages(p), "publish": c.Bool("publish")}
			if c.Bool("publish") {
				if _, ok := c.Env.Tool("oopuo"); !ok {
					return nil, core.MissingDep("oopuo", core.CheckDep(c.Env, "oopuo").Fix)
				}
			}
			return prev, nil
		},
		Run: func(c *core.Ctx) (any, error) {
			p, e := project(c)
			if e != nil {
				return nil, e
			}
			stages := canvasStages(p)
			t := template.Must(template.New("c").Parse(canvasTpl))
			var buf bytes.Buffer
			if err := t.Execute(&buf, map[string]any{"CSS": template.CSS(pageCSS), "Title": firstNonEmpty(p.P.Summary, p.Slug), "Status": p.P.Status, "Client": p.P.Client.Name,
				"Stages": stages, "Updated": c.Env.Now().UTC().Format("2006-01-02 15:04 UTC")}); err != nil {
				return nil, core.E("INTERNAL", err.Error(), "")
			}
			dir := p.Path("06-canvas")
			if err := os.MkdirAll(dir, 0o755); err != nil {
				return nil, core.E("IO", err.Error(), "")
			}
			f := filepath.Join(dir, "index.html")
			if err := os.WriteFile(f, buf.Bytes(), 0o644); err != nil {
				return nil, core.E("IO", err.Error(), "")
			}
			out := CanvasOut{File: f, Stages: stages}
			if c.Bool("publish") {
				r, e := runPublish(c, p, p.Slug+"-canvas", dir)
				if e != nil {
					return nil, e
				}
				pub := r.(PublishOut)
				out.Pub = &pub
			}
			return out, nil
		},
	}
}
