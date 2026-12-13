package ce

import (
	"bytes"
	"fmt"
	"html/template"
	"os"
	"path/filepath"
	"strings"
	"time"

	"oo/core"
	"oo/oocmd"
)

type offerLabels struct {
	Title, Offer, Date, Valid, Client, Site, Scope, Item, Qty, Unit, UnitPrice, Amount, Subtotal, VAT, Total, Prices, Subject, Body, Sig string
}

var labelsNL = offerLabels{Title: "Offerte", Offer: "Offertenummer", Date: "Datum", Valid: "Geldig tot", Client: "Opdrachtgever", Site: "Locatie", Scope: "Werkomschrijving",
	Item: "Omschrijving", Qty: "Aantal", Unit: "Eenheid", UnitPrice: "Prijs", Amount: "Bedrag", Subtotal: "Totaal excl. btw", VAT: "BTW", Total: "Totaal incl. btw",
	Prices: "Alle bedragen in euro.", Subject: "Offerte %s", Body: "Beste %s,\n\nHierbij ontvangt u onze offerte %s voor %s.\n\nGraag horen wij wat u ervan vindt.\n\n", Sig: "Met vriendelijke groet,\nCutting Edge"}
var labelsEN = offerLabels{Title: "Offer", Offer: "Offer number", Date: "Date", Valid: "Valid until", Client: "Client", Site: "Site", Scope: "Scope of work",
	Item: "Description", Qty: "Qty", Unit: "Unit", UnitPrice: "Price", Amount: "Amount", Subtotal: "Total excl. VAT", VAT: "VAT", Total: "Total incl. VAT",
	Prices: "All amounts in euro.", Subject: "Offer %s", Body: "Dear %s,\n\nPlease find our offer %s for %s attached.\n\nWe look forward to hearing from you.\n\n", Sig: "Kind regards,\nCutting Edge"}

func labelsFor(lang string) offerLabels {
	if lang == "en" {
		return labelsEN
	}
	return labelsNL
}

const offerStandardHTML = `<!doctype html>
<html lang="{{.Offer.Lang}}"><head><meta charset="utf-8"><title>{{.L.Title}} {{.Offer.Number}}</title>
<style>
@page{size:A4;margin:18mm 16mm}
body{font:11pt/1.45 Helvetica,Arial,sans-serif;color:#1d1d1f;margin:0}
h1{font-size:22pt;margin:0 0 2mm}
.meta{display:grid;grid-template-columns:auto 1fr;gap:1mm 6mm;margin:6mm 0}
.meta dt{color:#666}.meta dd{margin:0}
table{border-collapse:collapse;width:100%;margin-top:6mm}
th,td{padding:2mm 2mm;border-bottom:.2mm solid #ddd;text-align:left}
th{font-size:9pt;text-transform:uppercase;color:#666}
td.n,th.n{text-align:right;white-space:nowrap}
.totals{margin-top:4mm;margin-left:auto;width:90mm}
.totals div{display:flex;justify-content:space-between;padding:1mm 0}
.totals .grand{border-top:.4mm solid #1d1d1f;font-weight:bold;font-size:12pt;margin-top:1mm;padding-top:2mm}
ul{margin:2mm 0 0 5mm;padding:0}
.foot{margin-top:10mm;color:#666;font-size:9pt}
</style></head><body>
<h1>{{.L.Title}}</h1>
<dl class="meta">
<dt>{{.L.Offer}}</dt><dd>{{.Offer.Number}}</dd>
<dt>{{.L.Date}}</dt><dd>{{.Offer.Date}}</dd>
<dt>{{.L.Valid}}</dt><dd>{{.Offer.ValidUntil}}</dd>
<dt>{{.L.Client}}</dt><dd>{{.Offer.Client}}</dd>
<dt>{{.L.Site}}</dt><dd>{{.Offer.Site}}</dd>
</dl>
{{if .Offer.Scope}}<h3>{{.L.Scope}}</h3><ul>{{range .Offer.Scope}}<li>{{.}}</li>{{end}}</ul>{{end}}
<table><thead><tr><th>{{.L.Item}}</th><th class="n">{{.L.Qty}}</th><th>{{.L.Unit}}</th><th class="n">{{.L.UnitPrice}}</th><th class="n">{{.L.Amount}}</th></tr></thead><tbody>
{{range .Offer.Lines}}<tr><td>{{.Desc}}</td><td class="n">{{printf "%.2f" .Qty}}</td><td>{{.Unit}}</td><td class="n">{{printf "%.2f" .UnitPrice}}</td><td class="n">{{printf "%.2f" .Amount}}</td></tr>
{{end}}</tbody></table>
<div class="totals">
<div><span>{{.L.Subtotal}}</span><span>{{printf "%.2f" .Offer.Subtotal}}</span></div>
<div><span>{{.L.VAT}} {{.VATPct}}%</span><span>{{printf "%.2f" .Offer.VAT}}</span></div>
<div class="grand"><span>{{.L.Total}}</span><span>{{printf "%.2f" .Offer.Total}}</span></div>
</div>
<p class="foot">{{.L.Prices}}</p>
</body></html>`

