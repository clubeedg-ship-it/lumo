package ce

import (
	"bytes"
	"fmt"
	"html"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"oo/core"
	"oo/oocmd"
)

// ---------- parts ----------

type PartRow struct {
	ID       string  `json:"id"`
	Name     string  `json:"name"`
	Material string  `json:"material"`
	LengthMM float64 `json:"length_mm"`
	WidthMM  float64 `json:"width_mm"`
	ThickMM  float64 `json:"thickness_mm"`
	AreaM2   float64 `json:"area_m2"`
}

type MaterialTotal struct {
	Material string  `json:"material"`
	Item     string  `json:"item"`
	Kind     string  `json:"kind"`
	Pieces   int     `json:"pieces"`
	AreaM2   float64 `json:"area_m2"`
	LengthM  float64 `json:"length_m"`
	VolumeM3 float64 `json:"volume_m3"`
}

type PartsLsOut struct {
	Parts  []PartRow       `json:"parts"`
	Count  int             `json:"count"`
	Totals []MaterialTotal `json:"totals"`
}

func dims3(pc Piece) (l, w, t float64) {
	d := []float64{pc.Size[0], pc.Size[1], pc.Size[2]}
	sort.Sort(sort.Reverse(sort.Float64Slice(d)))
	return d[0], d[1], d[2]
}

func pieceRows(m *Model, ps []Piece, material string) ([]PartRow, []MaterialTotal) {
	var rows []PartRow
	tot := map[string]*MaterialTotal{}
	for _, pc := range ps {
		if material != "" && pc.Material != material {
			continue
		}
		l, w, t := dims3(pc)
		mt := m.Materials[pc.Material]
		rows = append(rows, PartRow{ID: pc.ID, Name: pc.Name, Material: pc.Material, LengthMM: round1(l), WidthMM: round1(w), ThickMM: round1(t), AreaM2: round2(l * w / 1e6)})
		x := tot[pc.Material]
		if x == nil {
			x = &MaterialTotal{Material: pc.Material, Item: mt.Item, Kind: mt.Kind}
			tot[pc.Material] = x
		}
		x.Pieces++
		x.AreaM2 += l * w / 1e6
		x.LengthM += l / 1000
		x.VolumeM3 += l * w * t / 1e9
	}
	var tl []MaterialTotal
	for _, k := range sortedKeys(tot) {
		x := *tot[k]
		x.AreaM2, x.LengthM, x.VolumeM3 = round2(x.AreaM2), round2(x.LengthM), math.Round(x.VolumeM3*10000)/10000
		tl = append(tl, x)
	}
	return rows, tl
}

func loadPieces(p *Proj) (*Model, []Piece, *core.Err) {
	m, e := p.loadModel()
	if e != nil {
		return nil, nil, e
	}
	ps, err := m.Expand()
	if err != nil {
		return nil, nil, dataErr("01-design/model.yaml", err)
	}
	return m, ps, nil
}

// ---------- nesting ----------

type rect struct {
	ID   string
	W, H float64 // W along the sheet length
}

type Placed struct {
	ID    string  `json:"id"`
	X     float64 `json:"x"`
	Y     float64 `json:"y"`
	W     float64 `json:"w"`
	H     float64 `json:"h"`
	Rot   bool    `json:"rotated"`
	Sheet int     `json:"sheet"`
}

type NestSheet struct {
	Index  int      `json:"sheet"`
	Placed []Placed `json:"placed"`
	UsedM2 float64  `json:"used_m2"`
}

type NestResult struct {
	Material    string      `json:"material"`
	SheetL      float64     `json:"sheet_length"`
	SheetW      float64     `json:"sheet_width"`
	Kerf        float64     `json:"kerf"`
	Sheets      []NestSheet `json:"sheets"`
	Unplaceable []string    `json:"unplaceable"`
	Utilization float64     `json:"utilization_pct"`
}

type shelf struct {
	y, h, x float64
}

