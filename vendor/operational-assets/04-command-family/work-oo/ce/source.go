package ce

import (
	"bytes"
	"context"
	"encoding/csv"
	"fmt"
	"html"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/chromedp/chromedp"
	"gopkg.in/yaml.v3"

	"oo/core"
	"oo/oocmd"
)

var emailRe = regexp.MustCompile(`^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$`)

// ---------- source ----------

type Vendor struct {
	Title   string `json:"title"`
	URL     string `json:"url"`
	Domain  string `json:"domain"`
	Snippet string `json:"snippet"`
	Score   int    `json:"score"`
	Region  string `json:"region_match,omitempty"`
}

type SourceOut struct {
	Spec    string   `json:"spec"`
	Regions []string `json:"regions"`
	Engine  string   `json:"engine"`
	Found   int      `json:"found"`
	Vendors []Vendor `json:"vendors"`
	Saved   string   `json:"saved_to,omitempty"`
}

var (
	ddgLink    = regexp.MustCompile(`(?s)<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>`)
	ddgSnippet = regexp.MustCompile(`(?s)class="result__snippet"[^>]*>(.*?)</a>`)
	tagStrip   = regexp.MustCompile(`<[^>]+>`)
)

var regionTLDs = map[string][]string{
	"NL": {".nl"}, "BE": {".be"}, "DE": {".de"}, "FR": {".fr"}, "UK": {".uk"}, "PL": {".pl"}, "IT": {".it"}, "ES": {".es"},
	"EU": {".eu", ".nl", ".be", ".de", ".fr", ".pl", ".it", ".es", ".at", ".dk", ".se", ".fi", ".cz"},
}

func parseDDG(body string) []Vendor {
	links := ddgLink.FindAllStringSubmatch(body, -1)
	snips := ddgSnippet.FindAllStringSubmatch(body, -1)
	var out []Vendor
	for i, m := range links {
		raw := html.UnescapeString(m[1])
		if strings.HasPrefix(raw, "//") {
			raw = "https:" + raw
		}
		if u, err := url.Parse(raw); err == nil && strings.Contains(u.Host, "duckduckgo.com") {
			if t := u.Query().Get("uddg"); t != "" {
				raw = t
			}
		}
		u, err := url.Parse(raw)
		if err != nil || u.Host == "" || (u.Scheme != "http" && u.Scheme != "https") {
			continue
		}
		v := Vendor{Title: strings.TrimSpace(html.UnescapeString(tagStrip.ReplaceAllString(m[2], ""))), URL: raw, Domain: strings.TrimPrefix(strings.ToLower(u.Hostname()), "www.")}
		if i < len(snips) {
			v.Snippet = strings.TrimSpace(html.UnescapeString(tagStrip.ReplaceAllString(snips[i][1], "")))
		}
		out = append(out, v)
	}
	return out
}

func sourceCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"source"}, Tier: core.R, Summary: "Vendor candidates for a part (web search, ranked by region and match; the list is saved as a new file in the project)",
			Args:  []core.ArgSpec{{Name: "part-spec", Type: "string", Required: true, Desc: "what you need, e.g. 'birch plywood 18mm 2500x1250'"}},
			Flags: []core.FlagSpec{{Name: "region", Type: "list", Desc: "NL,BE,DE,EU,… (default NL,EU)"}}, Out: SourceOut{},
			Run: func(c *core.Ctx) (any, error) {
				spec := strings.TrimSpace(c.Arg(0))
				if len(spec) < 3 || len(spec) > 200 {
					return nil, core.Usage("part-spec must be 3 to 200 characters")
				}
				regions := c.List("region")
				if len(regions) == 0 {
					regions = []string{"NL", "EU"}
				}
				var tlds []string
				for i, r := range regions {
					regions[i] = strings.ToUpper(r)
					tl, ok := regionTLDs[regions[i]]
					if !ok {
						return nil, core.Usage("unknown region %q (use %s)", r, strings.Join(sortedKeys(regionTLDs), ","))
					}
					tlds = append(tlds, tl...)
				}
				engine := firstNonEmpty(c.Env.Getenv("CE_SEARCH_URL"), "https://html.duckduckgo.com/html/")
				u, err := url.Parse(engine)
				if err != nil {
					return nil, core.E("USAGE", "CE_SEARCH_URL is not a URL", "")
				}
				q := u.Query()
				q.Set("q", spec+" supplier")
				u.RawQuery = q.Encode()
				req, _ := http.NewRequest("GET", u.String(), nil)
				req.Header.Set("User-Agent", "Mozilla/5.0 (X11; Linux x86_64) ce/"+core.Version)
				cl := &http.Client{Timeout: timeoutOr(c, 30*time.Second)}
				resp, err := cl.Do(req)
				if err != nil {
					if os.IsTimeout(err) {
						return nil, core.E("TIMEOUT", "search timed out", "raise --timeout")
					}
					return nil, core.E("UNREACHABLE", truncate(err.Error(), 160), "check the network; `oo web fetch --via mac` can reach blocked engines")
				}
				defer resp.Body.Close()
				body, _ := io.ReadAll(io.LimitReader(resp.Body, 3<<20))
				if resp.StatusCode == 202 || bytes.Contains(body, []byte("anomaly")) || bytes.Contains(body, []byte("captcha")) {
					return nil, core.E("BLOCKED", "the search engine asked for a captcha", "retry later, or set CE_SEARCH_URL to another engine with the DuckDuckGo html layout")
				}
				if resp.StatusCode >= 400 {
					return nil, core.E("FAILED", fmt.Sprintf("search engine answered HTTP %d", resp.StatusCode), "")
				}
				cands := parseDDG(string(body))
				words := strings.Fields(strings.ToLower(spec))
				seen := map[string]bool{}
				var vs []Vendor
				for _, v := range cands {
					if seen[v.Domain] {
						continue
					}
					seen[v.Domain] = true
					hay := strings.ToLower(v.Title + " " + v.Snippet)
					for _, w := range words {
						if len(w) > 2 && strings.Contains(hay, w) {
							v.Score++
						}
					}
					for _, t := range tlds {
						if strings.HasSuffix(v.Domain, t) {
							v.Score += 3
							v.Region = strings.TrimPrefix(t, ".")
							break
						}
					}
					vs = append(vs, v)
				}
				sort.SliceStable(vs, func(i, j int) bool { return vs[i].Score > vs[j].Score })
				if len(vs) > c.G.Limit {
					vs = vs[:c.G.Limit]
				}
				out := SourceOut{Spec: spec, Regions: regions, Engine: u.Host, Found: len(cands), Vendors: vs}
				if out.Vendors == nil {
					out.Vendors = []Vendor{}
				}
				if p, e := project(c); e == nil {
					f := p.Path("03-procurement", "sources", fmt.Sprintf("%s-%s.json", c.Env.Now().UTC().Format("20060102-150405"), safeName(strings.ToLower(spec))[:min(40, len(safeName(spec)))]))
					if err := writeJSON(f, out); err == nil {
						out.Saved = f
					}
				}
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				return []string{"ce rfq draft --supplier <name> --parts <selector>"}
			},
		},
	}
}

