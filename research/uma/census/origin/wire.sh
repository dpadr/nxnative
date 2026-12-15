#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
d=$(mktemp -d /private/tmp/uma349wire.XXXXXX)
xcrun clang -Wall -O2 -fobjc-arc -mmacosx-version-min=15.0 wire.m -framework Foundation -framework Metal -o "$d/test"
"$d/test"