// nest places rectangles on sheets with shelf (guillotine) packing, first-fit decreasing.
func nest(rs []rect, L, Wd, kerf float64, rotate bool) NestResult {
	res := NestResult{SheetL: L, SheetW: Wd, Kerf: kerf, Unplaceable: []string{}}
	sort.SliceStable(rs, func(i, j int) bool {
		if rs[i].H != rs[j].H {
			return rs[i].H > rs[j].H
		}
		return rs[i].W > rs[j].W
	})
	type sheetState struct {
		shelves []*shelf
		ns      NestSheet
	}
	var sheets []*sheetState
	tryPlace := func(r rect, rot bool) (int, *Placed) {
		w, h := r.W, r.H
		if rot {
			w, h = h, w
		}
		if w > L || h > Wd {
			return -1, nil
		}
		for si, sh := range sheets {
			for _, s := range sh.shelves {
				if h <= s.h && s.x+w <= L+1e-9 {
					pl := &Placed{ID: r.ID, X: s.x, Y: s.y, W: w, H: h, Rot: rot, Sheet: si + 1}
					s.x += w + kerf
					return si, pl
				}
			}
			var y float64
			if n := len(sh.shelves); n > 0 {
				last := sh.shelves[n-1]
				y = last.y + last.h + kerf
			}
			if y+h <= Wd+1e-9 {
				s := &shelf{y: y, h: h, x: w + kerf}
				sh.shelves = append(sh.shelves, s)
				return si, &Placed{ID: r.ID, X: 0, Y: y, W: w, H: h, Rot: rot, Sheet: si + 1}
			}
		}
		return -1, nil
	}
	for _, r := range rs {
		si, pl := tryPlace(r, false)
		if pl == nil && rotate {
			si, pl = tryPlace(r, true)
		}
		if pl == nil {
			// a new sheet
			w, h, rot := r.W, r.H, false
			if w > L || h > Wd {
				if rotate && r.H <= L && r.W <= Wd {
					w, h, rot = r.H, r.W, true
				} else {
					res.Unplaceable = append(res.Unplaceable, r.ID)
					continue
				}
			}
			sheets = append(sheets, &sheetState{ns: NestSheet{Index: len(sheets) + 1}})
			sh := sheets[len(sheets)-1]
			s := &shelf{y: 0, h: h, x: w + kerf}
			sh.shelves = append(sh.shelves, s)
			pl = &Placed{ID: r.ID, X: 0, Y: 0, W: w, H: h, Rot: rot, Sheet: len(sheets)}
			si = len(sheets) - 1
		}
		sheets[si].ns.Placed = append(sheets[si].ns.Placed, *pl)
		sheets[si].ns.UsedM2 += pl.W * pl.H / 1e6
	}
	used := 0.0
	for _, sh := range sheets {
		sh.ns.UsedM2 = round2(sh.ns.UsedM2)
		used += sh.ns.UsedM2
		res.Sheets = append(res.Sheets, sh.ns)
	}
	if n := len(res.Sheets); n > 0 {
		res.Utilization = round1(used / (float64(n) * L * Wd / 1e6) * 100)
	}
	return res
}

func nestMaterial(m *Model, ps []Piece, key string, sheetOverride []float64, kerf float64) (NestResult, *core.Err) {
	mt := m.Materials[key]
	L, W := 0.0, 0.0
	if len(sheetOverride) == 2 {
		L, W = sheetOverride[0], sheetOverride[1]
	} else if len(mt.Sheet) == 2 {
		L, W = mt.Sheet[0], mt.Sheet[1]
	} else {
		return NestResult{}, core.Ef("USAGE", "pass --sheet LxW", "material %s has no sheet size", key)
	}
	var rs []rect
	for _, pc := range ps {
		if pc.Material != key {
			continue
		}
		l, w, _ := dims3(pc)
		rs = append(rs, rect{ID: pc.ID, W: l, H: w})
	}
	r := nest(rs, L, W, kerf, !mt.Grain)
	r.Material = key
	return r, nil
}

// ---------- svg / dxf writers ----------

type dxfW struct{ b bytes.Buffer }

