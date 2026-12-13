package ce

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"oo/core"
)

func jsonUnmarshal(b []byte, v any) error { return json.Unmarshal(b, v) }

// ---------- price book ----------

func globalPricebookPath(e *core.Env) string { return filepath.Join(projectsRoot(e), "pricebook.yaml") }

func loadPricebook(path string) (*Pricebook, *core.Err) {
	var pb Pricebook
	if err := readYAMLStrict(path, &pb); err != nil {
		if os.IsNotExist(err) {
			return &Pricebook{Schema: SchemaVersion}, nil
		}
		return nil, dataErr(path, err)
	}
	if pb.Schema != SchemaVersion {
		return nil, dataErr(path, fmt.Errorf("schema must be %d", SchemaVersion))
	}
	for i, it := range pb.Items {
		if it.Item == "" || it.Unit == "" || it.Price < 0 {
			return nil, dataErr(path, fmt.Errorf("items[%d]: item, unit and a price >= 0 are required", i))
		}
		if it.ValidUntil != "" {
			if _, err := time.Parse("2006-01-02", it.ValidUntil); err != nil {
				return nil, dataErr(path, fmt.Errorf("items[%d].valid_until must be YYYY-MM-DD", i))
			}
		}
	}
	return &pb, nil
}

type PriceRow struct {
	Item       string  `json:"item"`
	Unit       string  `json:"unit"`
	Price      float64 `json:"price"`
	Supplier   string  `json:"supplier,omitempty"`
	ValidUntil string  `json:"valid_until,omitempty"`
	Source     string  `json:"source"` // project | global
	Expired    bool    `json:"expired"`
}

// mergedPrices: project entries override global ones with the same item.
func mergedPrices(c *core.Ctx, p *Proj) (map[string]PriceRow, *core.Err) {
	out := map[string]PriceRow{}
	now := c.Env.Now()
	add := func(pb *Pricebook, src string) {
		for _, it := range pb.Items {
			r := PriceRow{Item: it.Item, Unit: it.Unit, Price: it.Price, Supplier: it.Supplier, ValidUntil: it.ValidUntil, Source: src}
			if t, err := time.Parse("2006-01-02", it.ValidUntil); err == nil && now.After(t.Add(24*time.Hour)) {
				r.Expired = true
			}
			out[it.Item] = r
		}
	}
	g, e := loadPricebook(globalPricebookPath(c.Env))
	if e != nil {
		return nil, e
	}
	add(g, "global")
	if p != nil {
		pb, e := loadPricebook(p.Path("pricebook.yaml"))
		if e != nil {
			return nil, e
		}
		add(pb, "project")
	}
	return out, nil
}

type PriceLsOut struct {
	Prices []PriceRow `json:"prices"`
	Count  int        `json:"count"`
}
type PriceSetOut struct {
	Item  string  `json:"item"`
	Price float64 `json:"price"`
	Old   float64 `json:"old_price"`
	File  string  `json:"file"`
}

// ---------- takeoff ----------

type TakeoffOut struct {
	Takeoff
	File string `json:"file"`
}

func computeTakeoff(c *core.Ctx, p *Proj) (*Takeoff, *core.Err) {
	m, ps, e := loadPieces(p)
	if e != nil {
		return nil, e
	}
	tk := &Takeoff{Schema: SchemaVersion, Created: c.Env.Now().UTC().Format(time.RFC3339), ModelSHA: p.modelSHA(), Pieces: len(ps), Lines: []TakeoffLine{}}
	if revs := p.revDirs(filepath.Join("01-design", "build")); len(revs) > 0 {
		tk.ModelRev = revs[len(revs)-1]
	}
	_, tot := pieceRows(m, ps, "")
	for _, t := range tot {
		mt := m.Materials[t.Material]
		switch mt.Kind {
		case "sheet":
			r, e := nestMaterial(m, ps, t.Material, nil, 4)
			if e != nil {
				return nil, e
			}
			if len(r.Unplaceable) > 0 {
				return nil, core.Ef("INVALID_DATA", "run `ce model verify`", "parts %s do not fit a %s sheet", strings.Join(r.Unplaceable, ", "), t.Material)
			}
			tk.Lines = append(tk.Lines, TakeoffLine{Item: mt.Item, Desc: t.Material + " sheets", Qty: float64(len(r.Sheets)), Unit: "sheet",
				Basis: fmt.Sprintf("%d pieces nested on %.0fx%.0f sheets, 4 mm kerf, %.1f%% used", t.Pieces, r.SheetL, r.SheetW, r.Utilization)})
			tk.AreaM2 += t.AreaM2
		case "linear":
			unit := firstNonEmpty(mt.Unit, "m")
			tk.Lines = append(tk.Lines, TakeoffLine{Item: mt.Item, Desc: t.Material + " (net length)", Qty: round2(t.LengthM), Unit: unit, Basis: fmt.Sprintf("%d pieces, longest dimension of each", t.Pieces)})
		case "solid":
			tk.Lines = append(tk.Lines, TakeoffLine{Item: mt.Item, Desc: t.Material + " (net volume)", Qty: math.Round(t.VolumeM3*10000) / 10000, Unit: "m3", Basis: fmt.Sprintf("%d pieces", t.Pieces)})
		}
	}
	for _, h := range m.Hardware {
		tk.Lines = append(tk.Lines, TakeoffLine{Item: h.Item, Desc: firstNonEmpty(h.Desc, h.Item), Qty: h.Qty, Unit: firstNonEmpty(h.Unit, "pc"), Basis: "hardware list in model.yaml"})
	}
	tk.AreaM2 = round2(tk.AreaM2)
	return tk, nil
}

