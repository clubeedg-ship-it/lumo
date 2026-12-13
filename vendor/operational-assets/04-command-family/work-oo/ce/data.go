package ce

import (
	"bytes"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"gopkg.in/yaml.v3"

	"oo/core"
)

// ---------- data contracts (versioned; validated on every read) ----------

const SchemaVersion = 1

var Statuses = []string{"lead", "design", "quoted", "won", "build", "done", "lost"}

type Contact struct {
	Name  string `yaml:"name" json:"name"`
	Role  string `yaml:"role,omitempty" json:"role,omitempty"`
	Email string `yaml:"email,omitempty" json:"email,omitempty"`
	Phone string `yaml:"phone,omitempty" json:"phone,omitempty"`
}

type SubItem struct {
	Name   string  `yaml:"name" json:"name"`
	Amount float64 `yaml:"amount" json:"amount"`
}

type Project struct {
	Schema int    `yaml:"schema" json:"schema"`
	Slug   string `yaml:"slug" json:"slug"`
	Client struct {
		Name  string `yaml:"name" json:"name"`
		Email string `yaml:"email,omitempty" json:"email,omitempty"`
	} `yaml:"client" json:"client"`
	Site struct {
		Address string `yaml:"address,omitempty" json:"address,omitempty"`
	} `yaml:"site" json:"site"`
	Status   string            `yaml:"status" json:"status"`
	Created  string            `yaml:"created" json:"created"`
	Dates    map[string]string `yaml:"dates,omitempty" json:"dates,omitempty"`
	Contacts []Contact         `yaml:"contacts,omitempty" json:"contacts,omitempty"`
	Summary  string            `yaml:"summary,omitempty" json:"summary,omitempty"`
	Scope    []string          `yaml:"scope,omitempty" json:"scope,omitempty"`
	Margin   struct {
		Default float64 `yaml:"default" json:"default"`
		Min     float64 `yaml:"min,omitempty" json:"min,omitempty"`
	} `yaml:"margin" json:"margin"`
	Rates struct {
		Labour float64 `yaml:"labour" json:"labour"` // EUR per hour
	} `yaml:"rates" json:"rates"`
	Estimates struct {
		LabourHours float64   `yaml:"labour_hours,omitempty" json:"labour_hours,omitempty"`
		Transport   float64   `yaml:"transport,omitempty" json:"transport,omitempty"`
		Contingency float64   `yaml:"contingency,omitempty" json:"contingency,omitempty"`
		Subcontract []SubItem `yaml:"subcontract,omitempty" json:"subcontract,omitempty"`
	} `yaml:"estimates,omitempty" json:"estimates,omitempty"`
	Scenarios   map[string]ScenarioMod `yaml:"scenarios,omitempty" json:"scenarios,omitempty"`
	VAT         float64                `yaml:"vat" json:"vat"`
	MailAccount string                 `yaml:"mail_account,omitempty" json:"mail_account,omitempty"`
	Todo        []string               `yaml:"todo,omitempty" json:"todo,omitempty"`
}

// ScenarioMod are the policy knobs of a cost scenario (defaults below; override per project).
type ScenarioMod struct {
	Materials   float64 `yaml:"materials" json:"materials"`
	Hours       float64 `yaml:"hours" json:"hours"`
	Contingency float64 `yaml:"contingency" json:"contingency"`
}

var DefaultScenarios = map[string]ScenarioMod{
	"base":    {Materials: 1.00, Hours: 1.00, Contingency: 0.05},
	"lean":    {Materials: 0.92, Hours: 0.85, Contingency: 0.03},
	"premium": {Materials: 1.10, Hours: 1.15, Contingency: 0.10},
}

