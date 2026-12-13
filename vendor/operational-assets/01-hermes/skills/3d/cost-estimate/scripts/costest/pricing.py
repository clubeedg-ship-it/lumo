"""Price book + specs loading/validation and the Decimal estimate calculation.

Binding rules (nano, 2026-10-18): every rate, waste %, markup % and BTW % comes from nano's files.
A blank cell or missing key is MISSING (exit 2 with the list) -- never zero, never a default.
"""
from __future__ import annotations

import csv
import json
import re
from decimal import Decimal
from pathlib import Path

import jsonschema
import yaml

from .common import QUANTITY_UNITS, D, InputError

PB_FIELDS = ["code", "description", "category", "nen2699", "unit", "material_rate", "labour_rate",
             "equipment_rate", "waste_pct", "supplier", "source", "valid_from", "notes"]
PB_REQUIRED_COLS = ["code", "description", "category", "unit", "material_rate", "labour_rate", "equipment_rate", "waste_pct"]
RATE_FIELDS = ["material_rate", "labour_rate", "equipment_rate", "waste_pct"]
UNITS = {"m2", "m", "un", "h", "day", "lump", "m3", "kg", "week", "month"}
SURFACES = {  # specs surface key -> quantity name
    "floor": "net_floor_area", "ceiling": "ceiling_area", "walls": "net_wall_area", "walls_gross": "gross_wall_area",
    "skirting": "skirting_length", "columns": "column_face_area", "doors": "door_count", "windows": "window_count",
    "stair_edges": "stair_opening_edge_length",
}
MARKUPS = ["contingency_pct", "overhead_pct", "profit_pct", "btw_pct"]
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "references" / "specs.schema.json"


def parse_num(s: str, where: str, problems: list) -> Decimal | None:
    """'1234.56' or Dutch '1.234,56' / '12,5'. Blank -> None (missing). No thousands dots without a comma."""
    s = (s or "").strip().replace("\u20ac", "").replace(" ", "")
    if s == "":
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        problems.append(f"{where}: not a number: {s!r}")
        return None
    v = Decimal(s)
    if v < 0:
        problems.append(f"{where}: negative value {s}")
    return v


def load_pricebook(path: Path) -> dict:
    if not path.exists():
        raise InputError(f"price book not found: {path}", [str(path)])
    meta, rows = {}, []
    with open(path, newline="", encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    body = []
    for ln in lines:
        if ln.startswith("#"):
            m = re.match(r"#\s*([A-Za-z_]+)\s*[:=]\s*(.*)$", ln)
            if m:
                meta[m.group(1).lower()] = m.group(2).strip()
        elif ln.strip():
            body.append(ln)
    if not body:
        raise InputError("price book has no header row", ["add the header: " + ",".join(PB_FIELDS)])
    sample = body[0]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    rd = csv.DictReader(body, delimiter=delim)
    cols = [c.strip() for c in rd.fieldnames or []]
    miss_cols = [c for c in PB_REQUIRED_COLS if c not in cols]
    if miss_cols:
        raise InputError("price book is missing columns", miss_cols)
    problems = []
    if not meta.get("currency"):
        problems.append("price book header line '# currency: EUR' is missing")
    items = {}
    for i, r in enumerate(rd, start=2):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        code = r.get("code", "")
        if not code:
            continue
        if code in items:
            problems.append(f"price book: duplicate code {code}")
        unit = r.get("unit", "")
        if unit not in UNITS:
            problems.append(f"price book {code}: unit '{unit}' not one of {sorted(UNITS)}")
        rec = {k: r.get(k, "") for k in PB_FIELDS}
        rec["_row"] = i
        rec["_problems"] = []
        for fld in RATE_FIELDS:
            rec[fld] = parse_num(r.get(fld, ""), f"price book {code}.{fld}", rec["_problems"])
        items[code] = rec
    if problems:
        raise InputError("price book invalid", problems)
    return {"meta": meta, "items": items, "path": str(path), "delimiter": delim}


def load_specs(path: Path) -> dict:
    if not path.exists():
        raise InputError(f"specs not found: {path}", [str(path)])
    try:
        spec = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise InputError(f"specs YAML parse error: {e}", [str(e)], kind="spec_error") from e
    schema = json.loads(SCHEMA_PATH.read_text())
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(spec or {}), key=lambda e: list(e.path))
    if errs:
        raise InputError("specs.yaml does not match the schema (references/specs.schema.json)",
                         [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errs], kind="spec_error")
    return spec


