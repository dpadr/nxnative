#!/usr/bin/env python3
"""Per-game summary of a shader corpus: one small table to keep in the toolkit instead of the per-shader rows.

    summarize.py <corpus dir> <out dir>

<corpus dir> holds one `<game>.tsv` per game (census_lib.py output: key, stage, family, variants, p_* pattern
counts) and optionally `<game>.f1.tsv` (f1reach.py: file, flushes, removable, keep). Writes to <out dir>:

  summary.tsv  long format: game, title_id, name, chain, stage, metric, shaders, hits
               stage is `all` or a pipeline stage; metric is `total` (shaders only), a `p_*` pattern
               (shaders with at least one hit, and the hit count) or `f1_flushes` / `f1_removable` / `f1_keep`.
  summary.md   one table per game with every pattern, all stages.

Columns differ between games (patterns were added over time); a pattern a game's file lacks is left out
for that game, not written as zero. The chain comes from `<game>.chain` or `sources.tsv` (see chain_of); the
per-shader tables do not carry it.
"""
from __future__ import annotations

import collections
import csv
import os
import re
import sys

csv.field_size_limit(1 << 30)

# corpus file stem -> (title id, name). Stems that are already a title id only need a name.
GAMES = {
    'oot': ('0400486024DEC000', 'Zelda: Ocarina of Time'),
    'dk': ('040074A01BF12000', 'Donkey Kong Bananza'),
    'sr': ('0400380020056000', 'Splatoon Raiders'),
    '0400C76024710000': ('0400C76024710000', 'PRAGMATA'),
    '0100429011144000': ('0100429011144000', 'Subnautica'),
    '0100B7C00933A000': ('0100B7C00933A000', 'Pikmin 4'),
    '01004AB00A260000': ('01004AB00A260000', 'DARK SOULS: REMASTERED'),
    '040032B023CA4000': ('040032B023CA4000', 'Orbitals'),
    '01004A4010FEA000': ('01004A4010FEA000', 'Bayonetta 3'),
    '0400DDB020648000': ('0400DDB020648000', 'Cyberpunk 2077'),
    '0100B1A00D8CE000': ('0100B1A00D8CE000', 'DOOM Eternal'),
    '04007EF01F8AE000': ('04007EF01F8AE000', 'Fire Emblem Fortune\'s Weave'),
    '040077201BE50000': ('040077201BE50000', 'Kirby Air Riders'),
    '010019A01E2F2000': ('010019A01E2F2000', 'Metroid Prime 4'),
    '0100B8E016F76000': ('0100B8E016F76000', 'NieR:Automata'),
    '040000B0196AA000': ('040000B0196AA000', 'Red Dead Redemption'),
    '010011B029276000': ('010011B029276000', 'Thief'),
    '0100F2C0115B6000': ('0100F2C0115B6000', 'Zelda: Tears of the Kingdom'),
    '0400FF500E34A001': ('0400FF500E34A001', 'Xenoblade Chronicles DE (Switch 2)'),
    '010020D01AD24000': ('010020D01AD24000', 'Animal Well'),
    '040041E0212AE000': ('040041E0212AE000', 'Fast Fusion'),
    '0100B04011742000': ('0100B04011742000', 'Monster Hunter Rise'),
    '0100DCA0064A6000': ('0100DCA0064A6000', "Luigi's Mansion 3"),
    '0400E88025B1A000': ('0400E88025B1A000', 'Star Fox'),
}


def game_of(stem: str) -> tuple[str, str]:
    return GAMES.get(stem, (stem, stem))


def chain_of(src: str, stem: str) -> str:
    """The chain the game's library was built on: `<stem>.chain` (first word, `b-` optional), else the last
    `sources.tsv` row for the stem (stem, library path, date; the chain is the `b-<hash>` in the path), else `?`."""
    p = os.path.join(src, stem + '.chain')
    if os.path.exists(p):
        w = open(p).read().split()
        if w:
            return w[0].removeprefix('b-')
    p = os.path.join(src, 'sources.tsv')
    found = '?'
    if os.path.exists(p):
        for line in open(p):
            f = line.rstrip('\n').split('\t')
            if len(f) >= 2 and f[0] == stem:
                m = re.search(r'b-([0-9a-f]{12})', f[1])
                if m:
                    found = m.group(1)
    return found