func timeoutOr(c *core.Ctx, d time.Duration) time.Duration {
	if c.G.Timeout > 0 {
		return c.G.Timeout
	}
	return d
}

// ---------- quotes ----------

var (
	moneyRe  = regexp.MustCompile(`\d{1,3}(?:[.\s]\d{3})*,\d{2}|\d+\.\d{2}|\d+,\d{2}|\d+`)
	rowFull  = regexp.MustCompile(`^(.{3,80}?)\s+(\d+(?:[.,]\d+)?)\s*(st\.?|stuks|pcs|pc|m2|m²|m3|m|lm|plaat|platen|sheet|sheets|set|x|h|uur)?\s+(?:€|eur)?\s*(\d{1,3}(?:[.]\d{3})*,\d{2}|\d+\.\d{2}|\d+,\d{2})\s+(?:€|eur)?\s*(\d{1,3}(?:[.]\d{3})*,\d{2}|\d+\.\d{2}|\d+,\d{2})$`)
	totalRe  = regexp.MustCompile(`(?i)(?:total|totaal)[^0-9€]*(?:€|eur)?\s*(\d{1,3}(?:[.]\d{3})*,\d{2}|\d+\.\d{2}|\d+,\d{2})`)
	dateFind = regexp.MustCompile(`\b(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})\b`)
)

func parseEuro(s string) float64 {
	s = strings.TrimSpace(strings.ReplaceAll(s, " ", ""))
	if strings.Contains(s, ",") {
		s = strings.ReplaceAll(strings.ReplaceAll(s, ".", ""), ",", ".")
	}
	f, _ := strconv.ParseFloat(s, 64)
	return f
}

func parseQuoteText(text string) (lines []QuoteLine, unparsed int, total float64, date string) {
	for _, ln := range strings.Split(text, "\n") {
		t := strings.TrimSpace(ln)
		if t == "" {
			continue
		}
		if m := totalRe.FindStringSubmatch(t); m != nil && total == 0 {
			total = parseEuro(m[1])
			continue
		}
		if date == "" {
			if m := dateFind.FindStringSubmatch(t); m != nil {
				date = normDate(m[1])
			}
		}
		if m := rowFull.FindStringSubmatch(t); m != nil {
			qty, up, amt := parseEuro(m[2]), parseEuro(m[4]), parseEuro(m[5])
			if qty > 0 && up > 0 && absf(qty*up-amt) <= 0.05+0.01*amt {
				lines = append(lines, QuoteLine{Desc: strings.TrimSpace(m[1]), Qty: qty, Unit: strings.TrimSuffix(strings.ToLower(m[3]), "."), UnitPrice: up, Amount: amt, Raw: t})
				continue
			}
		}
		if len(moneyRe.FindAllString(t, -1)) >= 2 && regexp.MustCompile(`\d,\d{2}|\d\.\d{2}`).MatchString(t) {
			unparsed++
		}
	}
	return
}

func absf(f float64) float64 {
	if f < 0 {
		return -f
	}
	return f
}