// ---------- cost ----------

type CostOut struct {
	Cost
	File     string   `json:"file"`
	Warnings []string `json:"warnings"`
}

type CostCompareRow struct {
	Scenario string  `json:"scenario"`
	Cost     float64 `json:"cost"`
	Price    float64 `json:"price"`
	Margin   float64 `json:"margin"`
	Delta    float64 `json:"price_delta_vs_first"`
}
type CostCompareOut struct {
	Scenarios  []CostCompareRow              `json:"scenarios"`
	Categories map[string]map[string]float64 `json:"categories"`
}

func scenarioMod(p *Proj, name string) (ScenarioMod, *core.Err) {
	if m, ok := p.P.Scenarios[name]; ok {
		return m, nil
	}
	m, ok := DefaultScenarios[name]
	if !ok {
		return m, core.Ef("NOT_FOUND", "use base|lean|premium or define scenarios."+name+" in project.yaml", "unknown scenario %q", name)
	}
	if name == "base" && p.P.Estimates.Contingency > 0 {
		m.Contingency = p.P.Estimates.Contingency
	}
	return m, nil
}

func computeCost(c *core.Ctx, p *Proj, scenario string, margin, hours, rate float64) (*Cost, []string, *core.Err) {
	mod, e := scenarioMod(p, scenario)
	if e != nil {
		return nil, nil, e
	}
	var tk Takeoff
	if err := readJSON(p.Path("cost", "takeoff.json"), &tk); err != nil {
		return nil, nil, &core.Err{Code: "NOT_FOUND", Reason: "no takeoff yet", Fix: "run `ce takeoff` first"}
	}
	if tk.ModelSHA != p.modelSHA() {
		return nil, nil, &core.Err{Code: "STALE_INPUT", Reason: "the model changed since the takeoff", Fix: "run `ce takeoff` again"}
	}
	prices, e := mergedPrices(c, p)
	if e != nil {
		return nil, nil, e
	}
	if margin < 0 {
		margin = p.P.Margin.Default
	}
	if margin >= 0.9 {
		return nil, nil, core.Usage("--margin must be below 0.9")
	}
	if p.P.Margin.Min > 0 && margin < p.P.Margin.Min {
		return nil, nil, core.Ef("BELOW_MIN_MARGIN", fmt.Sprintf("pick a margin of at least %.2f or lower margin.min in project.yaml", p.P.Margin.Min), "margin %.2f is below the project minimum %.2f", margin, p.P.Margin.Min)
	}
	cost := &Cost{Schema: SchemaVersion, Scenario: scenario, Created: c.Env.Now().UTC().Format(time.RFC3339), Margin: margin, ModelRev: tk.ModelRev,
		Subtotals: map[string]float64{}, Lines: []CostLine{}, Assumptions: []string{}}
	var missing, warn []string
	for _, l := range tk.Lines {
		pr, ok := prices[l.Item]
		if !ok {
			missing = append(missing, l.Item)
			continue
		}
		if pr.Unit != l.Unit {
			return nil, nil, core.Ef("UNIT_MISMATCH", fmt.Sprintf("fix the price book: `ce price set %s <price per %s>`", l.Item, l.Unit), "takeoff counts %s in %s but the price book prices it per %s", l.Item, l.Unit, pr.Unit)
		}
		if pr.Expired {
			warn = append(warn, fmt.Sprintf("price of %s expired on %s (%s)", l.Item, pr.ValidUntil, pr.Supplier))
		}
		up := round2(pr.Price * mod.Materials)
		amt := round2(l.Qty * up)
		cost.Lines = append(cost.Lines, CostLine{Category: "materials", Item: l.Item, Desc: l.Desc, Qty: l.Qty, Unit: l.Unit, UnitPrice: up, Amount: amt, Supplier: pr.Supplier})
		cost.Subtotals["materials"] += amt
	}
	if len(missing) > 0 {
		sort.Strings(missing)
		return nil, nil, &core.Err{Code: "PRICE_MISSING", Reason: "no price for: " + strings.Join(missing, ", "), Fix: "ce price set " + missing[0] + " <price> [--supplier S] [--valid-until D]", Detail: missing}
	}
	if hours <= 0 {
		hours = p.P.Estimates.LabourHours
	}
	if hours <= 0 {
		return nil, nil, &core.Err{Code: "HOURS_MISSING", Reason: "no labour hours: neither --hours nor estimates.labour_hours", Fix: "ce project set estimates.labour_hours <n>   or   ce cost --hours <n>"}
	}
	if rate <= 0 {
		rate = p.P.Rates.Labour
	}
	if rate <= 0 {
		return nil, nil, &core.Err{Code: "RATE_MISSING", Reason: "no labour rate", Fix: "ce project set rates.labour <eur/h>"}
	}
	hours = round2(hours * mod.Hours)
	cost.Lines = append(cost.Lines, CostLine{Category: "labour", Item: "labour", Desc: "Workshop and installation labour", Qty: hours, Unit: "h", UnitPrice: rate, Amount: round2(hours * rate)})
	cost.Subtotals["labour"] = round2(hours * rate)
	for _, s := range p.P.Estimates.Subcontract {
		cost.Lines = append(cost.Lines, CostLine{Category: "subcontract", Item: "subcontract", Desc: s.Name, Qty: 1, Unit: "lot", UnitPrice: s.Amount, Amount: s.Amount})
		cost.Subtotals["subcontract"] += s.Amount
	}
	if t := p.P.Estimates.Transport; t > 0 {
		cost.Lines = append(cost.Lines, CostLine{Category: "transport", Item: "transport", Desc: "Transport", Qty: 1, Unit: "lot", UnitPrice: t, Amount: t})
		cost.Subtotals["transport"] = t
	}
	base := 0.0
	for _, v := range cost.Subtotals {
		base += v
	}
	if mod.Contingency > 0 {
		amt := round2(base * mod.Contingency)
		cost.Lines = append(cost.Lines, CostLine{Category: "contingency", Item: "contingency", Desc: fmt.Sprintf("Contingency %.0f%%", mod.Contingency*100), Qty: 1, Unit: "lot", UnitPrice: amt, Amount: amt})
		cost.Subtotals["contingency"] = amt
	}
	for k, v := range cost.Subtotals {
		cost.Subtotals[k] = round2(v)
		cost.Cost += v
	}
	cost.Cost = round2(cost.Cost)
	cost.Price = round2(cost.Cost / (1 - margin))
	cost.MarginAmt = round2(cost.Price - cost.Cost)
	cost.Markup = math.Round(cost.Price/cost.Cost*10000) / 10000
	cost.Assumptions = append(cost.Assumptions,
		fmt.Sprintf("scenario %s: materials x%.2f, labour hours x%.2f, contingency %.0f%% (policy defaults; override under scenarios: in project.yaml)", scenario, mod.Materials, mod.Hours, mod.Contingency*100),
		fmt.Sprintf("margin %.0f%% of the price (price = cost / (1 - margin))", margin*100),
		fmt.Sprintf("labour %.1f h at %.2f EUR/h", hours, rate),
		"sheet quantities come from the nesting in `ce takeoff` (full sheets, no offcut reuse)",
		"prices exclude VAT")
	return cost, warn, nil
}

