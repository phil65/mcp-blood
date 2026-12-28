# mcp-blood

MCP servers and clients in Blood. `blood guide` prints the language guide.

| File | Holds |
|---|---|
| `schema.blood`, `methods.blood`, `examples/roundtrip.blood` | **generated** by `tools/generate.py`; never edit |
| `wire.blood`, `rpc.blood` | helpers of the generated codecs; JSON-RPC messages and line framing |
| `server.blood` | the server's rules for both eras (sessions / stateless), without I/O |
| `http_server.blood`, `headers.blood` | the HTTP side of it, still without I/O; `Mcp-*` headers |
| `stdio.blood`, `http_loop.blood` | the two loops that do the server's I/O |
| `tasks.blood` | the server side of the tasks extension |
| `typed.blood`, `arguments.blood`, `derive.blood` | tools as an enum: the traits, what derived code calls, and the derivers, which run while compiling |
| `events.blood` | the server side of the events extension, polling only |
| `client.blood` | the client: versions, calls, tasks, events, both transports, the old HTTP+SSE one |
| `pipe.blood`, `sse.blood` | HTTP exchanges that can be watched together; event streams |
| `oauth.blood` | logging in: everything of the authorization spec's client side |
| `mcp_tests.blood` | unit tests |
| `examples/everything_*.blood` | the programs the conformance suite runs against |
| `examples/live_check.blood` | our client against our server, for what the suite does not cover |

`tools/check.sh` runs every check, CI included. Single ones: `blood check`, `blood test`, `tools/live.py`,
`tools/conformance.py client --suite PATH`. Never run two `blood` builds or tests at once here: the newer stops the older.

## Traps

- A `CancelToken` in a struct makes Blood treat all of the struct as borrowed. Keep a `CancelSource`.
- Linear fields (`child`, `standing`, `cancel`): `let held = move c.field`, then put something back on every path.
- A `Client` cannot go to another task (its TLS stream cannot); `share` gives a value that can.
- `http.Tls` cannot be captured by a closure or a task: `provide` it inside.
- Cutting a `str` inside a character and integer overflow end the program. For text from outside, look at bytes
  (`let b: [u8] = s`) or cut at what `find` gave, and cap numbers.
- Request IDs are unique only within a session, never across clients.
- `base64_str(.., .Url)` pads with `=`; tokens and PKCE need `b64`.

[`IDEAS.md`](IDEAS.md) holds what could be done next.

`.repodeck.toml` lists the upstream sources to watch, with their pins, and the recurring jobs with their steps
(`[[tasks]]`, e.g. `sync-spec`: look there before a sync), for [repodeck](https://github.com/phil65/repodeck).

## Updating the schema

Put the revision's `schema.json` into `schema/`, name it in `tools/generate.py` and run that. It stops at shapes its
codecs would get wrong. `LATEST` and `legacy_versions` are in `rpc.blood`.

`schema/events.json` is `schema/beta/schema.json` of the events extension; `events_extension` in `tools/generate.py`
names the types it takes from there.

## Specs

| Spec | URL | Targets | Code | Update check |
|---|---|---|---|---|
| MCP | https://modelcontextprotocol.io/specification/2026-07-28 | `LATEST` and `legacy_versions` in `rpc.blood` | all | releases of `modelcontextprotocol/modelcontextprotocol` |
| MCP conformance suite | https://github.com/modelcontextprotocol/conformance | `SUITE` in `tools/conformance.py` | `tools/conformance.py` | releases |
| Tasks extension | https://github.com/modelcontextprotocol/ext-tasks | commit in `.repodeck.toml` | `tasks.blood`, `client.blood` | commits on `specification/` |
| Events extension (beta), polling only | https://github.com/modelcontextprotocol/ext-events/blob/main/specification/beta/events/events.mdx | commit in `.repodeck.toml` | `events.blood`, `client.blood`, `headers.blood`, `schema/events.json` | commits on `specification/` and `schema/` |
| Authorization extensions | https://github.com/modelcontextprotocol/ext-auth | commit in `.repodeck.toml` | `oauth.blood` | commits on `specification/` |