func normDate(s string) string {
	for _, layout := range []string{"2006-01-02", "2-1-2006", "2/1/2006", "2.1.2006"} {
		if t, err := time.Parse(layout, s); err == nil {
			return t.Format("2006-01-02")
		}
	}
	return s
}

type QuotesImportOut struct {
	ID       string  `json:"id"`
	File     string  `json:"file"`
	Supplier string  `json:"supplier"`
	Lines    int     `json:"lines"`
	Unparsed int     `json:"unparsed_money_lines"`
	Total    float64 `json:"total"`
	Date     string  `json:"date"`
	Note     string  `json:"note"`
}

type QuoteRow struct {
	ID       string  `json:"id"`
	Supplier string  `json:"supplier"`
	Date     string  `json:"date"`
	Lines    int     `json:"lines"`
	Total    float64 `json:"total"`
}
type QuotesLsOut struct {
	Quotes []QuoteRow `json:"quotes"`
	Count  int        `json:"count"`
}

type CompareCell struct {
	Supplier  string  `json:"supplier"`
	UnitPrice float64 `json:"unit_price"`
	Qty       float64 `json:"qty"`
	Quote     string  `json:"quote"`
}
type CompareRow struct {
	Item     string        `json:"item"`
	Offers   []CompareCell `json:"offers"`
	Cheapest string        `json:"cheapest"`
	Spread   float64       `json:"spread_pct"`
}
type QuotesCompareOut struct {
	Items  []CompareRow `json:"items"`
	Count  int          `json:"count"`
	Quotes int          `json:"quotes"`
}

