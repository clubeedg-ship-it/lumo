package ce

import (
	"bytes"
	"encoding/binary"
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

	"oo/core"
	"oo/oocmd"
)

// ---------- geometry writers (mm in, glTF in metres Y-up) ----------

type boxFace struct {
	n      [3]float64
	corner [4][3]float64 // counter-clockwise seen from outside
}

func boxFaces(lo, hi [3]float64) []boxFace {
	x0, y0, z0, x1, y1, z1 := lo[0], lo[1], lo[2], hi[0], hi[1], hi[2]
	return []boxFace{
		{[3]float64{0, 0, 1}, [4][3]float64{{x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}, {x0, y1, z1}}},  // top
		{[3]float64{0, 0, -1}, [4][3]float64{{x0, y1, z0}, {x1, y1, z0}, {x1, y0, z0}, {x0, y0, z0}}}, // bottom
		{[3]float64{0, -1, 0}, [4][3]float64{{x0, y0, z0}, {x1, y0, z0}, {x1, y0, z1}, {x0, y0, z1}}}, // front (y min)
		{[3]float64{0, 1, 0}, [4][3]float64{{x1, y1, z0}, {x0, y1, z0}, {x0, y1, z1}, {x1, y1, z1}}},  // back
		{[3]float64{-1, 0, 0}, [4][3]float64{{x0, y1, z0}, {x0, y0, z0}, {x0, y0, z1}, {x0, y1, z1}}}, // left
		{[3]float64{1, 0, 0}, [4][3]float64{{x1, y0, z0}, {x1, y1, z0}, {x1, y1, z1}, {x1, y0, z1}}},  // right
	}
}

// to glTF axes: model (x, y, z) -> (x, z, -y), millimetres -> metres
func gl(p [3]float64) [3]float32 {
	return [3]float32{float32(p[0] / 1000), float32(p[2] / 1000), float32(-p[1] / 1000)}
}

func hexColor(s string) [4]float64 {
	s = strings.TrimPrefix(s, "#")
	if len(s) != 6 {
		return [4]float64{0.73, 0.73, 0.73, 1}
	}
	v, err := strconv.ParseUint(s, 16, 32)
	if err != nil {
		return [4]float64{0.73, 0.73, 0.73, 1}
	}
	return [4]float64{float64(v>>16&255) / 255, float64(v>>8&255) / 255, float64(v&255) / 255, 1}
}

// WriteGLB builds a binary glTF with one node and mesh per piece.
func WriteGLB(pieces []Piece, name string) []byte {
	var bin bytes.Buffer
	type bv struct{ off, len, target int }
	var views []map[string]any
	var accs []map[string]any
	var meshes, nodes, mats []map[string]any
	matIdx := map[string]int{}
	var root []int
	pad4 := func() {
		for bin.Len()%4 != 0 {
			bin.WriteByte(0)
		}
	}
	for _, p := range pieces {
		mi, ok := matIdx[p.Color]
		if !ok {
			mi = len(mats)
			matIdx[p.Color] = mi
			c := hexColor(p.Color)
			mats = append(mats, map[string]any{"name": p.Material, "pbrMetallicRoughness": map[string]any{"baseColorFactor": c[:], "metallicFactor": 0.0, "roughnessFactor": 0.85}})
		}
		hi := p.Max()
		faces := boxFaces(p.Min, hi)
		posOff := bin.Len()
		var minv, maxv [3]float32 = [3]float32{1e9, 1e9, 1e9}, [3]float32{-1e9, -1e9, -1e9}
		for _, f := range faces {
			for _, c := range f.corner {
				g := gl(c)
				for j := 0; j < 3; j++ {
					minv[j], maxv[j] = min(minv[j], g[j]), max(maxv[j], g[j])
					binary.Write(&bin, binary.LittleEndian, g[j])
				}
			}
		}
		posLen := bin.Len() - posOff
		nrmOff := bin.Len()
		for _, f := range faces {
			g := gl([3]float64{f.n[0] * 1000, f.n[1] * 1000, f.n[2] * 1000})
			for k := 0; k < 4; k++ {
				for j := 0; j < 3; j++ {
					binary.Write(&bin, binary.LittleEndian, g[j])
				}
			}
		}
		nrmLen := bin.Len() - nrmOff
		idxOff := bin.Len()
		for f := 0; f < 6; f++ {
			b := uint16(f * 4)
			for _, i := range []uint16{0, 1, 2, 0, 2, 3} {
				binary.Write(&bin, binary.LittleEndian, b+i)
			}
		}
		idxLen := bin.Len() - idxOff
		pad4()
		v0 := len(views)
		views = append(views,
			map[string]any{"buffer": 0, "byteOffset": posOff, "byteLength": posLen, "target": 34962},
			map[string]any{"buffer": 0, "byteOffset": nrmOff, "byteLength": nrmLen, "target": 34962},
			map[string]any{"buffer": 0, "byteOffset": idxOff, "byteLength": idxLen, "target": 34963})
		a0 := len(accs)
		accs = append(accs,
			map[string]any{"bufferView": v0, "componentType": 5126, "count": 24, "type": "VEC3", "min": minv[:], "max": maxv[:]},
			map[string]any{"bufferView": v0 + 1, "componentType": 5126, "count": 24, "type": "VEC3"},
			map[string]any{"bufferView": v0 + 2, "componentType": 5123, "count": 36, "type": "SCALAR"})
		meshes = append(meshes, map[string]any{"name": p.ID, "primitives": []map[string]any{{"attributes": map[string]any{"POSITION": a0, "NORMAL": a0 + 1}, "indices": a0 + 2, "material": mi}}})
		nodes = append(nodes, map[string]any{"name": p.ID, "mesh": len(meshes) - 1, "extras": map[string]any{"material": p.Material, "size_mm": p.Size}})
		root = append(root, len(nodes)-1)
	}
	doc := map[string]any{
		"asset":   map[string]any{"version": "2.0", "generator": "ce model build"},
		"scene":   0,
		"scenes":  []map[string]any{{"name": name, "nodes": root}},
		"nodes":   nodes,
		"meshes":  meshes,
		"buffers": []map[string]any{{"byteLength": bin.Len()}},
	}
	if len(mats) > 0 {
		doc["materials"] = mats
		doc["accessors"] = accs
		doc["bufferViews"] = views
	}
	js, _ := json.Marshal(doc)
	for len(js)%4 != 0 {
		js = append(js, ' ')
	}
	var out bytes.Buffer
	total := 12 + 8 + len(js) + 8 + bin.Len()
	out.WriteString("glTF")
	binary.Write(&out, binary.LittleEndian, uint32(2))
	binary.Write(&out, binary.LittleEndian, uint32(total))
	binary.Write(&out, binary.LittleEndian, uint32(len(js)))
	out.WriteString("JSON")
	out.Write(js)
	binary.Write(&out, binary.LittleEndian, uint32(bin.Len()))
	out.WriteString("BIN\x00")
	out.Write(bin.Bytes())
	return out.Bytes()
}