def compute(qto: dict, pb: dict, spec: dict) -> dict:
    """Return the full estimate (all money as Decimal). Raises InputError listing EVERY missing thing."""
    missing, problems = [], []
    cur_pb = pb["meta"].get("currency", "")
    if spec["currency"] != cur_pb:
        problems.append(f"currency mismatch: specs {spec['currency']} vs price book {cur_pb}")
    rooms = {r["id"]: r for r in qto["rooms"]}
    mk = spec.get("markups") or {}
    for k in MARKUPS:
        if mk.get(k) is None:
            missing.append(f"markups.{k} (set it in specs.yaml; use 0 explicitly if none)")
    room_specs = dict(spec.get("rooms") or {})
    default = room_specs.pop("*", None)
    excl = set(spec.get("exclude_rooms") or [])
    for rid in room_specs:
        if rid not in rooms:
            problems.append(f"specs.rooms.{rid}: no such room in quantities.json (rooms: {', '.join(rooms)})")
    for rid in excl:
        if rid not in rooms:
            problems.append(f"specs.exclude_rooms: no such room {rid}")
    lines = []

    def item(code, where):
        it = pb["items"].get(code)
        if it is None:
            missing.append(f"{where}: price book has no item '{code}'")
            return None
        for p in it["_problems"]:
            problems.append(p)
        blanks = [f for f in RATE_FIELDS if it[f] is None]
        if blanks:
            missing.append(f"price book {code}: blank {', '.join(blanks)} (enter a value; 0 only if truly none)")
            return None
        return it

    def add_line(it, qty: Decimal, room, qname, surface, trace: dict, factor: Decimal):
        w = it["waste_pct"]
        mat = qty * (Decimal(1) + w / Decimal(100)) * it["material_rate"]
        lab = qty * it["labour_rate"]
        eq = qty * it["equipment_rate"]
        lines.append({"room": room, "surface": surface, "code": it["code"], "description": it["description"],
                      "category": it["category"], "nen2699": it.get("nen2699") or None, "unit": it["unit"],
                      "quantity_name": qname, "quantity": qty, "factor": factor,
                      "waste_pct": w, "material_rate": it["material_rate"], "labour_rate": it["labour_rate"],
                      "equipment_rate": it["equipment_rate"],
                      "unit_rate": (Decimal(1) + w / Decimal(100)) * it["material_rate"] + it["labour_rate"] + it["equipment_rate"],
                      "material": mat, "labour": lab, "equipment": eq, "total": mat + lab + eq,
                      "formula": (f"qty x (1 + waste%) x material + qty x labour + qty x equipment = "
                                  f"{qty} x (1 + {w}/100) x {it['material_rate']} + {qty} x {it['labour_rate']} + "
                                  f"{qty} x {it['equipment_rate']}"),
                      "trace": trace})

    for r in qto["rooms"]:
        rid = r["id"]
        if rid in excl:
            continue
        rs = {}
        if default:
            rs.update(default)
        rs.update(room_specs.get(rid) or {})
        extra = rs.pop("items", []) or []
        entries = []
        for surf, val in rs.items():
            qn = SURFACES[surf]
            vals = val if isinstance(val, list) else [val]
            for v in vals:
                if v is None:
                    continue
                entries.append((surf, qn, v if isinstance(v, str) else v["code"],
                                Decimal(1) if isinstance(v, str) else D(v.get("factor", 1))))
        for e in extra:
            if e["quantity"] not in QUANTITY_UNITS:
                problems.append(f"specs.rooms.{rid}.items: unknown quantity '{e['quantity']}' "
                                f"(known: {', '.join(QUANTITY_UNITS)})")
                continue
            entries.append((None, e["quantity"], e["code"], D(e.get("factor", 1))))
        for surf, qn, code, factor in entries:
            where = f"specs.rooms.{rid}.{surf or 'items'}"
            it = item(code, where)
            qrec = r["quantities"].get(qn)
            if qrec is None or qrec["value"] is None:
                missing.append(f"{where}: quantity {qn} of room {rid} is unknown ({(qrec or {}).get('formula', 'not measured')})")
                continue
            if it is None:
                continue
            if it["unit"] != qrec["unit"]:
                problems.append(f"{where}: item {code} is priced per {it['unit']} but {qn} is in {qrec['unit']}")
                continue
            qty = D(qrec["value"]) * factor
            add_line(it, qty, rid, qn, surf, {"room": rid, "quantity": qn, "value": qrec["value"],
                                              "formula": qrec["formula"], "sources": qrec["sources"]}, factor)
    for i, e in enumerate(spec.get("items") or []):
        where = f"specs.items[{i}]"
        if e.get("room") and e["room"] not in rooms:
            problems.append(f"{where}: no such room {e['room']}")
        it = item(e["code"], where)
        if it is None:
            continue
        if "qty" in e:
            qty = D(e["qty"])
            trace = {"manual_qty": str(e["qty"]), "note": e.get("note")}
            add_line(it, qty, e.get("room"), None, "extra", trace, Decimal(1))
        else:
            src_room = e.get("room")
            qn = e["quantity"]
            if src_room:
                qrec = rooms.get(src_room, {}).get("quantities", {}).get(qn)
            else:
                qrec = qto.get("totals", {}).get(qn)
            if qrec is None or qrec.get("value") is None or qrec.get("unknown_in_rooms"):
                missing.append(f"{where}: quantity {qn} ({src_room or 'total'}) unknown or incomplete")
                continue
            if it["unit"] != qrec["unit"]:
                problems.append(f"{where}: item {e['code']} is priced per {it['unit']} but {qn} is in {qrec['unit']}")
                continue
            factor = D(e.get("factor", 1))
            add_line(it, D(qrec["value"]) * factor, src_room, qn, "extra",
                     {"room": src_room or "TOTAL", "quantity": qn, "value": qrec["value"],
                      "formula": qrec.get("formula"), "sources": qrec.get("sources", [])}, factor)
    if missing or problems:
        missing = list(dict.fromkeys(missing))
        problems = list(dict.fromkeys(problems))
        raise InputError(f"cannot price: {len(missing)} missing, {len(problems)} invalid",
                         missing + problems, kind="missing_prices" if missing else "spec_error")
    direct = sum((ln["total"] for ln in lines), Decimal(0))
    pct = {k: D(mk[k]) for k in MARKUPS}
    cont = direct * pct["contingency_pct"] / 100
    oh = direct * pct["overhead_pct"] / 100
    prof = (direct + cont + oh) * pct["profit_pct"] / 100
    excl_btw = direct + cont + oh + prof
    btw = excl_btw * pct["btw_pct"] / 100
    total = excl_btw + btw

    def group(key):
        g = {}
        for ln in lines:
            k = ln[key] or "(project)"
            g.setdefault(k, {"material": Decimal(0), "labour": Decimal(0), "equipment": Decimal(0), "total": Decimal(0)})
            for f in ("material", "labour", "equipment", "total"):
                g[k][f] += ln[f]
        return g
    return {"lines": lines, "by_category": group("category"), "by_room": group("room"), "by_item": group("code"),
            "by_nen2699": group("nen2699") if any(ln["nen2699"] for ln in lines) else {},
            "markups_pct": pct,
            "totals": {"material": sum((ln["material"] for ln in lines), Decimal(0)),
                       "labour": sum((ln["labour"] for ln in lines), Decimal(0)),
                       "equipment": sum((ln["equipment"] for ln in lines), Decimal(0)),
                       "direct": direct, "contingency": cont, "overhead": oh, "profit": prof,
                       "total_excl_btw": excl_btw, "btw": btw, "total_incl_btw": total},
            "markup_formula": ["contingency = direct x contingency_pct/100",
                               "overhead (AK) = direct x overhead_pct/100",
                               "profit (W&R) = (direct + contingency + overhead) x profit_pct/100",
                               "total_excl_btw = direct + contingency + overhead + profit",
                               "btw = total_excl_btw x btw_pct/100", "total_incl_btw = total_excl_btw + btw"]}
