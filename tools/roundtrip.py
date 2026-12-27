"""Check the codecs: random valid values of every schema type, from both revisions and the events extension, must survive
decode + encode.

    blood build --dev mcp.roundtrip.main -o build/roundtrip && python3 -I tools/roundtrip.py build/roundtrip [seed]
"""

import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "examples/roundtrip.blood").read_text()
TEXT = ["", "x", "héllo", 'quote " \\ \n', "日本", "a" * 40, "\u2028🙂"]


class Soft:
    """A value whose field may be missing afterwards: `null` or `[]` where that means omitted, or an unknown field."""

    def __init__(self, value: object) -> None:
        self.value = value


class Many(list):
    """A list of one that may come back as its element."""


def make(r: random.Random, o: dict, defs: dict, depth: int = 0) -> object:
    if "$ref" in o:
        return make(r, defs[o["$ref"].rsplit("/", 1)[1]], defs, depth + 1)
    if "const" in o:
        return o["const"]
    if "enum" in o:
        return r.choice(o["enum"])
    if "anyOf" in o:
        v = make(r, r.choice(o["anyOf"]), defs, depth)
        return Many(v) if isinstance(v, list) and len(v) == 1 and "$ref" in o["anyOf"][0] else v
    if "allOf" in o:
        out: dict = {}
        for part in o["allOf"]:
            out |= make(r, part, defs, depth)
        return out
    t = o.get("type")
    if isinstance(t, list):
        t = r.choice(t)
    if t == "object":
        res = {}
        for k, p in o.get("properties", {}).items():
            need = k in o.get("required", [])
            if need or r.random() < max(0.15, 0.7 - depth * 0.12):
                v = make(r, p, defs, depth + 1)
                res[k] = Soft(v) if not need and (v == [] or (v is None and (k == "_meta" or p.get("type") == ["null", "string"]))) else v
        if "properties" in o and r.random() < 0.2 and not o.get("additionalProperties"):
            res["zzUnknown"] = Soft({"a": [1, {"b": None}]})
        extra = o.get("additionalProperties")
        if isinstance(extra, dict):
            # Results are open, but the types keep only the fields the schema names.
            keep = (lambda v: Soft(v)) if "properties" in o and "_meta" in o["properties"] else (lambda v: v)
            res |= {f"k{i}": keep(make(r, extra, defs, depth + 1)) for i in range(r.randrange(3))}
        return res
    match t:
        case "string":
            return r.choice(TEXT)
        case "integer":
            return r.choice([-(2**53), -1, 0, 2**53])
        case "number":
            return r.choice([0.5, 1.25, -3.5, 7, 1e21])
        case "boolean":
            return r.random() < 0.5
        case "array":
            return [make(r, o["items"], defs, depth + 1) for _ in range(r.randrange(3))]
        case "null":
            return None
    return r.choice([1, "any", {"deep": [True]}, [1], None])


def same(want: object, got: object) -> bool:
    if isinstance(want, Soft):
        return same(want.value, got)
    if isinstance(want, Many) and not isinstance(got, list):
        return same(want[0], got)
    if isinstance(want, dict) and isinstance(got, dict):
        # `mode` may be omitted for its default, and is always written.
        # So are the parameters of `roots/list`.
        extra = {k for k in got.keys() - want.keys() if (k, got[k]) not in (("mode", "form"), ("params", {}))}
        return not extra and all(same(v, got[k]) if k in got else isinstance(v, Soft) for k, v in want.items())
    if isinstance(want, list) and isinstance(got, list):
        return len(want) == len(got) and all(map(same, want, got))
    return want == got and isinstance(want, bool) == isinstance(got, bool)


def unique(pairs: list[tuple[str, object]]) -> dict:
    assert len({k for k, _ in pairs}) == len(pairs), f"repeated key in {pairs}"
    return dict(pairs)


def dump(value: object, **options: bool) -> str:
    return json.dumps(value, default=lambda soft: soft.value, **options)


def main() -> int:
    r = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    cases = []
    for revision in ("2025-11-25", "2026-07-28", "events"):
        defs = json.loads((ROOT / f"schema/{revision}.json").read_text())["$defs"]
        cases += [(n, make(r, d, defs), revision) for n, d in defs.items() if f'"{n}" => again' in SOURCE and n != "ResourceContents" for _ in range(40)]
    text = "".join(f"{n}\t{dump(v, ensure_ascii=r.random() < 0.5)}\n" for n, v, _ in cases)
    run = subprocess.run([sys.argv[1]], input=text.encode(), capture_output=True, check=True)
    lines = run.stdout.decode().split("\n")[:-1]
    assert len(lines) == len(cases), (len(lines), len(cases))
    bad: dict[str, list[str]] = {}
    for (n, want, revision), line in zip(cases, lines, strict=True):
        if line.startswith("error:") or not same(want, json.loads(line, object_pairs_hook=unique)):
            bad.setdefault(f"{n} ({revision})", []).append(f"  in  {dump(want)[:500]}\n  out {line[:500]}")
    for n, rows in list(bad.items())[:12]:
        print(f"{n}: {len(rows)} of 40\n{rows[0]}")
    print(f"{len({n for n, *_ in cases})} types, {len(cases)} values, {sum(map(len, bad.values()))} wrong in {len(bad)} types")
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