func (d *dxfW) line(layer string, x1, y1, x2, y2 float64) {
	fmt.Fprintf(&d.b, "0\nLINE\n8\n%s\n10\n%.3f\n20\n%.3f\n30\n0.0\n11\n%.3f\n21\n%.3f\n31\n0.0\n", layer, x1, y1, x2, y2)
}
func (d *dxfW) rect(layer string, x, y, w, h float64) {
	d.line(layer, x, y, x+w, y)
	d.line(layer, x+w, y, x+w, y+h)
	d.line(layer, x+w, y+h, x, y+h)
	d.line(layer, x, y+h, x, y)
}
func (d *dxfW) text(layer string, x, y, h float64, s string) {
	fmt.Fprintf(&d.b, "0\nTEXT\n8\n%s\n10\n%.3f\n20\n%.3f\n30\n0.0\n40\n%.3f\n1\n%s\n", layer, x, y, h, s)
}
func (d *dxfW) bytes() []byte {
	var out bytes.Buffer
	out.WriteString("0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n")
	out.Write(d.b.Bytes())
	out.WriteString("0\nENDSEC\n0\nEOF\n")
	return out.Bytes()
}

type svgW struct {
	b    bytes.Buffer
	w, h float64
}

func newSVG(w, h float64) *svgW {
	s := &svgW{w: w, h: h}
	return s
}
func (s *svgW) rect(x, y, w, h float64, fill, stroke string, sw float64) {
	fmt.Fprintf(&s.b, `<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" stroke="%s" stroke-width="%.2f"/>`+"\n", x, y, w, h, fill, stroke, sw)
}
func (s *svgW) line(x1, y1, x2, y2 float64, stroke string, sw float64) {
	fmt.Fprintf(&s.b, `<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="%.2f"/>`+"\n", x1, y1, x2, y2, stroke, sw)
}
func (s *svgW) text(x, y, size float64, anchor, t string) {
	fmt.Fprintf(&s.b, `<text x="%.2f" y="%.2f" font-size="%.2f" text-anchor="%s" font-family="Helvetica,Arial,sans-serif" fill="#222">%s</text>`+"\n", x, y, size, anchor, html.EscapeString(t))
}
func (s *svgW) bytes() []byte {
	return []byte(fmt.Sprintf(`<?xml version="1.0" encoding="UTF-8"?>`+"\n"+`<svg xmlns="http://www.w3.org/2000/svg" width="%.0fmm" height="%.0fmm" viewBox="0 0 %.2f %.2f">`+"\n"+`<rect width="100%%" height="100%%" fill="white"/>`+"\n%s</svg>\n", s.w, s.h, s.w, s.h, s.b.String()))
}

const paperW, paperH = 420.0, 297.0 // A3 landscape, mm

var stdScales = []float64{1, 2, 5, 10, 20, 25, 50, 100, 200}

var scaleArgRe = regexp.MustCompile(`^1:(\d+(?:\.\d+)?)$`)

func pickScale(extentW, extentH float64, arg string) (float64, *core.Err) {
	availW, availH := paperW-80, paperH-90
	if arg != "" {
		m := scaleArgRe.FindStringSubmatch(arg)
		if m == nil {
			return 0, core.Usage("--scale must look like 1:20")
		}
		s, _ := strconv.ParseFloat(m[1], 64)
		if extentW/s > availW || extentH/s > availH {
			for _, c := range stdScales {
				if extentW/c <= availW && extentH/c <= availH {
					return 0, core.Ef("USAGE", fmt.Sprintf("use --scale 1:%g or smaller", c), "the drawing (%.0f x %.0f mm) does not fit an A3 sheet at 1:%g", extentW, extentH, s)
				}
			}
		}
		return s, nil
	}
	for _, c := range stdScales {
		if extentW/c <= availW && extentH/c <= availH {
			return c, nil
		}
	}
	return 0, core.Usage("model is too large for an A3 sheet at 1:200")
}

// view maps (axis a horizontal, axis b vertical) of the model to paper.
type projection struct {
	ha, va int // model axes used horizontally and vertically
	flipV  bool
}

type drawing struct {
	svg    *svgW
	dxf    *dxfW
	ox, oy float64 // paper origin (mm) of the model min corner
	scale  float64
	lo, hi [3]float64
	pr     projection
}

func (d *drawing) px(a float64) float64 { return d.ox + (a-d.lo[d.pr.ha])/d.scale }
func (d *drawing) py(b float64) float64 { return d.oy - (b-d.lo[d.pr.va])/d.scale } // paper y grows downward