type OfferView struct {
	Offer  *Offer
	L      offerLabels
	VATPct string
}

func (p *Proj) offerDir(rev int) string { return p.Path("02-offer", revName(rev)) }

func (p *Proj) loadOffer(rev int) (*Offer, *core.Err) {
	var o Offer
	f := filepath.Join(p.offerDir(rev), "offer.json")
	if err := readJSON(f, &o); err != nil {
		if os.IsNotExist(err) {
			return nil, core.Ef("NOT_FOUND", fmt.Sprintf("existing revisions: %v", p.revDirs("02-offer")), "offer rev %d does not exist", rev)
		}
		return nil, dataErr(f, err)
	}
	if o.Schema != SchemaVersion {
		return nil, dataErr(f, fmt.Errorf("schema must be %d", SchemaVersion))
	}
	return &o, nil
}

func (p *Proj) saveOffer(o *Offer) error {
	return writeJSON(filepath.Join(p.offerDir(o.Rev), "offer.json"), o)
}

func offerRev(c *core.Ctx, p *Proj) (int, *core.Err) {
	revs := p.revDirs("02-offer")
	if len(revs) == 0 {
		return 0, core.E("NOT_FOUND", "this project has no offers", "run `ce offer build`")
	}
	r := c.Int("rev")
	if r == 0 {
		return revs[len(revs)-1], nil
	}
	return r, nil
}

func renderOffer(c *core.Ctx, p *Proj, o *Offer, tpl string) ([]byte, *core.Err) {
	src := offerStandardHTML
	if tpl != "" && tpl != "standard" {
		f := filepath.Join(projectsRoot(c.Env), "_templates", "offer-"+safeName(tpl)+".html")
		b, err := os.ReadFile(f)
		if err != nil {
			return nil, core.Ef("NOT_FOUND", "use --template standard or create "+f, "no offer template %q", tpl)
		}
		src = string(b)
	}
	t, err := template.New("offer").Parse(src)
	if err != nil {
		return nil, core.Ef("INVALID_DATA", "", "offer template does not parse: %v", err)
	}
	var buf bytes.Buffer
	if err := t.Execute(&buf, OfferView{Offer: o, L: labelsFor(o.Lang), VATPct: fmt.Sprintf("%.0f", o.VATRate*100)}); err != nil {
		return nil, core.Ef("INVALID_DATA", "", "offer template failed: %v", err)
	}
	return buf.Bytes(), nil
}

type OfferBuildOut struct {
	Rev      int     `json:"rev"`
	NewRev   bool    `json:"new_rev"`
	Number   string  `json:"number"`
	Status   string  `json:"status"`
	Dir      string  `json:"dir"`
	Subtotal float64 `json:"subtotal"`
	VAT      float64 `json:"vat"`
	Total    float64 `json:"total"`
	Lines    int     `json:"lines"`
	JSON     string  `json:"json"`
	HTML     string  `json:"html"`
	PDF      string  `json:"pdf"`
}

