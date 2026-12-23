"""Runs the official MCP conformance suite against the everything server and client.

    python3 -I tools/conformance.py [server|client] [--suite PATH] [--built]

Builds the examples, runs both revisions at once and prints what failed. Exits with 1 if a check
that the revision requires fails. `--suite` runs a local build (`dist/index.js`) of the suite,
`--built` uses the examples as they are.
"""

import argparse
import concurrent.futures
import json
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import time

SUITE = "v0.2.0"  # https://github.com/modelcontextprotocol/conformance
REVISIONS = ("2025-11-25", "2026-07-28")
ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(suite: list[str], side: str, revision: str) -> tuple[str, str, list[str]]:
    out = BUILD / "conformance" / f"{side}-{revision}"
    shutil.rmtree(out, ignore_errors=True)
    server = None
    if side == "server":
        port = free_port()
        server = subprocess.Popen([BUILD / "everything-server", str(port)], stderr=subprocess.DEVNULL)
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.05)
        target = ["--url", f"http://localhost:{port}/mcp"]
    else:
        target = ["--command", str(BUILD / "everything-client")]
    try:
        done = subprocess.run([*suite, side, *target, "--requirements", revision, "-o", out],
                              capture_output=True, text=True, cwd=ROOT, check=False)
    finally:
        if server:
            server.terminate()
            server.wait()
    text = re.sub(r"\x1b\[[0-9;]*m", "", done.stdout + done.stderr)
    problems = []
    for file in sorted(out.rglob("checks.json")):
        scenario = re.sub(r"-\d{4}-\d\d-\d\dT.*", "", str(file.parent.relative_to(out)))
        for check in json.loads(file.read_text()):
            if check["status"] in ("FAILURE", "WARNING"):
                problems.append(f"  {check['status']} {scenario} {check['id']}: {check.get('errorMessage')}")
    return f"{side} {revision}", text, problems if done.returncode == 0 or problems else [text[-2000:]]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("side", nargs="?", choices=("server", "client"))
    parser.add_argument("--suite")
    parser.add_argument("--built", action="store_true")
    args = parser.parse_args()
    suite = ["node", args.suite] if args.suite else ["npx", "-y", f"@modelcontextprotocol/conformance@{SUITE.removeprefix('v')}"]
    sides = [args.side] if args.side else ["server", "client"]
    for side in [] if args.built else sides:
        subprocess.run(["blood", "build", "--dev", f"mcp.everything.{'main' if side == 'server' else 'client.main'}", "-o", BUILD / f"everything-{side}"],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    bad = False
    with concurrent.futures.ThreadPoolExecutor() as pool:
        for name, text, problems in pool.map(lambda job: run(suite, *job), [(s, r) for s in sides for r in REVISIONS]):
            total = re.search(r"Total: (\d+) passed, (\d+) failed", text)
            print(f"{name}: {total[0] if total else 'no result'}")
            print(*problems, sep="\n", end="\n" if problems else "")
            bad |= total is None or total[2] != "0"
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
