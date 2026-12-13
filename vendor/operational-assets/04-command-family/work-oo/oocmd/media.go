package oocmd

import (
	"context"
	"fmt"
	"html"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/chromedp/cdproto/page"
	"github.com/chromedp/chromedp"

	"oo/core"
)

// ChromeCtx starts headless chromium with the library path the host needs.
func ChromeCtx(c *core.Ctx, d time.Duration) (context.Context, context.CancelFunc, *core.Err) {
	bin, ok := c.Env.Chromium()
	if !ok {
		return nil, nil, core.MissingDep("chromium", core.CheckDep(c.Env, "chromium").Fix)
	}
	libs := c.Env.Expand(c.Env.Cfg.CE.ChromiumLibs)
	if !exists(libs) {
		return nil, nil, core.MissingDep("chromium-libs", core.CheckDep(c.Env, "chromium-libs").Fix)
	}
	opts := append([]chromedp.ExecAllocatorOption{}, chromedp.DefaultExecAllocatorOptions[:]...)
	opts = append(opts, chromedp.ExecPath(bin), chromedp.Flag("no-sandbox", true), chromedp.Flag("disable-gpu", true), chromedp.Flag("hide-scrollbars", true),
		chromedp.ModifyCmdFunc(func(cmd *exec.Cmd) {
			cmd.Env = core.CleanEnv("LD_LIBRARY_PATH=" + libs)
		}))
	base, cancel0 := context.WithTimeout(context.Background(), d)
	actx, cancel1 := chromedp.NewExecAllocator(base, opts...)
	cctx, cancel2 := chromedp.NewContext(actx)
	return cctx, func() { cancel2(); cancel1(); cancel0() }, nil
}

func fileURL(p string) string {
	abs, _ := filepath.Abs(p)
	return "file://" + (&url.URL{Path: abs}).EscapedPath()
}

// ScreenshotURL renders a page to PNG.
func ScreenshotURL(c *core.Ctx, target string, w, h int, full bool, waitFor string, d time.Duration) ([]byte, *core.Err) {
	ctx, cancel, e := ChromeCtx(c, d)
	if e != nil {
		return nil, e
	}
	defer cancel()
	var buf []byte
	acts := []chromedp.Action{chromedp.EmulateViewport(int64(w), int64(h)), chromedp.Navigate(target)}
	if waitFor != "" {
		acts = append(acts, chromedp.WaitVisible(waitFor, chromedp.ByQuery))
	} else {
		acts = append(acts, chromedp.Sleep(400*time.Millisecond))
	}
	if full {
		acts = append(acts, chromedp.FullScreenshot(&buf, 100))
	} else {
		acts = append(acts, chromedp.CaptureScreenshot(&buf))
	}
	if err := chromedp.Run(ctx, acts...); err != nil {
		if ctx.Err() == context.DeadlineExceeded || strings.Contains(err.Error(), "deadline") {
			return nil, core.E("TIMEOUT", "browser did not finish: "+err.Error(), "raise --timeout, or check --wait-for")
		}
		return nil, core.E("FAILED", "screenshot failed: "+truncRunes(err.Error(), 200), "")
	}
	return buf, nil
}

// PrintPDF renders an html file to PDF with chromium.
func PrintPDF(c *core.Ctx, htmlPath string, d time.Duration) ([]byte, *core.Err) {
	ctx, cancel, e := ChromeCtx(c, d)
	if e != nil {
		return nil, e
	}
	defer cancel()
	var pdf []byte
	err := chromedp.Run(ctx, chromedp.Navigate(fileURL(htmlPath)), chromedp.Sleep(300*time.Millisecond),
		chromedp.ActionFunc(func(ctx context.Context) error {
			b, _, err := page.PrintToPDF().WithPrintBackground(true).WithPreferCSSPageSize(true).Do(ctx)
			pdf = b
			return err
		}))
	if err != nil {
		return nil, core.E("FAILED", "pdf render failed: "+truncRunes(err.Error(), 200), "")
	}
	return pdf, nil
}

const pdfScript = `
import sys, pymupdf
src, out, a, b, dpi = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
doc = pymupdf.open(src)
n = doc.page_count
b = min(b, n) if b > 0 else n
print(n)
for i in range(a - 1, b):
    doc[i].get_pixmap(dpi=dpi).save("%s/page-%03d.png" % (out, i + 1))
`