func buildOfferData(c *core.Ctx, p *Proj, rev int, scenario, lang, tpl string) (*Offer, *core.Err) {
	var cost Cost
	cf := p.Path("cost", scenario+".json")
	if err := readJSON(cf, &cost); err != nil {
		return nil, core.Ef("NOT_FOUND", "run `ce cost --scenario "+scenario+"`", "no cost file for scenario %q", scenario)
	}
	if cost.Schema != SchemaVersion {
		return nil, dataErr(cf, fmt.Errorf("schema must be %d", SchemaVersion))
	}
	conting := cost.Subtotals["contingency"]
	base := cost.Cost - conting
	if base <= 0 {
		return nil, core.E("INVALID_DATA", "cost file has no cost lines", "run `ce cost`")
	}
	factor := cost.Price / base
	o := &Offer{Schema: SchemaVersion, Rev: rev, Status: "draft", Lang: lang, Template: tpl, Scenario: scenario,
		Number: fmt.Sprintf("CE-%s-%s-r%03d", c.Env.Now().UTC().Format("2006"), p.Slug, rev),
		Date:   c.Env.Now().UTC().Format("2006-01-02"), ValidUntil: c.Env.Now().UTC().AddDate(0, 0, 30).Format("2006-01-02"),
		Client: p.P.Client.Name, Site: p.P.Site.Address, Title: firstNonEmpty(p.P.Summary, p.Slug), Scope: nonNilS(p.P.Scope), VATRate: p.P.VAT, CostSHA: sha(mustRead(cf))}
	sum := 0.0
	for _, l := range cost.Lines {
		if l.Category == "contingency" {
			continue
		}
		// Rule: unit price to cents first, amount = round(qty x rounded unit price), total = sum of amounts.
		var up, amt float64
		if l.Qty > 0 {
			up = round2(l.Amount * factor / l.Qty)
			amt = round2(l.Qty * up)
		} else {
			amt = round2(l.Amount * factor)
			up = amt
		}
		o.Lines = append(o.Lines, OfferLine{Desc: l.Desc, Qty: l.Qty, Unit: l.Unit, UnitPrice: up, Amount: amt})
		sum += amt
	}
	o.Subtotal = round2(sum)
	o.VAT = round2(o.Subtotal * o.VATRate)
	o.Total = round2(o.Subtotal + o.VAT)
	return o, nil
}

type OfferRow struct {
	Rev    int     `json:"rev"`
	Number string  `json:"number"`
	Status string  `json:"status"`
	Date   string  `json:"date"`
	Total  float64 `json:"total_incl_vat"`
	SentTo string  `json:"sent_to,omitempty"`
	HasPDF bool    `json:"has_pdf"`
}
type OfferLsOut struct {
	Offers []OfferRow `json:"offers"`
	Count  int        `json:"count"`
}
type OfferShowOut struct {
	Offer
	HasPDF bool   `json:"has_pdf"`
	Dir    string `json:"dir"`
}

type LineChange struct {
	Desc   string `json:"desc"`
	Change string `json:"change"`
	Detail string `json:"detail,omitempty"`
}
type OfferDiffOut struct {
	A, B       int          `json:"-"`
	RevA       int          `json:"rev_a"`
	RevB       int          `json:"rev_b"`
	Lines      []LineChange `json:"lines"`
	SubtotalA  float64      `json:"subtotal_a"`
	SubtotalB  float64      `json:"subtotal_b"`
	TotalA     float64      `json:"total_a"`
	TotalB     float64      `json:"total_b"`
	TotalDelta float64      `json:"total_delta"`
	Identical  bool         `json:"identical"`
}

type OfferSendOut struct {
	Rev     int    `json:"rev"`
	To      string `json:"to"`
	Draft   string `json:"draft"`
	Queued  string `json:"queued"`
	Account string `json:"account"`
	Note    string `json:"note"`
}
type OfferStatusOut struct {
	Rev     int    `json:"rev"`
	Old     string `json:"old_status"`
	New     string `json:"new_status"`
	Project string `json:"project_status"`
}