func (p *Proj) quotes() []Quote {
	fs, _ := filepath.Glob(p.Path("03-procurement", "quotes", "*.json"))
	var out []Quote
	for _, f := range fs {
		var q Quote
		if readJSON(f, &q) == nil && q.Schema == SchemaVersion {
			out = append(out, q)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

func pdfText(c *core.Ctx, path string) (string, *core.Err) {
	py, ok := c.Env.PythonBin()
	if !ok {
		return "", core.MissingDep("python3", core.CheckDep(c.Env, "python3").Fix)
	}
	if d := core.CheckDep(c.Env, "pymupdf"); !d.OK {
		return "", core.MissingDep("pymupdf", d.Fix)
	}
	r := core.Exec(core.ExecOpts{Name: py, Args: []string{"-c", "import sys,pymupdf\nd=pymupdf.open(sys.argv[1])\nfor p in d: print(p.get_text())", path}, Timeout: 60 * time.Second, Env: core.CleanEnv()})
	if r.Exit != 0 {
		return "", core.E("FAILED", "cannot read the PDF: "+lastLines(r.Stderr, 2), "")
	}
	return string(r.Stdout), nil
}

var supplierLine = regexp.MustCompile(`(?i)\b(b\.?v\.?|gmbh|ltd|nv|vof|handel|hout|bouw|groothandel|supplies|store|shop)\b`)

func guessSupplier(text, from string) string {
	if from != "" {
		if m := regexp.MustCompile(`^"?([^"<]+?)"?\s*<`).FindStringSubmatch(from); m != nil && strings.TrimSpace(m[1]) != "" {
			return strings.TrimSpace(m[1])
		}
		if m := regexp.MustCompile(`@([A-Za-z0-9.\-]+)`).FindStringSubmatch(from); m != nil {
			return m[1]
		}
	}
	for i, ln := range strings.Split(text, "\n") {
		t := strings.TrimSpace(ln)
		if t != "" && (supplierLine.MatchString(t) || i < 2) && len(t) < 60 {
			return t
		}
	}
	return "unknown"
}

var mailIDRe = regexp.MustCompile(`^[^/\s]+@[^/\s]+/[^/]+/\d+$|^[^/\s]+@[^/\s]+/\d+$`)

func normItem(s string) string {
	s = strings.ToLower(s)
	s = regexp.MustCompile(`[^a-z0-9x. ]+`).ReplaceAllString(s, " ")
	return strings.Join(strings.Fields(s), " ")
}

func quoteCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"quotes", "import"}, Tier: core.W, Summary: "Extract quote lines from a supplier PDF or from a mail (id) with PDF attachments; saved as 03-procurement/quotes/<id>.json",
			Args: []core.ArgSpec{{Name: "source", Type: "string", Required: true, Desc: "mail id (account/folder/uid) or a pdf path/handle"}}, Out: QuotesImportOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("03-procurement", "quotes")}
				}
				return nil
			},
			Preview: func(c *core.Ctx) (any, error) { return map[string]any{"source": c.Arg(0)}, nil },
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				var text, from, src, mailDate string
				var raw []byte
				if mailIDRe.MatchString(c.Arg(0)) && !fileExists(c.Env.Expand(c.Arg(0))) {
					m, e := oocmd.MailRead(c, c.Arg(0), false, true)
					if e != nil {
						return nil, e
					}
					from, src, mailDate = m.From, "mail:"+c.Arg(0), m.Date
					for _, a := range m.Attachments {
						if a.TextHandle != "" {
							if b, e := c.Env.ReadArg(a.TextHandle); e == nil {
								text += string(b) + "\n"
							}
						}
					}
					if strings.TrimSpace(text) == "" {
						text = m.Body
					}
					raw = []byte(text)
				} else {
					path, e := c.Env.ResolveFile(c.Arg(0))
					if e != nil {
						return nil, e
					}
					if e := c.Env.CheckPath(path); e != nil {
						return nil, e
					}
					b, err := os.ReadFile(path)
					if err != nil {
						return nil, core.NotFound("%s not found", c.Arg(0))
					}
					raw, src = b, filepath.Base(path)
					if bytes.HasPrefix(b, []byte("%PDF")) {
						t, e := pdfText(c, path)
						if e != nil {
							return nil, e
						}
						text = t
					} else {
						text = string(b)
					}
				}
				lines, unparsed, total, date := parseQuoteText(text)
				if len(lines) == 0 {
					return nil, core.Ef("FAILED", "enter the lines by hand in 03-procurement/quotes/<id>.json (schema in `ce schema`)", "no quote lines recognised in %s (%d lines with amounts did not match the layout)", src, unparsed)
				}
				if date == "" {
					date = normDate(strings.TrimSpace(mailDate))
				}
				q := Quote{Schema: SchemaVersion, ID: "q-" + sha(raw)[:10], Source: src, SourceSHA: sha(raw), Supplier: guessSupplier(text, from), Date: date, Currency: "EUR", Lines: lines, Total: total, Unparsed: unparsed, Extraction: "heuristic row parser: check lines against the source"}
				f := p.Path("03-procurement", "quotes", q.ID+".json")
				if err := writeJSON(f, q); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("quote %s imported from %s (%d lines)", q.ID, src, len(lines)))
				return QuotesImportOut{ID: q.ID, File: f, Supplier: q.Supplier, Lines: len(lines), Unparsed: unparsed, Total: total, Date: date, Note: q.Extraction}, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"ce quotes compare"} },
		},
		{
			Path: []string{"quotes", "ls"}, Tier: core.R, Summary: "Imported supplier quotes", Out: QuotesLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				out := QuotesLsOut{Quotes: []QuoteRow{}}
				for _, q := range p.quotes() {
					out.Quotes = append(out.Quotes, QuoteRow{ID: q.ID, Supplier: q.Supplier, Date: q.Date, Lines: len(q.Lines), Total: q.Total})
				}
				out.Count = len(out.Quotes)
				return out, nil
			},
		},
		{
			Path: []string{"quotes", "compare"}, Tier: core.R, Summary: "Side-by-side unit prices per item across quotes",
			Flags: []core.FlagSpec{{Name: "item", Type: "string", Desc: "regular expression on the item text"}}, Out: QuotesCompareOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				re, e := compileRe(c.Str("item"))
				if e != nil {
					return nil, e
				}
				qs := p.quotes()
				by := map[string][]CompareCell{}
				for _, q := range qs {
					for _, l := range q.Lines {
						k := normItem(l.Desc)
						if re != nil && !re.MatchString(k) {
							continue
						}
						by[k] = append(by[k], CompareCell{Supplier: q.Supplier, UnitPrice: l.UnitPrice, Qty: l.Qty, Quote: q.ID})
					}
				}
				out := QuotesCompareOut{Items: []CompareRow{}, Quotes: len(qs)}
				for _, k := range sortedKeys(by) {
					cells := by[k]
					sort.Slice(cells, func(i, j int) bool { return cells[i].UnitPrice < cells[j].UnitPrice })
					row := CompareRow{Item: k, Offers: cells, Cheapest: cells[0].Supplier}
					if len(cells) > 1 && cells[0].UnitPrice > 0 {
						row.Spread = round1((cells[len(cells)-1].UnitPrice - cells[0].UnitPrice) / cells[0].UnitPrice * 100)
					}
					out.Items = append(out.Items, row)
				}
				out.Count = len(out.Items)
				return out, nil
			},
		},
	}
}

// ---------- rfq ----------

type Supplier struct {
	Name   string `yaml:"name"`
	Email  string `yaml:"email,omitempty"`
	Portal string `yaml:"portal,omitempty"`
}
type PortalStep struct {
	Goto     string `yaml:"goto,omitempty"`
	Fill     string `yaml:"fill,omitempty"`
	Value    string `yaml:"value,omitempty"`
	ValueEnv string `yaml:"value_env,omitempty"` // secret taken from the environment, never stored
	Click    string `yaml:"click,omitempty"`
	Wait     string `yaml:"wait,omitempty"`
	Upload   string `yaml:"upload,omitempty"`
	File     string `yaml:"file,omitempty"` // parts_csv | cut_csv | path
	Sleep    string `yaml:"sleep,omitempty"`
}
type Portal struct {
	URL   string       `yaml:"url"`
	Steps []PortalStep `yaml:"steps"`
}
type SuppliersFile struct {
	Schema    int               `yaml:"schema"`
	Suppliers []Supplier        `yaml:"suppliers"`
	Portals   map[string]Portal `yaml:"portals,omitempty"`
}

