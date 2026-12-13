package tests

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"oo/core"
)

// customSteps cover commands whose arguments only exist at run time (plan and snapshot ids).
func customSteps(h *H) []step {
	return []step{
		{bin: "oo", args: []string{"offer-rounding-rule"}, run: func(t *testing.T, h *H) {
			// every line of every fixture offer: unit price in cents, amount = round(qty x unit price), totals are sums
			cents := func(v float64) int64 { return int64(math.Round(v * 100)) }
			offers, _ := filepath.Glob(h.path("projects", "demo-wall", "02-offer", "rev-*", "offer.json"))
			if len(offers) < 2 {
				t.Fatalf("expected at least two fixture offers, found %d", len(offers))
			}
			for _, f := range offers {
				b, err := os.ReadFile(f)
				if err != nil {
					t.Fatal(err)
				}
				var o struct {
					Lines []struct {
						Qty       float64 `json:"qty"`
						UnitPrice float64 `json:"unit_price"`
						Amount    float64 `json:"amount"`
					} `json:"lines"`
					Subtotal float64 `json:"subtotal"`
					VATRate  float64 `json:"vat_rate"`
					VAT      float64 `json:"vat"`
					Total    float64 `json:"total"`
				}
				if err := json.Unmarshal(b, &o); err != nil {
					t.Fatal(err)
				}
				html, _ := os.ReadFile(filepath.Join(filepath.Dir(f), "offer.html"))
				var sum int64
				for i, l := range o.Lines {
					if math.Abs(l.UnitPrice*100-math.Round(l.UnitPrice*100)) > 1e-6 {
						t.Errorf("%s line %d: unit price %v is not in whole cents", f, i, l.UnitPrice)
					}
					if l.Qty > 0 {
						if want := cents(l.Qty * float64(cents(l.UnitPrice)) / 100); cents(l.Amount) != want {
							t.Errorf("%s line %d: amount %.2f != qty %v x unit price %.2f (want %.2f)", f, i, l.Amount, l.Qty, l.UnitPrice, float64(want)/100)
						}
					}
					for _, v := range []float64{l.UnitPrice, l.Amount} {
						if !strings.Contains(string(html), fmt.Sprintf(">%.2f<", v)) {
							t.Errorf("%s line %d: html does not show %.2f", f, i, v)
						}
					}
					sum += cents(l.Amount)
				}
				if cents(o.Subtotal) != sum {
					t.Errorf("%s: subtotal %.2f != sum of amounts %.2f", f, o.Subtotal, float64(sum)/100)
				}
				if cents(o.VAT) != cents(float64(sum)/100*o.VATRate) {
					t.Errorf("%s: vat %.2f != round(subtotal x rate)", f, o.VAT)
				}
				if cents(o.Total) != cents(o.Subtotal)+cents(o.VAT) {
					t.Errorf("%s: total %.2f != subtotal + vat", f, o.Total)
				}
			}
		}},
		{bin: "oo", args: []string{"snapshot-restore-flow"}, run: func(t *testing.T, h *H) {
			dir := h.path("snapdir")
			write(t, dir+"/f.txt", "original\n", 0o644)
			s := Data(t, h.Run("oo", "snap", "create", dir, "--label", "before"))
			id := s["snapshot"].(string)
			if err := os.WriteFile(dir+"/f.txt", []byte("changed\n"), 0o644); err != nil {
				t.Fatal(err)
			}
			rd := h.Run("oo", "snap", "diff", id)
			h.record(t, rd, false, false)
			d := Data(t, rd)
			if len(d["changes"].([]any)) != 1 {
				t.Fatalf("snap diff must show the one changed file: %v", d)
			}
			rr := h.Run("oo", "snap", "restore", id)
			h.record(t, rr, false, false)
			r := Data(t, rr)
			if r["undo_snapshot"] == nil && r["snapshot"] == nil {
				t.Logf("restore result: %v", r)
			}
			b, _ := os.ReadFile(dir + "/f.txt")
			if string(b) != "original\n" {
				t.Fatalf("restore did not bring the file back: %q", b)
			}
		}},
		{bin: "oo", args: []string{"approval-denied-flow"}, run: func(t *testing.T, h *H) {
			dry := Data(t, h.Run("oo", "publish", "rm", "demo", "--dry-run"))
			h.record(t, h.Run("oo", "plan", "show", dry["plan"].(string)), false, false)
			h.Appr.yes = false
			defer func() { h.Appr.yes = true }()
			r := h.Run("oo", "plan", "apply", dry["plan"].(string))
			if r.Env.OK || r.Env.Error.Code != "REFUSED" {
				t.Fatalf("a denied plan must not run: %+v", r.Env.Error)
			}
			if b, _ := os.ReadFile(hostFile(h)); !strings.Contains(string(b), "demo.oopuo.nl") {
				t.Fatal("the denied removal ran anyway")
			}
		}},
		{bin: "oo", args: []string{"stale-plan-flow"}, run: func(t *testing.T, h *H) {
			write(t, h.path("stale", "a"), "1", 0o644)
			dry := Data(t, h.Run("oo", "host", "copy", h.path("stale")+"/", h.path("stale-dst")+"/", "--delete", "--dry-run"))
			write(t, h.path("stale", "b"), "2", 0o644) // the world changes after the plan
			r := h.Run("oo", "plan", "apply", dry["plan"].(string))
			if r.Env.OK || r.Env.Error.Code != "STALE_PLAN" {
				t.Fatalf("a stale plan must be refused: ok=%v %+v", r.Env.OK, r.Env.Error)
			}
		}},
		{bin: "oo", args: []string{"mail-send-flow"}, run: func(t *testing.T, h *H) {
			d := Data(t, h.Run("oo", "mail", "draft", "--to", "x@y.test", "--account", "me@x.test", "--subject", "Hi", "--body", h.path("sample.txt")))
			// full gate: dry-run plan, direct run exits 4, apply as approver; records the oo mail send golden
			h.record(t, h.gate(t, step{bin: "oo", args: []string{"mail", "send", d["draft"].(string)}, gate: true}), true, false)
			if !logHas(h, "mailgate send") {
				t.Fatal("approved send did not reach mailgate")
			}
		}},
	}
}

var _ = core.Version
