#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d /private/tmp/uma349run.XXXXXX)
echo "$out"
xcrun clang -Wall -O2 -fobjc-arc probe.m -framework Foundation -framework Metal -o "$out/probe"
"$out/probe" | tee "$out/samples.txt"
