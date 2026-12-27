"""Generate `schema.blood` (types and codecs), `methods.blood` (the methods of each side) and
`examples/roundtrip.blood` (codec check) from the schemas of MCP and its events extension.

    python3 -I tools/generate.py [--check]

The stateful revision (2025-11-25) and the stateless one (2026-07-28) become one set of types. A
field that only one of them has, or requires, is optional.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALUE = "std.json.Value"
BAD = "std.json.Bad"
OLD, NEW = (json.loads((ROOT / f"schema/{v}.json").read_text())["$defs"] for v in ("2025-11-25", "2026-07-28"))
EVENTS = json.loads((ROOT / "schema/events.json").read_text())["$defs"]

ALIAS = {
    "RequestId": "jsonrpc.Id",
    "ProgressToken": "jsonrpc.Id",
    "Cursor": "str",
    "ResultType": "str",
    "InputResponse": VALUE,  # what it is depends on the request with the same key
    "InputRequests": "std.Map<str, InputRequest>",
    "InputResponses": f"std.Map<str, {VALUE}>",
    "EnumSchema": "PrimitiveSchemaDefinition",
    "EventCursor": "str",
    "GetTaskPayloadResult": VALUE,  # the result of the request the task is for
    # An older spelling of the untitled enum, told apart only by its optional `enumNames`.
    "LegacyTitledEnumSchema": "UntitledSingleSelectEnumSchema",
}
JSON_TYPES = {"JSONObject", "JSONValue", "JSONArray"}
# Mixins and unions nothing refers to; envelopes come from the `jsonrpc` package.
SKIP = {"BaseMetadata", "Icons", "ResourceContents", "ResourceRequestParams", "PaginatedResult", "CacheableResult", "Error",
        "SingleSelectEnumSchema", "MultiSelectEnumSchema", "TaskAugmentedRequestParams", "InputResponseRequestParams", "Request",
        "Notification", "Result", "ClientResult", "ServerResult"}
ENUM_NAMES = {"cacheScope": "CacheScope", "includeContext": "IncludeContext", "action": "ElicitAction"}
KEYWORDS = set(
    "as break const continue copy default defer else enum errdefer extern fail fails false fn for fork from "
    "if impl in is layer let linear loop match move mut namespace needs priv provide pub race recur region "
    "requires return scope self service struct test trait true try type unsafe view where while with".split()
)


def snake(s: str) -> str:
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s.lstrip("_$")).replace("-", "_").lower()


def pascal(s: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[_\-/.$ ]+", s) if p)


def ident(s: str) -> str:
    s = snake(s)
    return f"r#{s}" if s in KEYWORDS else s


def q(s: str) -> str:
    return json.dumps(s).replace("$", "$$")


def doc(text: str | None, indent: str = "") -> str:
    if not text:
        return ""
    first = re.sub(r"\{@link (\S+?)(?: \|? ?([^}]*))?\}", lambda m: m[2] or m[1], text.strip().split("\n\n")[0].replace("\n", " "))
    return f"{indent}/// {first}\n"


# --- One set of definitions ---------------------------------------------------------------------

def flat(d: dict, defs: dict) -> dict:
    """Resolves an `allOf` of objects into one object."""
    if "allOf" not in d:
        return d
    out = {"type": "object", "properties": {}, "required": [], "description": d.get("description", "")}
    for part in d["allOf"]:
        part = flat(defs[part["$ref"].rsplit("/", 1)[1]] if "$ref" in part else part, defs)
        out["properties"] |= part.get("properties", {})
        out["required"] += part.get("required", [])
    return out


def merged() -> dict:
    out = {}
    TASKS = tasks_extension()
    for name in [*NEW, *(n for n in OLD if n not in NEW)]:
        new, old = NEW.get(name), OLD.get(name)
        d = flat(new, NEW) if new else flat(old, OLD)
        if new and old and "properties" in d and "properties" in (o := flat(old, OLD)):
            required = set(d.get("required", [])) & set(o.get("required", []))
            d = d | {"properties": {k: join(v, o["properties"].get(k)) for k, v in d["properties"].items()}
                     | {k: v for k, v in o["properties"].items() if k not in d["properties"]},
                     "required": sorted(required)}
        out[name] = d
    # The tasks extension (io.modelcontextprotocol/tasks) adds this to subscriptions.
    out["SubscriptionFilter"]["properties"]["taskIds"] = {"type": "array", "items": {"type": "string"},
        "description": "The tasks to hear about (extension `io.modelcontextprotocol/tasks`)."}
    out |= TASKS | events_extension()
    legacy = out["LegacyTitledEnumSchema"]["properties"]["enumNames"]
    out["UntitledSingleSelectEnumSchema"]["properties"]["enumNames"] = legacy
    return out


def tasks_extension() -> dict:
    """The types of `io.modelcontextprotocol/tasks`, released only as TypeScript."""
    text = {"type": "string"}
    task = {
        "taskId": text, "status": {"$ref": "#/$defs/TaskStatus"}, "statusMessage": text | {"description": "What the task is doing, for people."},
        "createdAt": text | {"description": "ISO 8601."}, "lastUpdatedAt": text | {"description": "ISO 8601."},
        "ttlMs": {"type": ["integer", "null"], "description": "How long after its creation the server keeps the task, or `null` for no limit."},
        "pollIntervalMs": {"type": "integer", "description": "How long to wait between two `tasks/get`."},
    }
    required = ["taskId", "status", "createdAt", "lastUpdatedAt", "ttlMs"]
    requests = {"$ref": "#/$defs/InputRequests"}
    params = {"_meta": {"$ref": "#/$defs/RequestMetaObject"}, "taskId": text, "inputResponses": {"$ref": "#/$defs/InputResponses"}}
    return {
        "TaskHandle": {"type": "object", "description": "What a server answers instead of a result when the request goes on as a task (extension `io.modelcontextprotocol/tasks`).",
                       "properties": {"resultType": {"const": "task", "type": "string"}, "_meta": {"$ref": "#/$defs/ResultMetaObject"}} | task, "required": ["resultType", *required]},
        "DetailedTask": {"type": "object", "description": "A task with what belongs to its status; the answer to `tasks/get` in the extension `io.modelcontextprotocol/tasks`.",
                         "properties": {"_meta": {"$ref": "#/$defs/ResultMetaObject"}} | task | {
                             "inputRequests": requests | {"description": "For `input_required`."},
                             "result": {"type": "object", "description": "For `completed`: the result of the original request."},
                             "error": {"type": "object", "description": "For `failed`: the JSON-RPC error."}},
                         "required": required},
        "UpdateTaskRequest": {"type": "object", "properties": {"method": {"const": "tasks/update", "type": "string"},
                              "params": {"type": "object", "properties": params, "required": ["taskId", "inputResponses"]}}, "required": ["method", "params"]},
    }


def events_extension() -> dict:
    """The types of `io.modelcontextprotocol/events`, as far as polling needs them."""
    out = {n: EVENTS[n] for n in ("EventDeliveryMode", "EventType", "EventOccurrence", "ListEventsRequest", "ListEventsResult",
                                  "PollEventsRequestParams", "PollEventsRequest", "PollEventsResult")}
    for name, d in out.items():
        if "properties" in d:
            # The library adds these to what it sends.
            required = [k for k in d.get("required", []) if k not in ("_meta", "resultType")]
            out[name] = d | {"required": required, "properties": {
                k: EVENTS["EventCursor"] | p if p.get("$ref") == "#/$defs/EventCursor" else p for k, p in d["properties"].items()}}
    return out


def join(new: dict, old: dict | None) -> dict:
    """An inline object keeps the older fields the newer revision dropped, such as `roots.listChanged`."""
    if old and "properties" in new and "properties" in old and not new.get("additionalProperties") and not old.get("additionalProperties"):
        required = set(new.get("required", [])) & set(old.get("required", []))
        return new | {"properties": old["properties"] | new["properties"], "required": sorted(required)}
    return new


DEFS = merged()
EXTRA = {}  # objects and enums written inline in the schema, given a name


def skipped(name: str) -> bool:
    return (
        name in SKIP or name in ALIAS or name in JSON_TYPES or name.endswith(("MetaObject", "ResultResponse"))
        or name.startswith("JSONRPC") or (name.endswith(("Request", "Notification")) and name != "InputRequest")
        or (name.endswith("Error") and name != "Error")
    )


def named(name: str) -> str:
    if name in JSON_TYPES or name.endswith("MetaObject"):
        return VALUE
    return ALIAS.get(name, name)


def base_type(p: dict, owner: str, key: str) -> str:
    if "$ref" in p:
        return named(p["$ref"].rsplit("/", 1)[1])
    if "anyOf" in p:
        refs = {v["$ref"].rsplit("/", 1)[1] for v in p["anyOf"] if "$ref" in v}
        for union in ("ContentBlock", "SamplingMessageContentBlock"):
            if refs == {v["$ref"].rsplit("/", 1)[1] for v in DEFS[union]["anyOf"]}:
                return union
        if refs == {"TextResourceContents", "BlobResourceContents"}:
            EXTRA["ResourceContents"] = {"anyOf": p["anyOf"], "description": "The contents of a resource."}
            return "ResourceContents"
        if refs == {"PromptReference", "ResourceTemplateReference"}:
            EXTRA["CompletionReference"] = {"anyOf": p["anyOf"], "description": "What a completion is for."}
            return "CompletionReference"
        assert not refs, (owner, key, p)
        return VALUE
    t = p.get("type")
    if isinstance(t, list):
        t = [x for x in t if x != "null"]
        if len(t) > 1:
            return VALUE
        t = t[0]
    if "enum" in p:
        name = ENUM_NAMES.get(key) or owner + pascal(key)
        EXTRA[name] = p
        return name
    if key in ("_meta", "inputSchema", "outputSchema", "payloadSchema"):
        return VALUE
    match t:
        case None:
            return VALUE
        case "string":
            return "str"
        case "boolean":
            return "bool"
        case "number":
            return "f64"
        case "integer":
            return "i64"
        case "array":
            return f"Vec<{base_type(p['items'], owner, key.rstrip('s') if key != 'oneOf' else 'option')}>"
        case "object":
            extra = p.get("additionalProperties")
            if p.get("properties"):
                name = {"argument": "CompletionArgument", "context": "CompletionContext", "completion": "Completion",
                        "requestedSchema": "ElicitSchema", "items": f"{owner}Items", "option": "EnumOption", "anyOf": "EnumOption"}.get(key)
                name = name or owner + pascal(key)
                EXTRA[name] = p
                return name
            if isinstance(extra, dict) and extra:
                return f"std.Map<str, {base_type(extra, owner, key)}>"
            return VALUE
    raise AssertionError((owner, key, p))


# --- Structs ------------------------------------------------------------------------------------

class Field:
    def __init__(self, owner: str, key: str, p: dict, required: bool) -> None:
        self.key, self.name, self.doc = key, ident(key), p.get("description")
        many = [v for v in p.get("anyOf", []) if v.get("type") == "array" and "$ref" in v["items"]]
        self.type = "Vec<SamplingMessageContentBlock>" if many else base_type(p, owner, key)
        null = isinstance(p.get("type"), list) and "null" in p["type"]
        self.local = "f_" + snake(key)
        if many:
            self.kind = "many"  # one block, or a list of them
        elif required:
            self.kind = "null" if null else "plain"
        elif self.type.startswith("Vec<"):
            self.kind = "list"  # omitted and empty mean the same
        else:
            self.kind = "opt"
        self.full = f"Option<{self.type}>" if self.kind in ("opt", "null") else self.type

    def decl(self) -> str:
        default = {"opt": " = .None", "null": " = .None", "list": " = Vec.new()"}.get(self.kind, "")
        return f"{doc(self.doc, '    ')}    pub {self.name}: {self.full}{default}\n"

    def init(self) -> str:
        if self.kind in ("plain", "many"):
            return f"        let {self.local}: Option<{self.type}> = .None\n"
        return f"        let {self.local}: {self.full} = {'Vec.new()' if self.kind == 'list' else '.None'}\n"

    def read(self) -> str:
        if self.kind == "many":
            return f".Some(mcp.wire.one_or_many<{self.type[4:-1]}>(p.read_raw()?)?)"
        if self.kind == "plain" or (self.kind == "opt" and self.type == VALUE and self.key != "_meta"):
            return f".Some(p.decode<{self.type}>()?)"  # `null` is a value here
        if self.kind == "list":
            return f"p.decode<Option<{self.type}>>()? ?? Vec.new()"
        return f"p.decode<{self.full}>()?"

    def finish(self) -> tuple[str, str]:
        if self.kind in ("plain", "many"):
            v = "v_" + snake(self.key)
            return f"        let .Some({v}) = move {self.local} else {{ fail mcp.wire.missing({q(self.key)}) }}\n", v
        return "", self.local

    def write(self) -> str:
        call = {"opt": "field_opt", "many": "field_many"}.get(self.kind, "field")
        line = f"mcp.wire.{call}(mut out, mut at, mut first, {q(self.key)}, x.{self.name})"
        return f"    if x.{self.name}.len() > 0 {{ {line} }}\n" if self.kind == "list" else f"    {line}\n"


def impl(name: str, to_json: str, from_json: str) -> str:
    return (
        f"impl std.Json for {name} {{\n"
        f"    fn to_json(x: Self, mut out: [u8], mut at: u64) {{\n{to_json}    }}\n"
        f"    fn from_json(bytes: [u8], mut at: u64) -> {name} fails {{ {BAD} }} {{ std.Json.from_json_at(bytes, mut at, 0)? }}\n"
        f"    fn from_json_at(bytes: [u8], mut at: u64, _depth: u64) -> {name} fails {{ {BAD} }} {{\n{from_json}    }}\n"
        f"    fn absent() -> {name} fails {{ {BAD} }} {{ fail mcp.wire.missing({q(name)}) }}\n"
        "}\n\n"
    )


SPAN = """        let start = std.json.skip_ws(bytes, at)
        let end = start
        std.json.skip_value(bytes, mut end)?
        let raw = bytes[start..end]
