#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ${1:-} == smoke ]]; then
  test -s probe.m
  python3 -B review.py smoke
  exit
fi
[[ ${RQ_LOCKED:-} == 1 ]]
dir=$(mktemp -d "${TMPDIR:-/tmp}/tex356.XXXXXX")
xcrun --sdk macosx clang -fobjc-arc -O2 probe.m -framework Metal -framework Foundation -o "$dir/test"
"$dir/test" |tee samples.txt
python3 -B review.py samples.txt
