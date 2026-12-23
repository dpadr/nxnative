#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$1
game=${2:-0400486024DEC000}
profile=$(mktemp -d)
trap 'rm -f "$profile/game_profile.h"; rmdir "$profile"' EXIT
python3 -B "$root/dm/games/game.py" header "$game" "$profile/game_profile.h"
python3 -B -m unittest discover tests
nvn="$root/dm/gfx/nvn"
python3 instrument.py "$nvn/nvn_mtl.m" --stats | xcrun clang -x objective-c -fsyntax-only -fobjc-arc \
    -mmacosx-version-min=26.0 -I"$nvn" -I"$nvn/include" -I"$profile" \
    -I"$root/dm/third_party/vulkan-headers/include" -
