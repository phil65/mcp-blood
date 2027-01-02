# mcp-blood

The [Model Context Protocol](https://modelcontextprotocol.io) for [Blood](https://github.com/anomalyco/blood):
servers and clients, over stdio and HTTP, for every revision from 2024-11-05 to 2026-07-28. It passes the official
[conformance suite](https://github.com/modelcontextprotocol/conformance) on both sides.

An experiment, written against Blood 0.0.30, which still changes with every release.

## Install

In your `package.blood`, with the grants that Blood wants for what the library itself uses:

```blood
deps: [
    Dep { name: "mcp", source: .Git { url: "https://github.com/phil65/mcp-blood", branch: "main" }, caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }
    Dep { name: "jsonrpc", source: .Blood }
]
grants: [
    Grant { source: .Blood, via: ["mcp", "http"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { source: .Blood, via: ["mcp", "http.tls"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { source: .Blood, via: ["mcp", "http", "schedule"], caps: [.Clock] }
    Grant { source: .Blood, via: ["mcp", "http", "tls.io"], caps: [.Fs, .Net] }
    Grant { source: .Blood, via: ["mcp", "tls"], caps: [.Fs] }
]
```

## A server

Your handler gets typed events and answers them, at once or later. The same handler serves stdio and HTTP, and
clients of every revision.

```blood
@derive(mcp.Tools)
enum Call {
    /// Says it again.
    Echo {
        /// What to say.
        text: str
    }
}

fn on(mut state: State, move event: mcp.ServerEvent, mut server: mcp.Server) {
    let .Call { req, call } = event else { return }
    match call {
        .ListTools(_) => server.reply(req.key, mcp.ListToolsResult { tools: mcp.tools_of<Call>() })
        .CallTool(p) => {
            let .Some(tool) = server.read_tool<Call>(req, p) else { return }
            match tool {
                .Echo { text } => server.reply(req.key, mcp.text_result(text))
            }
        }
        _ => server.reject(req.key, jsonrpc.RpcError.new(-32601, "not supported"))
    }
}
```

`mcp.serve_stdio(mut server, mut state, on)` or `mcp.serve_http(config, mut server, mut state, on)` runs it.
[`examples/echo_server.blood`](examples/echo_server.blood) is the whole program;
[`examples/everything_server.blood`](examples/everything_server.blood) uses every feature.

Each variant is a tool, and its fields are the arguments. Doc comments become descriptions, which every tool needs. A
field may be left out if it is an `Option` or has a default. Fields are text, numbers, `bool`, `Vec`, any JSON as a
`std.json.Value`, or types with `@derive(mcp.Schema)`: structs, and enums without fields. `@mcp.Tools(name: "…",
title: "…", read_only: true)` says more about a tool. `read_tool` answers calls that do not fit, in words the model can
learn from. For tools that are only known when the server runs, `mcp.new_tool` takes a schema as text, and `p.read()`
gives the arguments as any type with `std.Json`.

- `server.ask` asks the user or the model for input during a call, in the way the client's revision has for it.
- `server.progress`, `server.log`, `server.wake_after` and `server.tools_changed` do what they say.
- `mcp.Tasks` keeps track of work that outlasts its call (the tasks extension).
- `mcp.Events` tells clients what has happened (the [events extension](#events)).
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

A program that reaches servers over HTTP provides `http.DnsLookup`, `http.tls.Live` and `tls.Unaudited`, so it has `http`,
`http.tls` and `tls` among its own `deps`, with the `caps` of their grants above. Blood then wants those three grants gone.

```sh
blood build --dev mcp.list_tools.main -o build/list-tools
build/list-tools https://learn.microsoft.com/api/mcp
build/list-tools uvx mcp-server-time
```

`mcp.Client.stdio(std.sys.argv_command(["npx", "-y", "some-server"]), config)` starts a server on this computer. Of your
environment it gets only what programs need to run, such as `PATH` and `HOME`: the rest may hold secrets. Name what else
it should have:

```blood
cmd.env = .Some(mcp.server_env(["GITHUB_TOKEN"]))
```

What a server says is not to be trusted. `mcp.printable(text)` takes out what could steer a terminal.

### Logging in

Set `client.oauth = .Some(mcp.OAuth.new(config))`. When the server wants a token, the handler gets
`.Authorize { url }`: open it in a browser, wait with `mcp.await_redirect(redirect_uri, timeout_ms, url)` and answer
`.Redirected(url)`. Keep `tokens`, `registrations` and `dpop_key` of the `OAuth` value to stay logged in.

Covered: discovery, client ID metadata documents, dynamic registration, PKCE, refresh, step-up, DPoP, client
credentials (secret or signed JWT), workload identity and enterprise-managed authorization.

> **HTTPS uses the TLS that the program provides** next to `http.tls.Live`, such as Blood's own,
> `tls.Unaudited`, whose authors call it "EARLY PRE-ALPHA and UNAUDITED. Do not use in production." Do not send secrets
> you care about through it.

## Events

With the [events extension](https://github.com/modelcontextprotocol/ext-events) (beta), clients ask a server what has
happened since they last did. The server keeps the latest events in memory:

```blood
let events = mcp.Events.new(std.sys.Random.bytes(32)?)
events.declare(mut server, [mcp.new_event_type("build.finished", "A build has ended.", FILTER_SCHEMA, BUILD_SCHEMA)?])?

// Whenever it happens:
let id = state.events.emit(server, "build.finished", Build { repo: "blood", ok: true })?

// In the handler; `poll` is for types that take arguments, `serve` for all the rest:
if call is .PollEvents(p) && p.name == "build.finished" {
    let filter: Filter = p.read()?
    state.events.poll(mut server, req, p, { e => if filter.fits(e.data) { .Some(e.clone()) } else { .None } })
} else if !state.events.serve(mut server, req, call) { … }
```

Every client can read every event. To keep some from a client, look at `req.principal` first: answer with
`mcp.forbidden(why)`, or leave them out in `poll`.

A client starts without a cursor and goes on with the one it got:

```blood
let ask = mcp.PollEventsRequestParams { name: "build.finished" }
loop {
    let news = client.poll_events(ask, mut state, on)?
    for e in news.events { … }  // `news.truncated` says that some are missing
    ask.cursor = news.cursor.clone()
    std.sys.Clock.sleep(std.time.millis(news.pause_ms()))
}
```

Events come from outside: treat them like the result of a tool. Clients before 2026-07-28 do not have this extension.

## Not there

- The server is no authorization server, and it does not check tokens by itself: that is what the gate is for.
- The server speaks plain HTTP; put a proxy before it for HTTPS.
- The client opens a connection per HTTP request.
- Events can only be polled: there are no streams, no webhooks and no news about changed types of events.
- Of the extensions, tasks, events and authorization are built in. Others, such as apps, pass through `_meta` and
  `capabilities.extensions`; `call_raw` calls their methods.

## License

MIT