func (p *Project) Validate() error {
	var errs []string
	if p.Schema != SchemaVersion {
		errs = append(errs, fmt.Sprintf("schema must be %d (found %d)", SchemaVersion, p.Schema))
	}
	if !slugRe.MatchString(p.Slug) {
		errs = append(errs, "slug must be lowercase letters, digits and dashes")
	}
	if strings.TrimSpace(p.Client.Name) == "" {
		errs = append(errs, "client.name is required")
	}
	if !contains(Statuses, p.Status) {
		errs = append(errs, "status must be one of "+strings.Join(Statuses, "|"))
	}
	if p.Margin.Default < 0 || p.Margin.Default >= 0.9 {
		errs = append(errs, "margin.default must be in [0, 0.9)")
	}
	if p.Rates.Labour < 0 {
		errs = append(errs, "rates.labour must be >= 0")
	}
	if p.VAT < 0 || p.VAT > 0.5 {
		errs = append(errs, "vat must be in [0, 0.5]")
	}
	for k, v := range p.Dates {
		if v != "" {
			if _, err := time.Parse("2006-01-02", v); err != nil {
				errs = append(errs, "dates."+k+" must be YYYY-MM-DD")
			}
		}
	}
	if len(errs) > 0 {
		return fmt.Errorf("%s", strings.Join(errs, "; "))
	}
	return nil
}

type Material struct {
	Item      string    `yaml:"item" json:"item"` // pricebook key
	Kind      string    `yaml:"kind" json:"kind"` // sheet | linear | solid
	Unit      string    `yaml:"unit,omitempty" json:"unit,omitempty"`
	Thickness float64   `yaml:"thickness,omitempty" json:"thickness,omitempty"`
	Sheet     []float64 `yaml:"sheet,omitempty" json:"sheet,omitempty"` // [length, width]
	Color     string    `yaml:"color,omitempty" json:"color,omitempty"`
	Grain     bool      `yaml:"grain,omitempty" json:"grain,omitempty"` // forbids rotation when nesting
}

type PartDef struct {
	ID       string   `yaml:"id" json:"id"`
	Name     string   `yaml:"name,omitempty" json:"name,omitempty"`
	Material string   `yaml:"material" json:"material"`
	Size     []string `yaml:"size" json:"size"` // 3 expressions: x, y, z extents in mm
	At       []string `yaml:"at,omitempty" json:"at,omitempty"`
	Count    int      `yaml:"count,omitempty" json:"count,omitempty"`
	Step     []string `yaml:"step,omitempty" json:"step,omitempty"`
	Allow    []string `yaml:"allow_overlap,omitempty" json:"allow_overlap,omitempty"`
	Group    string   `yaml:"group,omitempty" json:"group,omitempty"`
}

type HardwareDef struct {
	Item string  `yaml:"item" json:"item"`
	Desc string  `yaml:"desc,omitempty" json:"desc,omitempty"`
	Qty  float64 `yaml:"qty" json:"qty"`
	Unit string  `yaml:"unit,omitempty" json:"unit,omitempty"`
}

type Model struct {
	Schema    int                 `yaml:"schema" json:"schema"`
	Name      string              `yaml:"name,omitempty" json:"name,omitempty"`
	Units     string              `yaml:"units" json:"units"`
	Params    map[string]float64  `yaml:"params,omitempty" json:"params,omitempty"`
	Materials map[string]Material `yaml:"materials" json:"materials"`
	Spec      struct {
		Overall   []string `yaml:"overall,omitempty" json:"overall,omitempty"`
		Tolerance float64  `yaml:"tolerance,omitempty" json:"tolerance,omitempty"`
	} `yaml:"spec,omitempty" json:"spec,omitempty"`
	Parts    []PartDef     `yaml:"parts" json:"parts"`
	Hardware []HardwareDef `yaml:"hardware,omitempty" json:"hardware,omitempty"`
}

type PriceEntry struct {
	Item       string  `yaml:"item" json:"item"`
	Unit       string  `yaml:"unit" json:"unit"`
	Price      float64 `yaml:"price" json:"price"`
	Supplier   string  `yaml:"supplier,omitempty" json:"supplier,omitempty"`
	ValidUntil string  `yaml:"valid_until,omitempty" json:"valid_until,omitempty"`
}

type Pricebook struct {
	Schema int          `yaml:"schema" json:"schema"`
	Items  []PriceEntry `yaml:"items" json:"items"`
}

type TakeoffLine struct {
	Item  string  `json:"item"`
	Desc  string  `json:"desc"`
	Qty   float64 `json:"qty"`
	Unit  string  `json:"unit"`
	Basis string  `json:"basis"`
}