// RasterPDF renders PDF pages to PNG with pymupdf (page range 1-based, inclusive).
func RasterPDF(c *core.Ctx, pdfPath string, from, to, dpi int) (map[int][]byte, int, *core.Err) {
	py, ok := c.Env.PythonBin()
	if !ok {
		return nil, 0, core.MissingDep("python3", core.CheckDep(c.Env, "python3").Fix)
	}
	if d := core.CheckDep(c.Env, "pymupdf"); !d.OK {
		return nil, 0, core.MissingDep("pymupdf", d.Fix)
	}
	tmp, err := os.MkdirTemp("", "oo-pdf-")
	if err != nil {
		return nil, 0, core.E("IO", err.Error(), "")
	}
	defer os.RemoveAll(tmp)
	r := core.Exec(core.ExecOpts{Name: py, Args: []string{"-c", pdfScript, pdfPath, tmp, strconv.Itoa(from), strconv.Itoa(to), strconv.Itoa(dpi)}, Timeout: 120 * time.Second, Env: core.CleanEnv()})
	if r.Exit != 0 {
		return nil, 0, failFrom("pymupdf", r)
	}
	total, _ := strconv.Atoi(strings.TrimSpace(string(r.Stdout)))
	out := map[int][]byte{}
	ms, _ := filepath.Glob(filepath.Join(tmp, "page-*.png"))
	for _, m := range ms {
		var n int
		fmt.Sscanf(filepath.Base(m), "page-%d.png", &n)
		b, _ := os.ReadFile(m)
		out[n] = b
	}
	return out, total, nil
}

type ShotItem struct {
	Label  string `json:"label"` // viewport, page or view
	Handle string `json:"handle"`
	Path   string `json:"path"`
	Bytes  int    `json:"bytes"`
	W      int    `json:"width,omitempty"`
	H      int    `json:"height,omitempty"`
}

type ShotOut struct {
	Source string     `json:"source"`
	Kind   string     `json:"kind"`
	Shots  []ShotItem `json:"shots"`
	Pages  int        `json:"pages,omitempty"`
}

func savePNG(c *core.Ctx, label string, b []byte, w, h int) ShotItem {
	hdl, p, _ := c.Env.PutHandle(b)
	return ShotItem{Label: label, Handle: hdl, Path: p, Bytes: len(b), W: w, H: h}
}

var vpRe = regexp.MustCompile(`^(\d{2,5})x(\d{2,5})$`)

func parseViewports(s []string) ([][2]int, *core.Err) {
	if len(s) == 0 {
		return [][2]int{{1280, 800}}, nil
	}
	var out [][2]int
	for _, v := range s {
		m := vpRe.FindStringSubmatch(v)
		if m == nil {
			return nil, core.Usage("bad viewport %q (use WxH)", v)
		}
		w, _ := strconv.Atoi(m[1])
		h, _ := strconv.Atoi(m[2])
		if w > 4000 || h > 4000 {
			return nil, core.Usage("viewport %q too large (max 4000)", v)
		}
		out = append(out, [2]int{w, h})
	}
	return out, nil
}

var pagesRe = regexp.MustCompile(`^(\d+)(?:-(\d+))?$`)

func shotCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"shot"}, Tier: core.R, Summary: "Screenshots of a url, html file, pdf or glb as PNG handles",
		Args: []core.ArgSpec{{Name: "source", Type: "string", Required: true, Desc: "http(s) URL, .html, .pdf or .glb path/handle"}},
		Flags: []core.FlagSpec{
			{Name: "viewport", Type: "list", Desc: "WxH,… for url/html (default 1280x800)"},
			{Name: "pages", Type: "string", Desc: "A-B page range for pdf"},
			{Name: "views", Type: "list", Desc: "front,iso,top,side for glb (default front,iso,top)"},
			{Name: "wait-for", Type: "string", Desc: "CSS selector to wait for (url/html)"},
			{Name: "full", Type: "bool", Desc: "full page height (url/html)"},
		},
		Out: ShotOut{},
		Run: func(c *core.Ctx) (any, error) {
			src := c.Arg(0)
			d := timeout(c, 60*time.Second)
			if strings.HasPrefix(src, "http://") || strings.HasPrefix(src, "https://") || strings.HasPrefix(src, "file://") {
				vps, e := parseViewports(c.List("viewport"))
				if e != nil {
					return nil, e
				}
				out := ShotOut{Source: src, Kind: "url", Shots: []ShotItem{}}
				for _, vp := range vps {
					b, e := ScreenshotURL(c, src, vp[0], vp[1], c.Bool("full"), c.Str("wait-for"), d)
					if e != nil {
						return nil, e
					}
					out.Shots = append(out.Shots, savePNG(c, fmt.Sprintf("%dx%d", vp[0], vp[1]), b, vp[0], vp[1]))
				}
				return out, nil
			}
			p, e := c.Env.ResolveFile(src)
			if e != nil {
				return nil, e
			}
			if e := c.Env.CheckPath(p); e != nil {
				return nil, e
			}
			if !exists(p) {
				return nil, core.NotFound("%s does not exist", src)
			}
			kind := strings.ToLower(strings.TrimPrefix(filepath.Ext(c.Arg(0)), "."))
			if strings.HasPrefix(src, "h:") { // sniff handle content
				b, _ := os.ReadFile(p)
				switch {
				case strings.HasPrefix(string(b[:min(8, len(b))]), "%PDF"):
					kind = "pdf"
				case strings.HasPrefix(string(b[:min(4, len(b))]), "glTF"):
					kind = "glb"
				default:
					kind = "html"
				}
			}
			switch kind {
			case "html", "htm", "xhtml":
				vps, e := parseViewports(c.List("viewport"))
				if e != nil {
					return nil, e
				}
				out := ShotOut{Source: src, Kind: "html", Shots: []ShotItem{}}
				for _, vp := range vps {
					b, e := ScreenshotURL(c, fileURL(p), vp[0], vp[1], c.Bool("full"), c.Str("wait-for"), d)
					if e != nil {
						return nil, e
					}
					out.Shots = append(out.Shots, savePNG(c, fmt.Sprintf("%dx%d", vp[0], vp[1]), b, vp[0], vp[1]))
				}
				return out, nil
			case "pdf":
				from, to := 1, 3
				if pg := c.Str("pages"); pg != "" {
					m := pagesRe.FindStringSubmatch(pg)
					if m == nil {
						return nil, core.Usage("--pages must look like 1-3")
					}
					from, _ = strconv.Atoi(m[1])
					to = from
					if m[2] != "" {
						to, _ = strconv.Atoi(m[2])
					}
					if from < 1 || to < from || to-from > 40 {
						return nil, core.Usage("bad page range")
					}
				}
				imgs, total, e := RasterPDF(c, p, from, to, 90)
				if e != nil {
					return nil, e
				}
				out := ShotOut{Source: src, Kind: "pdf", Pages: total, Shots: []ShotItem{}}
				for n := from; n <= to; n++ {
					if b, ok := imgs[n]; ok {
						out.Shots = append(out.Shots, savePNG(c, fmt.Sprintf("page-%d", n), b, 0, 0))
					}
				}
				if len(out.Shots) == 0 {
					return nil, core.NotFound("pdf has %d pages; none in range %d-%d", total, from, to)
				}
				return out, nil
			case "glb":
				views := c.List("views")
				if len(views) == 0 {
					views = []string{"front", "iso", "top"}
				}
				b, err := os.ReadFile(p)
				if err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				out := ShotOut{Source: src, Kind: "glb", Shots: []ShotItem{}}
				for _, v := range views {
					png, err := RenderGLB(b, v, 900, 640)
					if err != nil {
						return nil, core.Usage("%v", err)
					}
					out.Shots = append(out.Shots, savePNG(c, v, png, 900, 640))
				}
				return out, nil
			}
			return nil, core.Usage("cannot tell what %q is: use an http(s) URL or a .html, .pdf or .glb file", src)
		},
		Next: func(c *core.Ctx, d any) []string {
			if o := d.(ShotOut); len(o.Shots) > 0 {
				return []string{"look at the PNG at " + o.Shots[0].Path}
			}
			return nil
		},
	}
}

// ---------- web fetch ----------

