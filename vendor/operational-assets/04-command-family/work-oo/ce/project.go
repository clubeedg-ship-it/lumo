package ce

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"

	"oo/core"
	"oo/oocmd"
)

// callOO runs an oo command from inside ce (publish, snapshots). S and D commands only run when the
// ce plan that led here was approved by a person (c.Approved).
func callOO(c *core.Ctx, argv ...string) (*core.Result, *core.Err) {
	reg := oocmd.NewRegistry()
	res := core.Execute(reg, c.Env, argv, core.IO{In: c.Stdin, Out: c.Stdout, Err: c.Stderr}, c.Approved)
	if !res.Env.OK {
		return res, res.Env.Error
	}
	return res, nil
}

// ---------- money / state summary ----------

type Money struct {
	OfferPrice    float64 `json:"offer_total_incl_vat"`
	OfferExcl     float64 `json:"offer_excl_vat"`
	OfferRev      int     `json:"offer_rev"`
	OfferStatus   string  `json:"offer_status"`
	BudgetCost    float64 `json:"budget_cost"`
	ActualCost    float64 `json:"actual_cost"`
	PlannedMargin float64 `json:"planned_margin_pct"`
	Realised      float64 `json:"realised_margin_pct"`
}

func (p *Proj) offers() []Offer {
	var out []Offer
	for _, n := range p.revDirs("02-offer") {
		var o Offer
		if readJSON(p.Path("02-offer", revName(n), "offer.json"), &o) == nil {
			out = append(out, o)
		}
	}
	return out
}

func (p *Proj) actuals() ([]Actual, float64) {
	f, err := os.Open(p.Path("actuals.jsonl"))
	if err != nil {
		return nil, 0
	}
	defer f.Close()
	var out []Actual
	sum := 0.0
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		var a Actual
		if jsonUnmarshal(sc.Bytes(), &a) == nil {
			out = append(out, a)
			sum += a.Amount
		}
	}
	return out, round2(sum)
}

func (p *Proj) money() Money {
	m := Money{}
	offs := p.offers()
	if len(offs) > 0 {
		o := offs[len(offs)-1]
		for i := len(offs) - 1; i >= 0; i-- {
			if offs[i].Status == "accepted" {
				o = offs[i]
				break
			}
		}
		m.OfferPrice, m.OfferExcl, m.OfferRev, m.OfferStatus = o.Total, o.Subtotal, o.Rev, o.Status
	}
	var cost Cost
	if readJSON(p.Path("cost", "base.json"), &cost) == nil {
		m.BudgetCost = cost.Cost
		if cost.Price > 0 {
			m.PlannedMargin = round1((cost.Price - cost.Cost) / cost.Price * 100)
		}
	}
	_, m.ActualCost = p.actuals()
	if m.OfferExcl > 0 && m.ActualCost > 0 {
		m.Realised = round1((m.OfferExcl - m.ActualCost) / m.OfferExcl * 100)
	}
	return m
}

