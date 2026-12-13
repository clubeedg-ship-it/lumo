---
name: cutting-edge-quote
description: "Write and render a Cutting Edge client quote (offerte) in Otto's standard one-page A4 PDF format: dark header with CE logo, lump-sum Onderdeel/Bedrag table, total excl. btw, Specificaties, Voorwaarden, signature lines. Use for any Cutting Edge offerte/quote/prijsopgave to a client."
version: 1.0.0
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [Cutting Edge, Quotes, Offerte, PDF]
    related_skills: [cost-estimate, supplier-quote-comparison, technical-drawing]
---

# Cutting Edge offerte (standard quote format)

Otto confirmed this is the standard format for Cutting Edge quotes (2026-10-22). Reference: `examples/Offerte-LED-Canopy.pdf`. Render it with `examples/led-canopy.json`; the output matches the original to within 1.5 pt.

This skill only writes and formats the quote. Prices come from the project's own costing (see `cost-estimate`, supplier offers). They are client prices, excl. btw. Never invent amounts. If a number is missing, ask Otto.

## Workflow

1. Gather scope, the agreed price per post, and any open choices (RAL colour, finish) from the project folder (`~/cutting-edge/operations/projects/<slug>/`) or from Otto.
2. Write `<project>/offerte/<slug>.json` using the schema below. Model it on `examples/led-canopy.json`.
3. Render: `unset PYTHONPATH; python3 ~/.hermes/skills/productivity/cutting-edge-quote/scripts/make_offerte.py <json> [--out Offerte-<Name>.pdf]`
   - Uses stdlib only. Chrome is found automatically (Playwright headless shell on the server, Chrome.app on the Mac, or `CHROME_BIN`).
   - Also writes a self-contained `.html` file with fonts and logo embedded.
   - Exits with an error if `total` ≠ sum of items. Warns if the result is more than one page.
4. Check the PDF yourself: one page, correct amounts and total, Dutch correct. Then send it to Otto. Don't send it to the client unless he says so.

## JSON schema

- `title`: short project name. Renders as "Offerte — {title}" (e.g. `LED-canopy`).
- `subtitle`: "{what it is} · {main dimensions} · {key quantity}". Write it in normal case; CSS renders it in uppercase.
- `date` (ISO, default today) and `valid_days` (default 14). The meta line shows "Datum: 2 oktober 2026 · Geldig tot 16 oktober 2026".
- `intro`: two sentences.
- `items[]`: `{name, description, amount}`. Amounts are euros excl. btw.
- `total`: optional check value.
- `specs[]`: list of strings.
- `conditions[]`: list of strings.
- `lang`: `nl` (default) or `en`. Switches title prefix (Offerte/Offer), meta line, column heads, section heads, total label, signature captions, month names and number format (€ 7.799 vs € 7,799). Use `en` when nano asks for an English version.
- `client` (optional): one line under the meta line, "Voor:/Prepared for: Company · Contact · email · phone". Omit when nano wants the client's name off the document.
- Optional overrides: `sender` (default "Cutting Edge · info@cuttingedge.world"), `total_label`, `signature[2]`, `col_item`, `col_amount`.

## House style (follow it, don't redesign)

- **Page:** one A4 page, Dutch, informal-polite "uw". Liberation Sans (Arial metrics). Ink colours #222/#333; secondary text #555/#666. No accent colour.
- **Header:** #333 bar with the white CE mark and wordmark. Title in bold white; key specs below it in small grey uppercase.
- **Meta line:** sender on the left, date and validity on the right. The format has no client name/address block and no quote number unless Otto asks for one.
- **Intro:**
  - Sentence 1 says what the client gets: quantity + object + the defining feature ("Een decoratieve canopy van 72 gebogen aluminium profielen met één doorlopende, dimbare lichtlijn.").
  - Sentence 2 lists design promises separated by semicolons and ends with "compleet geleverd en gemonteerd door één partij."
- **Table `ONDERDEEL | BEDRAG`:**
  - 4–6 lump-sum posts. Each has a short bold name, often in "X & Y" form, and one grey line that describes the benefit to the client.
  - Leave out unit prices, qty × rate, supplier names and margins.
  - Typical order: material/fabrication → finishing → lighting/technical → `Ontwerp & tekening` → `Transport & montage`.
  - Amounts are whole euros, written as `€ 7.799` (dot thousands).
- **Total:** a dark bar reading `Totaal, excl. btw`. Don't add a btw line or an incl. total.
- **SPECIFICATIES:** one line per post, as "Label: fact · fact · fact" (materials, dimensions, counts, finish, light specs such as K/CRI/V/dimming, crew and days).
- **VOORWAARDEN** (two lines):
  1. `50% bij opdracht, 50% bij oplevering · Geldig 14 dagen · <open choice> te bevestigen bij opdracht`
  2. `Niet genoemd is niet inbegrepen; meerwerk alleen na akkoord · <what the client must provide, e.g. Elektrische aansluiting op 230 V ter plaatse door opdrachtgever>`
- **Signature:** two hairlines captioned "Voor akkoord, opdrachtgever — naam, datum, handtekening" and "Cutting Edge".

## Pitfalls

- Keep the intro to 2 lines, item descriptions to 1–2 lines, and spec lines short. Otherwise the page overflows onto a second page.
- The `offer-template.html` in `~/cutting-edge/operations/scripts/templates/` is a different artifact: an interactive, multi-section web estimate ("indicatieve raming"). It is not this quote format.
- In the Hermes terminal, run `unset PYTHONPATH` first so `python3` is the system Python.
- `text-rendering: geometricPrecision` is what makes the text widths match the original. Keep it.

## Files

- `scripts/make_offerte.py`: JSON → HTML → PDF.
- `assets/ce-logo-white.png` and `assets/ce-logo-dark.png`: CE logo with a transparent background.
- `assets/fonts/`: Liberation Sans (SIL OFL licence).
- `examples/led-canopy.json` and `examples/Offerte-LED-Canopy.pdf`: the reference quote.