func (d *drawing) box(id, color string, min, size [3]float64, hatch bool) {
	x0, x1 := min[d.pr.ha], min[d.pr.ha]+size[d.pr.ha]
	y0, y1 := min[d.pr.va], min[d.pr.va]+size[d.pr.va]
	fill := color
	if hatch {
		fill = "#888"
	}
	d.svg.rect(d.px(x0), d.py(y1), (x1-x0)/d.scale, (y1-y0)/d.scale, fill+"55", "#222", 0.25)
	if (x1-x0)/d.scale > 12 && (y1-y0)/d.scale > 4 {
		d.svg.text(d.px((x0+x1)/2), d.py((y0+y1)/2)+1, 2.2, "middle", id)
	}
	d.dxf.rect("PARTS", x0, y0, x1-x0, y1-y0)
}

func (d *drawing) dimH(x0, x1, y float64, label string) {
	py := d.py(y) + 10
	d.svg.line(d.px(x0), py, d.px(x1), py, "#c00", 0.2)
	d.svg.line(d.px(x0), py-2, d.px(x0), py+2, "#c00", 0.2)
	d.svg.line(d.px(x1), py-2, d.px(x1), py+2, "#c00", 0.2)
	d.svg.text((d.px(x0)+d.px(x1))/2, py-1.2, 3, "middle", label)
	d.dxf.line("DIMS", x0, y-10*d.scale, x1, y-10*d.scale)
	d.dxf.text("DIMS", (x0+x1)/2, y-9*d.scale, 3*d.scale, label)
}

func (d *drawing) dimV(y0, y1, x float64, label string) {
	px := d.px(x) - 10
	d.svg.line(px, d.py(y0), px, d.py(y1), "#c00", 0.2)
	d.svg.line(px-2, d.py(y0), px+2, d.py(y0), "#c00", 0.2)
	d.svg.line(px-2, d.py(y1), px+2, d.py(y1), "#c00", 0.2)
	fmt.Fprintf(&d.svg.b, `<text transform="translate(%.2f %.2f) rotate(-90)" font-size="3" text-anchor="middle" font-family="Helvetica,Arial,sans-serif" fill="#222">%s</text>`+"\n", px-1.5, (d.py(y0)+d.py(y1))/2, html.EscapeString(label))
	d.dxf.line("DIMS", x-10*d.scale, y0, x-10*d.scale, y1)
	d.dxf.text("DIMS", x-11*d.scale, (y0+y1)/2, 3*d.scale, label)
}

type titleInfo struct{ project, sheet, scale, rev, date string }

func titleBlock(s *svgW, t titleInfo) {
	s.rect(10, paperH-28, paperW-20, 18, "none", "#222", 0.4)
	s.text(14, paperH-18, 5, "start", t.project)
	s.text(14, paperH-12.5, 3.2, "start", fmt.Sprintf("sheet: %s   scale: %s   model rev: %s   date: %s", t.sheet, t.scale, t.rev, t.date))
	s.rect(5, 5, paperW-10, paperH-10, "none", "#222", 0.5)
}

type DrawFile struct {
	Sheet  string `json:"sheet"`
	Format string `json:"format"`
	Path   string `json:"path"`
	Scale  string `json:"scale"`
	Bytes  int    `json:"bytes"`
}

type DrawOut struct {
	Rev    int        `json:"model_rev"`
	Files  []DrawFile `json:"files"`
	Sheets []string   `json:"sheets"`
}