type Takeoff struct {
	Schema   int           `json:"schema"`
	Created  string        `json:"created"`
	ModelRev int           `json:"model_rev"`
	ModelSHA string        `json:"model_sha"`
	Lines    []TakeoffLine `json:"lines"`
	AreaM2   float64       `json:"sheet_area_m2"`
	Pieces   int           `json:"pieces"`
}

type CostLine struct {
	Category  string  `json:"category"` // materials | labour | subcontract | transport | contingency
	Item      string  `json:"item"`
	Desc      string  `json:"desc"`
	Qty       float64 `json:"qty"`
	Unit      string  `json:"unit"`
	UnitPrice float64 `json:"unit_price"`
	Amount    float64 `json:"amount"`
	Supplier  string  `json:"supplier,omitempty"`
}

type Cost struct {
	Schema      int                `json:"schema"`
	Scenario    string             `json:"scenario"`
	Created     string             `json:"created"`
	Margin      float64            `json:"margin"`
	ModelRev    int                `json:"model_rev"`
	Assumptions []string           `json:"assumptions"`
	Lines       []CostLine         `json:"lines"`
	Subtotals   map[string]float64 `json:"subtotals"`
	Cost        float64            `json:"cost"`
	Price       float64            `json:"price"` // excl. VAT
	MarginAmt   float64            `json:"margin_amount"`
	Markup      float64            `json:"markup_factor"`
}

type OfferLine struct {
	Desc      string  `json:"desc"`
	Qty       float64 `json:"qty"`
	Unit      string  `json:"unit"`
	UnitPrice float64 `json:"unit_price"`
	Amount    float64 `json:"amount"`
}

type Offer struct {
	Schema     int         `json:"schema"`
	Number     string      `json:"number"`
	Rev        int         `json:"rev"`
	Status     string      `json:"status"` // draft | sent | accepted | rejected | revised
	Lang       string      `json:"lang"`
	Template   string      `json:"template"`
	Date       string      `json:"date"`
	ValidUntil string      `json:"valid_until"`
	Client     string      `json:"client"`
	Site       string      `json:"site"`
	Title      string      `json:"title"`
	Scope      []string    `json:"scope"`
	Scenario   string      `json:"scenario"`
	Lines      []OfferLine `json:"lines"`
	Subtotal   float64     `json:"subtotal"`
	VATRate    float64     `json:"vat_rate"`
	VAT        float64     `json:"vat"`
	Total      float64     `json:"total"`
	Note       string      `json:"note,omitempty"`
	SentTo     string      `json:"sent_to,omitempty"`
	SentAt     string      `json:"sent_at,omitempty"`
	CostSHA    string      `json:"cost_sha"`
}

type QuoteLine struct {
	Desc      string  `json:"desc"`
	Qty       float64 `json:"qty"`
	Unit      string  `json:"unit,omitempty"`
	UnitPrice float64 `json:"unit_price"`
	Amount    float64 `json:"amount"`
	Raw       string  `json:"raw"`
}

type Quote struct {
	Schema     int         `json:"schema"`
	ID         string      `json:"id"`
	Source     string      `json:"source"`
	SourceSHA  string      `json:"source_sha"`
	Supplier   string      `json:"supplier"`
	Date       string      `json:"date"`
	Currency   string      `json:"currency"`
	Lines      []QuoteLine `json:"lines"`
	Total      float64     `json:"total,omitempty"`
	Unparsed   int         `json:"unparsed_lines"`
	Extraction string      `json:"extraction"`
}

type Actual struct {
	TS       string  `json:"ts"`
	Amount   float64 `json:"amount"`
	Cat      string  `json:"cat"`
	Supplier string  `json:"supplier,omitempty"`
	Invoice  string  `json:"invoice,omitempty"`
	SHA      string  `json:"invoice_sha,omitempty"`
}