var (
	scriptRe = regexp.MustCompile(`(?is)<script\b.*?</script>|<style\b.*?</style>|<noscript\b.*?</noscript>|<svg\b.*?</svg>`)
	tagRe    = regexp.MustCompile(`(?s)<[^>]+>`)
	wsRe     = regexp.MustCompile(`[ \t\r\f]+`)
	nlRe     = regexp.MustCompile(`\n{3,}`)
	titleRe  = regexp.MustCompile(`(?is)<title[^>]*>(.*?)</title>`)
	blockRe  = regexp.MustCompile(`(?i)</(p|div|h[1-6]|li|tr|br|section|article)>|<br\s*/?>`)
)

func htmlToText(s string) (string, string) {
	title := ""
	if m := titleRe.FindStringSubmatch(s); m != nil {
		title = strings.TrimSpace(html.UnescapeString(m[1]))
	}
	s = scriptRe.ReplaceAllString(s, "")
	s = blockRe.ReplaceAllString(s, "\n")
	s = html.UnescapeString(tagRe.ReplaceAllString(s, ""))
	s = wsRe.ReplaceAllString(s, " ")
	lines := strings.Split(s, "\n")
	for i := range lines {
		lines[i] = strings.TrimSpace(lines[i])
	}
	return nlRe.ReplaceAllString(strings.Join(lines, "\n"), "\n\n"), title
}

func webFetch(c *core.Ctx) (any, error) {
	u := c.Arg(0)
	pu, err := url.Parse(u)
	if err != nil || (pu.Scheme != "http" && pu.Scheme != "https") || pu.Host == "" {
		return nil, core.Usage("web fetch needs an http(s) URL")
	}
	out := WebFetchOut{URL: u, Via: "local", Kind: "text"}
	if c.Bool("html") {
		out.Kind = "html"
	}
	if c.Bool("shot") {
		if c.Str("via") != "" {
			return nil, core.NotImplemented("--shot together with --via", "fetch with --via, or screenshot locally")
		}
		b, e := ScreenshotURL(c, u, 1280, 800, false, "", timeout(c, 60*time.Second))
		if e != nil {
			return nil, e
		}
		it := savePNG(c, "page", b, 1280, 800)
		out.Kind, out.Handle, out.Bytes, out.Text = "shot", it.Handle, it.Bytes, "screenshot saved at "+it.Path
		return out, nil
	}
	var body []byte
	if via := c.Str("via"); via != "" {
		h, e := hostOf(c, via)
		if e != nil {
			return nil, e
		}
		out.Via = via
		r, _, e := remote(c, via, h, joinQuoted([]string{"curl", "-sSL", "--max-time", "25", "--max-filesize", "4000000", "-A", "Mozilla/5.0", u}), timeout(c, 45*time.Second))
		if e != nil {
			return nil, e
		}
		if r.Exit != 0 {
			return nil, failFrom("curl on "+via, r)
		}
		body, out.Code = r.Stdout, 200
	} else {
		cl := &http.Client{Timeout: timeout(c, 30*time.Second)}
		req, _ := http.NewRequest("GET", u, nil)
		req.Header.Set("User-Agent", "Mozilla/5.0 (X11; Linux x86_64) oo/"+core.Version)
		resp, err := cl.Do(req)
		if err != nil {
			if os.IsTimeout(err) || strings.Contains(err.Error(), "deadline") {
				return nil, core.E("TIMEOUT", "request timed out", "raise --timeout")
			}
			return nil, core.E("UNREACHABLE", truncRunes(err.Error(), 200), "check the URL; blocked sites may work with --via mac")
		}
		defer resp.Body.Close()
		body, _ = io.ReadAll(io.LimitReader(resp.Body, 4<<20))
		out.Code = resp.StatusCode
	}
	out.Bytes = len(body)
	out.Handle = putHandle(c, body)
	if out.Kind == "html" {
		out.Text = string(body)
	} else {
		out.Text, out.Title = htmlToText(string(body))
	}
	if out.Code >= 400 {
		return nil, &core.Err{Code: "FAILED", Reason: fmt.Sprintf("server answered HTTP %d", out.Code), Fix: "the page body is at " + out.Handle, Detail: map[string]any{"handle": out.Handle}}
	}
	return out, nil
}