func WriteOBJ(pieces []Piece) []byte {
	var b bytes.Buffer
	b.WriteString("# ce model build (mm)\n")
	vi := 1
	for _, p := range pieces {
		fmt.Fprintf(&b, "o %s\n", strings.ReplaceAll(p.ID, " ", "_"))
		for _, f := range boxFaces(p.Min, p.Max()) {
			for _, c := range f.corner {
				fmt.Fprintf(&b, "v %.3f %.3f %.3f\n", c[0], c[1], c[2])
			}
			fmt.Fprintf(&b, "f %d %d %d %d\n", vi, vi+1, vi+2, vi+3)
			vi += 4
		}
	}
	return b.Bytes()
}

func WriteSTL(pieces []Piece) []byte {
	var b bytes.Buffer
	hdr := make([]byte, 80)
	copy(hdr, "ce model build (mm)")
	b.Write(hdr)
	binary.Write(&b, binary.LittleEndian, uint32(len(pieces)*12))
	for _, p := range pieces {
		for _, f := range boxFaces(p.Min, p.Max()) {
			for _, tri := range [][3]int{{0, 1, 2}, {0, 2, 3}} {
				for _, n := range f.n {
					binary.Write(&b, binary.LittleEndian, float32(n))
				}
				for _, k := range tri {
					for _, v := range f.corner[k] {
						binary.Write(&b, binary.LittleEndian, float32(v))
					}
				}
				binary.Write(&b, binary.LittleEndian, uint16(0))
			}
		}
	}
	return b.Bytes()
}

// ---------- site model (from model import) ----------

type Site struct {
	Schema   int          `yaml:"schema" json:"schema"`
	Source   string       `yaml:"source" json:"source"`
	SHA      string       `yaml:"sha" json:"sha"`
	Kind     string       `yaml:"kind" json:"kind"` // dxf | pdf
	Units    string       `yaml:"units" json:"units"`
	BBox     []float64    `yaml:"bbox,omitempty" json:"bbox,omitempty"` // minx, miny, maxx, maxy
	Segments [][4]float64 `yaml:"segments,omitempty" json:"segments,omitempty"`
	AreaM2   float64      `yaml:"room_area_m2,omitempty" json:"room_area_m2,omitempty"`
	Height   float64      `yaml:"height,omitempty" json:"height,omitempty"`
	Dims     []string     `yaml:"dimension_candidates,omitempty" json:"dimension_candidates,omitempty"`
	Scale    string       `yaml:"scale_note,omitempty" json:"scale_note,omitempty"`
	Pages    []string     `yaml:"page_images,omitempty" json:"page_images,omitempty"`
	Note     string       `yaml:"note,omitempty" json:"note,omitempty"`
}

func (p *Proj) loadSite() *Site {
	var s Site
	if err := readYAMLStrict(p.Path("01-design", "site.yaml"), &s); err != nil {
		return nil
	}
	return &s
}

func (s *Site) pieces() []Piece {
	var out []Piece
	h := s.Height
	if h <= 0 {
		h = 2600
	}
	for i, sg := range s.Segments {
		dx, dy := sg[2]-sg[0], sg[3]-sg[1]
		l := math.Hypot(dx, dy)
		if l < 50 {
			continue
		}
		// axis-aligned walls only become boxes; diagonal ones are skipped (listed in stats)
		const t = 100.0
		switch {
		case math.Abs(dy) < 1:
			out = append(out, Piece{ID: fmt.Sprintf("site-wall-%d", i+1), Part: "site", Name: "wall", Material: "site", Color: "#9aa0a6", Group: "site",
				Min: [3]float64{math.Min(sg[0], sg[2]), sg[1] - t/2, 0}, Size: [3]float64{l, t, h}})
		case math.Abs(dx) < 1:
			out = append(out, Piece{ID: fmt.Sprintf("site-wall-%d", i+1), Part: "site", Name: "wall", Material: "site", Color: "#9aa0a6", Group: "site",
				Min: [3]float64{sg[0] - t/2, math.Min(sg[1], sg[3]), 0}, Size: [3]float64{t, l, h}})
		}
	}
	return out
}

// ---------- commands ----------

type BlendStatus struct {
	Status string `json:"status"` // built | blocked | skipped
	Path   string `json:"path,omitempty"`
	Reason string `json:"reason,omitempty"`
	Fix    string `json:"fix,omitempty"`
}

