#!/usr/bin/env python3
"""Check mtlshim's output for t_mtlshim (MTLSHIM_FRAMES=1:2): usage check_draws.py <draws.tsv> <recipes.tsv> <shim log>."""
import csv, re, sys
from pathlib import Path

CMP = ['Never', 'Less', 'Equal', 'LessEqual', 'Greater', 'NotEqual', 'GreaterEqual', 'Always']   # MTLCompareFunction

def want_depth():
    """'<cmp>:<write>:' as t_mtlshim.m sets its depth-stencil state, read from the test's source."""
    t = (Path(__file__).parent / 't_mtlshim.m').read_text()
    c = re.search(r'depthCompareFunction\s*=\s*MTLCompareFunction(\w+)', t); w = re.search(r'depthWriteEnabled\s*=\s*(YES|NO)', t)
    if not c or not w or c.group(1) not in CMP: sys.exit('check_draws: cannot read the depth state from t_mtlshim.m')
    return f"{CMP.index(c.group(1))}:{1 if w.group(1) == 'YES' else 0}:"

def rows(p):
    with open(p, newline='') as f:
        return list(csv.DictReader(f, delimiter='\t'))

def main(draws, recipes, log):
    fails = []
    def want(c, msg):
        if not c: fails.append(msg)
    d, r, lg = rows(draws), rows(recipes), open(log).read()
    want('frame source: g_cur_frame' in lg, 'frame source is not the decoded g_cur_frame')
    want({x['frame'] for x in d} == {'1', '2'}, f"frames {sorted({x['frame'] for x in d})} != 1,2")
    spec = any(x['api'] == 'mtl4c-spec' for x in r)
    per = 4 if spec else 3
    want(len(d) == 2 * per, f'{len(d)} draws, want {2 * per}')
    dep = want_depth()
    named = set(re.findall(r'named at load: ([0-9a-f]{32}) \(source digest\)', lg))
    for x in d:
        want(x['label'].endswith(f'testkey d{per}'), f"label {x['label']}")
        want(x['recipe'] != '0', f"draw without recipe: {x}")
        if x['fs'] == 'main0_u':   # lib2: no host key, named by the shim at load
            want(re.fullmatch(r'[0-9a-f]{32}', x['fs_lib']) is not None and x['fs_lib'] in named, f"fs_lib {x['fs_lib']} (lib2) is not a source digest the shim logged")
        else:                      # lib: the host key g_lib_file, found through main_sym
            want(x['fs_lib'] == 'testkey_b.metallib', f"fs_lib {x['fs_lib']}")
        want(x['depth_cmp:write:stencil_front:back'].startswith(dep), f"depth {x['depth_cmp:write:stencil_front:back']}, want {dep}")
    by = {int(x['draw']): x for x in d if x['frame'] == '1'}
    want(by[0]['path'] == 'direct' and by[0]['fs_fc'] == '217=x80000000,218=0,219=0', f"draw 0: {by[0]['path']} {by[0]['fs_fc']}")
    want(by[1]['path'] == 'pre_fn' and by[1]['a2c'] == '1' and ':on:' in by[1]['colors'] and by[1]['instances'] == '2', f"draw 1: {by[1]}")
    want(by[2]['path'] == 'fn_off' and by[2]['fs'] == 'main0_u' and by[2]['kind'] == 'indexed' and by[2]['count'] == '6' and by[2]['instances'] == '3', f"draw 2: {by[2]}")
    want('218:0>1;' in by[2]['fs_fc'] and '219:0>1;' in by[2]['fs_fc'], f"draw 2 history: {by[2]['fs_fc']}")
    if spec:
        want(by[3]['api'] == 'mtl4c-spec' and by[3]['base'] not in ('0', '-1') and by[3]['path'] == 'pre_fn', f"draw 3: {by[3]}")
    want(len(r) >= 4, f'{len(r)} recipes')
    print('check_draws: ' + ('FAIL\n  ' + '\n  '.join(fails) if fails else f'ok ({len(d)} draws, {len(r)} recipes, specialization {"yes" if spec else "no"})'))
    return 1 if fails else 0

if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:4]))
