"""Offline semantics check. Entries are canonical, sorted, disjoint map rows."""
from bisect import bisect_right
from random import Random

CHUNK = 1 << 21
SLOTS = 8192
LIMIT = 1 << 40

def build(rows):
    records = {}
    for index, (lo, hi, delta) in enumerate(rows, 1):
        assert lo < hi and (index == 1 or rows[index-2][1] <= lo)
        assert index < SLOTS
        for tag in range(lo // CHUNK, min((hi-1)//CHUNK+1, LIMIT//CHUNK)):
            # Keep one candidate even in shared chunks. Any mismatch falls back.
            records[tag % SLOTS] = (tag, index, lo, hi, delta)
    return records

def exact(rows, starts, addr):
    i = bisect_right(starts, addr)
    if i and addr < rows[i-1][1]:
        return (i, *rows[i-1])
    return None

def lookup(records, rows, starts, addr):
    tag = addr // CHUNK
    rec = records.get(tag % SLOTS)
    if rec and addr < LIMIT and rec[0] == tag and rec[2] <= addr < rec[3]:
        return rec[1:], True
    return exact(rows, starts, addr), False

def check():
    rng = Random(354)
    hits = count = 0
    for generation in range(100):
        rows = []
        for base in (0, 1 << 32, SLOTS*CHUNK, LIMIT-CHUNK, LIMIT+SLOTS*CHUNK):
            v = base
            for _ in range(12):
                v += rng.randrange(0, 32)
                end = v + rng.choice((1, 16, CHUNK-1, CHUNK, CHUNK+32))
                rows.append((v,end,rng.randrange(-(1<<36),1<<36)))
                v = end
        starts = [r[0] for r in rows]
        table = build(rows)
        for lo, hi, _ in rows:
            for addr in (max(0,lo-1),lo,hi-1,hi,rng.randrange(lo,hi)):
                answer, hit = lookup(table,rows,starts,addr)
                expected = next(((i,*r) for i,r in enumerate(rows,1) if r[0]<=addr<r[1]), None)
                assert answer == expected
                hits += hit
                count += 1
    assert 0 < hits < count
    print(count, 'synthetic start-address checks passed, including direct hits and fallback')

if __name__ == '__main__':
    check()