type ModelBuildOut struct {
	Rev       int               `json:"rev"`
	NewRev    bool              `json:"new_rev"`
	Dir       string            `json:"dir"`
	Quality   string            `json:"quality"`
	Part      string            `json:"part,omitempty"`
	Parts     int               `json:"parts"`
	Pieces    int               `json:"pieces"`
	Triangles int               `json:"triangles"`
	SizeMM    [3]float64        `json:"bbox_mm"`
	VolumeM3  float64           `json:"volume_m3"`
	SiteShell int               `json:"site_walls"`
	Files     map[string]string `json:"files"`
	Blend     BlendStatus       `json:"blend"`
}

type BuildStats struct {
	Rev      int        `json:"rev"`
	ModelSHA string     `json:"model_sha"`
	Built    string     `json:"built"`
	Pieces   int        `json:"pieces"`
	BBox     [3]float64 `json:"bbox_mm"`
	Volume   float64    `json:"volume_m3"`
}

func (p *Proj) modelSHA() string {
	b, _ := os.ReadFile(p.Path("01-design", "model.yaml"))
	return sha(b)
}

// currentRev returns the rev a build would write to and whether it is new.
func (p *Proj) buildRev() (int, bool) {
	revs := p.revDirs(filepath.Join("01-design", "build"))
	if len(revs) == 0 {
		return 1, true
	}
	last := revs[len(revs)-1]
	var st BuildStats
	if readJSON(p.Path("01-design", "build", revName(last), "stats.json"), &st) == nil && st.ModelSHA == p.modelSHA() {
		return last, false
	}
	return last + 1, true
}

func modelCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"model", "import"}, Tier: core.W, Summary: "Import a plan (DXF walls, PDF dimensions and pages) into the project's site model; scans are not supported yet",
			Args: []core.ArgSpec{{Name: "source", Type: "path", Required: true, Desc: "plan.pdf, file.dxf or scan"}}, Out: ModelImportOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("01-design", "site.yaml"), p.Path("01-design", "import")}
				}
				return nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"source": c.Arg(0), "writes": "01-design/site.yaml and 01-design/import/"}, nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(p.Path("01-design", "site.yaml")) + core.FileSHA(c.Env.Expand(c.Arg(0))), nil
			},
			Run: modelImport,
		},
		{
			Path: []string{"model", "build"}, Tier: core.W, Summary: "Build the 3D model from model.yaml: .glb, .obj, stats (and .blend when Blender is installed)",
			Flags: []core.FlagSpec{{Name: "part", Type: "string", Desc: "build only this part id"}, {Name: "quality", Type: "string", Enum: []string{"preview", "final"}, Default: "preview", Desc: "final adds the site shell from site.yaml"}},
			Out:   ModelBuildOut{},
			Touches: func(c *core.Ctx) []string {
				p, e := project(c)
				if e != nil {
					return nil
				}
				rev, _ := p.buildRev()
				return []string{p.Path("01-design", "build", revName(rev))}
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return p.modelSHA() + c.Str("quality") + c.Str("part"), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				m, e := p.loadModel()
				if e != nil {
					return nil, e
				}
				ps, err := m.Expand()
				if err != nil {
					return nil, dataErr("model.yaml", err)
				}
				rev, isNew := p.buildRev()
				return map[string]any{"rev": rev, "new_rev": isNew, "pieces": len(ps), "writes": "01-design/build/" + revName(rev) + "/"}, nil
			},
			Run: modelBuild,
			Next: func(c *core.Ctx, d any) []string {
				o := d.(ModelBuildOut)
				return []string{"ce model verify", "oo shot " + o.Files["glb"], "ce takeoff"}
			},
		},
		{
			Path: []string{"model", "verify"}, Tier: core.R, Summary: "Check the model: dimensions vs spec, overlaps, coplanar faces, thickness, scale (exit 0 even with errors: read data.pass)",
			Out: ModelVerifyOut{}, Run: modelVerify,
		},
		{
			Path: []string{"model", "diff"}, Tier: core.R, Summary: "Changed parts and dimensions between two built revisions",
			Flags: []core.FlagSpec{{Name: "rev", Type: "string", Repeat: true, Desc: "revision number (give it twice: --rev A --rev B)"}},
			Out:   ModelDiffOut{}, Run: modelDiff,
		},
		{
			Path: []string{"model", "export"}, Tier: core.W, Summary: "Export glb, stl or obj (step needs a CAD kernel and is not implemented)",
			Flags: []core.FlagSpec{{Name: "format", Type: "string", Enum: []string{"glb", "stl", "step", "obj"}, Default: "glb"}, {Name: "part", Type: "string"}},
			Out:   ModelExportOut{},
			Touches: func(c *core.Ctx) []string {
				p, e := project(c)
				if e != nil {
					return nil
				}
				return []string{p.Path("01-design", "export")}
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"format": c.Str("format"), "part": c.Str("part")}, nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return p.modelSHA(), nil
			},
			Run: modelExport,
		},
	}
}

type ModelImportOut struct {
	Kind      string   `json:"kind"`
	Source    string   `json:"source"`
	Site      string   `json:"site_file"`
	Segments  int      `json:"segments"`
	AreaM2    float64  `json:"room_area_m2"`
	Pages     int      `json:"pages,omitempty"`
	DimsFound int      `json:"dimension_candidates"`
	Dims      []string `json:"dims_sample"`
	Note      string   `json:"note"`
}