func drawSheet(p *Proj, m *Model, ps []Piece, sheet, scaleArg string, rev int, now time.Time) (*drawing, string, *core.Err) {
	lo, hi := bbox(ps)
	size := [3]float64{hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]}
	var pr projection
	switch sheet {
	case "plan":
		pr = projection{ha: 0, va: 1}
	case "elevation", "section":
		pr = projection{ha: 0, va: 2}
	default:
		return nil, "", core.Usage("unknown sheet %q", sheet)
	}
	sc, e := pickScale(size[pr.ha]+40, size[pr.va]+40, scaleArg)
	if e != nil {
		return nil, "", e
	}
	d := &drawing{svg: newSVG(paperW, paperH), dxf: &dxfW{}, scale: sc, lo: lo, hi: hi, pr: pr}
	d.ox = (paperW - size[pr.ha]/sc) / 2
	d.oy = (paperH-28-size[pr.va]/sc)/2 + size[pr.va]/sc
	cut := (lo[1] + hi[1]) / 2
	for _, pc := range ps {
		switch sheet {
		case "section":
			// keep pieces the cutting plane y=cut passes through
			if !(pc.Min[1] <= cut && pc.Min[1]+pc.Size[1] >= cut) {
				continue
			}
			d.box(pc.ID, pc.Color, pc.Min, pc.Size, true)
		case "plan":
			d.box(pc.ID, pc.Color, pc.Min, pc.Size, false)
		default:
			d.box(pc.ID, pc.Color, pc.Min, pc.Size, false)
		}
	}
	d.dimH(lo[pr.ha], hi[pr.ha], lo[pr.va], fmt.Sprintf("%.0f", size[pr.ha]))
	d.dimV(lo[pr.va], hi[pr.va], lo[pr.ha], fmt.Sprintf("%.0f", size[pr.va]))
	label := fmt.Sprintf("1:%g", sc)
	title := sheet
	if sheet == "section" {
		title = fmt.Sprintf("section at y=%.0f", cut-lo[1])
	}
	titleBlock(d.svg, titleInfo{project: p.P.Client.Name + " / " + p.Slug, sheet: title, scale: label, rev: revName(rev), date: now.UTC().Format("2006-01-02")})
	return d, label, nil
}

func detailSheet(p *Proj, m *Model, ps []Piece, scaleArg string, rev int, now time.Time) (*drawing, string, *core.Err) {
	// one outline per distinct part, laid out in a grid, 1:scale
	seen := map[string]bool{}
	var parts []Piece
	for _, pc := range ps {
		if !seen[pc.Part] {
			seen[pc.Part] = true
			parts = append(parts, pc)
		}
	}
	maxL, maxW := 0.0, 0.0
	for _, pc := range parts {
		l, w, _ := dims3(pc)
		maxL, maxW = math.Max(maxL, l), math.Max(maxW, w)
	}
	cols := int(math.Ceil(math.Sqrt(float64(len(parts)))))
	rows := int(math.Ceil(float64(len(parts)) / float64(cols)))
	sc, e := pickScale((maxL+80)*float64(cols), (maxW+80)*float64(rows), scaleArg)
	if e != nil {
		return nil, "", e
	}
	d := &drawing{svg: newSVG(paperW, paperH), dxf: &dxfW{}, scale: sc}
	cw, ch := (paperW-20)/float64(cols), (paperH-60)/float64(rows)
	for i, pc := range parts {
		l, w, t := dims3(pc)
		cx, cy := 10+float64(i%cols)*cw, 15+float64(i/cols)*ch
		x, y := cx+(cw-l/sc)/2, cy+(ch-w/sc)/2
		d.svg.rect(x, y, l/sc, w/sc, pc.Color+"55", "#222", 0.3)
		d.svg.line(x, y+w/sc+4, x+l/sc, y+w/sc+4, "#c00", 0.2)
		d.svg.text(x+l/sc/2, y+w/sc+3, 3, "middle", fmt.Sprintf("%.0f", l))
		d.svg.text(x-1.5, y+w/sc/2, 3, "end", fmt.Sprintf("%.0f", w))
		d.svg.text(cx+cw/2, cy+8, 3.5, "middle", fmt.Sprintf("%s  %s  t=%.0f", pc.Part, pc.Material, t))
		d.dxf.rect("PARTS", float64(i%cols)*(maxL+100), -float64(i/cols)*(maxW+100), l, w)
		d.dxf.text("PARTS", float64(i%cols)*(maxL+100), -float64(i/cols)*(maxW+100)-30, 20, pc.Part)
	}
	label := fmt.Sprintf("1:%g", sc)
	titleBlock(d.svg, titleInfo{project: p.P.Client.Name + " / " + p.Slug, sheet: "detail (part outlines)", scale: label, rev: revName(rev), date: now.UTC().Format("2006-01-02")})
	return d, label, nil
}