var slugRe = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,60}[a-z0-9])?$`)

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func round2(f float64) float64 { return math.Round(f*100) / 100 }
func round1(f float64) float64 { return math.Round(f*10) / 10 }

// ---------- project resolution ----------

func projectsRoot(e *core.Env) string {
	if v := e.Getenv("CE_PROJECTS_ROOT"); v != "" {
		return v
	}
	return e.Expand(e.Cfg.CE.ProjectsRoot)
}

// Proj is a resolved project directory.
type Proj struct {
	Slug string
	Dir  string
	P    *Project
}

func (p *Proj) Path(parts ...string) string {
	return filepath.Join(append([]string{p.Dir}, parts...)...)
}

func dataErr(file string, err error) *core.Err {
	return &core.Err{Code: "INVALID_DATA", Reason: fmt.Sprintf("%s: %v", file, err), Fix: "fix the file (see `ce schema` for the contract) and retry"}
}

func readYAMLStrict(path string, v any) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	dec := yaml.NewDecoder(bytes.NewReader(b))
	dec.KnownFields(true)
	if err := dec.Decode(v); err != nil {
		return err
	}
	return nil
}

func writeYAML(path string, v any) error {
	b, err := yaml.Marshal(v)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, b, 0o644)
}

func writeJSON(path string, v any) error {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", " ")
	if err := enc.Encode(v); err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, buf.Bytes(), 0o644)
}

func readJSON(path string, v any) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	return json.Unmarshal(b, v)
}

func loadProjectAt(dir string) (*Proj, *core.Err) {
	f := filepath.Join(dir, "project.yaml")
	var p Project
	if err := readYAMLStrict(f, &p); err != nil {
		if os.IsNotExist(err) {
			return nil, core.NotFound("%s has no project.yaml", dir)
		}
		return nil, dataErr(f, err)
	}
	if err := p.Validate(); err != nil {
		return nil, dataErr(f, err)
	}
	if p.Slug != filepath.Base(dir) {
		return nil, dataErr(f, fmt.Errorf("slug %q does not match its folder %q", p.Slug, filepath.Base(dir)))
	}
	return &Proj{Slug: p.Slug, Dir: dir, P: &p}, nil
}

// project resolves -p SLUG or the project of the cwd.
func project(c *core.Ctx) (*Proj, *core.Err) {
	return projectBySlug(c, c.G.Project)
}

func projectBySlug(c *core.Ctx, slug string) (*Proj, *core.Err) {
	root := projectsRoot(c.Env)
	if slug != "" {
		if !slugRe.MatchString(slug) {
			return nil, core.Usage("bad project slug %q", slug)
		}
		return loadProjectAt(filepath.Join(root, slug))
	}
	dir := c.Env.Cwd
	for i := 0; i < 8; i++ {
		if _, err := os.Stat(filepath.Join(dir, "project.yaml")); err == nil {
			return loadProjectAt(dir)
		}
		if parent := filepath.Dir(dir); parent != dir {
			dir = parent
		}
	}
	return nil, &core.Err{Code: "NOT_FOUND", Reason: "no project: the cwd is not inside a project folder and -p SLUG was not given", Fix: "cd into projects/<slug> or pass -p SLUG (`ce project ls` lists them)"}
}

func (p *Proj) save() error {
	return writeYAML(p.Path("project.yaml"), p.P)
}

func (p *Proj) loadModel() (*Model, *core.Err) {
	f := p.Path("01-design", "model.yaml")
	var m Model
	if err := readYAMLStrict(f, &m); err != nil {
		if os.IsNotExist(err) {
			return nil, &core.Err{Code: "NOT_FOUND", Reason: "this project has no 01-design/model.yaml", Fix: "create it (see `ce schema model.yaml`) or import a plan with `ce model import`"}
		}
		return nil, dataErr(f, err)
	}
	if err := m.Validate(); err != nil {
		return nil, dataErr(f, err)
	}
	return &m, nil
}

func (m *Model) Validate() error {
	var errs []string
	if m.Schema != SchemaVersion {
		errs = append(errs, fmt.Sprintf("schema must be %d", SchemaVersion))
	}
	if m.Units != "mm" {
		errs = append(errs, "units must be mm")
	}
	if len(m.Parts) == 0 {
		errs = append(errs, "parts is empty")
	}
	seen := map[string]bool{}
	for i, pt := range m.Parts {
		w := fmt.Sprintf("parts[%d] (%s)", i, pt.ID)
		if !partIDRe.MatchString(pt.ID) {
			errs = append(errs, w+": id must be letters, digits, - _ .")
		}
		if seen[pt.ID] {
			errs = append(errs, w+": duplicate id")
		}
		seen[pt.ID] = true
		if _, ok := m.Materials[pt.Material]; !ok {
			errs = append(errs, w+": unknown material "+pt.Material)
		}
		if len(pt.Size) != 3 {
			errs = append(errs, w+": size needs 3 values [x, y, z]")
		}
		if len(pt.At) != 0 && len(pt.At) != 3 {
			errs = append(errs, w+": at needs 3 values")
		}
		if pt.Count < 0 || pt.Count > 500 {
			errs = append(errs, w+": count out of range")
		}
	}
	for k, mt := range m.Materials {
		if mt.Item == "" {
			errs = append(errs, "materials."+k+".item is required")
		}
		if !contains([]string{"sheet", "linear", "solid"}, mt.Kind) {
			errs = append(errs, "materials."+k+".kind must be sheet|linear|solid")
		}
		if mt.Kind == "sheet" && len(mt.Sheet) != 2 {
			errs = append(errs, "materials."+k+".sheet needs [length, width]")
		}
	}
	if len(errs) > 0 {
		sort.Strings(errs)
		return fmt.Errorf("%s", strings.Join(errs, "; "))
	}
	return nil
}

var partIDRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.\-]{0,60}$`)