func selectPieces(ps []Piece, part string) ([]Piece, *core.Err) {
	if part == "" {
		return ps, nil
	}
	var out []Piece
	for _, p := range ps {
		if p.Part == part || p.ID == part {
			out = append(out, p)
		}
	}
	if len(out) == 0 {
		return nil, core.NotFound("no part %q in model.yaml", part)
	}
	return out, nil
}

func modelBuild(c *core.Ctx) (any, error) {
	p, e := project(c)
	if e != nil {
		return nil, e
	}
	m, e := p.loadModel()
	if e != nil {
		return nil, e
	}
	pieces, err := m.Expand()
	if err != nil {
		return nil, dataErr("01-design/model.yaml", err)
	}
	pieces, e = selectPieces(pieces, c.Str("part"))
	if e != nil {
		return nil, e
	}
	out := ModelBuildOut{Quality: c.Str("quality"), Part: c.Str("part"), Files: map[string]string{}, Pieces: len(pieces)}
	parts := map[string]bool{}
	for _, pc := range pieces {
		parts[pc.Part] = true
	}
	out.Parts = len(parts)
	all := pieces
	if c.Str("quality") == "final" {
		if site := p.loadSite(); site != nil {
			shell := site.pieces()
			out.SiteShell = len(shell)
			all = append(append([]Piece{}, shell...), pieces...)
		}
	}
	rev, isNew := p.buildRev()
	out.Rev, out.NewRev = rev, isNew
	dir := p.Path("01-design", "build", revName(rev))
	out.Dir = dir
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	suffix := ""
	if c.Str("part") != "" {
		suffix = "-part-" + safeName(c.Str("part"))
	}
	glb := WriteGLB(all, m.Name)
	files := map[string][]byte{"glb": glb, "obj": WriteOBJ(all)}
	for k, b := range files {
		f := filepath.Join(dir, "model"+suffix+"."+k)
		if err := os.WriteFile(f, b, 0o644); err != nil {
			return nil, core.E("IO", err.Error(), "")
		}
		out.Files[k] = f
	}
	lo, hi := bbox(pieces)
	for i := 0; i < 3; i++ {
		out.SizeMM[i] = round2(hi[i] - lo[i])
	}
	for _, pc := range pieces {
		out.VolumeM3 += pc.Size[0] * pc.Size[1] * pc.Size[2] / 1e9
	}
	out.VolumeM3 = math.Round(out.VolumeM3*10000) / 10000
	out.Triangles = len(all) * 12
	if suffix == "" {
		_ = os.WriteFile(filepath.Join(dir, "model.yaml"), mustRead(p.Path("01-design", "model.yaml")), 0o644)
		st := BuildStats{Rev: rev, ModelSHA: p.modelSHA(), Built: c.Env.Now().UTC().Format(time.RFC3339), Pieces: len(pieces), BBox: out.SizeMM, Volume: out.VolumeM3}
		_ = writeJSON(filepath.Join(dir, "stats.json"), st)
		out.Files["stats"] = filepath.Join(dir, "stats.json")
	}
	out.Blend = buildBlend(c, glb, filepath.Join(dir, "model"+suffix+".blend"), filepath.Join(dir, "model"+suffix+".glb"))
	if out.Blend.Status == "built" {
		out.Files["blend"] = out.Blend.Path
	}
	if err := p.journalAdd(c.Env.Now(), fmt.Sprintf("model build rev %d (%d pieces, %s)", rev, len(pieces), c.Str("quality"))); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	return out, nil
}

func mustRead(p string) []byte { b, _ := os.ReadFile(p); return b }

func safeName(s string) string {
	return regexp.MustCompile(`[^A-Za-z0-9_.-]+`).ReplaceAllString(s, "_")
}

// buildBlend converts the glb to .blend with Blender when it is installed. Without Blender the
// result is reported as blocked, never faked.
func buildBlend(c *core.Ctx, _ []byte, blendPath, glbPath string) BlendStatus {
	bl, ok := c.Env.Tool("blender")
	if !ok {
		d := core.CheckDep(c.Env, "blender")
		return BlendStatus{Status: "blocked", Reason: "blender is not available on this host", Fix: d.Fix}
	}
	expr := fmt.Sprintf("import bpy; bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.import_scene.gltf(filepath=%q); bpy.ops.wm.save_as_mainfile(filepath=%q)", glbPath, blendPath)
	r := core.Exec(core.ExecOpts{Name: bl, Args: []string{"-b", "--python-expr", expr}, Timeout: 3 * time.Minute, Env: core.CleanEnv()})
	if r.Exit != 0 || !fileExists(blendPath) {
		return BlendStatus{Status: "blocked", Reason: "blender ran but did not write the .blend: " + lastLines(r.Stderr, 2), Fix: "run blender -b by hand to see the error"}
	}
	return BlendStatus{Status: "built", Path: blendPath}
}

func fileExists(p string) bool { _, err := os.Stat(p); return err == nil }

func lastLines(b []byte, n int) string {
	ls := strings.Split(strings.TrimSpace(string(b)), "\n")
	if len(ls) > n {
		ls = ls[len(ls)-n:]
	}
	return strings.Join(ls, " | ")
}

// ---------- verify ----------

type Finding struct {
	Severity string   `json:"severity"` // error | warning
	Check    string   `json:"check"`
	Parts    []string `json:"parts"`
	Detail   string   `json:"detail"`
}

type ModelVerifyOut struct {
	Pass     bool       `json:"pass"`
	Errors   int        `json:"errors"`
	Warnings int        `json:"warnings"`
	Checks   []string   `json:"checks_run"`
	Findings []Finding  `json:"findings"`
	BBoxMM   [3]float64 `json:"bbox_mm"`
	Pieces   int        `json:"pieces"`
}

