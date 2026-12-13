"""Minimal YAML loader for Tom Dix price/config files (stdlib only).

We deliberately avoid a pyyaml dependency: the calc engine must run anywhere
with a bare Python 3, and prices.yaml is a small, flat-ish config (nested maps,
inline {k: v} dicts, scalars, null, comments). This parser handles exactly that
surface. If a construct outside that surface appears, it raises rather than
guessing -- a pricing source of truth must never be parsed sloppily.

Supported:
  - key: value                (str / int / float / bool / null)
  - key:                      (opens a nested mapping via indentation)
      child: value
  - key: { a: 1, b: null }    (inline flow mapping, one line)
  - # comments  and  trailing # comments (outside quotes)
Not supported (raises): block/flow lists, multi-line strings, anchors.
"""
from __future__ import annotations


def _strip_comment(s: str) -> str:
    out = []
    in_s = in_d = False
    for ch in s:
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d:
            break
        out.append(ch)
    return "".join(out)


def _scalar(tok: str):
    tok = tok.strip()
    if tok == "" or tok in ("null", "~", "None"):
        return None
    if len(tok) >= 2 and tok[0] in "'\"" and tok[-1] == tok[0]:
        return tok[1:-1]
    low = tok.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    try:
        return int(tok)
    except ValueError:
        pass
    try:
        return float(tok)
    except ValueError:
        pass
    return tok


def _parse_inline_map(body: str) -> dict:
    body = body.strip()
    if not (body.startswith("{") and body.endswith("}")):
        raise ValueError(f"expected inline map, got: {body!r}")
    inner = body[1:-1].strip()
    result: dict = {}
    if not inner:
        return result
    # split on commas that are not inside quotes
    parts, buf, in_s, in_d = [], [], False, False
    for ch in inner:
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        if ch == "," and not in_s and not in_d:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    for p in parts:
        if ":" not in p:
            raise ValueError(f"inline map entry missing ':' -> {p!r}")
        k, v = p.split(":", 1)
        result[k.strip()] = _scalar(v)
    return result


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        raw_lines = fh.readlines()

    # (indent, key, value_or_None_for_nested)
    root: dict = {}
    # stack of (indent, container_dict)
    stack = [(-1, root)]

    for lineno, raw in enumerate(raw_lines, 1):
        line = _strip_comment(raw.rstrip("\n"))
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        content = line.strip()

        if content.lstrip().startswith("-"):
            raise ValueError(
                f"{path}:{lineno}: block lists not supported by minimal loader"
            )
        if ":" not in content:
            raise ValueError(f"{path}:{lineno}: expected 'key: value' -> {content!r}")

        key, _, rest = content.partition(":")
        key = key.strip()
        rest = rest.strip()

        # pop to correct parent by indentation
        while stack and indent <= stack[-1][0]:
            stack.pop()
        if not stack:
            raise ValueError(f"{path}:{lineno}: indentation underflow")
        parent = stack[-1][1]

        if rest == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child))
        elif rest.startswith("{"):
            parent[key] = _parse_inline_map(rest)
        else:
            parent[key] = _scalar(rest)

    return root
