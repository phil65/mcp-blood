# Ideas

Not planned, only written down. Most came from reading
[reality-tunnel/mcp-blood-sdk](https://github.com/reality-tunnel/mcp-blood-sdk) (v0.4.0, 2026-12-24), a Blood SDK for
revision 2026-07-28 with threads for its handlers. It is Apache-2.0 and this is MIT: write our own, do not copy.

## Server

- **Wake the loop.** Work in another task is noticed only when the handler looks again (`wake_after`). A handle that
  other tasks can call, over `std.sys.Waker` for HTTP and the input channel for stdio, would bring an event at once.
- **Say so when full.** Above `max_connections` a connection is closed without a word. A 503 with `Retry-After` tells
  the client what to do.
- **Maps with keys from outside.** `inputResponses`, `arguments` of prompts, `extensions` and others are decoded into
  `std.Map`, which Blood calls unsafe for keys that an attacker picks (`std.SecureMap` is for that). Measure first what
  a request of `max_body` with colliding keys costs. The types are generated: the change belongs in `tools/generate.py`.
- **Fewer permissions for stdio.** Theirs has a second release without `http` and `tls`, which needs neither `.Net` nor
  `.Fs`. Worth it once somebody wants a server that provably has no network.

## Checks against schemas

- The client could check `structuredContent` against the `outputSchema` of the tool, which the specification asks for,
  and forms against `requestedSchema`; the server could check its own results. Theirs is a validator for JSON Schema
  2020-12 of about 530 lines.

## Typed tools (`@derive(mcp.Tools)`)

- An output schema and `structuredContent` from the type of a result.
- Limits on a field, such as a length or a pattern, and the rules of refined types (`type Percent = u8 where self <= 100`)
  as `minimum` and `maximum`. Until then such a field does not compile, and a handler checks its own limits.
- The same for forms: `requestedSchema` of a question to the user, and its answer, from a struct.

## Tests

- **Memory checker in CI.** `blood test --asan --all-reaching`, and the conformance suite and `tools/live.py` against
  programs built with `--asan` (`BLOOD_RT_NOCACHE=1`, `ASAN_OPTIONS=log_path=…`, as the scripts hide what programs
  print). Clean at a8c26c7 on 2026-12-27, by hand. Blood's ownership checker has gaps, so this can find real mistakes.
- **Servers that mean harm.** Their `scripts/client_hostile.py` runs a client against about 40 lies of a server and its
  authorization server: metadata for another issuer, redirects with a token, endless documents, control characters. By
  reading, `oauth.blood` handles many of them; nothing tests it.
- **Conformance of events.** The scenarios `events-discovery` and `events-poll` of
  [conformance#521](https://github.com/modelcontextprotocol/conformance/pull/521), once that is merged.

## Not wanted for now

Handlers on threads, storage that outlives the process, webhooks for events: a lot of code, and nobody here needs it.