func overlap1(a0, a1, b0, b1 float64) float64 { return math.Min(a1, b1) - math.Max(a0, b0) }

func modelVerify(c *core.Ctx) (any, error) {
	p, e := project(c)
	if e != nil {
		return nil, e
	}
	m, e := p.loadModel()
	if e != nil {
		return nil, e
	}
	ps, err := m.Expand()
	if err != nil {
		return nil, dataErr("01-design/model.yaml", err)
	}
	out := ModelVerifyOut{Findings: []Finding{}, Pieces: len(ps), Checks: []string{"dimensions-vs-spec", "overlaps", "coplanar-faces", "thickness", "scale", "floating-parts", "site-fit"}}
	add := func(sev, check, detail string, parts ...string) {
		out.Findings = append(out.Findings, Finding{Severity: sev, Check: check, Parts: parts, Detail: detail})
		if sev == "error" {
			out.Errors++
		} else {
			out.Warnings++
		}
	}
	lo, hi := bbox(ps)
	for i := 0; i < 3; i++ {
		out.BBoxMM[i] = round2(hi[i] - lo[i])
	}
	// 1 dimensions vs spec
	tol := m.Spec.Tolerance
	if tol == 0 {
		tol = 2
	}
	if len(m.Spec.Overall) == 3 {
		for i, ex := range m.Spec.Overall {
			want, err := evalExpr(ex, m.Params)
			if err != nil {
				add("error", "dimensions-vs-spec", err.Error())
				continue
			}
			if math.Abs(out.BBoxMM[i]-want) > tol {
				add("error", "dimensions-vs-spec", fmt.Sprintf("overall %s is %.1f mm but the spec says %.1f mm (tolerance %.1f)", "xyz"[i:i+1], out.BBoxMM[i], want, tol))
			}
		}
	}
	// 2 overlaps, 3 coplanar
	for i := 0; i < len(ps); i++ {
		for j := i + 1; j < len(ps); j++ {
			a, b := ps[i], ps[j]
			if a.Part == b.Part && a.Part != "" {
				// instances of one pattern may touch but must not overlap either; check below like any pair
			}
			if contains(a.Allow, b.Part) || contains(b.Allow, a.Part) || contains(a.Allow, b.ID) || contains(b.Allow, a.ID) {
				continue
			}
			am, bm := a.Max(), b.Max()
			ox, oy, oz := overlap1(a.Min[0], am[0], b.Min[0], bm[0]), overlap1(a.Min[1], am[1], b.Min[1], bm[1]), overlap1(a.Min[2], am[2], b.Min[2], bm[2])
			if ox > 0.01 && oy > 0.01 && oz > 0.01 {
				add("error", "overlaps", fmt.Sprintf("%s and %s intersect over %.1f x %.1f x %.1f mm (%.0f cm3)", a.ID, b.ID, ox, oy, oz, ox*oy*oz/1000), a.ID, b.ID)
				continue
			}
			// coplanar same-direction faces with overlapping area (z-fighting)
			for ax := 0; ax < 3; ax++ {
				o1, o2 := (ax+1)%3, (ax+2)%3
				if overlap1(a.Min[o1], am[o1], b.Min[o1], bm[o1]) > 0.01 && overlap1(a.Min[o2], am[o2], b.Min[o2], bm[o2]) > 0.01 {
					if math.Abs(a.Min[ax]-b.Min[ax]) < 0.01 && !(math.Abs(am[ax]-b.Min[ax]) < 0.01) {
						add("warning", "coplanar-faces", fmt.Sprintf("%s and %s have coplanar faces on the %s minimum plane (z-fighting in the viewer)", a.ID, b.ID, "xyz"[ax:ax+1]), a.ID, b.ID)
					}
					if math.Abs(am[ax]-bm[ax]) < 0.01 && !(math.Abs(a.Min[ax]-bm[ax]) < 0.01) {
						add("warning", "coplanar-faces", fmt.Sprintf("%s and %s have coplanar faces on the %s maximum plane (z-fighting in the viewer)", a.ID, b.ID, "xyz"[ax:ax+1]), a.ID, b.ID)
					}
				}
			}
		}
	}
	// 4 thickness of sheet parts
	for _, pc := range ps {
		mt := m.Materials[pc.Material]
		minDim := math.Min(pc.Size[0], math.Min(pc.Size[1], pc.Size[2]))
		if mt.Kind == "sheet" && mt.Thickness > 0 && math.Abs(minDim-mt.Thickness) > 0.01 {
			add("error", "thickness", fmt.Sprintf("%s is %.1f mm thick but material %s is %.1f mm", pc.ID, minDim, pc.Material, mt.Thickness), pc.ID)
		}
		if mt.Kind == "sheet" && len(mt.Sheet) == 2 {
			big := math.Max(pc.Size[0], math.Max(pc.Size[1], pc.Size[2]))
			mid := pc.Size[0] + pc.Size[1] + pc.Size[2] - big - minDim
			if big > math.Max(mt.Sheet[0], mt.Sheet[1]) || mid > math.Min(mt.Sheet[0], mt.Sheet[1]) {
				add("error", "thickness", fmt.Sprintf("%s (%.0f x %.0f) does not fit a %s sheet (%.0f x %.0f)", pc.ID, big, mid, pc.Material, mt.Sheet[0], mt.Sheet[1]), pc.ID)
			}
		}
		if minDim < 1 {
			add("error", "scale", fmt.Sprintf("%s has a dimension under 1 mm: units?", pc.ID), pc.ID)
		}
	}
	// 5 scale
	big := math.Max(out.BBoxMM[0], math.Max(out.BBoxMM[1], out.BBoxMM[2]))
	if big < 100 || big > 50000 {
		add("warning", "scale", fmt.Sprintf("the largest overall dimension is %.0f mm; check the units and scale", big))
	}
	// 6 floating parts
	if len(ps) > 1 {
		for i, a := range ps {
			touch := false
			am := a.Max()
			for j, b := range ps {
				if i == j {
					continue
				}
				bm := b.Max()
				if overlap1(a.Min[0], am[0], b.Min[0], bm[0]) >= -0.5 && overlap1(a.Min[1], am[1], b.Min[1], bm[1]) >= -0.5 && overlap1(a.Min[2], am[2], b.Min[2], bm[2]) >= -0.5 {
					touch = true
					break
				}
			}
			if !touch {
				add("warning", "floating-parts", fmt.Sprintf("%s touches no other part", a.ID), a.ID)
			}
		}
	}
	// 7 site fit
	if site := p.loadSite(); site != nil && len(site.BBox) == 4 {
		sw, sd := site.BBox[2]-site.BBox[0], site.BBox[3]-site.BBox[1]
		if out.BBoxMM[0] > sw+tol && out.BBoxMM[0] > sd+tol || out.BBoxMM[1] > math.Max(sw, sd)+tol {
			add("warning", "site-fit", fmt.Sprintf("model footprint %.0f x %.0f mm is larger than the imported room %.0f x %.0f mm", out.BBoxMM[0], out.BBoxMM[1], sw, sd))
		}
	}
	sort.SliceStable(out.Findings, func(i, j int) bool { return out.Findings[i].Severity < out.Findings[j].Severity })
	out.Pass = out.Errors == 0
	return out, nil
}