// ---------- expressions: + - * / ( ) numbers and parameter names ----------

type exprParser struct {
	s      string
	i      int
	params map[string]float64
}

func evalExpr(s string, params map[string]float64) (float64, error) {
	p := &exprParser{s: s, params: params}
	v, err := p.expr()
	if err != nil {
		return 0, fmt.Errorf("expression %q: %v", s, err)
	}
	p.ws()
	if p.i != len(p.s) {
		return 0, fmt.Errorf("expression %q: unexpected %q", s, p.s[p.i:])
	}
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return 0, fmt.Errorf("expression %q is not finite", s)
	}
	return v, nil
}

func (p *exprParser) ws() {
	for p.i < len(p.s) && p.s[p.i] == ' ' {
		p.i++
	}
}
func (p *exprParser) expr() (float64, error) {
	v, err := p.term()
	for err == nil {
		p.ws()
		if p.i < len(p.s) && (p.s[p.i] == '+' || p.s[p.i] == '-') {
			op := p.s[p.i]
			p.i++
			r, e := p.term()
			if e != nil {
				return 0, e
			}
			if op == '+' {
				v += r
			} else {
				v -= r
			}
			continue
		}
		break
	}
	return v, err
}
func (p *exprParser) term() (float64, error) {
	v, err := p.factor()
	for err == nil {
		p.ws()
		if p.i < len(p.s) && (p.s[p.i] == '*' || p.s[p.i] == '/') {
			op := p.s[p.i]
			p.i++
			r, e := p.factor()
			if e != nil {
				return 0, e
			}
			if op == '*' {
				v *= r
			} else {
				if r == 0 {
					return 0, fmt.Errorf("division by zero")
				}
				v /= r
			}
			continue
		}
		break
	}
	return v, err
}
func (p *exprParser) factor() (float64, error) {
	p.ws()
	if p.i >= len(p.s) {
		return 0, fmt.Errorf("unexpected end")
	}
	switch c := p.s[p.i]; {
	case c == '-':
		p.i++
		v, err := p.factor()
		return -v, err
	case c == '(':
		p.i++
		v, err := p.expr()
		if err != nil {
			return 0, err
		}
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != ')' {
			return 0, fmt.Errorf("missing )")
		}
		p.i++
		return v, nil
	case c >= '0' && c <= '9' || c == '.':
		j := p.i
		for j < len(p.s) && (p.s[j] >= '0' && p.s[j] <= '9' || p.s[j] == '.') {
			j++
		}
		v, err := strconv.ParseFloat(p.s[p.i:j], 64)
		p.i = j
		return v, err
	case c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c == '_':
		j := p.i
		for j < len(p.s) && (p.s[j] >= 'a' && p.s[j] <= 'z' || p.s[j] >= 'A' && p.s[j] <= 'Z' || p.s[j] >= '0' && p.s[j] <= '9' || p.s[j] == '_') {
			j++
		}
		name := p.s[p.i:j]
		p.i = j
		v, ok := p.params[name]
		if !ok {
			return 0, fmt.Errorf("unknown parameter %q", name)
		}
		return v, nil
	}
	return 0, fmt.Errorf("unexpected %q", string(p.s[p.i]))
}

