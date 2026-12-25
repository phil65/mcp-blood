"""Runs `examples/live_check.blood` over every transport, and against small servers with a will of their own.

    python3 -I tools/live.py [--built]

Builds the programs first, unless `--built` says they are there.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import hashlib
import json
from pathlib import Path
from queue import Queue
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
LOGINS = threading.Lock()


class Login(BaseHTTPRequestHandler):
    """An MCP server of 2025-06-18 and its authorization server in one. A token is good for two calls, and the
    second time the client wants to refresh it, the server is busy. The fourth time it has forgotten the client."""

    state: dict = {"uses": 0, "issued": 0, "challenge": "", "codes": 0, "busy": 1, "clients": 0}

    def log_message(self, *_args: object) -> None:
        pass

    def reply(self, status: int, body: object = None, **headers: str) -> None:
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Content-Type", "application/json")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(raw)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/.well-known/oauth-protected-resource/mcp":
            self.reply(200, {"resource": f"{self.base}/mcp", "authorization_servers": [f"{self.base}/tenant"]})
        elif url.path == "/tenant/.well-known/openid-configuration":
            self.reply(200, {"issuer": f"{self.base}/tenant", "authorization_endpoint": f"{self.base}/authorize?x=1", "token_endpoint": f"{self.base}/token",
                             "registration_endpoint": f"{self.base}/register", "code_challenge_methods_supported": ["S256"]})
        elif url.path == "/authorize":
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            assert q["x"] == "1"
            self.state["challenge"] = q["code_challenge"]
            self.reply(302, None, Location=f"{q['redirect_uri']}?{urlencode({'code': 'c o+d/e', 'state': q['state'], 'iss': f'{self.base}/tenant'})}")
        else:
            self.reply(404)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        s = self.state
        if self.path == "/register":
            s["clients"] += 1
            self.reply(201, {"client_id": f"client-{s['clients']}", **json.loads(body)})
        elif self.path == "/token":
            q = {k: v[0] for k, v in parse_qs(body).items()}
            if q["client_id"] != ("client-2" if s["issued"] >= 4 else "client-1"):
                self.reply(401, {"error": "invalid_client"})
                return
            verifier = base64.urlsafe_b64encode(hashlib.sha256(q.get("code_verifier", "").encode()).digest()).decode().rstrip("=")
            good = (q["grant_type"] == "authorization_code" and q["code"] == "c o+d/e" and verifier == s["challenge"]) or (
                q["grant_type"] == "refresh_token" and q["refresh_token"] == f"refresh-{s['issued']}")
            if not good or q["resource"] != f"{self.base}/mcp":
                self.reply(400, {"error": "invalid_grant"})
                return
            if s["issued"] == 2 and s["busy"]:
                s["busy"] -= 1
                self.reply(503)
                return
            s["issued"] += 1
            s["uses"] = 0
            self.reply(200, {"access_token": f"token-{s['issued']}", "token_type": "Bearer", "refresh_token": f"refresh-{s['issued']}"})
        elif self.headers.get("Authorization") != f"Bearer token-{s['issued']}" or s["uses"] >= 2:
            self.reply(401, None, WWW_Authenticate='Basic realm="a, b", Bearer realm="mcp"')
        else:
            s["uses"] += 1
            self.answer(json.loads(body))

    def answer(self, m: dict) -> None:
        if "id" not in m:
            self.reply(202)
        elif m["method"] == "initialize":
            self.reply(200, {"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "login", "version": "1"}}})
        elif m["method"] == "tools/list":
            self.reply(200, {"jsonrpc": "2.0", "id": m["id"], "result": {"tools": []}})
        else:
            self.reply(400, {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "what?"}})


class OldLogin(Login):
    """The same with the transport of 2024-11-05: asks for the login when the client opens the stream."""

    state: dict = {**Login.state, "messages": Queue()}

    def do_GET(self) -> None:
        if self.path != "/mcp":
            super().do_GET()
        elif self.headers.get("Authorization") != f"Bearer token-{self.state['issued']}":
            self.reply(401, None, WWW_Authenticate='Bearer realm="mcp"')
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"event: endpoint\ndata: /message\n\n")
            while m := self.state["messages"].get():
                self.wfile.write(f"data: {json.dumps(m)}\n\n".encode())

    def do_POST(self) -> None:
        if self.path == "/mcp":
            self.reply(405)
        else:
            super().do_POST()

    def answer(self, m: dict) -> None:
        if m["method"] == "initialize":
            self.state["messages"].put({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "login", "version": "1"}}})
        elif "id" in m:
            self.state["messages"].put({"jsonrpc": "2.0", "id": m["id"], "result": {"tools": []}})
        self.reply(202)


# Says nothing before `initialize`. An "old" server takes that; a "slow" one only got around to reading
# by then, and has the newest revision alone.
QUIET = """
import json, sys
kind, awake = sys.argv[1], False
for line in sys.stdin:
    m = json.loads(line)
    awake = awake or m["method"] == "initialize"
    if "id" not in m or not awake:
        continue
    info = {"name": kind, "version": "1"}
    results = {
        "initialize": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}, "serverInfo": info},
        "server/discover": {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}, "resultType": "complete", "ttlMs": 0, "cacheScope": "private"},
        "tools/list": {"tools": [], "resultType": "complete", "ttlMs": 0, "cacheScope": "private"},
    }
    del results["initialize" if kind == "slow" else "server/discover"]
    got = {"result": results[m["method"]]} if m["method"] in results else {"error": {"code": -32601, "message": "what?"}}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], **got}), flush=True)
