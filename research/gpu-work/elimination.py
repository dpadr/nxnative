"""Generate an isolated replay diagnostic from repeated zero-sample passes."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys

import capture
import visibility


def candidates(lines, target):
    """Keep signatures observed exclusively in the selected all-zero pass."""
    rows = list(visibility.analyze(lines))
    selected = [r for r in rows if r[0] == target]
    if not selected or any(r[-1] != 0 for r in selected):
        raise ValueError("expected a measured all-zero pass")
    queries = {(p, d): (v, f, n) for p, d, v, f, _, n in rows}
    keys = defaultdict(set)
    for line in lines:
        if not line.startswith("index "):
            continue
        _, p, d, v, f, *tail = line.split()
        vs, fs, result = queries[p, d]
        if (vs, fs) != (v, f) or result == "unavailable":
            raise ValueError("inconsistent or incomplete index coverage")
        fields = tuple(map(int, tail[:-1]))
        if not all(re.fullmatch('[a-zA-Z0-9_]+', k) for k in (v, f)):
            continue
        keys[(v, f, *fields)].add(p)
    return {k for k, passes in keys.items() if passes == {target}}


def generate(source, keys, width, height):
    if not keys or min(width, height) <= 0:
        raise ValueError("missing candidates or target dimensions")
    cases = defaultdict(list)
    for v, f, prim, base, first, instances, size, count in sorted(keys):
        if size not in (1, 2, 4) or count <= 0:
            raise ValueError("invalid index type or count")
        cases[count].append(
            f'(prim == {prim} && (int)di->base_vertex == {base} && di->base_instance == {first}u'
            f' && di->instances == {instances}u && di->itype == {size.bit_length()-1}'
            f' && !strcmp(pr->sh[0]->key,"{v}") && !strcmp(pr->sh[1]->key,"{f}"))')
    switch = '\n'.join(f"case {n}: hit = " + " || ".join(expr) + "; break;"
                       for n, expr in sorted(cases.items()))
    body = Path(__file__).with_suffix('.inc').read_text()
    body = body.replace('AB_WIDTH', str(width)).replace('AB_HEIGHT', str(height)).replace('AB_CASES', switch)
    anchor = 'static void draw_issue('
    call = '    draw_issue(en, mp, prim, dw, di, tr, mdx, !pm_split);'
    if source.count(anchor) != 1 or source.count(call) != 1:
        raise ValueError("unexpected host draw path")
    return source.replace(anchor, body + '\n' + anchor).replace(
        call, '    if (pm_split || !ab_skip(pr, prim, di))\n    ' + call)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--size', nargs=2, type=int, required=True)
    parser.add_argument('--capture', nargs=2, action='append', required=True, metavar=('WORK', 'PASS'))
    args = parser.parse_args()
    if len(args.capture) < 2:
        parser.error("supply repeated captures")
    sets = []
    for path, target in args.capture:
        with open(path) as f:
            sets.append(candidates(list(capture.records(f, {"query"})), target))
    keys = set.intersection(*sets)
    print(len(keys), "shared draw signatures", file=sys.stderr)
    print(generate(args.source.read_text(), keys, *args.size))
