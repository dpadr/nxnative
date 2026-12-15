"""Offline T-349 sensitivity analysis. Values returned contain no guest addresses."""
import collections
import csv
from pathlib import Path
import re
import sys


def slot(addr, shift):
    return (((addr >> shift) * 0x9E3779B97F4A7C15) & ((1 << 64) - 1)) >> 54


def events(folder, keys):
    if 'DM_NVN_PASSDUMP_ALL=1' not in (folder/'run.env').read_text():
        raise ValueError('Need complete binding dump')
    current = {}
    with (folder/'game.log').open(errors='replace') as lines:
        for line in lines:
            if line.startswith('[pass] F2400 K '):
                w = line.split()
                current[w[3], w[4]] = w[5].split('=')[1][:16]
            elif line.startswith('[pass] F2400 B '):
                w = line.split()
                if w[5] not in ('cb', 'sbufp') or ' dummy ' in line:
                    continue
                addr, n = re.search(r'addr=(\w+) size=(\d+)', line).groups()
                span = int(addr, 0), int(n)
                if not all(span):
                    continue
                key = current.get((w[3], w[4]))
                hot = w[4]=='st1' and w[5]=='sbufp' and key in keys
                yield span, w[4:7], hot, key, w[3]


def simulate(bindings, scope, t337):
    last = None
    wide, page = {}, {}
    recent = collections.deque(maxlen=8)
    count = collections.Counter()
    for span, (_, kind, _), hot, _, _ in bindings:
        if scope=='hot' and not hot or scope=='sb' and kind!='sbufp':
            continue
        pi, wi = slot(span[0], 12), slot(span[0], 16)
        if t337 and last==span:
            outcome = 'last'
        elif t337 and wide.get(wi)==span:
            outcome = 'wide'
        elif page.get(pi)==span:
            outcome = 'page'
        elif span in recent:
            outcome = 'recent'
        else:
            outcome = 'miss'
            recent.append(span)
        if hot:
            count[outcome]+=1
        if outcome in ('recent','miss'):
            page[pi] = span
        if t337 and outcome in ('page','recent','miss'):
            wide[wi] = span
        last = span
    return [count[k] for k in ('last','wide','page','recent','miss')]


def analyze(root):
    with (root/'t349/inventory.tsv').open() as f:
        keys = {r['key'] for r in csv.DictReader(f, delimiter='\t') if r['game']=='oot'}
    if len(keys)!=21:
        raise ValueError('Expected T-349 OoT inventory')
    seen = set()
    print('scene hot_rows passes unique_ranges unique_page_slots unique_wide_slots repeated_reg changed_reg first_reg')
    for scene in ('kokiri','town','zora','dodongo','house'):
        bindings = list(events(root/'runs'/('t191sc2-'+scene), keys))
        seen.update(key for _,_,hot,key,_ in bindings if hot)
        spans = {span for span,_,hot,_,_ in bindings if hot}
        active = {p for _,_,hot,_,p in bindings if hot}
        repeat = change = cold = 0
        previous = {}
        for span, (stage, kind, reg), hot, _, _ in bindings:
            if stage!='st1' or kind!='sbufp':
                continue
            if hot:
                if reg not in previous:
                    cold += 1
                elif previous[reg]==span:
                    repeat += 1
                else:
                    change += 1
            previous[reg]=span
        hits = repeat+change+cold
        print(scene,hits,len(active),len(spans),*[len({slot(a,shift) for a,n in spans}) for shift in (12,16)],repeat,change,cold)
        for scope in ('hot','sb','all'):
            for t337 in (False,True):
                counts = simulate(bindings,scope,t337)
                if sum(counts)!=hits:
                    raise ValueError('Count mismatch')
                print('  model',scope,'T337' if t337 else 'checkout',*counts)
    print('Distinct hot keys',len(seen))


if __name__=='__main__':
    analyze(Path(sys.argv[1]))
