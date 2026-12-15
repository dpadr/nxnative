"""T-354 compiler-only variant for B3 MSL. Never load into the unmodified host.

Append 8192 records of 8 uints to the 65536 canonical map words in the same
immutable snapshot. Each candidate is (tag, canonical index, start lo/hi,
exclusive end lo/hi, delta lo/hi). The host must zero invalid records.
Only first lookups change. Keep the exact cold straddle search, all original
index consumers, and all downstream address arithmetic and access checks.
"""
from pathlib import Path
import hashlib
import re
import sys

# SHA256 of B3 EmitRawLookup through its conditional index select after
# renaming SSA variables by first occurrence. Reject any different data flow.
B3 = "e0296b453d8d647ffcec6538cd8b116381bc165e6e0103b1b3906ff537530306"
SYMBOL = re.compile(r'\b_\d+|[vcf]p_s\d+')


def lookup(lo, hi, table, index, endlo, endhi):
    words = table + '._m0'
    return f"""    // T354 direct record. The guest address and canonical index stay unchanged.
    uint t354lo = uint({lo}), t354hi = uint({hi});
    uint t354tag = (t354hi << 11u) | (t354lo >> 21u);
    uint t354row = 65536u + (t354tag & 8191u) * 8u;
    uint t354key = {words}[t354row];
    int {index} = int({words}[t354row + 1u]);
    uint t354sl = {words}[t354row + 2u], t354sh = {words}[t354row + 3u];
    uint t354el = {words}[t354row + 4u], t354eh = {words}[t354row + 5u];
    uint t354dl = {words}[t354row + 6u], t354dh = {words}[t354row + 7u];
    bool t354after = t354hi > t354sh || (t354hi == t354sh && t354lo >= t354sl);
    bool t354before = t354hi < t354eh || (t354hi == t354eh && t354lo < t354el);
    if (!(t354hi < 256u && t354tag == t354key && {index} != 0 && t354after && t354before))
    {{
        {index} = dmsh_raw_find({lo}, {hi}, {table});
        uint t354base = uint({index}) * 8u;
        t354el = {words}[t354base + 2u];
        t354eh = {words}[t354base + 3u];
        t354dl = {words}[t354base + 4u];
        t354dh = {words}[t354base + 5u];
    }}
    float {endlo} = as_type<float>(t354el);
    float {endhi} = as_type<float>(t354eh);"""


def transform(source: str) -> str:
    if 't354row' in source or source.count('int dmsh_raw_find(') != 1:
        raise ValueError('expected unmodified T-350 B3 raw shader')
    lines = source.splitlines(keepends=True)
    sites = [i for i, s in enumerate(lines) if ' = dmsh_raw_find(' in s]
    changed = 0
    for i in reversed(sites):
        a = i - 19
        if '<< 11;' not in lines[a]:
            # Second dmsh_raw_base lookup, using the exact page straddle address.
            if ' & 4095;' not in lines[i-13] or '4096 -' not in lines[i-12]:
                raise ValueError(f'unrecognized raw lookup at line {i+1}')
            continue
        ids = {}
        value = SYMBOL.sub(lambda m: ids.setdefault(m[0], 'v'+str(len(ids))),
                           ''.join(lines[a:a+43]).rstrip('\n'))
        if hashlib.sha256(value.encode()).hexdigest() != B3:
            raise ValueError(f'unknown B3 pattern at line {a+1}')
        names = list(ids)
        table, index = names[9], names[41]
        start = a+46
        if lines[start].strip() == '{':
            start += 1
        loads = ''.join(lines[start:start+5])
        expected = (rf'        int (_\d+) = {index} \* 8;\n'
                    rf'        int (_\d+) = \1 \+ 4;\n'
                    rf'        float (_\d+) = as_type<float>\({table}\._m0\[\2\]\);\n'
                    rf'        int (_\d+) = \1 \+ 5;\n'
                    rf'        float (_\d+) = as_type<float>\({table}\._m0\[\4\]\);\n')
        match = re.fullmatch(expected, loads)
        if not match:
            raise ValueError(f'unknown delta loads at line {start+1}')
        lines[start:start+5] = [f'        float {match[3]} = as_type<float>(t354dl);\n',
                               f'        float {match[5]} = as_type<float>(t354dh);\n']
        lines[a:a+43] = [lookup(names[3], names[1], table, index, names[27], names[29])+'\n']
        changed += 1
    result = ''.join(lines)
    if not changed or changed != len(sites)-1 or result.count('dmsh_raw_find(') != source.count('dmsh_raw_find('):
        raise ValueError('expected direct candidates plus one untouched straddle search')
    return result


if __name__ == '__main__':
    src, out = map(Path, sys.argv[1:])
    result = transform(src.read_text())
    with out.open('x') as stream:
        stream.write(result)
    print('T-354 direct lookup helpers:', result.count('uint t354row ='))
