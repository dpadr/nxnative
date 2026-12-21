"""Join per-draw samples even when GPU feedback arrives out of order."""
import sys


def analyze(lines):
    queries, samples = {}, {}
    for line in lines:
        fields = line.split()
        if not fields or fields[0] not in ("query", "samples"):
            continue
        kind, p, d, *values = fields
        table = queries if kind == "query" else samples
        if (p, d) in table:
            raise ValueError(f"duplicate {kind} {p} {d}")
        if kind == "query":
            vs, fs, indirect, state = values
            queries[p, d] = vs, fs, indirect, state
        else:
            value, = values
            samples[p, d] = int(value)
    if samples.keys() - queries.keys():
        raise ValueError("orphan samples")
    for (p, d), (vs, fs, indirect, state) in queries.items():
        count = samples.get((p, d))
        if (state == "pending") != (count is not None):
            raise ValueError(f"incomplete or conflicting visibility {p} {d}")
        yield p, d, vs, fs, indirect, count if count is not None else "unavailable"


if __name__ == "__main__":
    from capture import records
    with open(sys.argv[1]) as capture:
        rows = list(analyze(records(capture, {"query"})))
    if not rows:
        sys.exit("no queries recorded")
    print("pass\tdraw\tvs\tfs\tindirect\tpassing_samples")
    for row in rows:
        print(*row, sep="\t")