type RFQPart struct {
	ID       string  `json:"id"`
	Name     string  `json:"name"`
	Material string  `json:"material"`
	Length   float64 `json:"length_mm"`
	Width    float64 `json:"width_mm"`
	Thick    float64 `json:"thickness_mm"`
	Qty      float64 `json:"qty"`
}
type RFQ struct {
	Schema   int       `json:"schema"`
	ID       string    `json:"id"`
	Supplier string    `json:"supplier"`
	To       string    `json:"to,omitempty"`
	Portal   string    `json:"portal,omitempty"`
	Channel  string    `json:"channel"`
	Created  string    `json:"created"`
	Status   string    `json:"status"` // draft | sent
	Parts    []RFQPart `json:"parts"`
	Subject  string    `json:"subject"`
	SentAt   string    `json:"sent_at,omitempty"`
	Queued   string    `json:"queued_as,omitempty"`
}

func loadSuppliers(p *Proj) (*SuppliersFile, *core.Err) {
	f := p.Path("03-procurement", "suppliers.yaml")
	var s SuppliersFile
	if err := readYAMLStrict(f, &s); err != nil {
		if os.IsNotExist(err) {
			return nil, core.Ef("NOT_FOUND", "create 03-procurement/suppliers.yaml with `suppliers: [{name, email}]`", "no suppliers.yaml")
		}
		return nil, dataErr(f, err)
	}
	if s.Schema != SchemaVersion {
		return nil, dataErr(f, fmt.Errorf("schema must be %d", SchemaVersion))
	}
	return &s, nil
}

func (p *Proj) rfqDir(id string) string { return p.Path("03-procurement", "rfq", id) }

func (p *Proj) nextRFQ() string {
	ents, _ := os.ReadDir(p.Path("03-procurement", "rfq"))
	n := 0
	for _, e := range ents {
		var k int
		if _, err := fmt.Sscanf(e.Name(), "rfq-%d", &k); err == nil && k > n {
			n = k
		}
	}
	return fmt.Sprintf("rfq-%03d", n+1)
}

func selectParts(ps []Piece, m *Model, sel string) ([]RFQPart, *core.Err) {
	var out []RFQPart
	toks := strings.Split(sel, ",")
	agg := map[string]*RFQPart{}
	var order []string
	for _, pc := range ps {
		hit := false
		for _, t := range toks {
			t = strings.TrimSpace(t)
			switch {
			case strings.HasPrefix(t, "material:"):
				hit = hit || pc.Material == strings.TrimPrefix(t, "material:")
			case t == "all" || t == "*":
				hit = true
			default:
				ok, _ := filepath.Match(t, pc.Part)
				hit = hit || ok || pc.Part == t || pc.ID == t
			}
		}
		if !hit {
			continue
		}
		l, w, t := dims3(pc)
		k := fmt.Sprintf("%s|%s|%.1f|%.1f|%.1f", pc.Part, pc.Material, l, w, t)
		if a, ok := agg[k]; ok {
			a.Qty++
			continue
		}
		agg[k] = &RFQPart{ID: pc.Part, Name: pc.Name, Material: pc.Material, Length: round1(l), Width: round1(w), Thick: round1(t), Qty: 1}
		order = append(order, k)
	}
	for _, k := range order {
		out = append(out, *agg[k])
	}
	if len(out) == 0 {
		return nil, core.Ef("NOT_FOUND", "selectors: part ids, globs (side-*), material:PLY18 or all", "no part matches %q", sel)
	}
	return out, nil
}

func partsCSV(parts []RFQPart) []byte {
	var b bytes.Buffer
	w := csv.NewWriter(&b)
	_ = w.Write([]string{"id", "name", "material", "length_mm", "width_mm", "thickness_mm", "qty"})
	for _, p := range parts {
		_ = w.Write([]string{p.ID, p.Name, p.Material, fmt.Sprint(p.Length), fmt.Sprint(p.Width), fmt.Sprint(p.Thick), fmt.Sprint(p.Qty)})
	}
	w.Flush()
	return b.Bytes()
}

func readPartsCSV(path string) ([]RFQPart, *core.Err) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, core.NotFound("%s not found", path)
	}
	recs, err := csv.NewReader(bytes.NewReader(b)).ReadAll()
	if err != nil || len(recs) < 2 {
		return nil, core.Ef("INVALID_DATA", "use the header id,name,material,length_mm,width_mm,thickness_mm,qty", "cannot read %s as a parts csv", filepath.Base(path))
	}
	idx := map[string]int{}
	for i, h := range recs[0] {
		idx[strings.ToLower(strings.TrimSpace(h))] = i
	}
	if _, ok := idx["qty"]; !ok {
		return nil, core.Ef("INVALID_DATA", "add a qty column", "%s has no qty column", filepath.Base(path))
	}
	get := func(r []string, k string) string {
		if i, ok := idx[k]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	var out []RFQPart
	for n, r := range recs[1:] {
		q, err := strconv.ParseFloat(get(r, "qty"), 64)
		if err != nil || q <= 0 {
			return nil, core.Ef("INVALID_DATA", "", "row %d of %s: qty must be a positive number", n+2, filepath.Base(path))
		}
		l, _ := strconv.ParseFloat(get(r, "length_mm"), 64)
		w, _ := strconv.ParseFloat(get(r, "width_mm"), 64)
		t, _ := strconv.ParseFloat(get(r, "thickness_mm"), 64)
		out = append(out, RFQPart{ID: firstNonEmpty(get(r, "id"), get(r, "name")), Name: get(r, "name"), Material: get(r, "material"), Length: l, Width: w, Thick: t, Qty: q})
	}
	return out, nil
}