type ActualsAddOut struct {
	Amount  float64 `json:"amount"`
	Cat     string  `json:"cat"`
	Total   float64 `json:"total_actual_cost"`
	Entry   int     `json:"entries"`
	Invoice string  `json:"invoice,omitempty"`
}

type ProfitRow struct {
	Slug       string             `json:"slug"`
	Status     string             `json:"status"`
	OfferExcl  float64            `json:"offer_excl_vat"`
	Budget     float64            `json:"budget_cost"`
	Actual     float64            `json:"actual_cost"`
	ByCat      map[string]float64 `json:"actual_by_category"`
	BudgetCat  map[string]float64 `json:"budget_by_category"`
	Variance   float64            `json:"budget_minus_actual"`
	PlannedPct float64            `json:"planned_margin_pct"`
	RealPct    float64            `json:"realised_margin_pct"`
}
type ProfitOut struct {
	Projects []ProfitRow `json:"projects"`
	Count    int         `json:"count"`
	Note     string      `json:"note"`
}

func profitRow(p *Proj) ProfitRow {
	m := p.money()
	r := ProfitRow{Slug: p.Slug, Status: p.P.Status, OfferExcl: m.OfferExcl, Budget: m.BudgetCost, Actual: m.ActualCost, ByCat: map[string]float64{}, BudgetCat: map[string]float64{}}
	acts, _ := p.actuals()
	for _, a := range acts {
		r.ByCat[a.Cat] = round2(r.ByCat[a.Cat] + a.Amount)
	}
	var c Cost
	if readJSON(p.Path("cost", "base.json"), &c) == nil {
		for k, v := range c.Subtotals {
			r.BudgetCat[k] = v
		}
	}
	r.Variance = round2(r.Budget - r.Actual)
	r.PlannedPct, r.RealPct = m.PlannedMargin, m.Realised
	return r
}