func offerCmds() []*core.Cmd {
	revFlag := core.FlagSpec{Name: "rev", Type: "int", Desc: "offer revision (default: latest)"}
	return []*core.Cmd{
		{
			Path: []string{"offer", "build"}, Tier: core.W, Summary: "Build the offer (JSON, HTML, PDF) from scope and cost; revisions are numbered",
			Flags: []core.FlagSpec{
				{Name: "new-rev", Type: "bool", Desc: "start a new revision (needed once the latest is sent)"},
				{Name: "lang", Type: "string", Enum: []string{"nl", "en"}, Default: "nl"},
				{Name: "template", Type: "string", Default: "standard"},
				{Name: "scenario", Type: "string", Default: "base", Desc: "cost scenario to price from"},
			},
			Out: OfferBuildOut{},
			Touches: func(c *core.Ctx) []string {
				p, e := project(c)
				if e != nil {
					return nil
				}
				return []string{p.Path("02-offer")}
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(p.Path("cost", c.Str("scenario")+".json")) + fmt.Sprint(p.revDirs("02-offer")), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				rev, isNew, e := nextOfferRev(p, c.Bool("new-rev"))
				if e != nil {
					return nil, e
				}
				o, e := buildOfferData(c, p, rev, c.Str("scenario"), c.Str("lang"), c.Str("template"))
				if e != nil {
					return nil, e
				}
				return map[string]any{"rev": rev, "new_rev": isNew, "subtotal": o.Subtotal, "total": o.Total, "lines": len(o.Lines)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				rev, isNew, e := nextOfferRev(p, c.Bool("new-rev"))
				if e != nil {
					return nil, e
				}
				o, e := buildOfferData(c, p, rev, c.Str("scenario"), c.Str("lang"), c.Str("template"))
				if e != nil {
					return nil, e
				}
				page, e := renderOffer(c, p, o, c.Str("template"))
				if e != nil {
					return nil, e
				}
				dir := p.offerDir(rev)
				if err := os.MkdirAll(dir, 0o755); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if isNew { // earlier sent revisions are superseded
					for _, n := range p.revDirs("02-offer") {
						if n == rev {
							continue
						}
						if old, e := p.loadOffer(n); e == nil && old.Status == "sent" {
							old.Status = "revised"
							_ = p.saveOffer(old)
						}
					}
				}
				out := OfferBuildOut{Rev: rev, NewRev: isNew, Number: o.Number, Status: o.Status, Dir: dir, Subtotal: o.Subtotal, VAT: o.VAT, Total: o.Total, Lines: len(o.Lines)}
				out.JSON, out.HTML = filepath.Join(dir, "offer.json"), filepath.Join(dir, "offer.html")
				if err := p.saveOffer(o); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if err := os.WriteFile(out.HTML, page, 0o644); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				pdf, perr := oocmd.PrintPDF(c, out.HTML, 60*time.Second)
				if perr != nil {
					out.PDF = "blocked: " + perr.Reason + " (" + perr.Fix + ")"
				} else {
					out.PDF = filepath.Join(dir, "offer.pdf")
					if err := os.WriteFile(out.PDF, pdf, 0o644); err != nil {
						return nil, core.E("IO", err.Error(), "")
					}
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("offer rev %d built: %.2f excl. VAT", rev, o.Subtotal))
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				o := d.(OfferBuildOut)
				n := []string{fmt.Sprintf("ce offer show --rev %d", o.Rev)}
				if strings.HasSuffix(o.PDF, ".pdf") {
					n = append(n, "oo shot "+o.PDF)
				}
				return append(n, fmt.Sprintf("ce offer diff --rev %d --rev %d", max(o.Rev-1, 1), o.Rev))
			},
		},
		{
			Path: []string{"offer", "ls"}, Tier: core.R, Summary: "Offer revisions with status and totals", Out: OfferLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				out := OfferLsOut{Offers: []OfferRow{}}
				for _, o := range p.offers() {
					out.Offers = append(out.Offers, OfferRow{Rev: o.Rev, Number: o.Number, Status: o.Status, Date: o.Date, Total: o.Total, SentTo: o.SentTo, HasPDF: fileExists(filepath.Join(p.offerDir(o.Rev), "offer.pdf"))})
				}
				out.Count = len(out.Offers)
				return out, nil
			},
		},
		{
			Path: []string{"offer", "show"}, Tier: core.R, Summary: "One offer revision in full", Flags: []core.FlagSpec{revFlag}, Out: OfferShowOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				rev, e := offerRev(c, p)
				if e != nil {
					return nil, e
				}
				o, e := p.loadOffer(rev)
				if e != nil {
					return nil, e
				}
				return OfferShowOut{Offer: *o, HasPDF: fileExists(filepath.Join(p.offerDir(rev), "offer.pdf")), Dir: p.offerDir(rev)}, nil
			},
		},
		{
			Path: []string{"offer", "diff"}, Tier: core.R, Summary: "Lines and totals that differ between two offer revisions",
			Flags: []core.FlagSpec{{Name: "rev", Type: "string", Repeat: true, Desc: "give it twice: --rev A --rev B"}}, Out: OfferDiffOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				a, b, e := twoRevs(c)
				if e != nil {
					return nil, e
				}
				oa, e := p.loadOffer(a)
				if e != nil {
					return nil, e
				}
				ob, e := p.loadOffer(b)
				if e != nil {
					return nil, e
				}
				out := OfferDiffOut{RevA: a, RevB: b, Lines: []LineChange{}, SubtotalA: oa.Subtotal, SubtotalB: ob.Subtotal, TotalA: oa.Total, TotalB: ob.Total, TotalDelta: round2(ob.Total - oa.Total)}
				ma, mb := map[string]OfferLine{}, map[string]OfferLine{}
				for _, l := range oa.Lines {
					ma[l.Desc] = l
				}
				for _, l := range ob.Lines {
					mb[l.Desc] = l
				}
				for _, k := range sortedKeys(ma) {
					la := ma[k]
					lb, ok := mb[k]
					switch {
					case !ok:
						out.Lines = append(out.Lines, LineChange{Desc: k, Change: "removed", Detail: fmt.Sprintf("%.2f", la.Amount)})
					case la != lb:
						out.Lines = append(out.Lines, LineChange{Desc: k, Change: "changed", Detail: fmt.Sprintf("qty %.2f -> %.2f, unit price %.2f -> %.2f, amount %.2f -> %.2f", la.Qty, lb.Qty, la.UnitPrice, lb.UnitPrice, la.Amount, lb.Amount)})
					}
				}
				for _, k := range sortedKeys(mb) {
					if _, ok := ma[k]; !ok {
						out.Lines = append(out.Lines, LineChange{Desc: k, Change: "added", Detail: fmt.Sprintf("%.2f", mb[k].Amount)})
					}
				}
				out.Identical = len(out.Lines) == 0 && out.TotalDelta == 0
				return out, nil
			},
		},
		{
			Path: []string{"offer", "send"}, Tier: core.S, Summary: "Send an offer revision by mail through mailgate (needs approval; mailgate adds its own Telegram approval)", Needs: []string{"mailgate"},
			Flags: []core.FlagSpec{revFlag, {Name: "to", Type: "string", Desc: "recipient address"}, {Name: "cover", Type: "path", Desc: "cover text file or h: handle"}, {Name: "account", Type: "string", Desc: "mailgate account to send from (default: project mail_account)"}},
			Out:   OfferSendOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				rev, e := offerRev(c, p)
				if e != nil {
					return "", e
				}
				return core.FileSHA(filepath.Join(p.offerDir(rev), "offer.json")) + core.FileSHA(filepath.Join(p.offerDir(rev), "offer.pdf")), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				d, _, _, e := offerMailParts(c)
				if e != nil {
					return nil, e
				}
				return map[string]any{"account": d.account, "to": d.to, "subject": d.subject, "body": d.body, "attachment": d.pdf, "attachment_sha": core.FileSHA(d.pdf)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				mp, p, o, e := offerMailParts(c)
				if e != nil {
					return nil, e
				}
				dr, e := oocmd.NewDraft(c.Env, mp.account, mp.to, mp.subject, "", []byte(mp.body), []string{mp.pdf})
				if e != nil {
					return nil, e
				}
				q, e := oocmd.QueueMail(c, dr)
				if e != nil {
					return nil, e
				}
				dr.Sent = q
				_ = oocmd.SaveDraft(c.Env, dr)
				o.Status, o.SentTo, o.SentAt = "sent", mp.to, c.Env.Now().UTC().Format(time.RFC3339)
				if err := p.saveOffer(o); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if p.P.Status == "lead" || p.P.Status == "design" {
					p.P.Status = "quoted"
					if p.P.Dates == nil {
						p.P.Dates = map[string]string{}
					}
					p.P.Dates["quote_sent"] = c.Env.Now().UTC().Format("2006-01-02")
					_ = p.save()
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("offer rev %d queued for mail to %s", o.Rev, mp.to))
				return OfferSendOut{Rev: o.Rev, To: mp.to, Draft: dr.ID, Queued: q, Account: mp.account, Note: "queued in mailgate; delivery needs mailgate's own Telegram approval"}, nil
			},
		},
		{
			Path: []string{"offer", "status"}, Tier: core.W, Summary: "Record the client's answer to an offer: accepted (project becomes won), rejected or revised",
			Args:  []core.ArgSpec{{Name: "status", Type: "string", Required: true, Enum: []string{"accepted", "rejected", "revised"}}},
			Flags: []core.FlagSpec{{Name: "rev", Type: "int", Desc: "offer revision (required)"}, {Name: "note", Type: "string"}}, Out: OfferStatusOut{},
			Touches: func(c *core.Ctx) []string {
				p, e := project(c)
				if e != nil {
					return nil
				}
				return []string{p.Path("02-offer"), p.Path("project.yaml")}
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(filepath.Join(p.offerDir(c.Int("rev")), "offer.json")), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"rev": c.Int("rev"), "status": c.Arg(0), "note": c.Str("note")}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				if c.Int("rev") < 1 {
					return nil, core.Usage("--rev N is required")
				}
				o, e := p.loadOffer(c.Int("rev"))
				if e != nil {
					return nil, e
				}
				out := OfferStatusOut{Rev: o.Rev, Old: o.Status, New: c.Arg(0), Project: p.P.Status}
				if o.Status == "draft" {
					return nil, core.Ef("REFUSED", fmt.Sprintf("send it first: ce offer send --rev %d --to ADDR", o.Rev), "offer rev %d is still a draft; the client has not seen it", o.Rev)
				}
				o.Status = c.Arg(0)
				if n := strings.TrimSpace(c.Str("note")); n != "" {
					o.Note = n
				}
				if err := p.saveOffer(o); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				if c.Arg(0) == "accepted" {
					p.P.Status = "won"
					if p.P.Dates == nil {
						p.P.Dates = map[string]string{}
					}
					p.P.Dates["won"] = c.Env.Now().UTC().Format("2006-01-02")
					if err := p.save(); err != nil {
						return nil, core.E("IO", err.Error(), "")
					}
				}
				out.Project = p.P.Status
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("offer rev %d %s %s", o.Rev, c.Arg(0), strings.TrimSpace(c.Str("note"))))
				return out, nil
			},
		},
	}
}

