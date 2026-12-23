#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d /private/tmp/uma349mem.XXXXXX)
echo "$out"
xcrun clang -O2 -Wall -fobjc-arc -mmacosx-version-min=15.0 probe.m -framework Metal -framework Foundation -o "$out/probe"
if [[ ${1:-} == --wire ]]; then export WIRE=1; fi
if [[ ${1:-} == --settle ]]; then export WIRE=1 LONG_WIRE=1; fi
if [[ ${1:-} == --active ]]; then export WIRE=1 ACTIVE_WIRE=1; fi
for mode in whole all grow rotate release release rotate grow all whole; do
    "$out/probe" "$mode" | tee -a "$out/samples.txt"
done
