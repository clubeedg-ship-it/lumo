"""Diff two quantities.json or two estimate.json files (change re-runs)."""
from __future__ import annotations

from decimal import Decimal


def diff_quantities(old: dict, new: dict, tol: float = 1e-4) -> dict:
    o = {r["id"]: r for r in old.get("rooms", [])}
    n = {r["id"]: r for r in new.get("rooms", [])}
    changes = []
    for rid in sorted(set(o) & set(n)):
        for qn in sorted(set(o[rid]["quantities"]) | set(n[rid]["quantities"])):
            a = o[rid]["quantities"].get(qn, {}).get("value")
            b = n[rid]["quantities"].get(qn, {}).get("value")
            if (a is None) != (b is None) or (a is not None and abs(a - b) > tol):
                changes.append({"room": rid, "quantity": qn, "old": a, "new": b,
                                "delta": None if a is None or b is None else round(b - a, 4)})
    return {"rooms_added": sorted(set(n) - set(o)), "rooms_removed": sorted(set(o) - set(n)),
            "changes": changes, "old_source": old.get("source"), "new_source": new.get("source"),
            "changed": bool(changes or set(n) ^ set(o))}


def diff_estimates(old: dict, new: dict) -> dict:
    def key(ln):
        return (ln.get("room") or "", ln["code"], ln.get("quantity_name") or "", ln.get("surface") or "")
    o = {key(x): x for x in old.get("lines", [])}
    n = {key(x): x for x in new.get("lines", [])}
    lines = []
    for k in sorted(set(o) | set(n)):
        a, b = o.get(k), n.get(k)
        qa = Decimal(a["quantity"]) if a else Decimal(0)
        qb = Decimal(b["quantity"]) if b else Decimal(0)
        ta = Decimal(a["total"]) if a else Decimal(0)
        tb = Decimal(b["total"]) if b else Decimal(0)
        if a is None or b is None or qa != qb or ta != tb or a.get("unit_rate") != b.get("unit_rate"):
            lines.append({"room": k[0] or None, "code": k[1], "quantity_name": k[2] or None,
                          "status": "added" if a is None else ("removed" if b is None else "changed"),
                          "quantity_old": str(qa) if a else None, "quantity_new": str(qb) if b else None,
                          "total_old": str(ta) if a else None, "total_new": str(tb) if b else None,
                          "delta": str(tb - ta)})
    to = {k: Decimal(v) for k, v in old.get("totals", {}).items() if v is not None}
    tn = {k: Decimal(v) for k, v in new.get("totals", {}).items() if v is not None}
    tot = {k: {"old": str(to.get(k)) if k in to else None, "new": str(tn.get(k)) if k in tn else None,
               "delta": str(tn.get(k, Decimal(0)) - to.get(k, Decimal(0)))} for k in sorted(set(to) | set(tn))}
    return {"lines": lines, "totals": tot, "changed": bool(lines) or any(v["delta"] not in ("0", "0.00") and
                                                                       Decimal(v["delta"]) != 0 for v in tot.values()),
            "old_generated": old.get("generated"), "new_generated": new.get("generated")}
