#!/bin/zsh
# T-350 ledger before/after (author 12-14): ledger.py per arm over the T-348 capture (SASS/IR/SPIR-V are main's: B3 rows keep MSL/AIR/AGX only)
export PATH=$HOME/kit/bin:$PATH; T=$HOME/kit/t348; cd $HOME/kit/t350
for g in oot:0400486024DEC000:keys_oot.txt prag:0400C76024710000:keys_pragmata.txt; do
  n=${g%%:*}; r=${g#*:}; id=${r%%:*}; k=${r#*:}; pkg=$HOME/kit/$id/pkg; [ $n = oot ] && pkg=$HOME/kit/oot/pkg
  for a in main b3; do
    ag=(); [ -f ledger/agx-$a-$n.tsv ] && ag=(--agx AGX-t350-$a=ledger/agx-$a-$n.tsv)
    ~/kit/venv/bin/python $T/tk/layer-ledger/ledger.py --tools $T/nx2/dm/tools --cap $T/$n/cap --lib $(ls -d out/$a-$n/lib/b-*.img) --pkg $pkg --game $T/nx2/dm/games/$id \
      --keys $T/$k --out ledger/ledger-$a-$n.tsv --sm86 $T/ref/sm86_audit.py --agx-check $HOME/kit/agx/agx_check.py $ag > ledger/ledger-$a-$n.out 2>&1; echo "$a $n rc=$?"
  done
done
