"""Compare the queued T-337 app with existing T-323 stats. No GPU, no extraction."""
import hashlib
import csv
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode=True
root=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root/'harness'),str(root/'t337/tree/dm/tools')]
from fsbench_fc import IN_GAME_FC
import shader_lib

drive=Path('/Volumes/2TB/nxnative-external')
app=drive/'PRAGMATA/t337/apps/PRAGMATA t337-hint.app/Contents/PlugIns/ShaderLibraries.bundle/Contents/Resources/msl'
ref=drive/'t323-pragmata/base'
lib='b-97977ce15a1e.img'
image=shader_lib.view(str(app/lib))
base=shader_lib.view(str(ref/lib))
with (ref/'stats-fcA-pscs/stats.jsonl').open() as f:
    stats={r['key']:r['kv'] for r in map(json.loads,f) if r['stage']=='ps' and r['ok'] and r['fc']==IN_GAME_FC}
with (root/'t349/hot.tsv').open() as f:
    rows=[r for r in csv.DictReader(f,delimiter='\t') if r['game']=='pragmata']
if len({r['key'] for r in rows})!=52:
    sys.exit('Unexpected hot list')
w=csv.writer(sys.stdout,delimiter='\t',lineterminator='\n')
w.writerow('key historical_pass historical_draws_per_frame raw_sites base_sites storage_slots same_binary same_legacy_source legacy_raw_sites legacy_base_sites source_sha256 fc regs spill_bytes instr'.split())
for row in rows:
    key=row['key']
    name=key+'_b.metallib'
    code=(image/(key+'_b.metal')).read_bytes().decode()
    match=(image/name).read_bytes()==(base/name).read_bytes()
    kv=stats.get(key,{}) if match else {}
    sweep=(root/'t310/agx-eval/base/pragmata/b-678ec29da40b'/(key+'_b.metal')).read_text()
    old_calls=[max(0,len(re.findall(r'\bdmsh_raw_'+name+r'\w*\(',sweep))-1) for name in ('find','base')]
    calls=[max(0,len(re.findall(r'\bdmsh_raw_'+name+r'\w*\(',code))-1) for name in ('find','base')]
    slots=len(re.findall(r'\* fp_s\d+ \[\[id',code))
    w.writerow([key,row['pass_set'],row['events_per_frame'],*calls,slots,int(match),int(sweep==code),*old_calls,hashlib.sha256(code.encode()).hexdigest(),IN_GAME_FC,
                *[kv.get(metric,'') for metric in ('regs','spill','instr')]])
