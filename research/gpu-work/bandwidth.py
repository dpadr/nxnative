"""Nominal bytes requested. No assumption about compression or tile retention."""
from collections import Counter
import json
import sys


def analyze(lines):
    totals = Counter()
    by_pass = {}
    stores, copies = {}, set()
    candidates, unknown = [], []
    for line in lines:
        fields = line.split()
        if fields[:1] == ["copy"]:
            src, so, dst, do, n = signature = tuple(map(int, fields[1:]))
            totals["buffer_read"] += n
            totals["buffer_write"] += n
            if signature in copies:
                totals["repeat_copy_payload"] += n
            copies.add(signature)
        if fields[:1] != ["attachment"]:
            continue
        _, p, rid, aspect, *values = fields
        level, sl, plane, w, h, layers, samples, fmt, bpp, transient, load, store = map(int, values)
        key = rid, aspect, level, sl, plane, layers
        previous = stores.pop(key, None)
        if previous and load in (0, 2):
            candidates.append(dict(source=previous[0], next_pass=p, resource=key, bytes=previous[1]))
        if not bpp or store not in (0, 1, 2, 3) or load not in (0, 1, 2):
            unknown.append(line.strip())
            continue
        size = max(1, w >> level)*max(1, h >> level)*layers*bpp
        payload = size*samples
        write = store in (1, 3) and not transient
        if write:
            stores[key] = p, payload
        counts = Counter(load=payload if load == 1 and not transient else 0,
                         store=payload if write else 0, resolve=size if store in (2, 3) else 0)
        by_pass.setdefault(p, Counter()).update(counts)
        totals.update(counts)
    return dict(bytes=totals, passes=by_pass, store_candidates=candidates, unknown=unknown)


if __name__ == "__main__":
    from capture import records
    with open(sys.argv[1]) as capture:
        print(json.dumps(analyze(records(capture, {"copy", "attachment"})), indent=2))
