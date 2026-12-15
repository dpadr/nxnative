#!/bin/zsh
set -euo pipefail
[[ ${RQ_LOCKED:-0} == 1 ]]
cd /Users/d/Games/OOT/0400486024DEC000-work/t349/flat-main
[[ $(git rev-parse HEAD) == c0c465fae981cc9b35f61e4042525d8ab8767568 ]]
X=/Volumes/2TB/nxnative-external
export PATH="/Users/d/Games/macnative-venv/bin:$PATH"
python3 -B scripts/regress.py --root "$X/OoT/0400486024DEC000-work/t349-regress-b1" --games-dir "$X" check --quick --baseline c0c465fae --candidate worktree --jobs 4 --games 0400486024DEC000,010020D01AD24000,0100F2C0115B6000,0400FF500E34A001,040074A01BF12000