func svgPDF(c *core.Ctx, svg []byte, tmpName string) ([]byte, *core.Err) {
	dir, err := os.MkdirTemp("", "ce-pdf-")
	if err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	defer os.RemoveAll(dir)
	page := fmt.Sprintf(`<!doctype html><meta charset="utf-8"><style>@page{size:%.0fmm %.0fmm;margin:0}html,body{margin:0;padding:0}svg{display:block;width:%.0fmm;height:%.0fmm}</style>%s`, paperW, paperH, paperW, paperH, strings.TrimPrefix(string(svg), `<?xml version="1.0" encoding="UTF-8"?>`+"\n"))
	f := filepath.Join(dir, tmpName+".html")
	if err := os.WriteFile(f, []byte(page), 0o644); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	return oocmd.PrintPDF(c, f, 60*time.Second)
}

func drawingCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"parts", "ls"}, Tier: core.R, Summary: "Piece list from the model with sizes and totals per material",
			Flags: []core.FlagSpec{{Name: "material", Type: "string"}}, Out: PartsLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				m, ps, e := loadPieces(p)
				if e != nil {
					return nil, e
				}
				if mat := c.Str("material"); mat != "" {
					if _, ok := m.Materials[mat]; !ok {
						return nil, core.Ef("NOT_FOUND", "materials: "+strings.Join(sortedKeys(m.Materials), ", "), "no material %q in model.yaml", mat)
					}
				}
				rows, tot := pieceRows(m, ps, c.Str("material"))
				if rows == nil {
					rows = []PartRow{}
				}
				if tot == nil {
					tot = []MaterialTotal{}
				}
				c.G.Limit = max(c.G.Limit, 20)
				return PartsLsOut{Parts: rows, Count: len(rows), Totals: tot}, nil
			},
		},
		{
			Path: []string{"draw"}, Tier: core.W, Summary: "Drawing sheets from the model: plan, elevation, section, detail as pdf, svg or dxf (A3, dimensioned)",
			Flags: []core.FlagSpec{
				{Name: "sheet", Type: "string", Enum: []string{"plan", "elevation", "section", "detail"}, Default: "plan"},
				{Name: "format", Type: "string", Enum: []string{"pdf", "svg", "dxf"}, Default: "pdf"},
				{Name: "scale", Type: "string", Desc: "e.g. 1:20 (default: the largest standard scale that fits)"},
			},
			Out: DrawOut{},
			Touches: func(c *core.Ctx) []string {
				p, e := project(c)
				if e != nil {
					return nil
				}
				rev, _ := p.buildRev()
				return []string{p.Path("01-design", "drawings", revName(rev))}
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
				rev, _ := p.buildRev()
				return map[string]any{"sheet": c.Str("sheet"), "format": c.Str("format"), "writes": "01-design/drawings/" + revName(rev) + "/"}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				m, ps, e := loadPieces(p)
				if e != nil {
					return nil, e
				}
				rev, _ := p.buildRev()
				var d *drawing
				var label string
				if c.Str("sheet") == "detail" {
					d, label, e = detailSheet(p, m, ps, c.Str("scale"), rev, c.Env.Now())
				} else {
					d, label, e = drawSheet(p, m, ps, c.Str("sheet"), c.Str("scale"), rev, c.Env.Now())
				}
				if e != nil {
					return nil, e
				}
				out := DrawOut{Rev: rev, Files: []DrawFile{}, Sheets: []string{c.Str("sheet")}}
				dir := p.Path("01-design", "drawings", revName(rev))
				if err := os.MkdirAll(dir, 0o755); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				var data []byte
				switch c.Str("format") {
				case "svg":
					data = d.svg.bytes()
				case "dxf":
					data = d.dxf.bytes()
				case "pdf":
					pdf, e := svgPDF(c, d.svg.bytes(), c.Str("sheet"))
					if e != nil {
						return nil, e
					}
					data = pdf
				}
				f := filepath.Join(dir, c.Str("sheet")+"."+c.Str("format"))
				if err := os.WriteFile(f, data, 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				out.Files = append(out.Files, DrawFile{Sheet: c.Str("sheet"), Format: c.Str("format"), Path: f, Scale: label, Bytes: len(data)})
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				o := d.(DrawOut)
				if len(o.Files) > 0 && o.Files[0].Format != "dxf" {
					return []string{"oo shot " + o.Files[0].Path}
				}
				return nil
			},
		},
		{
			Path: []string{"cut"}, Tier: core.W, Summary: "Nest sheet parts and write the cut list (csv), layouts (dxf, svg, pdf) per material",
			Flags: []core.FlagSpec{
				{Name: "material", Type: "string", Desc: "only this material (default: all sheet materials)"},
				{Name: "sheet", Type: "string", Desc: "sheet size LxW in mm (default: from the material)"},
				{Name: "kerf", Type: "float", Desc: "saw kerf in mm", Default: "4"},
			},
			Out: CutOut{},
			Touches: func(c *core.Ctx) []string {
				p, e := project(c)
				if e != nil {
					return nil
				}
				rev, _ := p.buildRev()
				return []string{p.Path("01-design", "cut", revName(rev))}
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return p.modelSHA(), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"material": c.Str("material"), "sheet": c.Str("sheet"), "kerf": c.Float("kerf")}, nil
			},
			Run: runCut,
		},
	}
}