// ---------- diff ----------

type PartChange struct {
	ID     string `json:"id"`
	Change string `json:"change"` // added | removed | changed
	Detail string `json:"detail,omitempty"`
}
type ModelDiffOut struct {
	A       int          `json:"rev_a"`
	B       int          `json:"rev_b"`
	Changes []PartChange `json:"changes"`
	Params  []string     `json:"param_changes"`
	BBoxA   [3]float64   `json:"bbox_a_mm"`
	BBoxB   [3]float64   `json:"bbox_b_mm"`
	Same    bool         `json:"identical"`
}

func twoRevs(c *core.Ctx) (int, int, *core.Err) {
	rs := c.List("rev")
	if len(rs) != 2 {
		return 0, 0, core.Usage("give --rev A --rev B")
	}
	a, e1 := strconv.Atoi(rs[0])
	b, e2 := strconv.Atoi(rs[1])
	if e1 != nil || e2 != nil || a < 1 || b < 1 {
		return 0, 0, core.Usage("revisions are positive integers")
	}
	return a, b, nil
}

func (p *Proj) revModel(n int) (*Model, []Piece, *core.Err) {
	f := p.Path("01-design", "build", revName(n), "model.yaml")
	var m Model
	if err := readYAMLStrict(f, &m); err != nil {
		if os.IsNotExist(err) {
			return nil, nil, core.Ef("NOT_FOUND", "run `ce model build` to create revisions; built: "+fmt.Sprint(p.revDirs(filepath.Join("01-design", "build"))), "no built model revision %d", n)
		}
		return nil, nil, dataErr(f, err)
	}
	ps, err := m.Expand()
	if err != nil {
		return nil, nil, dataErr(f, err)
	}
	return &m, ps, nil
}

func modelDiff(c *core.Ctx) (any, error) {
	p, e := project(c)
	if e != nil {
		return nil, e
	}
	a, b, e := twoRevs(c)
	if e != nil {
		return nil, e
	}
	ma, pa, e := p.revModel(a)
	if e != nil {
		return nil, e
	}
	mb, pb, e := p.revModel(b)
	if e != nil {
		return nil, e
	}
	out := ModelDiffOut{A: a, B: b, Changes: []PartChange{}, Params: []string{}}
	la, ha := bbox(pa)
	lb, hb := bbox(pb)
	for i := 0; i < 3; i++ {
		out.BBoxA[i], out.BBoxB[i] = round2(ha[i]-la[i]), round2(hb[i]-lb[i])
	}
	ia, ib := map[string]Piece{}, map[string]Piece{}
	for _, x := range pa {
		ia[x.ID] = x
	}
	for _, x := range pb {
		ib[x.ID] = x
	}
	for _, id := range sortedKeys(ia) {
		x := ia[id]
		y, ok := ib[id]
		if !ok {
			out.Changes = append(out.Changes, PartChange{ID: id, Change: "removed", Detail: dimStr(x)})
			continue
		}
		var d []string
		if x.Size != y.Size {
			d = append(d, fmt.Sprintf("size %v -> %v", fmtv(x.Size), fmtv(y.Size)))
		}
		if x.Min != y.Min {
			d = append(d, fmt.Sprintf("at %v -> %v", fmtv(x.Min), fmtv(y.Min)))
		}
		if x.Material != y.Material {
			d = append(d, fmt.Sprintf("material %s -> %s", x.Material, y.Material))
		}
		if len(d) > 0 {
			out.Changes = append(out.Changes, PartChange{ID: id, Change: "changed", Detail: strings.Join(d, "; ")})
		}
	}
	for _, id := range sortedKeys(ib) {
		if _, ok := ia[id]; !ok {
			out.Changes = append(out.Changes, PartChange{ID: id, Change: "added", Detail: dimStr(ib[id])})
		}
	}
	for _, k := range sortedKeys(ma.Params) {
		if mb.Params[k] != ma.Params[k] {
			out.Params = append(out.Params, fmt.Sprintf("%s: %v -> %v", k, ma.Params[k], mb.Params[k]))
		}
	}
	for _, k := range sortedKeys(mb.Params) {
		if _, ok := ma.Params[k]; !ok {
			out.Params = append(out.Params, fmt.Sprintf("%s: (new) %v", k, mb.Params[k]))
		}
	}
	out.Same = len(out.Changes) == 0 && len(out.Params) == 0
	return out, nil
}

