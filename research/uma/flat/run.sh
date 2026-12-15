#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d /private/tmp/uma349flat.XXXXXX)
echo "$out"
xcrun clang -O2 -Wall -fobjc-arc -mmacosx-version-min=15.0 probe.m -framework Foundation -framework Metal -o "$out/probe"
"$out/probe" | tee "$out/result.txt"