type CutMaterial struct {
	Material    string   `json:"material"`
	Sheets      int      `json:"sheets"`
	Pieces      int      `json:"pieces"`
	Utilization float64  `json:"utilization_pct"`
	Unplaceable []string `json:"unplaceable"`
	Files       []string `json:"files"`
	PDF         string   `json:"pdf"` // path, or why it is blocked
}

type CutOut struct {
	Rev       int           `json:"model_rev"`
	Dir       string        `json:"dir"`
	Kerf      float64       `json:"kerf_mm"`
	Materials []CutMaterial `json:"materials"`
}

func parseSheetArg(s string) ([]float64, *core.Err) {
	if s == "" {
		return nil, nil
	}
	m := regexp.MustCompile(`^(\d{3,5})[xX](\d{3,5})$`).FindStringSubmatch(s)
	if m == nil {
		return nil, core.Usage("--sheet must look like 2500x1250")
	}
	a, _ := strconv.ParseFloat(m[1], 64)
	b, _ := strconv.ParseFloat(m[2], 64)
	return []float64{math.Max(a, b), math.Min(a, b)}, nil
}

func (n NestResult) svg(title string) *svgW {
	gap := 40.0
	scale := 1.0 / 6 // 1 paper mm per 6 mm
	w := n.SheetL*scale*float64(len(n.Sheets)) + gap*float64(len(n.Sheets)+1)
	h := n.SheetW*scale + 80
	s := newSVG(w, h)
	s.text(gap/2, 14, 6, "start", title)
	for i, sh := range n.Sheets {
		ox, oy := gap/2+float64(i)*(n.SheetL*scale+gap), 30.0
		s.rect(ox, oy, n.SheetL*scale, n.SheetW*scale, "#f6f1e7", "#222", 0.4)
		for _, pl := range sh.Placed {
			s.rect(ox+pl.X*scale, oy+pl.Y*scale, pl.W*scale, pl.H*scale, "#d9c3a099", "#222", 0.25)
			if pl.W*scale > 14 && pl.H*scale > 4 {
				s.text(ox+(pl.X+pl.W/2)*scale, oy+(pl.Y+pl.H/2)*scale+1, 2.4, "middle", fmt.Sprintf("%s %.0fx%.0f", pl.ID, pl.W, pl.H))
			}
		}
		s.text(ox, oy+n.SheetW*scale+8, 4, "start", fmt.Sprintf("sheet %d  used %.2f m2", sh.Index, sh.UsedM2))
	}
	return s
}

func (n NestResult) dxf() []byte {
	d := &dxfW{}
	for i, sh := range n.Sheets {
		ox := float64(i) * (n.SheetL + 200)
		d.rect("SHEET", ox, 0, n.SheetL, n.SheetW)
		for _, pl := range sh.Placed {
			d.rect("CUT", ox+pl.X, pl.Y, pl.W, pl.H)
			d.text("LABEL", ox+pl.X+5, pl.Y+5, 20, pl.ID)
		}
	}
	return d.bytes()
}

