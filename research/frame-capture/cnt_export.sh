#!/bin/zsh
# cnt_export.sh <run dir> [trace] [out dir] (T-301 step 3A, 2026-12-07): export a counter + shader-profiler trace's tables to TSV (mst_parse.py),
# default trace <run>/cnt.trace, out <run>/cnt. XML is deleted once its TSV is written. Exit 1 if the counter table is empty.
set -u
R=$1; T=${2:-$R/cnt.trace}; X=${3:-$R/cnt}; D=${0:A:h}; mkdir -p $X
xcrun xctrace export --input $T --toc > $X/toc.xml 2>$X/export.err || { echo "cnt_export: --toc failed"; exit 1; }
for t in metal-gpu-intervals gpu-counter-info gpu-counter-value metal-gpu-counter-intervals metal-shader-profiler-intervals metal-shader-profiler-shader-list \
         gpu-shader-profiler-interval gpu-shader-profiler-sample gpu-performance-state-intervals metal-gpu-counter-profile metal-object-label \
         graphics-compiler-activity-intervals; do
  grep -q "schema=\"$t\"" $X/toc.xml || { echo "$t: not in trace"; continue; }
  xcrun xctrace export --input $T --xpath "/trace-toc/run[@number=\"1\"]/data/table[@schema=\"$t\"]" > $X/$t.xml 2>>$X/export.err
  python3 $D/mst_parse.py $X/$t.xml $X/$t.tsv && rm -f $X/$t.xml
  echo "$t: $(( $(wc -l < $X/$t.tsv) - 1 )) rows"
done
# Phase 4.2: the shader list is an attach-time snapshot that can come out empty (12-08); say how many dmhost rows it has
[ -f $X/metal-shader-profiler-shader-list.tsv ] && echo "SHADER_LIST dmhost rows: $(awk -F'\t' 'NR==1{for(i=1;i<=NF;i++) if($i=="process") c=i; next} c && $c ~ /^dmhost/{n++} END{print n+0}' $X/metal-shader-profiler-shader-list.tsv)"
[ -s $X/gpu-counter-value.tsv ] && [ $(wc -l < $X/gpu-counter-value.tsv) -gt 1 ] || { echo "cnt_export: no counter values"; exit 1; }