type RFQDraftOut struct {
	ID       string `json:"id"`
	Dir      string `json:"dir"`
	Supplier string `json:"supplier"`
	Channel  string `json:"channel"`
	To       string `json:"to,omitempty"`
	Parts    int    `json:"parts"`
	CSV      string `json:"csv"`
	Mail     string `json:"mail_text"`
}
type RFQSendOut struct {
	ID      string `json:"id"`
	Channel string `json:"channel"`
	Queued  string `json:"queued,omitempty"`
	Portal  string `json:"portal,omitempty"`
	Steps   int    `json:"portal_steps_run,omitempty"`
	Note    string `json:"note"`
}

func (p *Proj) loadRFQ(id string) (*RFQ, *core.Err) {
	if !regexp.MustCompile(`^rfq-\d{3,}$`).MatchString(id) {
		return nil, core.Usage("rfq id looks like rfq-001")
	}
	var r RFQ
	f := filepath.Join(p.rfqDir(id), "rfq.json")
	if err := readJSON(f, &r); err != nil {
		if os.IsNotExist(err) {
			return nil, core.NotFound("no %s in this project", id)
		}
		return nil, dataErr(f, err)
	}
	return &r, nil
}

func rfqCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"rfq", "draft"}, Tier: core.W, Summary: "Draft a request for quotation: parts.csv plus the mail text (or portal pack) in 03-procurement/rfq/rfq-NNN/",
			Flags: []core.FlagSpec{
				{Name: "supplier", Type: "string", Desc: "supplier name from 03-procurement/suppliers.yaml"},
				{Name: "parts", Type: "string", Desc: "selector: part ids, globs, material:PLY18 or all"},
				{Name: "file", Type: "path", Desc: "parts.csv (id,name,material,length_mm,width_mm,thickness_mm,qty)"},
			},
			Out: RFQDraftOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("03-procurement", "rfq")}
				}
				return nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"supplier": c.Str("supplier"), "parts": c.Str("parts"), "file": c.Str("file")}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				if c.Str("supplier") == "" {
					return nil, core.Usage("--supplier is required")
				}
				if (c.Str("parts") == "") == (c.Str("file") == "") {
					return nil, core.Usage("give exactly one of --parts SEL or --file parts.csv")
				}
				sf, e := loadSuppliers(p)
				if e != nil {
					return nil, e
				}
				var sup *Supplier
				for i := range sf.Suppliers {
					if strings.EqualFold(sf.Suppliers[i].Name, c.Str("supplier")) {
						sup = &sf.Suppliers[i]
					}
				}
				if sup == nil {
					var names []string
					for _, s := range sf.Suppliers {
						names = append(names, s.Name)
					}
					return nil, core.Ef("NOT_FOUND", "known suppliers: "+strings.Join(names, ", "), "supplier %q is not in suppliers.yaml", c.Str("supplier"))
				}
				var parts []RFQPart
				if c.Str("parts") != "" {
					m, ps, e := loadPieces(p)
					if e != nil {
						return nil, e
					}
					parts, e = selectParts(ps, m, c.Str("parts"))
					if e != nil {
						return nil, e
					}
				} else {
					path, e := c.Env.ResolveFile(c.Str("file"))
					if e != nil {
						return nil, e
					}
					parts, e = readPartsCSV(path)
					if e != nil {
						return nil, e
					}
				}
				id := p.nextRFQ()
				ch := "email"
				if sup.Portal != "" {
					ch = "portal"
				} else if !emailRe.MatchString(sup.Email) {
					return nil, core.Ef("INVALID_DATA", "add email: or portal: to the supplier", "supplier %s has neither a valid email nor a portal", sup.Name)
				}
				r := RFQ{Schema: SchemaVersion, ID: id, Supplier: sup.Name, To: sup.Email, Portal: sup.Portal, Channel: ch, Created: c.Env.Now().UTC().Format(time.RFC3339), Status: "draft", Parts: parts,
					Subject: fmt.Sprintf("Request for quotation: %s (%s)", firstNonEmpty(p.P.Summary, p.Slug), id)}
				dir := p.rfqDir(id)
				if err := os.MkdirAll(dir, 0o755); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				csvB := partsCSV(parts)
				var body strings.Builder
				fmt.Fprintf(&body, "Dear %s,\n\nWe would like to request a quotation for the items below (project %s). Please state unit price, lead time and validity.\n\n", sup.Name, p.Slug)
				for _, pt := range parts {
					fmt.Fprintf(&body, "- %s x %g: %s, %g x %g x %g mm (%s)\n", pt.ID, pt.Qty, pt.Material, pt.Length, pt.Width, pt.Thick, pt.Name)
				}
				body.WriteString("\nThe same list is attached as parts.csv.\n\nKind regards,\nCutting Edge\n")
				out := RFQDraftOut{ID: id, Dir: dir, Supplier: sup.Name, Channel: ch, To: sup.Email, Parts: len(parts), CSV: filepath.Join(dir, "parts.csv"), Mail: filepath.Join(dir, "mail.txt")}
				if err := os.WriteFile(out.CSV, csvB, 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if err := os.WriteFile(out.Mail, []byte(body.String()), 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if err := writeJSON(filepath.Join(dir, "rfq.json"), r); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("%s drafted for %s (%d parts)", id, sup.Name, len(parts)))
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"ce rfq send " + d.(RFQDraftOut).ID + " --dry-run"} },
		},
		{
			Path: []string{"rfq", "send"}, Tier: core.S, Summary: "Send an RFQ: by mail through mailgate, or --portal NAME to upload through the supplier portal (needs approval)",
			Args:  []core.ArgSpec{{Name: "rfq-id", Type: "string", Required: true}},
			Flags: []core.FlagSpec{{Name: "portal", Type: "string", Desc: "portal name from suppliers.yaml (steps are run in headless chromium)"}, {Name: "account", Type: "string", Desc: "mailgate account (default: project mail_account)"}}, Out: RFQSendOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(filepath.Join(p.rfqDir(c.Arg(0)), "rfq.json")) + core.FileSHA(filepath.Join(p.rfqDir(c.Arg(0)), "parts.csv")), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				r, e := p.loadRFQ(c.Arg(0))
				if e != nil {
					return nil, e
				}
				m := map[string]any{"rfq": r.ID, "supplier": r.Supplier, "channel": r.Channel, "parts": len(r.Parts), "status": r.Status}
				if c.Str("portal") != "" || r.Channel == "portal" {
					sf, e := loadSuppliers(p)
					if e != nil {
						return nil, e
					}
					pn := firstNonEmpty(c.Str("portal"), r.Portal)
					pt, ok := sf.Portals[pn]
					if !ok {
						return nil, core.Ef("NOT_FOUND", "define it under portals: in suppliers.yaml", "no portal %q", pn)
					}
					m["portal"], m["portal_url"], m["steps"] = pn, pt.URL, len(pt.Steps)
				} else {
					m["to"], m["subject"] = r.To, r.Subject
				}
				return m, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				r, e := p.loadRFQ(c.Arg(0))
				if e != nil {
					return nil, e
				}
				if r.Status == "sent" {
					return nil, core.Ef("REFUSED", "draft a new RFQ", "%s was already sent at %s", r.ID, r.SentAt)
				}
				dir := p.rfqDir(r.ID)
				out := RFQSendOut{ID: r.ID}
				if pn := firstNonEmpty(c.Str("portal"), r.Portal); pn != "" && (c.Str("portal") != "" || r.Channel == "portal") {
					sf, e := loadSuppliers(p)
					if e != nil {
						return nil, e
					}
					pt, ok := sf.Portals[pn]
					if !ok {
						return nil, core.Ef("NOT_FOUND", "define it under portals: in suppliers.yaml", "no portal %q", pn)
					}
					n, e := runPortal(c, pt, map[string]string{"parts_csv": filepath.Join(dir, "parts.csv")}, timeoutOr(c, 3*time.Minute))
					if e != nil {
						return nil, e
					}
					out.Channel, out.Portal, out.Steps, out.Note = "portal", pn, n, "portal steps completed; check the supplier portal for the confirmation"
				} else {
					if r.Channel != "email" {
						return nil, core.Usage("%s is a portal RFQ: pass --portal NAME", r.ID)
					}
					acc := firstNonEmpty(c.Str("account"), p.P.MailAccount)
					if acc == "" {
						return nil, core.E("USAGE", "no sending account", "pass --account A or `ce project set mail_account A`")
					}
					body, _ := os.ReadFile(filepath.Join(dir, "mail.txt"))
					d, e := oocmd.NewDraft(c.Env, acc, r.To, r.Subject, "", body, []string{filepath.Join(dir, "parts.csv")})
					if e != nil {
						return nil, e
					}
					q, e := oocmd.QueueMail(c, d)
					if e != nil {
						return nil, e
					}
					d.Sent = q
					_ = oocmd.SaveDraft(c.Env, d)
					r.Queued = q
					out.Channel, out.Queued, out.Note = "email", q, "queued in mailgate; delivery needs mailgate's own Telegram approval"
				}
				r.Status, r.SentAt = "sent", c.Env.Now().UTC().Format(time.RFC3339)
				if err := writeJSON(filepath.Join(dir, "rfq.json"), r); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("%s sent to %s via %s", r.ID, r.Supplier, out.Channel))
				return out, nil
			},
		},
	}
}