func (n NestResult) csv() []byte {
	var b bytes.Buffer
	b.WriteString("sheet,id,x_mm,y_mm,length_mm,width_mm,rotated\n")
	for _, sh := range n.Sheets {
		for _, pl := range sh.Placed {
			fmt.Fprintf(&b, "%d,%s,%.1f,%.1f,%.1f,%.1f,%v\n", sh.Index, strings.ReplaceAll(pl.ID, ",", "_"), pl.X, pl.Y, pl.W, pl.H, pl.Rot)
		}
	}
	return b.Bytes()
}

func runCut(c *core.Ctx) (any, error) {
	p, e := project(c)
	if e != nil {
		return nil, e
	}
	m, ps, e := loadPieces(p)
	if e != nil {
		return nil, e
	}
	sheet, e := parseSheetArg(c.Str("sheet"))
	if e != nil {
		return nil, e
	}
	kerf := c.Float("kerf")
	if kerf < 0 || kerf > 20 {
		return nil, core.Usage("--kerf must be between 0 and 20 mm")
	}
	var mats []string
	if mt := c.Str("material"); mt != "" {
		x, ok := m.Materials[mt]
		if !ok {
			return nil, core.Ef("NOT_FOUND", "materials: "+strings.Join(sortedKeys(m.Materials), ", "), "no material %q in model.yaml", mt)
		}
		if x.Kind != "sheet" && len(sheet) == 0 {
			return nil, core.Usage("%s is not a sheet material", mt)
		}
		mats = []string{mt}
	} else {
		for _, k := range sortedKeys(m.Materials) {
			if m.Materials[k].Kind == "sheet" {
				mats = append(mats, k)
			}
		}
	}
	if len(mats) == 0 {
		return nil, core.Usage("the model has no sheet materials to cut")
	}
	rev, _ := p.buildRev()
	dir := p.Path("01-design", "cut", revName(rev))
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	out := CutOut{Rev: rev, Dir: dir, Kerf: kerf, Materials: []CutMaterial{}}
	_, chromiumOK := c.Env.Chromium()
	for _, mk := range mats {
		r, e := nestMaterial(m, ps, mk, sheet, kerf)
		if e != nil {
			return nil, e
		}
		if len(r.Sheets) == 0 && len(r.Unplaceable) == 0 {
			continue
		}
		cm := CutMaterial{Material: mk, Sheets: len(r.Sheets), Utilization: r.Utilization, Unplaceable: append([]string{}, r.Unplaceable...), Files: []string{}}
		for _, sh := range r.Sheets {
			cm.Pieces += len(sh.Placed)
		}
		write := func(name string, b []byte) string {
			f := filepath.Join(dir, mk+"-"+name)
			_ = os.WriteFile(f, b, 0o644)
			cm.Files = append(cm.Files, f)
			return f
		}
		write("cutlist.csv", r.csv())
		write("layout.dxf", r.dxf())
		svg := r.svg(fmt.Sprintf("%s  %s  kerf %.0f mm  utilisation %.1f%%", p.Slug, mk, kerf, r.Utilization))
		write("layout.svg", svg.bytes())
		if chromiumOK {
			dirTmp, _ := os.MkdirTemp("", "ce-cut-")
			f := filepath.Join(dirTmp, "l.html")
			page := fmt.Sprintf(`<!doctype html><meta charset="utf-8"><style>@page{size:%.0fmm %.0fmm;margin:0}body{margin:0}svg{display:block}</style>%s`, svg.w, svg.h, strings.TrimPrefix(string(svg.bytes()), `<?xml version="1.0" encoding="UTF-8"?>`+"\n"))
			_ = os.WriteFile(f, []byte(page), 0o644)
			if pdf, err := oocmd.PrintPDF(c, f, 60*time.Second); err == nil {
				cm.PDF = write("layout.pdf", pdf)
			} else {
				cm.PDF = "blocked: " + err.Reason
			}
			os.RemoveAll(dirTmp)
		} else {
			cm.PDF = "blocked: chromium is not available (" + core.CheckDep(c.Env, "chromium").Fix + ")"
		}
		out.Materials = append(out.Materials, cm)
	}
	_ = p.journalAdd(c.Env.Now(), "cut list "+strings.Join(mats, ","))
	return out, nil
}