func fmtv(v [3]float64) string {
	return fmt.Sprintf("%g x %g x %g", round2(v[0]), round2(v[1]), round2(v[2]))
}
func dimStr(p Piece) string { return fmt.Sprintf("%s %s at %s", p.Material, fmtv(p.Size), fmtv(p.Min)) }

func sortedKeys[V any](m map[string]V) []string {
	ks := make([]string, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	return ks
}

// ---------- export ----------

type ModelExportOut struct {
	Format string `json:"format"`
	File   string `json:"file"`
	Bytes  int    `json:"bytes"`
	Pieces int    `json:"pieces"`
	Handle string `json:"handle"`
}

func modelExport(c *core.Ctx) (any, error) {
	p, e := project(c)
	if e != nil {
		return nil, e
	}
	if c.Str("format") == "step" {
		return nil, core.NotImplemented("STEP export", "needs a CAD kernel (OpenCascade/FreeCAD) that is not installed; use --format glb|stl|obj")
	}
	m, e := p.loadModel()
	if e != nil {
		return nil, e
	}
	ps, err := m.Expand()
	if err != nil {
		return nil, dataErr("model.yaml", err)
	}
	ps, e = selectPieces(ps, c.Str("part"))
	if e != nil {
		return nil, e
	}
	var b []byte
	switch c.Str("format") {
	case "glb":
		b = WriteGLB(ps, m.Name)
	case "obj":
		b = WriteOBJ(ps)
	case "stl":
		b = WriteSTL(ps)
	}
	name := "model"
	if c.Str("part") != "" {
		name += "-" + safeName(c.Str("part"))
	}
	f := p.Path("01-design", "export", name+"."+c.Str("format"))
	if err := os.MkdirAll(filepath.Dir(f), 0o755); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	if err := os.WriteFile(f, b, 0o644); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	h, _, _ := c.Env.PutHandle(b)
	return ModelExportOut{Format: c.Str("format"), File: f, Bytes: len(b), Pieces: len(ps), Handle: h}, nil
}

// ---------- import ----------

func dxfPairs(b []byte) [][2]string {
	lines := strings.Split(strings.ReplaceAll(string(b), "\r\n", "\n"), "\n")
	var out [][2]string
	for i := 0; i+1 < len(lines); i += 2 {
		out = append(out, [2]string{strings.TrimSpace(lines[i]), strings.TrimSpace(lines[i+1])})
	}
	return out
}

func parseDXF(b []byte) (*Site, error) {
	pairs := dxfPairs(b)
	unitScale := 1.0
	unitName := "mm"
	inEntities := false
	var segs [][4]float64
	var areas []float64
	i := 0
	f := func(s string) float64 { v, _ := strconv.ParseFloat(s, 64); return v }
	for i < len(pairs) {
		g, v := pairs[i][0], pairs[i][1]
		if g == "9" && v == "$INSUNITS" && i+1 < len(pairs) {
			switch pairs[i+1][1] {
			case "5":
				unitScale, unitName = 10, "cm"
			case "6":
				unitScale, unitName = 1000, "m"
			case "1":
				unitScale, unitName = 25.4, "in"
			}
		}
		if g == "2" && v == "ENTITIES" {
			inEntities = true
		}
		if g == "0" && v == "ENDSEC" {
			inEntities = false
		}
		if inEntities && g == "0" {
			switch v {
			case "LINE":
				var c [4]float64
				for j := i + 1; j < len(pairs) && pairs[j][0] != "0"; j++ {
					switch pairs[j][0] {
					case "10":
						c[0] = f(pairs[j][1])
					case "20":
						c[1] = f(pairs[j][1])
					case "11":
						c[2] = f(pairs[j][1])
					case "21":
						c[3] = f(pairs[j][1])
					}
				}
				segs = append(segs, c)
			case "LWPOLYLINE":
				var xs, ys []float64
				closed := false
				j := i + 1
				for ; j < len(pairs) && pairs[j][0] != "0"; j++ {
					switch pairs[j][0] {
					case "10":
						xs = append(xs, f(pairs[j][1]))
					case "20":
						ys = append(ys, f(pairs[j][1]))
					case "70":
						closed = int(f(pairs[j][1]))&1 == 1
					}
				}
				n := min(len(xs), len(ys))
				for k := 0; k+1 < n; k++ {
					segs = append(segs, [4]float64{xs[k], ys[k], xs[k+1], ys[k+1]})
				}
				if closed && n > 2 {
					segs = append(segs, [4]float64{xs[n-1], ys[n-1], xs[0], ys[0]})
					a := 0.0
					for k := 0; k < n; k++ {
						k2 := (k + 1) % n
						a += xs[k]*ys[k2] - xs[k2]*ys[k]
					}
					areas = append(areas, math.Abs(a)/2*unitScale*unitScale/1e6)
				}
			}
		}
		i++
	}
	if len(segs) == 0 {
		return nil, fmt.Errorf("no LINE or LWPOLYLINE entities found (ascii DXF only)")
	}
	s := &Site{Schema: SchemaVersion, Kind: "dxf", Units: "mm", Height: 2600}
	minx, miny, maxx, maxy := math.Inf(1), math.Inf(1), math.Inf(-1), math.Inf(-1)
	for _, sg := range segs {
		for k := 0; k < 4; k++ {
			sg[k] *= unitScale
		}
		s.Segments = append(s.Segments, [4]float64{round2(sg[0]), round2(sg[1]), round2(sg[2]), round2(sg[3])})
		minx, maxx = math.Min(minx, math.Min(sg[0], sg[2])), math.Max(maxx, math.Max(sg[0], sg[2]))
		miny, maxy = math.Min(miny, math.Min(sg[1], sg[3])), math.Max(maxy, math.Max(sg[1], sg[3]))
	}
	if len(s.Segments) > 5000 {
		s.Segments = s.Segments[:5000]
		s.Note = "segments capped at 5000"
	}
	s.BBox = []float64{round2(minx), round2(miny), round2(maxx), round2(maxy)}
	sort.Float64s(areas)
	if len(areas) > 0 {
		s.AreaM2 = round2(areas[len(areas)-1])
	} else {
		s.AreaM2 = round2((maxx - minx) * (maxy - miny) / 1e6)
		s.Note = strings.TrimSpace(s.Note + " no closed polyline: room area is the bounding box")
	}
	s.Note = strings.TrimSpace(s.Note + " drawing units read as " + unitName)
	return s, nil
}

var dimRe = regexp.MustCompile(`(?i)\b(\d{2,5})\s*(?:x|×)\s*(\d{2,5})(?:\s*(?:x|×)\s*(\d{2,5}))?\s*(mm|cm|m)?\b|\b(\d{3,5})\s*mm\b`)
var scaleRe = regexp.MustCompile(`\b1\s*:\s*(\d{1,4})\b`)

func modelImport(c *core.Ctx) (any, error) {
	p, e := project(c)
	if e != nil {
		return nil, e
	}
	src, e := c.Env.ResolveFile(c.Arg(0))
	if e != nil {
		return nil, e
	}
	if e := c.Env.CheckPath(src); e != nil {
		return nil, e
	}
	st, err := os.Stat(src)
	if err != nil {
		return nil, core.NotFound("%s does not exist", c.Arg(0))
	}
	ext := strings.ToLower(filepath.Ext(src))
	if strings.HasPrefix(c.Arg(0), "h:") {
		b, _ := os.ReadFile(src)
		if bytes.HasPrefix(b, []byte("%PDF")) {
			ext = ".pdf"
		} else {
			ext = ".dxf"
		}
	}
	if st.IsDir() || ext == ".ply" || ext == ".e57" || ext == ".usdz" || ext == ".las" || ext == ".zip" || ext == ".scan" {
		return nil, core.NotImplemented("scan import", "the scan bundle format has not been specified (the kira3d scan service processes scans server-side); import a DXF or PDF plan, or define the scan format")
	}
	raw, err := os.ReadFile(src)
	if err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	site := &Site{}
	out := ModelImportOut{Source: c.Arg(0), Dims: []string{}}
	switch ext {
	case ".dxf":
		site, err = parseDXF(raw)
		if err != nil {
			return nil, core.E("FAILED", "cannot read DXF: "+err.Error(), "export an ASCII DXF (R12-R2018) with LINE or LWPOLYLINE walls")
		}
		out.Kind = "dxf"
		out.Segments, out.AreaM2 = len(site.Segments), site.AreaM2
	case ".pdf":
		py, ok := c.Env.PythonBin()
		if !ok {
			return nil, core.MissingDep("python3", core.CheckDep(c.Env, "python3").Fix)
		}
		if d := core.CheckDep(c.Env, "pymupdf"); !d.OK {
			return nil, core.MissingDep("pymupdf", d.Fix)
		}
		r := core.Exec(core.ExecOpts{Name: py, Args: []string{"-c", "import sys,pymupdf\nd=pymupdf.open(sys.argv[1])\nfor p in d: print(p.get_text())", src}, Timeout: 60 * time.Second, Env: core.CleanEnv()})
		if r.Exit != 0 {
			return nil, core.E("FAILED", "cannot read the PDF: "+lastLines(r.Stderr, 2), "")
		}
		text := string(r.Stdout)
		seen := map[string]bool{}
		for _, m := range dimRe.FindAllString(text, 200) {
			m = strings.TrimSpace(m)
			if !seen[m] {
				seen[m] = true
				site.Dims = append(site.Dims, m)
			}
		}
		if m := scaleRe.FindString(text); m != "" {
			site.Scale = m
		}
		imgs, total, e := oocmd.RasterPDF(c, src, 1, 6, 110)
		if e != nil {
			return nil, e
		}
		dir := p.Path("01-design", "import", safeName(strings.TrimSuffix(filepath.Base(src), ext)))
		_ = os.MkdirAll(dir, 0o755)
		for n := 1; n <= total && n <= 6; n++ {
			if b, ok := imgs[n]; ok {
				f := filepath.Join(dir, fmt.Sprintf("page-%d.png", n))
				_ = os.WriteFile(f, b, 0o644)
				site.Pages = append(site.Pages, f)
			}
		}
		site.Kind, site.Units = "pdf", "mm"
		site.Note = "dimension candidates are text matches, not measurements: check them against the drawing before using them in model.yaml"
		out.Kind, out.Pages, out.DimsFound = "pdf", total, len(site.Dims)
		out.Dims = site.Dims[:min(len(site.Dims), 8)]
	default:
		return nil, core.Usage("import supports .dxf and .pdf (got %q)", ext)
	}
	site.Schema, site.Source, site.SHA = SchemaVersion, filepath.Base(src), sha(raw)
	if err := writeYAML(p.Path("01-design", "site.yaml"), site); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	out.Site = p.Path("01-design", "site.yaml")
	out.Note = site.Note
	_ = p.journalAdd(c.Env.Now(), "model import "+filepath.Base(src))
	return out, nil
}
