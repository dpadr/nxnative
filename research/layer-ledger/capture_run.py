#!/usr/bin/env python3
"""T-348 layer ledger: run dmsh_build.py unchanged and capture what each layer sees.

    capture_run.py <nxnative tree>/dm/gfx/tools/dmsh_build.py <dmsh_build arguments...>

dmsh_build.py runs as __main__ in this process (its own tool-lock check, its own translator: the chain's committed
dmsh_xlate). The only hook is around subprocess.run: when the command is the chain translator (`<XLATE> <jobs.json> <dir>`),
the call runs as usual, then for each job in the batch:
  - the job JSON, its guest code, and the stock .spv / .res.json go to LEDGER_DIR/cap/<key>.*;
  - the research translator (LEDGER_IRXLATE, dmsh_xlate.dll built from the same source plus ryujinx/0001-ir-ledger-dump*.patch,
    run with `dotnet`) translates the job alone with DMSH_IRDUMP=LEDGER_DIR/cap/<key>.ir.jsonl, and
    LEDGER_DIR/cap/<key>.spvmatch records whether its SPIR-V is byte-identical to the stock one ('same' / 'differs' / 'missing').
Nothing the research translator writes reaches dmsh_build. Env: LEDGER_DIR, LEDGER_IRXLATE, LEDGER_DOTNET (default dotnet), LEDGER_KEYS (keys file: IR only for those).
"""
import json, os, runpy, shutil, subprocess, sys, tempfile

cap = os.path.join(os.environ['LEDGER_DIR'], 'cap'); os.makedirs(cap, exist_ok=True)
irx, dotnet = os.environ.get('LEDGER_IRXLATE'), os.environ.get('LEDGER_DOTNET', 'dotnet')
# LEDGER_KEYS=<keys file>: only these keys get the IR re-translation (pair dependencies of a key are built too, and a dotnet start each is slow)
only = {l.split()[0][:16] for l in open(os.environ['LEDGER_KEYS']) if l.strip() and not l.startswith('#')} if os.environ.get('LEDGER_KEYS') else None
_run = subprocess.run


def capture(jobs_path, outdir):
    for job in json.load(open(jobs_path)):
        key = job['key']
        try: shutil.copyfile(job['code'], os.path.join(cap, key + '.code.bin'))
        except OSError: pass
        json.dump(job, open(os.path.join(cap, key + '.job.json'), 'w'), indent=1)
        for ext in ('.spv', '.res.json'):
            p = os.path.join(outdir, key + ext)
            if os.path.exists(p): shutil.copyfile(p, os.path.join(cap, key + ext))
        if not irx or (only is not None and key not in only): continue
        with tempfile.TemporaryDirectory() as td:
            one = os.path.join(td, 'job.json'); json.dump([job], open(one, 'w'))
            ir = os.path.join(cap, key + '.ir.jsonl')
            if os.path.exists(ir): os.unlink(ir)
            rr = _run([dotnet, irx, one, td], capture_output=True, text=True, env={**os.environ, 'DMSH_IRDUMP': ir})
            a, b = os.path.join(td, key + '.spv'), os.path.join(outdir, key + '.spv')
            state = 'missing' if not (os.path.exists(a) and os.path.exists(b)) else ('same' if open(a, 'rb').read() == open(b, 'rb').read() else 'differs')
            open(os.path.join(cap, key + '.spvmatch'), 'w').write(state + '\n' + rr.stderr[-2000:])


def run(cmd, *a, **k):
    r = _run(cmd, *a, **k)
    if isinstance(cmd, (list, tuple)) and len(cmd) == 3 and os.path.basename(str(cmd[0])) == 'dmsh_xlate' and str(cmd[1]).endswith('.json'):
        capture(cmd[1], cmd[2])
    return r


subprocess.run = run
script = sys.argv[1]; sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
try:   # main (12-13) calls the translator through dmsh_pch.spawn_run, not subprocess.run
    import dmsh_pch
    _spawn = dmsh_pch.spawn_run
    def spawn_run(cmd, *a, **k):
        r = _spawn(cmd, *a, **k)
        if isinstance(cmd, (list, tuple)) and len(cmd) == 3 and os.path.basename(str(cmd[0])) == 'dmsh_xlate' and str(cmd[1]).endswith('.json'):
            capture(cmd[1], cmd[2])
        return r
    dmsh_pch.spawn_run = spawn_run
except (ImportError, AttributeError):
    pass
runpy.run_path(script, run_name='__main__')