func (p *Proj) nextSteps(now time.Time) ([]string, []string) {
	var next, overdue []string
	switch {
	case !fileExists(p.Path("01-design", "model.yaml")):
		next = append(next, "write 01-design/model.yaml, or `ce model import <plan.pdf|file.dxf>` for the site")
	case len(p.revDirs(filepath.Join("01-design", "build"))) == 0:
		next = append(next, "ce model build")
	}
	if fileExists(p.Path("01-design", "model.yaml")) {
		var tk Takeoff
		if readJSON(p.Path("cost", "takeoff.json"), &tk) != nil {
			next = append(next, "ce takeoff")
		} else if tk.ModelSHA != p.modelSHA() {
			next = append(next, "model changed since the takeoff: ce takeoff")
		}
	}
	if fileExists(p.Path("cost", "takeoff.json")) && !fileExists(p.Path("cost", "base.json")) {
		next = append(next, "ce cost")
	}
	offs := p.offers()
	if fileExists(p.Path("cost", "base.json")) && len(offs) == 0 {
		next = append(next, "ce offer build")
	}
	if len(offs) > 0 {
		o := offs[len(offs)-1]
		switch o.Status {
		case "draft":
			next = append(next, fmt.Sprintf("ce offer send --rev %d --to <address>", o.Rev))
		case "sent":
			if t, err := time.Parse(time.RFC3339, o.SentAt); err == nil && now.Sub(t) > 14*24*time.Hour {
				overdue = append(overdue, fmt.Sprintf("offer rev %d was sent %d days ago without an answer", o.Rev, int(now.Sub(t).Hours()/24)))
			}
			if vu, err := time.Parse("2006-01-02", o.ValidUntil); err == nil && now.After(vu) {
				overdue = append(overdue, fmt.Sprintf("offer rev %d expired on %s", o.Rev, o.ValidUntil))
			}
		}
	}
	for k, v := range p.P.Dates {
		if t, err := time.Parse("2006-01-02", v); err == nil && strings.Contains(k, "deadline") && now.After(t.Add(24*time.Hour)) && p.P.Status != "done" && p.P.Status != "lost" {
			overdue = append(overdue, fmt.Sprintf("%s was %s", k, v))
		}
	}
	if (p.P.Status == "won" || p.P.Status == "build") && !fileExists(p.Path("actuals.jsonl")) {
		next = append(next, "record costs with `ce actuals add`")
	}
	return next, overdue
}

// ---------- project commands ----------

type ProjectRow struct {
	Slug    string `json:"slug"`
	Client  string `json:"client,omitempty"`
	Status  string `json:"status"`
	Valid   bool   `json:"valid"`
	Problem string `json:"problem,omitempty"`
}
type ProjectLsOut struct {
	Root     string       `json:"root"`
	Projects []ProjectRow `json:"projects"`
	Count    int          `json:"count"`
}

type ProjectShowOut struct {
	Slug     string            `json:"slug"`
	Client   string            `json:"client"`
	Site     string            `json:"site"`
	Status   string            `json:"status"`
	Dates    map[string]string `json:"dates"`
	Scope    []string          `json:"scope"`
	Money    Money             `json:"money"`
	Next     []string          `json:"next_steps"`
	Overdue  []string          `json:"overdue"`
	Dir      string            `json:"dir"`
	Contacts []Contact         `json:"contacts"`
}

type ProjectNewOut struct {
	Slug string   `json:"slug"`
	Dir  string   `json:"dir"`
	Made []string `json:"created"`
}

type LogEntryRow struct {
	When string `json:"when"`
	Text string `json:"text"`
}
type ProjectLogOut struct {
	Slug    string        `json:"slug"`
	Entries []LogEntryRow `json:"entries"`
	Added   bool          `json:"added"`
}

type ProjectSetOut struct {
	Slug  string `json:"slug"`
	Field string `json:"field"`
	Old   string `json:"old"`
	New   string `json:"new"`
}

type StatusRow struct {
	Slug    string   `json:"slug"`
	Status  string   `json:"status"`
	Client  string   `json:"client"`
	Next    []string `json:"next_steps"`
	Overdue []string `json:"overdue"`
	Price   float64  `json:"offer_total_incl_vat"`
	Actual  float64  `json:"actual_cost"`
}
type CeStatusOut struct {
	Projects []StatusRow `json:"projects"`
	Count    int         `json:"count"`
	Overdue  int         `json:"overdue_total"`
}

func listProjects(c *core.Ctx) ([]ProjectRow, string) {
	root := projectsRoot(c.Env)
	ents, _ := os.ReadDir(root)
	var rows []ProjectRow
	for _, e := range ents {
		if !e.IsDir() || strings.HasPrefix(e.Name(), ".") || strings.HasPrefix(e.Name(), "_") {
			continue
		}
		if !fileExists(filepath.Join(root, e.Name(), "project.yaml")) {
			continue
		}
		row := ProjectRow{Slug: e.Name()}
		if pr, err := loadProjectAt(filepath.Join(root, e.Name())); err != nil {
			row.Problem = truncate(err.Reason, 160)
			var raw struct {
				Status string `yaml:"status"`
			}
			_ = yaml.Unmarshal(mustRead(filepath.Join(root, e.Name(), "project.yaml")), &raw)
			row.Status = raw.Status
		} else {
			row.Valid, row.Client, row.Status = true, pr.P.Client.Name, pr.P.Status
		}
		rows = append(rows, row)
	}
	return rows, root
}