"""


# Accepts a subscription and has nothing to say for a while. Ends one without a filter.
# Its task takes long, and may be looked at once a minute.
SLOW = """
import json, sys, time
def say(**m):
    print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    if m["method"] == "server/discover":
        say(id=m["id"], result={"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {"listChanged": True}}, "resultType": "complete", "ttlMs": 0, "cacheScope": "private"})
    elif m["method"] == "subscriptions/listen":
        meta = {"io.modelcontextprotocol/subscriptionId": m["id"]}
        say(method="notifications/subscriptions/acknowledged", params={"_meta": meta, "notifications": {"toolsListChanged": True}})
        if m["params"]["notifications"]:
            time.sleep(3)
            say(method="notifications/tools/list_changed", params={"_meta": meta})
        else:
            say(method="notifications/cancelled", params={"requestId": m["id"]})
    elif m["method"] == "tasks/get":
        say(id=m["id"], result={"taskId": "t", "status": "working", "createdAt": "", "lastUpdatedAt": "", "ttlMs": None, "pollIntervalMs": 60000, "resultType": "complete"})
"""


def patient() -> tuple[str, int, str]:
    try:
        done = subprocess.run([BUILD / "live-check", "patient", "stdio", sys.executable, "-c", SLOW], capture_output=True, text=True, timeout=50, check=False)
        return "patient", done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired as e:
        return "patient", 1, f"{(e.stderr or b'').decode()}  FAIL took too long\n"


def quiet(kind: str, version: str) -> tuple[str, int, str]:
    """Connects to a server that ignores the first question."""
    try:
        done = subprocess.run([BUILD / "list-tools", sys.executable, "-c", QUIET, kind], capture_output=True, text=True, timeout=60, check=False)
        return f"quiet {kind}", int(done.returncode != 0 or f"MCP {version}" not in done.stderr), done.stderr
    except subprocess.TimeoutExpired:
        return f"quiet {kind}", 1, "  FAIL took too long\n"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def build(main: str, name: str) -> None:
    subprocess.run(["blood", "build", "--dev", main, "-o", BUILD / name], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


def live(era: str, kind: str, path: str) -> tuple[str, int, str]:
    """One run, with a server of its own."""
    server = None
    target = str(BUILD / "everything-server")
    if kind == "http":
        port = free_port()
        server = subprocess.Popen([target, str(port)], stderr=subprocess.DEVNULL)
        target = f"http://localhost:{port}{path}"
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.05)
    try:
        done = subprocess.run([BUILD / "live-check", era, kind, target], capture_output=True, text=True, timeout=60, check=False)
        return f"{era} {kind} {path}", done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired as e:
        return f"{era} {kind} {path}", 1, f"{(e.stdout or b'').decode()}  FAIL took too long\n"
    finally:
        if server:
            server.terminate()
            server.wait()


def login(name: str, handler: type[Login]) -> tuple[str, int, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # Every login comes back to the same port.
    with LOGINS:
        done = subprocess.run([BUILD / "live-check", "login", "http", f"http://127.0.0.1:{server.server_address[1]}/mcp"],
                              capture_output=True, text=True, timeout=60, check=False)
    server.shutdown()
    return name, done.returncode, done.stdout + done.stderr


def main() -> int:
    BUILD.mkdir(exist_ok=True)
    if "--built" not in sys.argv:
        # One after the other: Blood stops a build when a newer one starts.
        build("mcp.everything.main", "everything-server")
        build("mcp.live.main", "live-check")
        build("mcp.list_tools.main", "list-tools")
    runs = [(era, kind, "/mcp" if kind == "http" else "") for era in ("auto", "stateless", "legacy") for kind in ("stdio", "http")]
    # The transport of 2024-11-05 is found after the newer ones fail.
    runs.append(("legacy", "http", "/sse"))
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(live, *r) for r in runs] + [pool.submit(login, "login", Login), pool.submit(login, "login 2024-11-05", OldLogin), pool.submit(quiet, "old", "2025-11-25"), pool.submit(quiet, "slow", "2026-07-28"), pool.submit(patient)]
        results = [j.result() for j in jobs]
    for name, code, text in results:
        print(f"{name}: {'ok' if code == 0 else 'FAILED'}")
        for line in text.splitlines():
            if code != 0 or "version" in line:
                print(line)
    return int(any(code for _, code, _ in results))


if __name__ == "__main__":
    sys.exit(main())