// Piece is one expanded, placed box (mm, model axes: x width, y depth, z height).
type Piece struct {
	ID       string     `json:"id"`
	Part     string     `json:"part"`
	Name     string     `json:"name"`
	Material string     `json:"material"`
	Color    string     `json:"color"`
	Min      [3]float64 `json:"min"`
	Size     [3]float64 `json:"size"`
	Group    string     `json:"group,omitempty"`
	Allow    []string   `json:"allow_overlap,omitempty"`
}

func (pc Piece) Max() [3]float64 {
	return [3]float64{pc.Min[0] + pc.Size[0], pc.Min[1] + pc.Size[1], pc.Min[2] + pc.Size[2]}
}

func (m *Model) Expand() ([]Piece, error) {
	var out []Piece
	ev := func(exprs []string) ([3]float64, error) {
		var v [3]float64
		for i := 0; i < 3; i++ {
			if i >= len(exprs) {
				continue
			}
			f, err := evalExpr(exprs[i], m.Params)
			if err != nil {
				return v, err
			}
			v[i] = f
		}
		return v, nil
	}
	for _, pd := range m.Parts {
		size, err := ev(pd.Size)
		if err != nil {
			return nil, fmt.Errorf("part %s size: %v", pd.ID, err)
		}
		at, err := ev(pd.At)
		if err != nil {
			return nil, fmt.Errorf("part %s at: %v", pd.ID, err)
		}
		step, err := ev(pd.Step)
		if err != nil {
			return nil, fmt.Errorf("part %s step: %v", pd.ID, err)
		}
		for _, s := range size {
			if s <= 0 {
				return nil, fmt.Errorf("part %s has a non-positive dimension %v", pd.ID, size)
			}
		}
		n := max(pd.Count, 1)
		mt := m.Materials[pd.Material]
		for k := 0; k < n; k++ {
			id := pd.ID
			if n > 1 {
				id = fmt.Sprintf("%s#%d", pd.ID, k+1)
			}
			out = append(out, Piece{ID: id, Part: pd.ID, Name: firstNonEmpty(pd.Name, pd.ID), Material: pd.Material, Color: firstNonEmpty(mt.Color, "#bbbbbb"),
				Min: [3]float64{at[0] + step[0]*float64(k), at[1] + step[1]*float64(k), at[2] + step[2]*float64(k)}, Size: size, Group: pd.Group, Allow: pd.Allow})
		}
	}
	return out, nil
}

func firstNonEmpty(s ...string) string {
	for _, x := range s {
		if x != "" {
			return x
		}
	}
	return ""
}

func bbox(ps []Piece) (lo, hi [3]float64) {
	lo = [3]float64{math.Inf(1), math.Inf(1), math.Inf(1)}
	hi = [3]float64{math.Inf(-1), math.Inf(-1), math.Inf(-1)}
	for _, p := range ps {
		mx := p.Max()
		for i := 0; i < 3; i++ {
			lo[i], hi[i] = math.Min(lo[i], p.Min[i]), math.Max(hi[i], mx[i])
		}
	}
	return
}

// ---------- revisions ----------

func (p *Proj) revDirs(sub string) []int {
	ents, _ := os.ReadDir(p.Path(sub))
	var revs []int
	for _, e := range ents {
		if e.IsDir() && strings.HasPrefix(e.Name(), "rev-") {
			if n, err := strconv.Atoi(strings.TrimPrefix(e.Name(), "rev-")); err == nil {
				revs = append(revs, n)
			}
		}
	}
	sort.Ints(revs)
	return revs
}

func revName(n int) string { return fmt.Sprintf("rev-%03d", n) }

func (p *Proj) journalAdd(now time.Time, text string) error {
	f := p.Path("journal.md")
	line := fmt.Sprintf("- %s %s\n", now.UTC().Format("2006-01-02 15:04"), strings.TrimSpace(text))
	fh, err := os.OpenFile(f, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer fh.Close()
	_, err = fh.WriteString(line)
	return err
}

func sha(b []byte) string { return core.Sha(string(b)) }
