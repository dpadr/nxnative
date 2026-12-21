#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -f "$work/test" "$work/capture"; rmdir "$work"' EXIT
xcrun clang -mmacosx-version-min=26.0 -fobjc-arc -framework Metal -framework Foundation tests/metal.m -o "$work/test"
DM_WORK_OUT="$work/capture" DM_WORK_FRAME=0 DM_WORK_VIS=1 DM_WORK_BYTES=1 DM_WORK_INDEX=1 "$work/test"
python3 -B - "$work/capture" <<'PY'
import sys
import geometry, visibility, bandwidth, capture
lines = list(capture.records(open(sys.argv[1])))
rows = list(visibility.analyze(lines))
assert [r[-1] for r in rows] == [256, 0, 256, 0, 256, 0, 256, 0], lines
assert rows[4][4] == "1"
indices = list(geometry.analyze(lines))
assert [r[4] for r in indices[7:]] == ["missing"]*4, lines
assert [r[-1] for r in indices[:7]] == ['-', '-', '1', '2', '2', '1', '2'], lines
assert bandwidth.analyze(lines)['bytes']['store'] == 4096, lines
print("Metal fixture passed")
PY