var catRe = regexp.MustCompile(`^(materials|labour|subcontract|transport|contingency|other)$`)

func costCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"takeoff"}, Tier: core.W, Summary: "Quantities from the model: sheets (nested), lengths, volumes and hardware, written to cost/takeoff.json", Out: TakeoffOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("cost", "takeoff.json")}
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
				tk, e := computeTakeoff(c, p)
				if e != nil {
					return nil, e
				}
				return tk, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				tk, e := computeTakeoff(c, p)
				if e != nil {
					return nil, e
				}
				f := p.Path("cost", "takeoff.json")
				if err := writeJSON(f, tk); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("takeoff: %d lines", len(tk.Lines)))
				return TakeoffOut{Takeoff: *tk, File: f}, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"ce cost"} },
		},
		{
			Path: []string{"price", "ls"}, Tier: core.R, Summary: "Price book (project entries override the global one)",
			Flags: []core.FlagSpec{{Name: "item", Type: "string", Desc: "regular expression on the item"}}, Out: PriceLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, _ := project(c)
				mp, e := mergedPrices(c, p)
				if e != nil {
					return nil, e
				}
				re, e := compileRe(c.Str("item"))
				if e != nil {
					return nil, e
				}
				out := PriceLsOut{Prices: []PriceRow{}}
				for _, k := range sortedKeys(mp) {
					if re == nil || re.MatchString(k) {
						out.Prices = append(out.Prices, mp[k])
					}
				}
				out.Count = len(out.Prices)
				return out, nil
			},
		},
		{
			Path: []string{"price", "set"}, Tier: core.W, Summary: "Set a price in the project price book (--global for the shared one)",
			Args:    []core.ArgSpec{{Name: "item", Type: "string", Required: true}, {Name: "price", Type: "string", Required: true, Desc: "EUR per unit"}},
			Flags:   []core.FlagSpec{{Name: "unit", Type: "string", Desc: "unit (required when the item is new)"}, {Name: "supplier", Type: "string"}, {Name: "valid-until", Type: "string", Desc: "YYYY-MM-DD"}, {Name: "global", Type: "bool"}},
			Out:     PriceSetOut{},
			Touches: func(c *core.Ctx) []string { return []string{pbFile(c)} },
			Precond: func(c *core.Ctx) (string, error) { return core.FileSHA(pbFile(c)), nil },
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"item": c.Arg(0), "price": c.Arg(1), "file": pbFile(c)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				var price float64
				if _, err := fmt.Sscanf(c.Arg(1), "%f", &price); err != nil || price < 0 || math.IsInf(price, 0) {
					return nil, core.Usage("price must be a number >= 0")
				}
				if !partIDRe.MatchString(c.Arg(0)) {
					return nil, core.Usage("item must be letters, digits and - _ .")
				}
				if v := c.Str("valid-until"); v != "" {
					if _, err := time.Parse("2006-01-02", v); err != nil {
						return nil, core.Usage("--valid-until must be YYYY-MM-DD")
					}
				}
				f := pbFile(c)
				pb, e := loadPricebook(f)
				if e != nil {
					return nil, e
				}
				pb.Schema = SchemaVersion
				out := PriceSetOut{Item: c.Arg(0), Price: price, File: f}
				found := false
				for i := range pb.Items {
					if pb.Items[i].Item == c.Arg(0) {
						out.Old = pb.Items[i].Price
						pb.Items[i].Price = price
						if c.Str("supplier") != "" {
							pb.Items[i].Supplier = c.Str("supplier")
						}
						if c.Str("valid-until") != "" {
							pb.Items[i].ValidUntil = c.Str("valid-until")
						}
						if c.Str("unit") != "" {
							pb.Items[i].Unit = c.Str("unit")
						}
						found = true
					}
				}
				if !found {
					if c.Str("unit") == "" {
						return nil, core.Ef("USAGE", "add --unit sheet|m|m3|pc|h", "%s is a new item: --unit is required", c.Arg(0))
					}
					pb.Items = append(pb.Items, PriceEntry{Item: c.Arg(0), Unit: c.Str("unit"), Price: price, Supplier: c.Str("supplier"), ValidUntil: c.Str("valid-until")})
				}
				sort.Slice(pb.Items, func(i, j int) bool { return pb.Items[i].Item < pb.Items[j].Item })
				if err := writeYAML(f, pb); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				return out, nil
			},
		},
		{
			Path: []string{"cost"}, Tier: core.W, Summary: "Materials, labour, subcontract, transport and contingency -> cost, price and margin for a scenario",
			Flags: []core.FlagSpec{
				{Name: "scenario", Type: "string", Default: "base", Desc: "base|lean|premium or one defined in project.yaml"},
				{Name: "margin", Type: "float", Desc: "share of the price, default from project.yaml (0.30)", Default: "-1"},
				{Name: "hours", Type: "float", Desc: "labour hours (default estimates.labour_hours)"},
				{Name: "rate", Type: "float", Desc: "labour EUR/h (default rates.labour)"},
			},
			Out: CostOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("cost", c.Str("scenario")+".json")}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(p.Path("cost", "takeoff.json")) + core.FileSHA(p.Path("project.yaml")), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				co, warn, e := computeCost(c, p, c.Str("scenario"), c.Float("margin"), c.Float("hours"), c.Float("rate"))
				if e != nil {
					return nil, e
				}
				return map[string]any{"cost": co.Cost, "price": co.Price, "margin": co.Margin, "warnings": warn}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				if !regexp.MustCompile(`^[a-z0-9-]{1,30}$`).MatchString(c.Str("scenario")) {
					return nil, core.Usage("bad scenario name")
				}
				co, warn, e := computeCost(c, p, c.Str("scenario"), c.Float("margin"), c.Float("hours"), c.Float("rate"))
				if e != nil {
					return nil, e
				}
				f := p.Path("cost", c.Str("scenario")+".json")
				if err := writeJSON(f, co); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("cost %s: cost %.2f price %.2f", co.Scenario, co.Cost, co.Price))
				return CostOut{Cost: *co, File: f, Warnings: nonNilS(warn)}, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"ce offer build"} },
		},
		{
			Path: []string{"cost", "compare"}, Tier: core.R, Summary: "Side-by-side totals and categories of cost scenarios",
			Flags: []core.FlagSpec{{Name: "scenario", Type: "list", Desc: "A,B[,C]"}}, Out: CostCompareOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				sc := c.List("scenario")
				if len(sc) < 2 {
					return nil, core.Usage("give at least two scenarios: --scenario base,lean")
				}
				out := CostCompareOut{Scenarios: []CostCompareRow{}, Categories: map[string]map[string]float64{}}
				first := 0.0
				for i, s := range sc {
					var co Cost
					if err := readJSON(p.Path("cost", s+".json"), &co); err != nil {
						return nil, core.Ef("NOT_FOUND", "run `ce cost --scenario "+s+"`", "no cost file for scenario %q", s)
					}
					if i == 0 {
						first = co.Price
					}
					out.Scenarios = append(out.Scenarios, CostCompareRow{Scenario: s, Cost: co.Cost, Price: co.Price, Margin: co.Margin, Delta: round2(co.Price - first)})
					for k, v := range co.Subtotals {
						if out.Categories[k] == nil {
							out.Categories[k] = map[string]float64{}
						}
						out.Categories[k][s] = v
					}
				}
				return out, nil
			},
		},
		{
			Path: []string{"actuals", "add"}, Tier: core.W, Summary: "Record an actual cost (appended to actuals.jsonl; the invoice file is copied into the project)",
			Args:  []core.ArgSpec{{Name: "amount", Type: "string", Required: true, Desc: "EUR excl. VAT"}},
			Flags: []core.FlagSpec{{Name: "cat", Type: "string", Desc: "materials|labour|subcontract|transport|contingency|other"}, {Name: "supplier", Type: "string"}, {Name: "invoice", Type: "path"}},
			Out:   ActualsAddOut{},
			Touches: func(c *core.Ctx) []string {
				if p, e := project(c); e == nil {
					return []string{p.Path("actuals.jsonl")}
				}
				return nil
			},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := project(c)
				if e != nil {
					return "", e
				}
				return core.FileSHA(p.Path("actuals.jsonl")), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"amount": c.Arg(0), "cat": c.Str("cat"), "supplier": c.Str("supplier"), "invoice": c.Str("invoice")}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := project(c)
				if e != nil {
					return nil, e
				}
				var amt float64
				if _, err := fmt.Sscanf(c.Arg(0), "%f", &amt); err != nil || math.IsInf(amt, 0) || math.IsNaN(amt) {
					return nil, core.Usage("amount must be a number")
				}
				if !catRe.MatchString(c.Str("cat")) {
					return nil, core.Usage("--cat must be materials|labour|subcontract|transport|contingency|other")
				}
				a := Actual{TS: c.Env.Now().UTC().Format(time.RFC3339), Amount: round2(amt), Cat: c.Str("cat"), Supplier: c.Str("supplier")}
				if inv := c.Str("invoice"); inv != "" {
					src, e := c.Env.ResolveFile(inv)
					if e != nil {
						return nil, e
					}
					in, err := os.Open(src)
					if err != nil {
						return nil, core.NotFound("invoice %s not found", inv)
					}
					defer in.Close()
					b, _ := io.ReadAll(io.LimitReader(in, 50<<20))
					a.SHA = sha(b)
					dst := p.Path("03-procurement", "invoices", a.SHA[:10]+"-"+safeName(filepath.Base(src)))
					_ = os.MkdirAll(filepath.Dir(dst), 0o755)
					if err := os.WriteFile(dst, b, 0o644); err != nil {
						return nil, core.E("IO", err.Error(), "")
					}
					a.Invoice, _ = filepath.Rel(p.Dir, dst)
				}
				line, _ := json.Marshal(a)
				f, err := os.OpenFile(p.Path("actuals.jsonl"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
				if err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				defer f.Close()
				if _, err := f.Write(append(line, '\n')); err != nil {
					return nil, core.E("IO", err.Error(), "")
				}
				acts, total := p.actuals()
				_ = p.journalAdd(c.Env.Now(), fmt.Sprintf("actual %s %.2f %s", a.Cat, a.Amount, a.Supplier))
				return ActualsAddOut{Amount: a.Amount, Cat: a.Cat, Total: total, Entry: len(acts), Invoice: a.Invoice}, nil
			},
		},
		{
			Path: []string{"profit"}, Tier: core.R, Summary: "Budget vs actual cost and realised margin of one project or all",
			Args:  []core.ArgSpec{{Name: "slug", Type: "string"}},
			Flags: []core.FlagSpec{{Name: "all", Type: "bool"}}, Out: ProfitOut{},
			Run: func(c *core.Ctx) (any, error) {
				out := ProfitOut{Projects: []ProfitRow{}, Note: "margins are on price excl. VAT; realised margin needs an offer and at least one actual"}
				if c.Bool("all") {
					rows, root := listProjects(c)
					for _, r := range rows {
						if r.Valid {
							if p, e := loadProjectAt(filepath.Join(root, r.Slug)); e == nil {
								out.Projects = append(out.Projects, profitRow(p))
							}
						}
					}
				} else {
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
					out.Projects = append(out.Projects, profitRow(p))
				}
				out.Count = len(out.Projects)
				return out, nil
			},
		},
	}
}

func pbFile(c *core.Ctx) string {
	if c.Bool("global") {
		return globalPricebookPath(c.Env)
	}
	if p, e := project(c); e == nil {
		return p.Path("pricebook.yaml")
	}
	return globalPricebookPath(c.Env)
}

func compileRe(s string) (*regexp.Regexp, *core.Err) {
	if s == "" {
		return nil, nil
	}
	r, err := regexp.Compile("(?i)" + s)
	if err != nil {
		return nil, core.Usage("bad regular expression %q", s)
	}
	return r, nil
}