def summarize_census(path: str) -> tuple[collections.Counter, dict, list[str]]:
    """total per stage; (stage, pattern) -> [shaders, hits]; pattern names in file order."""
    total: collections.Counter = collections.Counter()
    pats: dict = collections.defaultdict(lambda: [0, 0])
    with open(path, newline='', encoding='utf-8', errors='replace') as f:
        r = csv.reader(f, delimiter='\t')
        head = next(r)
        si = head.index('stage')
        pcols = [(i, h) for i, h in enumerate(head) if h.startswith('p_')]
        for row in r:
            if len(row) < len(head):
                continue
            st = row[si] or '?'
            total[st] += 1
            for i, h in pcols:
                try:
                    n = int(row[i] or 0)
                except ValueError:
                    continue
                if n > 0:
                    for k in ((st, h), ('all', h)):
                        pats[k][0] += 1
                        pats[k][1] += n
    return total, pats, [h for _, h in pcols]


def summarize_f1(path: str) -> dict:
    out = {}
    with open(path, newline='', encoding='utf-8', errors='replace') as f:
        r = csv.reader(f, delimiter='\t')
        head = next(r)
        cols = [c for c in ('flushes', 'removable', 'keep') if c in head]
        idx = {c: head.index(c) for c in cols}
        acc = {c: [0, 0] for c in cols}
        for row in r:
            if len(row) < len(head):
                continue
            for c in cols:
                try:
                    n = int(row[idx[c]] or 0)
                except ValueError:
                    continue
                if n > 0:
                    acc[c][0] += 1
                    acc[c][1] += n
        for c in cols:
            out['f1_' + c] = acc[c]
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    os.makedirs(dst, exist_ok=True)
    stems = sorted(fn[:-4] for fn in os.listdir(src) if fn.endswith('.tsv') and not fn.endswith('.f1.tsv'))
    stems = [s for s in stems if s != 'sources']
    rows: list[list] = []
    md = ['# Shader corpus summary', '',
          'Generated by `research/census/summarize.py` from the per-shader census (census_lib.py + f1reach.py).',
          'Shaders = shaders with at least one hit; hits = occurrences. `p_phi_var_decl` counts uninitialized',
          'Function-scope locals (where PhiElimination would act); an approximation, not an on/off diff.', '']
    index = ['| Game | Title ID | Chain | Shaders | Stages |', '|---|---|---|---:|---|']
    per_game: list[str] = []
    for s in stems:
        tid, name = game_of(s)
        chain = chain_of(src, s)
        total, pats, order = summarize_census(os.path.join(src, s + '.tsv'))
        n = sum(total.values())
        for st, c in sorted(total.items()):
            rows.append([s, tid, name, chain, st, 'total', c, ''])
        rows.append([s, tid, name, chain, 'all', 'total', n, ''])
        for (st, h), (sh, hits) in sorted(pats.items()):
            rows.append([s, tid, name, chain, st, h, sh, hits])
        f1p = os.path.join(src, s + '.f1.tsv')
        f1 = summarize_f1(f1p) if os.path.exists(f1p) else {}
        for m, (sh, hits) in f1.items():
            rows.append([s, tid, name, chain, 'all', m, sh, hits])
        stages = ', '.join(f'{k} {v:,}' for k, v in total.most_common())
        index.append(f'| {name} | `{tid}` | `{chain}` | {n:,} | {stages} |')
        per_game += [f'## {name} (`{tid}`, chain `{chain}`, {n:,} shaders)', '', '| Pattern | Shaders | % | Hits |', '|---|---:|---:|---:|']
        for h in order:
            sh, hits = pats.get(('all', h), [0, 0])
            per_game.append(f'| `{h}` | {sh:,} | {100 * sh / n if n else 0:.1f} | {hits:,} |')
        for m, (sh, hits) in f1.items():
            per_game.append(f'| `{m}` | {sh:,} | {100 * sh / n if n else 0:.1f} | {hits:,} |')
        per_game.append('')
    with open(os.path.join(dst, 'summary.tsv'), 'w', newline='') as f:
        w = csv.writer(f, delimiter='\t', lineterminator='\n')
        w.writerow(['game', 'title_id', 'name', 'chain', 'stage', 'metric', 'shaders', 'hits'])
        w.writerows(rows)
    with open(os.path.join(dst, 'summary.md'), 'w') as f:
        f.write('\n'.join(md + index + [''] + per_game))
    print(f'{len(stems)} games, {len(rows)} rows -> {dst}/summary.tsv, summary.md')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
