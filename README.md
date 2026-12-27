# mcp-blood

The [Model Context Protocol](https://modelcontextprotocol.io) for [Blood](https://github.com/anomalyco/blood):
servers and clients, over stdio and HTTP, for every revision from 2024-11-05 to 2026-07-28. It passes the official
[conformance suite](https://github.com/modelcontextprotocol/conformance) on both sides.

An experiment, written against Blood 0.0.24, which still changes with every release.

## Install

In your `package.blood`, with the grants that Blood wants for what the library itself uses:

```blood
deps: [Dep { name: "mcp", source: .Git { url: "https://github.com/phil65/mcp-blood", branch: "main" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }]
grants: [
    Grant { via: ["mcp", "http"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { via: ["mcp", "http.tls"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { via: ["mcp", "http", "schedule"], caps: [.Clock] }
    Grant { via: ["mcp", "http", "tls.io"], caps: [.Fs, .Net] }
    Grant { via: ["mcp", "tls"], caps: [.Fs] }
]
```

## A server

Your handler gets typed events and answers them, at once or later. The same handler serves stdio and HTTP, and
clients of every revision.

```blood
@derive(std.Json)
struct Echo { text: str }

fn on(mut state: State, move event: mcp.ServerEvent, mut server: mcp.Server) {
    let .Call { req, call } = event else { return }
    match call {
        .ListTools(_) => server.reply(req.key, mcp.ListToolsResult { tools: state.tools.clone() })
        .CallTool(p) => {
            let args: Result<Echo, mcp.BadArguments> = try p.read()
            match args {
                .Ok(a) => server.reply(req.key, mcp.text_result(a.text))
                .Err(e) => server.tool_error(req.key, e.why)
            }
        }
        _ => server.reject(req.key, jsonrpc.RpcError.new(-32601, "not supported"))
    }
}
```

`mcp.serve_stdio(mut server, mut state, on)` or `mcp.serve_http(config, mut server, mut state, on)` runs it.
[`examples/echo_server.blood`](examples/echo_server.blood) is the whole program;
[`examples/everything_server.blood`](examples/everything_server.blood) uses every feature.

- `server.ask` asks the user or the model for input during a call, in the way the client's revision has for it.
- `server.progress`, `server.log`, `server.wake_after` and `server.tools_changed` do what they say.
- `mcp.Tasks` keeps track of work that outlasts its call (the tasks extension).
- `mcp.serve_http_with` takes a gate that sees each HTTP request first, to check tokens and to serve other pages.

Everything runs on one thread, so a handler must not block: do slow work elsewhere and look at it in `Wake` or `Timer`.

## A client

```blood
let client = mcp.Client.http("https://learn.microsoft.com/api/mcp", config)
client.connect(mut state, on)?
let tools = client.list_all_tools(mut state, on)?
let result = client.call_tool("echo", arguments, mut state, on)?
mcp.Client.close(move client)
```

`on` gets what the server asks or tells during a call, and answers it: `mcp.accept(form, values)` for a form, for
example. `call_tool` and `await_task` cover tasks, `listen` waits for changes, `share` and `join` allow calls from
several tasks at the same time, `stop_on` lets another task stop a call.

```sh
blood build --dev mcp.list_tools.main -o build/list-tools
build/list-tools https://learn.microsoft.com/api/mcp
build/list-tools uvx mcp-server-time
```

### Logging in

Set `client.oauth = .Some(mcp.OAuth.new(config))`. When the server wants a token, the handler gets
`.Authorize { url }`: open it in a browser, wait with `mcp.await_redirect(redirect_uri, timeout_ms, url)` and answer
`.Redirected(url)`. Keep `tokens`, `registrations` and `dpop_key` of the `OAuth` value to stay logged in.

Covered: discovery, client ID metadata documents, dynamic registration, PKCE, refresh, step-up, DPoP, client
credentials (secret or signed JWT), workload identity and enterprise-managed authorization.

> **HTTPS uses Blood's own TLS** (`http.tls.Live`), whose authors call it "EARLY PRE-ALPHA and UNAUDITED. Do not use
> in production." Do not send secrets you care about through it.

## Not there

- The server is no authorization server, and it does not check tokens by itself: that is what the gate is for.
- The server speaks plain HTTP; put a proxy before it for HTTPS.
- The client opens a connection per HTTP request.
- Of the extensions, tasks and authorization are built in. Others, such as apps, pass through `_meta` and
  `capabilities.extensions`; `call_raw` calls their methods.

## License

MIT
