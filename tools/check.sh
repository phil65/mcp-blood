#!/bin/sh
# Every check of this repository. The official conformance suite runs through `npx`; $SUITE can name
# a local build of it (`dist/index.js`).
set -eu
cd "$(dirname "$0")/.."

python3 -I tools/generate.py --check
blood check
blood lint
blood test
# One build after the other: Blood stops a build when a newer one starts.
for p in roundtrip:roundtrip list_tools:list-tools echo:echo-server live:live-check everything:everything-server everything.client:everything-client; do
    blood build --dev "mcp.${p%:*}.main" -o "build/${p#*:}"
done
build/list-tools build/echo-server 2>&1 | grep -q '^echo: Says it again.'

# The rest at the same time; `wait` gives the result of each.
jobs=
python3 -I tools/conformance.py --built ${SUITE:+--suite "$SUITE"} & jobs="$jobs $!"
python3 -I tools/live.py --built & jobs="$jobs $!"
for seed in 1 2 3 4; do python3 -I tools/roundtrip.py build/roundtrip $seed & jobs="$jobs $!"; done
failed=0
for j in $jobs; do wait "$j" || failed=1; done
exit $failed
