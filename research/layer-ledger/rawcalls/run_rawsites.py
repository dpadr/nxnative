#!/usr/bin/env python3
# T-348: re-translate captured jobs with xlate_ir3 (DumpRawSites) and write <out>/<key>.raw.jsonl + .spvmatch.
# run_rawsites.py <cap dir> <keys file> <out dir>
import json, os, subprocess, sys, tempfile
cap, keys, out = sys.argv[1:4]
T = os.path.expanduser('~/kit/t348'); dn = os.path.expanduser('~/kit/dotnet10/dotnet')
os.makedirs(out, exist_ok=True)
for key in [l.split()[0] for l in open(keys) if l.strip() and not l.startswith('#')]:
    jp = os.path.join(cap, key + '.job.json')
    if not os.path.exists(jp): print(key, 'nojob'); continue
    job = json.load(open(jp)); job['code'] = os.path.join(cap, key + '.code.bin')
    dump = os.path.join(out, key + '.raw.jsonl')
    if os.path.exists(dump): os.unlink(dump)
    with tempfile.TemporaryDirectory() as td:
        one = os.path.join(td, 'job.json'); json.dump([job], open(one, 'w'))
        r = subprocess.run([dn, T + '/xlate_ir3/dmsh_xlate.dll', one, td], capture_output=True, text=True,
                           env={**os.environ, 'DMSH_IRDUMP': dump, 'DOTNET_ROOT': os.path.dirname(dn)})
        a, b = os.path.join(td, key + '.spv'), os.path.join(cap, key + '.spv')
        st = 'missing' if not (os.path.exists(a) and os.path.exists(b)) else ('same' if open(a, 'rb').read() == open(b, 'rb').read() else 'differs')
    print(key, st, r.returncode)