// runPortal drives a supplier portal with the declared steps in headless chromium.
func runPortal(c *core.Ctx, pt Portal, files map[string]string, d time.Duration) (int, *core.Err) {
	ctx, cancel, e := oocmd.ChromeCtx(c, d)
	if e != nil {
		return 0, e
	}
	defer cancel()
	n := 0
	for i, s := range pt.Steps {
		var act chromedp.Action
		switch {
		case s.Goto != "":
			u := s.Goto
			if u == "url" || u == "" {
				u = pt.URL
			}
			act = chromedp.Navigate(u)
		case s.Fill != "":
			v := s.Value
			if s.ValueEnv != "" {
				v = c.Env.Getenv(s.ValueEnv)
				if v == "" {
					return n, core.Ef("DEPENDENCY_MISSING", "export "+s.ValueEnv+" in the environment of the person running the plan", "portal step %d needs the environment variable %s", i+1, s.ValueEnv)
				}
			}
			act = chromedp.SendKeys(s.Fill, v, chromedp.ByQuery)
		case s.Click != "":
			act = chromedp.Click(s.Click, chromedp.ByQuery)
		case s.Wait != "":
			act = chromedp.WaitVisible(s.Wait, chromedp.ByQuery)
		case s.Upload != "":
			f := s.File
			if v, ok := files[f]; ok {
				f = v
			}
			if f == "" || !fileExists(f) {
				return n, core.Ef("NOT_FOUND", "", "portal step %d: file %q does not exist", i+1, s.File)
			}
			act = chromedp.SetUploadFiles(s.Upload, []string{f}, chromedp.ByQuery)
		case s.Sleep != "":
			dd, err := time.ParseDuration(s.Sleep)
			if err != nil {
				return n, core.Usage("portal step %d: bad sleep %q", i+1, s.Sleep)
			}
			act = chromedp.Sleep(dd)
		default:
			return n, core.Usage("portal step %d does nothing", i+1)
		}
		if err := chromedp.Run(ctx, act); err != nil {
			if ctx.Err() == context.DeadlineExceeded {
				return n, core.E("TIMEOUT", fmt.Sprintf("portal step %d did not finish", i+1), "raise --timeout")
			}
			return n, core.Ef("FAILED", "the portal may have changed: update the steps in suppliers.yaml", "portal step %d failed: %s", i+1, truncate(err.Error(), 160))
		}
		n++
	}
	return n, nil
}