func truncate(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		return string(r[:n]) + "…"
	}
	return s
}

var ymdRe = regexp.MustCompile(`^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) (.*)$`)
var intRe = regexp.MustCompile(`^-?\d+$`)
var floatRe = regexp.MustCompile(`^-?\d*\.\d+$`)
var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
var fieldRe = regexp.MustCompile(`^[a-z_][a-z0-9_]*(\.[a-z0-9_]+)*$`)

// setYAMLPath sets a dotted path in a yaml document keeping order and comments.
func setYAMLPath(doc *yaml.Node, path []string, value string) (string, error) {
	root := doc
	if root.Kind == yaml.DocumentNode && len(root.Content) > 0 {
		root = root.Content[0]
	}
	cur := root
	for i, key := range path {
		if cur.Kind != yaml.MappingNode {
			return "", fmt.Errorf("%s is not a section", strings.Join(path[:i], "."))
		}
		var next *yaml.Node
		for j := 0; j+1 < len(cur.Content); j += 2 {
			if cur.Content[j].Value == key {
				next = cur.Content[j+1]
				if i == len(path)-1 {
					old := next.Value
					setScalar(next, value)
					return old, nil
				}
				break
			}
		}
		if next == nil {
			k := &yaml.Node{Kind: yaml.ScalarNode, Value: key, Tag: "!!str"}
			if i == len(path)-1 {
				v := &yaml.Node{Kind: yaml.ScalarNode}
				setScalar(v, value)
				cur.Content = append(cur.Content, k, v)
				return "", nil
			}
			next = &yaml.Node{Kind: yaml.MappingNode, Tag: "!!map"}
			cur.Content = append(cur.Content, k, next)
		}
		cur = next
	}
	return "", fmt.Errorf("empty path")
}

func setScalar(n *yaml.Node, v string) {
	n.Kind, n.Value, n.Content = yaml.ScalarNode, v, nil
	n.Style = 0
	switch {
	case intRe.MatchString(v):
		n.Tag = "!!int"
	case floatRe.MatchString(v):
		n.Tag = "!!float"
	case v == "true" || v == "false":
		n.Tag = "!!bool"
	default:
		n.Tag = "!!str"
		if dateRe.MatchString(v) {
			n.Style = yaml.DoubleQuotedStyle
		}
	}
}

func projectCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"project", "ls"}, Tier: core.R, Summary: "Projects under the projects root (invalid project.yaml files are listed with the problem)",
			Flags: []core.FlagSpec{{Name: "status", Type: "string", Enum: Statuses}}, Out: ProjectLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				rows, root := listProjects(c)
				out := ProjectLsOut{Root: root, Projects: []ProjectRow{}}
				for _, r := range rows {
					if s := c.Str("status"); s != "" && !strings.EqualFold(r.Status, s) {
						continue
					}
					out.Projects = append(out.Projects, r)
				}
				out.Count = len(out.Projects)
				return out, nil
			},
		},
		{
			Path: []string{"project", "show"}, Tier: core.R, Summary: "Client, site, phase, money and next steps of one project",
			Args: []core.ArgSpec{{Name: "slug", Type: "string"}}, Out: ProjectShowOut{},
			Run: func(c *core.Ctx) (any, error) {
				var p *Proj
				var e *core.Err
				if c.Arg(0) != "" {
					p, e = projectBySlug(c, c.Arg(0))
				} else {
					p, e = project(c)
				}
				if e != nil {
					return nil, e
				}
				next, over := p.nextSteps(c.Env.Now())
				return ProjectShowOut{Slug: p.Slug, Client: p.P.Client.Name, Site: p.P.Site.Address, Status: p.P.Status, Dates: nonNilMap(p.P.Dates), Scope: nonNilS(p.P.Scope),
					Money: p.money(), Next: nonNilS(next), Overdue: nonNilS(over), Dir: p.Dir, Contacts: nonNilC(p.P.Contacts)}, nil
			},
		},
		{
			Path: []string{"project", "new"}, Tier: core.W, Summary: "Create the project folders and project.yaml",
			Args:    []core.ArgSpec{{Name: "slug", Type: "string", Required: true}},
			Flags:   []core.FlagSpec{{Name: "client", Type: "string", Desc: "client name"}, {Name: "site", Type: "string", Desc: "site address"}},
			Out:     ProjectNewOut{},
			Touches: func(c *core.Ctx) []string { return []string{filepath.Join(projectsRoot(c.Env), c.Arg(0))} },
			Precond: func(c *core.Ctx) (string, error) {
				return fmt.Sprint(fileExists(filepath.Join(projectsRoot(c.Env), c.Arg(0)))), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"dir": filepath.Join(projectsRoot(c.Env), c.Arg(0)), "client": c.Str("client"), "site": c.Str("site")}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				slug := c.Arg(0)
				if !slugRe.MatchString(slug) {
					return nil, core.Usage("slug must be lowercase letters, digits and dashes")
				}
				if strings.TrimSpace(c.Str("client")) == "" {
					return nil, core.Usage("--client NAME is required")
				}
				dir := filepath.Join(projectsRoot(c.Env), slug)
				if fileExists(dir) {
					return nil, core.Ef("REFUSED", "pick another slug or use `ce project show "+slug+"`", "project %s already exists", slug)
				}
				pr := Project{Schema: SchemaVersion, Slug: slug, Status: "lead", Created: c.Env.Now().UTC().Format("2006-01-02"), VAT: 0.21}
				pr.Client.Name = strings.TrimSpace(c.Str("client"))
				pr.Site.Address = strings.TrimSpace(c.Str("site"))
				pr.Margin.Default, pr.Margin.Min = 0.30, 0.15
				pr.Rates.Labour = 55
				out := ProjectNewOut{Slug: slug, Dir: dir, Made: []string{}}
				for _, d := range []string{"01-design", "02-offer", "03-procurement", "04-site", "cost", "05-pages"} {
					if err := os.MkdirAll(filepath.Join(dir, d), 0o755); err != nil {
						return nil, core.E("IO", err.Error(), "")
					}
					out.Made = append(out.Made, d+"/")
				}
				p := &Proj{Slug: slug, Dir: dir, P: &pr}
				if err := p.save(); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if err := os.WriteFile(p.Path("journal.md"), []byte("# Journal: "+slug+"\n\n"), 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), "project created for "+pr.Client.Name)
				out.Made = append(out.Made, "project.yaml", "journal.md")
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				return []string{"ce -p " + c.Arg(0) + " project set margin.default 0.30", "write 01-design/model.yaml, then `ce model build`"}
			},
		},
		{
			Path: []string{"project", "log"}, Tier: core.R, Summary: "Read the journal, or add an entry with --add (then tier W)",
			Flags: []core.FlagSpec{{Name: "add", Type: "string", Desc: "append this text to journal.md"}, {Name: "since", Type: "duration", Desc: "only entries newer than this, e.g. 14d"}},
			TierFn: func(c *core.Ctx) core.Tier {
				if c.Has("add") {
					return core.W
				}
				return core.R
			},
			Out: ProjectLogOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("journal.md")}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(p.Path("journal.md")), nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				out := ProjectLogOut{Slug: p.Slug, Entries: []LogEntryRow{}}
				if c.Has("add") {
					t := c.Str("add")
					if strings.TrimSpace(t) == "" || strings.ContainsAny(t, "\n\r") {
						return nil, core.Usage("--add needs one line of text")
					}
					if err := p.journalAdd(c.Env.Now(), t); err != nil {
						return nil, core.E("IO", err.Error(), "")
					}
					out.Added = true
				}
				cut := time.Time{}
				if d := c.Dur("since"); d > 0 {
					cut = c.Env.Now().Add(-d)
				}
				for _, ln := range strings.Split(string(mustRead(p.Path("journal.md"))), "\n") {
					m := ymdRe.FindStringSubmatch(ln)
					if m == nil {
						continue
					}
					if t, err := time.Parse("2006-01-02 15:04", m[1]); err == nil && !cut.IsZero() && t.Before(cut) {
						continue
					}
					out.Entries = append(out.Entries, LogEntryRow{When: m[1], Text: m[2]})
				}
				return out, nil
			},
		},
		{
			Path: []string{"project", "set"}, Tier: core.W, Summary: "Set a project.yaml field (dotted path, e.g. status won, margin.default 0.35); the result is validated",
			Args: []core.ArgSpec{{Name: "field", Type: "string", Required: true}, {Name: "value", Type: "string", Required: true}}, Out: ProjectSetOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("project.yaml")}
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
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"field": c.Arg(0), "value": c.Arg(1)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				if !fieldRe.MatchString(c.Arg(0)) {
					return nil, core.Usage("field must be a dotted path like margin.default")
				}
				if c.Arg(0) == "slug" || c.Arg(0) == "schema" {
					return nil, core.E("REFUSED", c.Arg(0)+" cannot be changed", "")
				}
				orig := mustRead(p.Path("project.yaml"))
				var doc yaml.Node
				if err := yaml.Unmarshal(orig, &doc); err != nil {
					return nil, dataErr("project.yaml", err)
				}
				old, err := setYAMLPath(&doc, strings.Split(c.Arg(0), "."), c.Arg(1))
				if err != nil {
					return nil, core.Usage("%v", err)
				}
				b, err := yaml.Marshal(&doc)
				if err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				tmp := filepath.Join(p.Dir, ".project.yaml.new")
				if err := os.WriteFile(tmp, b, 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				defer os.Remove(tmp)
				var chk Project
				if err := readYAMLStrict(tmp, &chk); err != nil {
					return nil, core.Ef("INVALID_DATA", "see `ce schema` for valid fields", "%s is not a valid project field or value: %v", c.Arg(0), err)
				}
				if err := chk.Validate(); err != nil {
					return nil, core.Ef("INVALID_DATA", "nothing was changed", "%v", err)
				}
				if err := os.WriteFile(p.Path("project.yaml"), b, 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("set %s = %s", c.Arg(0), c.Arg(1)))
				return ProjectSetOut{Slug: p.Slug, Field: c.Arg(0), Old: old, New: c.Arg(1)}, nil
			},
		},
		{
			Path: []string{"status"}, Tier: core.R, Summary: "Phase, open items, overdue items and money of this project (--all: every project)",
			Flags: []core.FlagSpec{{Name: "all", Type: "bool", Desc: "all valid projects"}}, Out: CeStatusOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := CeStatusOut{Projects: []StatusRow{}}
				var ps []*Proj
				if c.Bool("all") {
					rows, root := listProjects(c)
					for _, r := range rows {
						if r.Valid {
							if p, e := loadProjectAt(filepath.Join(root, r.Slug)); e == nil {
								ps = append(ps, p)
							}
						}
					}
				} else {
					p, e := project(c)
					if e != nil {
						return nil, e
					}
					ps = []*Proj{p}
				}
				for _, p := range ps {
					next, over := p.nextSteps(c.Env.Now())
					m := p.money()
					out.Projects = append(out.Projects, StatusRow{Slug: p.Slug, Status: p.P.Status, Client: p.P.Client.Name, Next: nonNilS(next), Overdue: nonNilS(over), Price: m.OfferPrice, Actual: m.ActualCost})
					out.Overdue += len(over)
				}
				sort.Slice(out.Projects, func(i, j int) bool { return out.Projects[i].Slug < out.Projects[j].Slug })
				out.Count = len(out.Projects)
				return out, nil
			},
		},
		canvasCmd(),
	}
}

func nonNilS(s []string) []string {
	if s == nil {
		return []string{}
	}
	return s
}
func nonNilMap(m map[string]string) map[string]string {
	if m == nil {
		return map[string]string{}
	}
	return m
}
func nonNilC(c []Contact) []Contact {
	if c == nil {
		return []Contact{}
	}
	return c
}
