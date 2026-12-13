package oocmd

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"math"
	"os"
	"sort"
)

// A small software renderer for the binary glTF files that `ce model build` writes.
// Orthographic, flat shaded, z-buffered; no GPU and no browser needed.

type glbMesh struct {
	tris  [][3][3]float64
	color [3]float64
}

type glbDoc struct {
	JSON struct {
		Scene  int `json:"scene"`
		Scenes []struct {
			Nodes []int `json:"nodes"`
		} `json:"scenes"`
		Nodes []struct {
			Mesh        *int      `json:"mesh"`
			Children    []int     `json:"children"`
			Matrix      []float64 `json:"matrix"`
			Translation []float64 `json:"translation"`
			Rotation    []float64 `json:"rotation"`
			Scale       []float64 `json:"scale"`
		} `json:"nodes"`
		Meshes []struct {
			Primitives []struct {
				Attributes struct {
					Position int `json:"POSITION"`
				} `json:"attributes"`
				Indices  *int `json:"indices"`
				Material *int `json:"material"`
			} `json:"primitives"`
		} `json:"meshes"`
		Materials []struct {
			PBR struct {
				Base []float64 `json:"baseColorFactor"`
			} `json:"pbrMetallicRoughness"`
		} `json:"materials"`
		Accessors []struct {
			BufferView *int   `json:"bufferView"`
			ByteOffset int    `json:"byteOffset"`
			Component  int    `json:"componentType"`
			Count      int    `json:"count"`
			Type       string `json:"type"`
		} `json:"accessors"`
		BufferViews []struct {
			ByteOffset int `json:"byteOffset"`
			ByteLength int `json:"byteLength"`
			Stride     int `json:"byteStride"`
		} `json:"bufferViews"`
	}
	bin []byte
}

func parseGLB(b []byte) (*glbDoc, error) {
	if len(b) < 20 || string(b[:4]) != "glTF" {
		return nil, fmt.Errorf("not a binary glTF (.glb) file")
	}
	d := &glbDoc{}
	off := 12
	for off+8 <= len(b) {
		l := int(binary.LittleEndian.Uint32(b[off:]))
		t := string(b[off+4 : off+8])
		if off+8+l > len(b) {
			return nil, fmt.Errorf("truncated glb chunk")
		}
		body := b[off+8 : off+8+l]
		switch t {
		case "JSON":
			if err := json.Unmarshal(bytes.TrimRight(body, " \x00"), &d.JSON); err != nil {
				return nil, err
			}
		case "BIN\x00":
			d.bin = body
		}
		off += 8 + l
	}
	return d, nil
}

type mat [16]float64

func ident() mat { return mat{1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1} }
func (a mat) mul(b mat) mat {
	var r mat
	for c := 0; c < 4; c++ {
		for rr := 0; rr < 4; rr++ {
			for k := 0; k < 4; k++ {
				r[c*4+rr] += a[k*4+rr] * b[c*4+k]
			}
		}
	}
	return r
}
func (a mat) apply(p [3]float64) [3]float64 {
	return [3]float64{
		a[0]*p[0] + a[4]*p[1] + a[8]*p[2] + a[12],
		a[1]*p[0] + a[5]*p[1] + a[9]*p[2] + a[13],
		a[2]*p[0] + a[6]*p[1] + a[10]*p[2] + a[14],
	}
}

func trs(t, q, s []float64) mat {
	m := ident()
	if len(s) == 3 {
		m[0], m[5], m[10] = s[0], s[1], s[2]
	}
	if len(q) == 4 {
		x, y, z, w := q[0], q[1], q[2], q[3]
		r := mat{1 - 2*(y*y+z*z), 2 * (x*y + z*w), 2 * (x*z - y*w), 0, 2 * (x*y - z*w), 1 - 2*(x*x+z*z), 2 * (y*z + x*w), 0, 2 * (x*z + y*w), 2 * (y*z - x*w), 1 - 2*(x*x+y*y), 0, 0, 0, 0, 1}
		m = r.mul(m)
	}
	if len(t) == 3 {
		m[12], m[13], m[14] = t[0], t[1], t[2]
	}
	return m
}

func (d *glbDoc) accessorFloats(i int) ([][3]float64, error) {
	a := d.JSON.Accessors[i]
	if a.BufferView == nil || a.Type != "VEC3" || a.Component != 5126 {
		return nil, fmt.Errorf("unsupported POSITION accessor")
	}
	bv := d.JSON.BufferViews[*a.BufferView]
	stride := bv.Stride
	if stride == 0 {
		stride = 12
	}
	out := make([][3]float64, a.Count)
	for k := 0; k < a.Count; k++ {
		o := bv.ByteOffset + a.ByteOffset + k*stride
		if o+12 > len(d.bin) {
			return nil, fmt.Errorf("accessor out of range")
		}
		for j := 0; j < 3; j++ {
			out[k][j] = float64(math.Float32frombits(binary.LittleEndian.Uint32(d.bin[o+4*j:])))
		}
	}
	return out, nil
}