// ---------- mail tied to the project ----------

type MailLink struct {
	ID      string `json:"id"`
	Subject string `json:"subject"`
	From    string `json:"from"`
	Date    string `json:"date"`
	Linked  string `json:"linked_at"`
}
type CeMailOut struct {
	Project string          `json:"project"`
	Linked  []MailLink      `json:"linked"`
	Found   []oocmd.MailMsg `json:"found_by_search"`
	Query   []string        `json:"search_terms"`
}
type MailLinkOut struct {
	ID    string `json:"id"`
	Total int    `json:"linked_total"`
}

func (p *Proj) mailLinks() []MailLink {
	var l []MailLink
	_ = readJSON(p.Path("03-procurement", "mail.json"), &l)
	return l
}

func mailCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"mail"}, Tier: core.R, Summary: "Mail threads tied to this project: linked messages plus a search for the client and project slug", Needs: []string{"mailgate"},
			Flags: []core.FlagSpec{{Name: "since", Type: "duration", Desc: "search window, e.g. 30d", Default: "30d"}}, Out: CeMailOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				out := CeMailOut{Project: p.Slug, Linked: p.mailLinks(), Found: []oocmd.MailMsg{}, Query: []string{}}
				if out.Linked == nil {
					out.Linked = []MailLink{}
				}
				seen := map[string]bool{}
				for _, l := range out.Linked {
					seen[l.ID] = true
				}
				terms := []string{p.Slug}
				if p.P.Client.Email != "" {
					terms = append(terms, p.P.Client.Email)
				}
				for _, t := range terms {
					out.Query = append(out.Query, t)
					ms, e := oocmd.MailSearch(c, p.P.MailAccount, "", t, "", c.Dur("since"), 30)
					if e != nil {
						return nil, e
					}
					for _, m := range ms {
						if !seen[m.ID] {
							seen[m.ID] = true
							out.Found = append(out.Found, m)
						}
					}
				}
				return out, nil
			},
		},
		{
			Path: []string{"mail", "link"}, Tier: core.W, Summary: "Tie a mail to this project (recorded in 03-procurement/mail.json)", Needs: []string{"mailgate"},
			Args: []core.ArgSpec{{Name: "mail-id", Type: "string", Required: true, Desc: "account/folder/uid"}}, Out: MailLinkOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("03-procurement", "mail.json")}
				}
				return nil
			},
			Preview: func(c *core.Ctx) (any, error) { return map[string]any{"mail": c.Arg(0)}, nil },
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				m, e := oocmd.MailRead(c, c.Arg(0), false, false)
				if e != nil {
					return nil, e
				}
				links := p.mailLinks()
				for _, l := range links {
					if l.ID == c.Arg(0) {
						return MailLinkOut{ID: l.ID, Total: len(links)}, nil
					}
				}
				links = append(links, MailLink{ID: c.Arg(0), Subject: m.Subject, From: m.From, Date: m.Date, Linked: c.Env.Now().UTC().Format(time.RFC3339)})
				if err := writeJSON(p.Path("03-procurement", "mail.json"), links); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				return MailLinkOut{ID: c.Arg(0), Total: len(links)}, nil
			},
		},
	}
}

var _ = yaml.Marshal