func nextOfferRev(p *Proj, newRev bool) (int, bool, *core.Err) {
	revs := p.revDirs("02-offer")
	if len(revs) == 0 {
		return 1, true, nil
	}
	last := revs[len(revs)-1]
	if newRev {
		return last + 1, true, nil
	}
	o, e := p.loadOffer(last)
	if e != nil {
		return 0, false, e
	}
	if o.Status != "draft" {
		return 0, false, core.Ef("REFUSED", "add --new-rev to start revision "+fmt.Sprint(last+1), "offer rev %d is %s and must not be overwritten", last, o.Status)
	}
	return last, false, nil
}

type mailParts struct{ account, to, subject, body, pdf string }

func offerMailParts(c *core.Ctx) (*mailParts, *Proj, *Offer, *core.Err) {
	p, e := project(c)
	if e != nil {
		return nil, nil, nil, e
	}
	if c.Int("rev") < 1 {
		return nil, nil, nil, core.Usage("--rev N is required")
	}
	o, e := p.loadOffer(c.Int("rev"))
	if e != nil {
		return nil, nil, nil, e
	}
	to := strings.TrimSpace(c.Str("to"))
	if !emailRe.MatchString(to) {
		return nil, nil, nil, core.Usage("--to needs one email address")
	}
	pdf := filepath.Join(p.offerDir(o.Rev), "offer.pdf")
	if !fileExists(pdf) {
		return nil, nil, nil, core.Ef("NOT_FOUND", "run `ce offer build` where chromium works to produce the PDF", "offer rev %d has no offer.pdf to attach", o.Rev)
	}
	acc := firstNonEmpty(c.Str("account"), p.P.MailAccount)
	if acc == "" {
		return nil, nil, nil, core.E("USAGE", "no sending account", "pass --account A or `ce project set mail_account A` (see `oo mail search` for account names)")
	}
	L := labelsFor(o.Lang)
	body := ""
	if cv := c.Str("cover"); cv != "" {
		b, e := c.Env.ReadArg(cv)
		if e != nil {
			return nil, nil, nil, e
		}
		body = string(b)
	} else {
		body = fmt.Sprintf(L.Body, firstNonEmpty(p.P.Client.Name, "client"), o.Number, firstNonEmpty(o.Title, p.Slug)) + L.Sig
	}
	return &mailParts{account: acc, to: to, subject: fmt.Sprintf(L.Subject, o.Number), body: body, pdf: pdf}, p, o, nil
}
