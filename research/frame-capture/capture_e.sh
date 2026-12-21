#!/bin/zsh
setopt no_bg_nice
{   # parsed whole before it runs
# capture_e.sh (T-301 step 3A, 2026-12-07): one Relaxed DM_NVN_CMDLOG capture with a GPU-counter + shader-profiler trace attached inside its
# window, on a host built with patches/ (see README.md, "Running a capture" for every variable).
#   Paths (no defaults inside a game folder): WORK (required: runs go to $WORK/runs/<TAG>, scratch to $WORK/scratch/frame-capture),
#   HARNESS (default $WORK: holds route4.sh, which launches APP with the env, KEYS, SAVE and END and honours <run>/abort.txt, and ownhost.sh,
#   which prints this run's dmhost pid), APP (the Mac app with the patched host), PSO (pipeline archive, APFS-cloned per run), KEYS, SAVE,
#   CHECK_DIR (default $WORK/checks: check-<TAG>.txt), CONDITIONS (optional: a script printing GPU clock / power / die temperature for a run),
#   REF (optional: an uninstrumented capture of the same scene for `counters_join.py ratio`).
#   SCENE        a label (kk, ct = OoT parked stills, Kokiri / Castle Town); EXT_RUNNER (optional): a runner script for another game, called as
#                `env HB=<host> WIN=<win> END=<end> zsh $EXT_RUNNER <TAG>` instead of route4.sh (it was used for Donkey Kong Bananza: WIN 3600:450, CNT_AT -200).
#   TEMPLATE     REQUIRED: the Instruments template set up by hand (path to a .tracetemplate, or a template name). The counter profile cannot
#                be set from the CLI, so it lives in the template. No default: the script stops without it.
#   At frame F0+CNT_AT (60): `xctrace record --template $TEMPLATE --attach <own dmhost> --time-limit ${CNT_S}s` into runs/<tag>/cnt.trace.
#   Watchdog: past its limit, SIGINT to our own xctrace pid once the trace stops growing (below). END is set high so the host stays alive >= 60 s past the trace
#   (an earlier run's host exited before the trace finalised); the post step checks it from game.log's mtime vs xctrace's exit.
#   Then (spec A.3) a 2 s attach with TEMPLATE2 ('Game Performance Overview'), --toc + schemas only, deleted.
#   Then export (cnt_export.sh) to runs/<tag>/cnt/*.tsv, delete cnt.trace unless KEEP=1, counters_join.py join + ratio vs REF (when set). Needs >= 25 GB free.
#   Stops via abort.txt (route4 / capture_dk watch it); never kills a host. Counter-run frame times are never a verdict (~14 fps under counters).
# Phase 4 (12-08):
#   4.5B CNT_AT may be negative (attach before F0): xctrace --attach takes ~120 frames on OoT, ~260 on DK before it records, so the defaults
#        are kk/ct CNT_AT -60 (WIN 1800:300), dk CNT_AT -200 with WIN 3600:450. After the export, mst_join.py must find >= 30 labeled
#        frames inside the CMDLOG window, else [RED] and exit 4 (12-07 dk recorded after the window closed).
#   4.2  SHADER_PROF=1: cold archive (no DM_PSO_ARCHIVE, DM_PSO_PREPARE=0) so pipelines compile in the run, CNT_S 12, and a second 2 s attach
#        with TEMPLATE right after (sl.trace -> cnt/sl/): metal-shader-profiler-shader-list is a snapshot Instruments takes ~1 s into a
#        recording (12-08: all 13108 dmhost rows of t301e-cnt-ct-a at 1.01-1.05 s; ct-b, kk-a, kk-b, dk got 0 rows for every process), so a
#        second snapshot of the same process backs it up (PC ranges hold within one process). counters_join then runs with SHADER_PROF_REQ=1.
#        No ratio vs the step-2c run (cold pipelines perturb it). Keep warm counter runs (SHADER_PROF=0) separate.
# T-332 (12-09; t301-42-ct: xctrace stuck in "Stopping recording..." after the host reached END and exited, SIGINT ignored, killed only at the
#   job cap 3 h later, 40K trace): (1) the run no longer ends at END: route4/capture_dk get END+END_EXTRA (12000) and cnt_run ends it through
#   abort.txt ("capture_e end", not a guard) once every xctrace has exited, HOLD_S (60) s have passed and frame END is reached (bounds: the
#   watchdogs below, TMO 2400 s). (2) watchdog per recording, bounded by progress past the limit: SIGINT once the trace has not grown for CNT_STALL (300) s, or at
#   limit+CNT_MAX (900) s; SIGKILL CNT_KILL (60) s later, both in cnt.txt. xctrace's log is block-buffered, so its phase lines cannot be used,
#   and a fixed SIGINT at limit+120 s killed slow stops and saves.
#   (3) [RED] + exit 4 when the counter trace was SIGKILLed or is under CNT_MINKB (1024) KB. XCTRACE overrides "xcrun xctrace" (smoke stubs).
# CAP_VOL=<dir> (optional): the run folder lives in <dir>/<tag> with runs/<tag> a symlink to it; the 25 GB check applies to <dir>,
#   the work volume needs 8 GB (pipeline archive copy, logs).
# DRY=1: checks only. Run alone under a run lock (RQ_LOCKED=1).
set -u
W=${WORK:?WORK (the folder for runs and scratch)}; H=${HARNESS:-$W}; D=${0:A:h}; CD=${CHECK_DIR:-$W/checks}; mkdir -p $CD
EXT=${EXT_RUNNER:-}; COND=${CONDITIONS:-}; REF=${REF:-}
SCENE=${SCENE:?SCENE label}; TAG=${TAG:?TAG}; TEMPLATE=${TEMPLATE:-}; TEMPLATE2=${TEMPLATE2:-Game Performance Overview}
SHADER_PROF=${SHADER_PROF:-0}; CNT_AT=${CNT_AT:--60}; CNT_S=${CNT_S:-$([ $SHADER_PROF = 1 ] && echo 12 || echo 3)}; KEEP=${KEEP:-0}; R=$W/runs/$TAG
CNT_KILL=${CNT_KILL:-60}; CNT_STALL=${CNT_STALL:-300}; CNT_MAX=${CNT_MAX:-900}; HOLD_S=${HOLD_S:-60}; END_EXTRA=${END_EXTRA:-12000}; CNT_MINKB=${CNT_MINKB:-1024}; XC=${XCTRACE:-xcrun xctrace}
APP=${APP:-}; PSO=${PSO:-}; KEYS=${KEYS:-}; SAVE=${SAVE:-}; HB=${HB:-}; WIN=${WIN:-$([ $SHADER_PROF = 1 ] && echo 1800:600 || echo 1800:300)}
COMMON="DM_OPMODE=0 DM_DYNAMIC_RESOLUTION=0 DM_UPSCALER=metalfx DM_FPS_HOLD=off DM_FPS_TARGET=60 DM_FRAMEGEN=0 DM_PSO_PREPARE=$([ $SHADER_PROF = 1 ] && echo 0 || echo 1) DM_GUEST_FILE=1"
F0=${WIN%%:*}; NF=${WIN#*:}; END=${END:-$((F0 + 4200))}   # ~140 s past F0 at ~30 fps (DK used F0 + 6000)
[ -n "$TEMPLATE" ] || { echo "capture_e: TEMPLATE not set (the user's Instruments template with the counter profile)"; exit 2; }
case $TEMPLATE in /*) [ -e "$TEMPLATE" ] || { echo "capture_e: missing template $TEMPLATE"; exit 2; };; esac
for x in $H/ownhost.sh $D/cnt_export.sh $D/mst_parse.py $D/frame_capture.py $D/cmdlog_check.py ${COND:+$COND}; do [ -e "$x" ] || { echo "capture_e: missing $x"; exit 2; }; done
if [ -n "$EXT" ]; then [ -e "$EXT" ] && [ -x "$HB" ] || { echo "capture_e: EXT_RUNNER needs the runner and HB (its dmhost)"; exit 2; }
else [ -n "$APP" ] && [ -n "$KEYS" ] && [ -n "$SAVE" ] && { [ $SHADER_PROF = 1 ] || [ -n "$PSO" ]; } || { echo "capture_e: set APP, KEYS, SAVE and PSO (PSO not with SHADER_PROF=1)"; exit 2; }
  for x in "$APP/Contents/MacOS/dmhost" ${PSO:+$PSO} $KEYS $SAVE $H/route4.sh; do [ -e "$x" ] || { echo "capture_e: missing $x"; exit 2; }; done; fi
CAP_VOL=${CAP_VOL:-}; if [ -n "$CAP_VOL" ]; then [ -d "$CAP_VOL" ] || { echo "capture_e: CAP_VOL $CAP_VOL is not mounted"; exit 2; }
  free=$(df -g "$CAP_VOL" | awk 'NR==2{print $4}'); wfree=$(df -g $W | awk 'NR==2{print $4}')
else free=$(df -g $W | awk 'NR==2{print $4}'); wfree=$free; fi
[ $SHADER_PROF = 1 ] && [ -n "$EXT" ] && { echo "capture_e: SHADER_PROF=1 is for the route4.sh path (an EXT_RUNNER sets its own archive)"; exit 2; }
[ "${DRY:-0}" = 1 ] && { echo "DRY OK: $TAG scene $SCENE win $WIN end $END (+$END_EXTRA, held until xctrace exits + ${HOLD_S}s) watchdog stall ${CNT_STALL}s / max +${CNT_MAX}s INT +${CNT_KILL}s KILL template '$TEMPLATE' at F0+$CNT_AT (frame $((F0 + CNT_AT))) for ${CNT_S}s, shader_prof $SHADER_PROF, keep $KEEP, free ${free} GB"; exit 0; }
[ "${RQ_LOCKED:-0}" = 1 ] || { echo "capture_e: run it alone on an idle machine under a run lock (set RQ_LOCKED=1 to confirm)"; exit 1; }
[ "$free" -ge 25 ] || { echo "capture_e: ${free} GB free < 25${CAP_VOL:+ on $CAP_VOL}"; exit 1; }
[ -e $R ] && { echo "capture_e: runs/$TAG exists"; exit 2; }
[ "$wfree" -ge 8 ] || { echo "capture_e: work volume ${wfree} GB free < 8"; exit 1; }
if [ -n "$CAP_VOL" ]; then [ -e "$CAP_VOL/$TAG" ] && { echo "capture_e: $CAP_VOL/$TAG exists"; exit 2; }
  mkdir -p "$CAP_VOL/$TAG" && ln -s "$CAP_VOL/$TAG" $R || { echo "capture_e: cannot place runs/$TAG on $CAP_VOL"; exit 1; }; echo "capture_e: runs/$TAG -> $CAP_VOL/$TAG"; fi
cd $W || exit 97
fr() { awk -F'\t' '$2=="@frame_ms"{f=$1} END{print f+0}' $R/frames.tsv 2>/dev/null; }
cnt() {   # waits for F0+CNT_AT, attaches the counter trace, then the 2 s overview; writes $R/cnt.txt
  local f=0 p= w=0 xp t0 t1
  while [ $w -lt 2400 ]; do sleep 2; w=$((w+2)); [ -f $R/abort.txt ] && return 1; f=$(fr); [ "${f:-0}" -ge $((F0 + CNT_AT)) ] && break; done
  p=$(zsh $H/ownhost.sh $R/memstat.tsv $R/game.log); [ -n "$p" ] || { echo "cnt: no dmhost of this run (frame $f)" | tee -a $R/cnt.txt; return 1; }
  t0=$(date +%s); echo "cnt: attach $p at frame $f ($(date +%T)) template '$TEMPLATE'" | tee -a $R/cnt.txt
  xrec cnt $CNT_S "$TEMPLATE" $R/cnt.trace $R/xctrace.log; local rc=$?; t1=$(date +%s)
  echo "cnt: xctrace rc $rc after $((t1 - t0)) s, at frame $(fr), $(du -sh $R/cnt.trace 2>/dev/null | cut -f1); host $(kill -0 $p 2>/dev/null && echo alive || echo GONE)" | tee -a $R/cnt.txt
  echo "xctrace_rc	$rc" >> $R/cnt.txt; echo "xctrace_end_epoch	$t1" >> $R/cnt.txt
  [ $rc = 137 ] && { echo "cnt: xctrace was SIGKILLed: no sl/gpo attach" | tee -a $R/cnt.txt; return 1; }
  [ $SHADER_PROF = 1 ] && kill -0 $p 2>/dev/null && {   # 4.2: a second shader-list snapshot of the same process
    xrec sl 2 "$TEMPLATE" $R/sl.trace $R/xctrace-sl.log; echo "sl: rc $? at frame $(fr)" | tee -a $R/cnt.txt; }
  [ -n "$TEMPLATE2" ] && kill -0 $p 2>/dev/null && {
    xrec gpo 2 "$TEMPLATE2" $R/gpo.trace $R/xctrace-gpo.log; echo "gpo: rc $? at frame $(fr)" >> $R/cnt.txt
    [ -d $R/gpo.trace ] && { ${=XC} export --input $R/gpo.trace --toc > $R/gpo-toc.xml 2>/dev/null; rm -rf $R/gpo.trace; } }
  return 0
}
xrec() {   # <label> <limit s> <template> <out> <log>: one attach to $p, bounded (T-332): SIGINT past the limit on CNT_STALL s without trace growth or at limit+CNT_MAX, SIGKILL CNT_KILL s later
  local lab=$1 lim=$2 xp wd rc
  ${=XC} record --template "$3" --attach $p --time-limit ${lim}s --output $4 > $5 2>&1 & xp=$!
  ( s=0; i=0; sz=-1; gs=0; while kill -0 $xp 2>/dev/null; do sleep 2; s=$((s + 2))
      if [ $i = 0 ] && [ $s -ge $lim ]; then
        if [ $((s % 10)) = 0 ]; then n=$(du -sk $4 2>/dev/null | cut -f1); [ "${n:-0}" != "$sz" ] && { sz=${n:-0}; gs=$s; }; fi
        [ $gs -lt $lim ] && gs=$lim
        if [ $((s - gs)) -ge $CNT_STALL ] || [ $s -ge $((lim + CNT_MAX)) ]; then i=1; ks=$s; echo "$lab: watchdog SIGINT xctrace $xp at ${s} s ($(date +%T), frame $(fr)): trace ${sz} KB, no growth for $((s - gs)) s" >> $R/cnt.txt; kill -INT $xp 2>/dev/null; fi
        continue; fi
      if [ $i = 1 ] && [ $s -ge $((ks + CNT_KILL)) ]; then echo "$lab: watchdog SIGKILL xctrace $xp at ${s} s ($(date +%T)): still running ${CNT_KILL} s after SIGINT" >> $R/cnt.txt; kill -KILL $xp 2>/dev/null; break; fi
    done ) & wd=$!
  wait $xp; rc=$?; kill $wd 2>/dev/null; wait $wd 2>/dev/null
  return $rc
}
cnt_run() {   # T-332: cnt, then end the run itself (abort.txt) once xctrace is gone + HOLD_S, at frame >= END, while this run's host lives
  cnt; local c=$? xe=$(date +%s) n=0 g=0
  while [ ! -f $R/abort.txt ]; do   # the host gone for 3 checks in a row (30 s): route4 ends by itself
    [ $((n % 5)) = 0 ] && { [ -n "$(zsh $H/ownhost.sh $R/memstat.tsv $R/game.log)" ] && g=0 || g=$((g + 1)); [ $g -ge 3 ] && break; }
    [ "$(fr)" -ge $END ] && [ $(( $(date +%s) - xe )) -ge $HOLD_S ] && {
      printf 'capture_e end\tnot a guard: xctrace done (cnt rc %s), held %s s, frame %s >= END %s (T-332)\n' $c $(( $(date +%s) - xe )) "$(fr)" $END > $R/abort.txt
      echo "cnt_run: ended the run at frame $(fr), $(( $(date +%s) - xe )) s after xctrace" >> $R/cnt.txt; break; }
    sleep 2; n=$((n + 1))
  done
}
if [ -n "$EXT" ]; then
  ( while [ ! -e $R/frames.tsv ]; do sleep 2; done; cnt_run ) & cp_=$!
  env HB=$HB WIN=$WIN END=$((END + END_EXTRA)) zsh $EXT $TAG; rc=$?
else
  PA=$W/scratch/frame-capture/pso-$TAG; rm -rf $PA; mkdir -p $W/scratch/frame-capture $R
  if [ $SHADER_PROF = 1 ]; then PAE=; else cp -c -R $PSO $PA || exit 1; PAE=DM_PSO_ARCHIVE=$PA; fi   # 4.2: cold archive
  cnt_run & cp_=$!
  env MAXGB=12 SWAPGB=8 ENC_THREAD=1 TMO=2400 KEYS=$KEYS SAVE=$SAVE END=$((END + END_EXTRA)) zsh $H/route4.sh "$APP" $TAG ${=COMMON} ${=PAE} DM_NVN_CMDLOG=$WIN:mid=relaxed:$R/cmdlog.tsv; rc=$?
  rm -rf $PA
  python3 $D/cmdlog_check.py $R $F0 $NF | tee -a $CD/check-$TAG.txt
  python3 $D/frame_capture.py $R | tee -a $CD/check-$TAG.txt
  [ -n "$COND" ] && echo "clock and heat: $(/usr/bin/python3 $COND $R 2>&1 | tail -1)" | tee -a $CD/check-$TAG.txt
fi
wait $cp_
le=$(stat -f %m $R/game.log 2>/dev/null); xe=$(awk -F'\t' '$1=="xctrace_end_epoch"{print $2}' $R/cnt.txt 2>/dev/null)
echo "host alive past the trace: $(( ${le:-0} - ${xe:-0} )) s (need >= 60)" | tee -a $R/cnt.txt
[ -d $R/cnt.trace ] || { echo "[RED] capture_e: no cnt.trace" | tee -a $R/cnt.txt $CD/check-$TAG.txt; exit 4; }
xr=$(awk -F'\t' '$1=="xctrace_rc"{print $2}' $R/cnt.txt); kb=$(du -sk $R/cnt.trace | cut -f1)   # T-332: a killed or empty recording is no trace
if [ "${xr:-x}" = 137 ] || [ "${kb:-0}" -lt $CNT_MINKB ]; then
  echo "[RED] capture_e: counter trace unusable: xctrace rc ${xr:-?}$([ "${xr:-}" = 137 ] && echo ' (SIGKILLed by the watchdog)'), ${kb} KB (empty under $CNT_MINKB KB); trace kept, not exported" | tee -a $R/cnt.txt $CD/check-$TAG.txt; exit 4; fi
zsh $D/cnt_export.sh $R || { echo "capture_e: export failed; trace kept"; exit 1; }
[ -d $R/sl.trace ] && { zsh $D/cnt_export.sh $R $R/sl.trace $R/cnt/sl | tee -a $R/cnt.txt; }   # 4.2 snapshot (its counter check may fail: the list is what counts)
[ $KEEP = 1 ] || { rm -rf $R/cnt.trace $R/sl.trace; echo "cnt.trace deleted (KEEP=0)"; }
# 4.5B overlap guard: labeled MST frames inside the CMDLOG window
ov=$(python3 $D/mst_join.py $R/cnt/metal-gpu-intervals.tsv $R/cmdlog.tsv 2>&1 | sed -n 's/^frames [0-9]*-[0-9]* (\([0-9]*\)).*/\1/p' | head -1)
echo "OVERLAP labeled frames in the CMDLOG window: ${ov:-0} (need >= 30)" | tee -a $R/cnt.txt $CD/check-$TAG.txt
[ "${ov:-0}" -ge 30 ] || { echo "[RED] capture_e: counter trace overlaps the CMDLOG window by ${ov:-0} frames (< 30); CNT_AT $CNT_AT" | tee -a $CD/check-$TAG.txt; exit 4; }
env SHADER_PROF_REQ=$SHADER_PROF python3 $D/counters_join.py join $R 2>&1 | grep -v '^counters (' | tee -a $CD/check-$TAG.txt; jrc=${pipestatus[1]}
[ $SHADER_PROF = 0 ] && [ -n "$REF" ] && [ -s $REF/timeline.tsv ] && python3 $D/counters_join.py ratio $R $REF 2>&1 | tee -a $CD/check-$TAG.txt
[ $rc = 0 ] && rc=$jrc
exit $rc
}; exit