func (d *glbDoc) accessorIndices(i int) ([]int, error) {
	a := d.JSON.Accessors[i]
	if a.BufferView == nil {
		return nil, fmt.Errorf("sparse indices unsupported")
	}
	bv := d.JSON.BufferViews[*a.BufferView]
	out := make([]int, a.Count)
	for k := 0; k < a.Count; k++ {
		switch a.Component {
		case 5123:
			o := bv.ByteOffset + a.ByteOffset + k*2
			out[k] = int(binary.LittleEndian.Uint16(d.bin[o:]))
		case 5125:
			o := bv.ByteOffset + a.ByteOffset + k*4
			out[k] = int(binary.LittleEndian.Uint32(d.bin[o:]))
		case 5121:
			out[k] = int(d.bin[bv.ByteOffset+a.ByteOffset+k])
		default:
			return nil, fmt.Errorf("unsupported index type")
		}
	}
	return out, nil
}

func (d *glbDoc) meshes() ([]glbMesh, error) {
	var out []glbMesh
	var walk func(n int, parent mat) error
	walk = func(n int, parent mat) error {
		nd := d.JSON.Nodes[n]
		m := ident()
		if len(nd.Matrix) == 16 {
			copy(m[:], nd.Matrix)
		} else {
			m = trs(nd.Translation, nd.Rotation, nd.Scale)
		}
		world := parent.mul(m)
		if nd.Mesh != nil {
			for _, pr := range d.JSON.Meshes[*nd.Mesh].Primitives {
				pos, err := d.accessorFloats(pr.Attributes.Position)
				if err != nil {
					return err
				}
				var idx []int
				if pr.Indices != nil {
					if idx, err = d.accessorIndices(*pr.Indices); err != nil {
						return err
					}
				} else {
					for k := range pos {
						idx = append(idx, k)
					}
				}
				gm := glbMesh{color: [3]float64{0.7, 0.7, 0.72}}
				if pr.Material != nil && *pr.Material < len(d.JSON.Materials) {
					if b := d.JSON.Materials[*pr.Material].PBR.Base; len(b) >= 3 {
						gm.color = [3]float64{b[0], b[1], b[2]}
					}
				}
				for k := 0; k+2 < len(idx); k += 3 {
					gm.tris = append(gm.tris, [3][3]float64{world.apply(pos[idx[k]]), world.apply(pos[idx[k+1]]), world.apply(pos[idx[k+2]])})
				}
				out = append(out, gm)
			}
		}
		for _, ch := range nd.Children {
			if err := walk(ch, world); err != nil {
				return err
			}
		}
		return nil
	}
	roots := []int{}
	if len(d.JSON.Scenes) > 0 {
		roots = d.JSON.Scenes[d.JSON.Scene].Nodes
	}
	for _, r := range roots {
		if err := walk(r, ident()); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// RenderGLB draws a glb from one of the standard views: front, iso, top, side.
func RenderGLB(glb []byte, view string, w, h int) ([]byte, error) {
	d, err := parseGLB(glb)
	if err != nil {
		return nil, err
	}
	ms, err := d.meshes()
	if err != nil {
		return nil, err
	}
	var tris int
	for _, m := range ms {
		tris += len(m.tris)
	}
	if tris == 0 {
		return nil, fmt.Errorf("glb contains no triangles")
	}
	// view rotation: world (x right, y up, z toward viewer) -> camera
	var yaw, pitch float64
	switch view {
	case "front":
	case "side":
		yaw = 90
	case "top":
		pitch = 90
	case "iso":
		yaw, pitch = 35, 30
	default:
		return nil, fmt.Errorf("unknown view %q (front, side, top, iso)", view)
	}
	cy, sy := math.Cos(yaw*math.Pi/180), math.Sin(yaw*math.Pi/180)
	cp, sp := math.Cos(pitch*math.Pi/180), math.Sin(pitch*math.Pi/180)
	rot := func(p [3]float64) [3]float64 {
		x, y, z := p[0]*cy+p[2]*sy, p[1], -p[0]*sy+p[2]*cy
		return [3]float64{x, y*cp - z*sp, y*sp + z*cp}
	}
	type ctri struct {
		p [3][3]float64
		c [3]float64
		n [3]float64
	}
	var all []ctri
	minv := [3]float64{math.Inf(1), math.Inf(1), math.Inf(1)}
	maxv := [3]float64{math.Inf(-1), math.Inf(-1), math.Inf(-1)}
	for _, m := range ms {
		for _, t := range m.tris {
			var ct ctri
			ct.c = m.color
			for i := 0; i < 3; i++ {
				ct.p[i] = rot(t[i])
				for j := 0; j < 3; j++ {
					minv[j], maxv[j] = math.Min(minv[j], ct.p[i][j]), math.Max(maxv[j], ct.p[i][j])
				}
			}
			u := [3]float64{ct.p[1][0] - ct.p[0][0], ct.p[1][1] - ct.p[0][1], ct.p[1][2] - ct.p[0][2]}
			v := [3]float64{ct.p[2][0] - ct.p[0][0], ct.p[2][1] - ct.p[0][1], ct.p[2][2] - ct.p[0][2]}
			n := [3]float64{u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0]}
			l := math.Sqrt(n[0]*n[0] + n[1]*n[1] + n[2]*n[2])
			if l == 0 {
				continue
			}
			ct.n = [3]float64{n[0] / l, n[1] / l, n[2] / l}
			all = append(all, ct)
		}
	}
	sx, sy2 := maxv[0]-minv[0], maxv[1]-minv[1]
	if sx == 0 {
		sx = 1
	}
	if sy2 == 0 {
		sy2 = 1
	}
	margin := 0.08
	scale := math.Min(float64(w)*(1-2*margin)/sx, float64(h)*(1-2*margin)/sy2)
	ox := (float64(w) - sx*scale) / 2
	oy := (float64(h) - sy2*scale) / 2
	img := image.NewRGBA(image.Rect(0, 0, w, h))
	bg := color.RGBA{248, 248, 246, 255}
	for i := range img.Pix {
		img.Pix[i] = 0
	}
	for y := 0; y < h; y++ {
		for x := 0; x < w; x++ {
			img.SetRGBA(x, y, bg)
		}
	}
	zbuf := make([]float64, w*h)
	for i := range zbuf {
		zbuf[i] = math.Inf(-1)
	}
	light := [3]float64{0.35, 0.8, 0.5}
	ll := math.Sqrt(light[0]*light[0] + light[1]*light[1] + light[2]*light[2])
	sort.Slice(all, func(i, j int) bool { return all[i].p[0][2] < all[j].p[0][2] })
	toPx := func(p [3]float64) (float64, float64, float64) {
		return ox + (p[0]-minv[0])*scale, float64(h) - (oy + (p[1]-minv[1])*scale), p[2]
	}
	for _, t := range all {
		shade := 0.55 + 0.45*math.Abs((t.n[0]*light[0]+t.n[1]*light[1]+t.n[2]*light[2])/ll)
		col := color.RGBA{uint8(math.Min(255, t.c[0]*shade*255)), uint8(math.Min(255, t.c[1]*shade*255)), uint8(math.Min(255, t.c[2]*shade*255)), 255}
		x0, y0, z0 := toPx(t.p[0])
		x1, y1, z1 := toPx(t.p[1])
		x2, y2, z2 := toPx(t.p[2])
		minx, maxx := int(math.Floor(math.Min(x0, math.Min(x1, x2)))), int(math.Ceil(math.Max(x0, math.Max(x1, x2))))
		miny, maxy := int(math.Floor(math.Min(y0, math.Min(y1, y2)))), int(math.Ceil(math.Max(y0, math.Max(y1, y2))))
		den := (y1-y2)*(x0-x2) + (x2-x1)*(y0-y2)
		if math.Abs(den) < 1e-9 {
			continue
		}
		for y := max(miny, 0); y <= min(maxy, h-1); y++ {
			for x := max(minx, 0); x <= min(maxx, w-1); x++ {
				px, py := float64(x)+0.5, float64(y)+0.5
				a := ((y1-y2)*(px-x2) + (x2-x1)*(py-y2)) / den
				b := ((y2-y0)*(px-x2) + (x0-x2)*(py-y2)) / den
				c := 1 - a - b
				if a < -0.001 || b < -0.001 || c < -0.001 {
					continue
				}
				z := a*z0 + b*z1 + c*z2
				if z >= zbuf[y*w+x] {
					zbuf[y*w+x] = z
					edge := false
					if edge {
						img.SetRGBA(x, y, color.RGBA{col.R / 2, col.G / 2, col.B / 2, 255})
					} else {
						img.SetRGBA(x, y, col)
					}
				}
			}
		}
	}
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

var _ = context.Background
var _ = os.Getenv