"""
OBJECT = """        let first = true
        std.json.put(mut out, mut at, "{{")
        {name}.put_fields(x, mut out, mut at, mut first)
        std.json.put(mut out, mut at, "}}")
"""


def struct(name: str, d: dict) -> str:
    props, required = d.get("properties", {}), set(d.get("required", []))
    consts = {k: p["const"] for k, p in props.items() if "const" in p}
    fields = [Field(name, k, p, k in required) for k, p in props.items() if "const" not in p]
    out = doc(d.get("description")) + f"@derive(std.Eq)\npub struct {name} {{\n" + "".join(f.decl() for f in fields) + "}\n\n"
    under = "" if fields or consts else "_"
    out += f"/// Writes the fields without the braces.\npub fn {name}.put_fields({'' if fields else '_'}x: {name}, mut {under}out: [u8], mut {under}at: u64, mut {under}first: bool) {{\n"
    out += "".join(f"    mcp.wire.field(mut out, mut at, mut first, {q(k)}, {q(c)})\n" for k, c in consts.items())
    out += "".join(f.write() for f in fields) + "}\n\n"
    body = SPAN + "".join(f"        mcp.wire.expect(raw, {q(k)}, {q(c)}, {'true' if k in required else 'false'})?\n" for k, c in consts.items())
    body += "        let p = std.json.Pull.new(raw)\n" + "".join(f.init() for f in fields) + "        p.enter_object()?\n"
    if fields:
        arms = "\n            else ".join(f"if std.json.key_eq(k, {q(f.key)}) {{ {f.local} = {f.read()} }}" for f in fields)
        body += f"        while p.next_field_key()? is .Some(k) {{\n            {arms}\n            else {{ p.skip_value()? }}\n        }}\n"
    else:
        body += "        while p.next_field_key()? is .Some(_) { p.skip_value()? }\n"
    done = [(f, *f.finish()) for f in fields]
    body += "".join(pre for _, pre, _ in done) + "        at = end\n"
    body += f"        {name} {{ {', '.join(f'{f.name}: move {v}' for f, _, v in done)} }}\n"
    return out + impl(name, OBJECT.format(name=name), body)


# --- Enums and unions ---------------------------------------------------------------------------

def enum(name: str, d: dict) -> str:
    out = doc(d.get("description")) + f"@derive(std.Eq, std.Show, Copy)\npub enum {name} {{\n" + "".join(f"    {pascal(v)}\n" for v in d["enum"]) + "}\n\n"
    out += f"pub fn {name}.as_str(x: {name}) -> str {{\n    match x {{\n" + "".join(f"        .{pascal(v)} => {q(v)}\n" for v in d["enum"]) + "    }\n}\n\n"
    read = "".join(f"            {q(v)} => .{pascal(v)},\n" for v in d["enum"])
    body = f"        let from = at\n        let s: str = std.Json.from_json_at(bytes, mut at, 0)?\n        match s {{\n{read}"
    body += f'            _ => fail {BAD} {{ at: from, field: .None, expected: {q("one of " + ", ".join(d["enum"]))}, found: .Str }},\n        }}\n'
    return out + impl(name, f"        std.json.put_str(mut out, mut at, {name}.as_str(x))\n", body)


def union(name: str, d: dict) -> str:
    refs = [v["$ref"].rsplit("/", 1)[1] for v in d["anyOf"]]
    if name == "PrimitiveSchemaDefinition":  # the most specific first: they share their `type`
        refs = ["TitledMultiSelectEnumSchema", "UntitledMultiSelectEnumSchema", "TitledSingleSelectEnumSchema",
                "UntitledSingleSelectEnumSchema", "StringSchema", "NumberSchema", "BooleanSchema"]
    short = lambda r: re.sub(r"(ResourceContents|Schema|Content|EnumSchema|Params)$", "", r.replace("ElicitRequest", "")) or r
    tags = {k for r in refs for k, p in DEFS[r].get("properties", {}).items() if "const" in p}
    consts = [next((p["const"] for p in DEFS[r].get("properties", {}).values() if "const" in p), None) for r in refs]
    out = doc(d.get("description") or f"One of the kinds of {name}.") + f"@derive(std.Eq)\npub enum {name} {{\n"
    out += "".join(doc(DEFS[r].get("description"), "    ") + f"    {short(r)}({r})\n" for r in refs)
    tagged = len(tags) == 1 and None not in consts and len(set(consts)) == len(consts)
    opened = tagged and name.endswith("ContentBlock")
    if opened:
        out += "    /// A kind of content these versions of the protocol do not name.\n    Other(std.json.Value)\n"
    out += "}\n\n"
    write = "".join(f"            .{short(r)}(v) => std.Json.to_json(v, mut out, mut at)\n" for r in refs)
    if opened:
        write += "            .Other(v) => std.Json.to_json(v, mut out, mut at)\n"
    body = SPAN + "        at = end\n"
    if tagged:
        (key,) = tags
        first = next((r for r in refs if key not in DEFS[r].get("required", [])), None)
        body += f"        let tag = mcp.wire.tag(raw, {q(key)})?" + (f" ?? {q(consts[refs.index(first)])}\n" if first else f" ?? fail mcp.wire.missing({q(key)})\n")
        body += "        match tag {\n" + "".join(f"            {q(c)} => .{short(r)}(mcp.wire.decode<{r}>(raw)?),\n" for r, c in zip(refs, consts))
        body += "            _ => .Other(mcp.wire.decode<std.json.Value>(raw)?),\n        }\n" if opened else f"            _ => fail mcp.wire.unexpected({q(key)}, {q(' or '.join(consts))}),\n        }}\n"
    else:
        for r in refs:
            s = "as_" + snake(short(r))
            body += f"        let {s}: Option<{r}> = (try {{ mcp.wire.decode<{r}>(raw)? }}).ok()\n        if move {s} is .Some(v) {{ return .{short(r)}(move v) }}\n"
        body += f'        fail {BAD} {{ at: start, field: .None, expected: "{name}", found: .Other }}\n'
    return out + impl(name, f"        match x {{\n{write}        }}\n", body)


def input_request() -> str:
    """A request inside an `InputRequiredResult`: only `method` and `params`, without an ID."""
    rows = [(n[:-7], OLD[n]["properties"]["method"]["const"], params_type(n)) for n in ("ElicitRequest", "CreateMessageRequest", "ListRootsRequest")]
    out = "/// What a server asks for in an [[InputRequiredResult]].\n@derive(std.Eq)\npub enum InputRequest {\n"
    out += "".join(f"    /// `{m}`\n    {v}({t})\n" for v, m, t in rows) + "}\n\n"
    out += "pub fn InputRequest.method(x: InputRequest) -> str {\n    match x {\n" + "".join(f"        .{v}(_) => {q(m)}\n" for v, m, _ in rows) + "    }\n}\n\n"
    write = "        let first = true\n        std.json.put(mut out, mut at, \"{\")\n        mcp.wire.field(mut out, mut at, mut first, \"method\", InputRequest.method(x))\n        match x {\n"
    write += "".join(f"            .{v}(v) => mcp.wire.field(mut out, mut at, mut first, \"params\", v)\n" for v, _, _ in rows) + "        }\n        std.json.put(mut out, mut at, \"}\")\n"
    body = SPAN + "        at = end\n        let method = mcp.wire.tag(raw, \"method\")? ?? fail mcp.wire.missing(\"method\")\n"
    body += "        let params = mcp.wire.part(raw, \"params\")?\n        match method {\n"
    body += "".join(f"            {q(m)} => .{v}(mcp.wire.decode<{t}>(params)?),\n" for v, m, t in rows)
    body += f"            _ => fail mcp.wire.unexpected(\"method\", {q(' or '.join(m for _, m, _ in rows))}),\n        }}\n"
    return out + impl("InputRequest", write, body)


def types() -> list[tuple[str, dict]]:
    """Every type to generate, with the inline ones found on the way."""
    out, seen = [], set()
    todo = [(n, d) for n, d in DEFS.items() if not skipped(n)]
    while todo:
        for name, d in todo:
            if name in seen:
                continue
            seen.add(name)
            out.append((name, d))
            if "properties" in d:
                for k, p in d["properties"].items():
                    if "const" not in p:
                        Field(name, k, p, True)
        todo = [(n, d) for n, d in EXTRA.items() if n not in seen]
    return out


def generate(name: str, d: dict) -> str:
    if name == "InputRequest":
        return input_request()
    if "$ref" in d:
        return struct(name, DEFS[d["$ref"].rsplit("/", 1)[1]] | {"description": d.get("description")})
    if "enum" in d:
        return enum(name, d)
    if "anyOf" in d:
        return union(name, d)
    assert d.get("type") == "object", (name, d)
    return struct(name, d)


HEAD = "/// Generated by `tools/generate.py`; do not edit.\nnamespace {ns}\n\n"


def schema() -> str:
    return "/// Types and JSON codecs of MCP, for the revisions up to 2026-07-28.\n" + HEAD.format(ns="mcp") + "".join(generate(n, d) for n, d in types()).rstrip() + "\n"


# --- Methods ------------------------------------------------------------------------------------

def params_type(name: str) -> str:
    p = DEFS[name].get("properties", {}).get("params")
    if not p:
        return VALUE
    if "$ref" in p:
        return named(p["$ref"].rsplit("/", 1)[1])
    if set(p.get("properties", {})) <= {"_meta"}:
        return "RequestParams"
    n = name + "Params"
    if n not in EXTRA:
        EXTRA[n] = p | {"description": f"The parameters of `{DEFS[name]['properties']['method']['const']}`."}
    return n


def members(union: str) -> list[str]:
    out = []
    for defs in (NEW, OLD):
        d = defs.get(union, {})
        out += [v["$ref"].rsplit("/", 1)[1] for v in d.get("anyOf", [])] or ([d["properties"] and "CancelledNotification"] if "properties" in d else [])
    return list(dict.fromkeys(out + (["UpdateTaskRequest", "ListEventsRequest", "PollEventsRequest"] if union == "ClientRequest" else [])))


for n in list(DEFS):  # parameters written inline need their types before `types()` runs
    if n.endswith(("Request", "Notification")) and "method" in DEFS[n].get("properties", {}):
        params_type(n)


def result_type(request: str) -> str:
    r = request.removesuffix("Request") + "Result"
    if request in ("GetTaskRequest", "CancelTaskRequest"):
        return VALUE  # the extension and 2025-11-25 differ
    return named(r) if r in DEFS else "EmptyResult"


def methods() -> str:
    out = "/// The methods each side answers.\n" + HEAD.format(ns="mcp")
    for side, label, kinds in (("server", "Server", "Client"), ("client", "Client", "Server")):
        for what, suffix in (("request", "Request"), ("notification", "Notification")):
            rows = [(n, DEFS[n]["properties"]["method"]["const"], n.removesuffix(suffix), params_type(n)) for n in members(kinds + suffix)]
            name = label + ("Call" if what == "request" else "Note")
            out += f"/// A {what} the {side} receives.\n@derive(std.Eq)\npub enum {name} {{\n" + "".join(f"    /// `{m}`\n    {v}({t})\n" for _, m, v, t in rows)
            out += f"    /// Any other method, such as one of an extension.\n    Other {{ method: str, params: {VALUE} }}\n}}\n\n"
            out += f"/// Decodes the parameters of `method`; omitted ones read as `{{}}`.\npub fn {name}.decode(method: str, params: Option<str>) -> {name} fails {{ jsonrpc.RpcError }} {{\n"
            out += '    let raw: str = params ?? "{}"\n    match method {\n' + "".join(f"        {q(m)} => .{v}(params_of<{t}>(raw)?),\n" for _, m, v, t in rows)
            out += f"        _ => .Other {{ method: method.clone(), params: params_of<{VALUE}>(raw)? }},\n    }}\n}}\n\n"
            table = ("Which revisions of the protocol have this method: up to 2025-11-25, and since 2026-07-28.")
            here = lambda defs: {defs[n]["properties"]["method"]["const"] for n in defs if "method" in defs[n].get("properties", {}) and n in
                                 [v["$ref"].rsplit("/", 1)[1] for v in defs.get(kinds + suffix, {}).get("anyOf", [])] + (["CancelledNotification"] if suffix == "Notification" else [])}
            old, new = here(OLD), here(NEW)
            out += f"/// {table}\npub fn {name}.eras(method: str) -> (bool, bool) {{\n    match method {{\n" + "".join(f"        {q(m)} => ({str(m in old).lower()}, {str(m in new).lower()}),\n" for _, m, _, _ in rows)
            out += "        _ => (false, false),\n    }\n}\n\n"
    out += "/// The result type of each request, for [[Client]] calls.\n"
    for n in members("ClientRequest"):
        if n in ("InitializeRequest", "DiscoverRequest", "SubscriptionsListenRequest"):
            continue
        m, t, r, fn = DEFS[n]["properties"]["method"]["const"], params_type(n), result_type(n), snake(n.removesuffix("Request"))
        out += f"/// `{m}`\npub fn request_{fn}(params: {t}) -> Request<{r}> {{ Request<{r}> {{ method: {q(m)}, params: std.json.encode(params) }} }}\n\n"
    return out.replace("/// The result type of each request, for [[Client]] calls.\n", "").rstrip() + "\n"


def roundtrip() -> str:
    names = [n for n, _ in types()]
    out = "/// Re-encodes `Type<TAB>json` lines, for `tools/roundtrip.py`.\n" + HEAD.format(ns="mcp.roundtrip")
    out += f"priv fn again<T: std.Json>(json: str) -> str fails {{ {BAD} }} {{ std.json.encode(std.json.decode<T>(json)?) }}\n\n"
    out += f"priv fn convert(name: str, json: str) -> str fails {{ {BAD} }} {{\n    match name {{\n" + "".join(f"        {q(n)} => again<mcp.{n}>(json)?,\n" for n in names)
    out += f"        _ => fail {BAD} {{ at: 0, field: .None, expected: \"a type name\", found: .Str }}\n    }}\n}}\n\n"
    return out + """pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError, Malformed } {
    let input = std.bytes.Bytes.new()
    while std.sys.Stdio.read_in(mut input)? > 0 {}
    let text = input.to_str()?
    let out = std.bytes.Bytes.new()
    for line in text.lines() {
        let tab = line.find("\\t") ?? 0
        let r = try { convert(line[0..tab], line[tab + 1..line.len()])? } catch { e => "error: $e" }
        out.push_str(r)
        out.push_byte('\\n')
    }
    std.sys.Stdio.write_out(out)?
}
"""


def main() -> int:
    files = {"schema.blood": schema(), "methods.blood": methods(), "examples/roundtrip.blood": roundtrip()}
    stale = [n for n, text in files.items() if not (ROOT / n).exists() or (ROOT / n).read_text() != text]
    if "--check" in sys.argv:
        print("stale: " + ", ".join(stale) if stale else "up to date")
        return bool(stale)
    for n in stale:
        (ROOT / n).write_text(files[n])
    print({n: t.count("\n") for n, t in files.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
