#!/bin/zsh
set -euo pipefail
D=${0:A:h}
zsh "$D/shaders.sh" "$1" build
zsh "$D/play.sh" "$1" audit
zsh "$D/play.sh" "$1" time
