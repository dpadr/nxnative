"""Join per-draw samples even when GPU feedback arrives out of order."""
import argparse
from collections import defaultdict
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
            if state not in {"pending", "unavailable"} or indirect not in {"0", "1"}:
                raise ValueError(f"bad query {p} {d}")
            queries[p, d] = vs, fs, indirect, state
        else:
            value, = values
            if not value.isdecimal() or int(value) >= 1 << 64:
                raise ValueError(f"bad sample count {p} {d}")
            samples[p, d] = int(value)
    if samples.keys() - queries.keys():
        raise ValueError("orphan samples")
    for (p, d), (vs, fs, indirect, state) in queries.items():
        count = samples.get((p, d))
        if (state == "pending") != (count is not None):
            raise ValueError(f"incomplete or conflicting visibility {p} {d}")
        yield p, d, vs, fs, indirect, count if count is not None else "unavailable"


def coverage(rows, geometry=()):
    """Totals for issued queries and direct indexed references with known counts."""
    counts = defaultdict(int)
    by_id = {}
    for p, d, vs, fs, indirect, n in rows:
        by_id[p, d] = vs, fs, n
        counts["draws"] += 1
        counts["indirect"] += int(indirect)
        counts["measured"] += n != "unavailable"
        counts["zero"] += n == 0
    seen = set()
    for p, d, vs, fs, refs, *_ in geometry:
        if (p, d) in seen or (p, d) not in by_id or by_id[p, d][:2] != (vs, fs):
            raise ValueError(f"unmatched or duplicate index stream {p} {d}")
        seen.add((p, d))
        if refs == "missing":
            counts["missing_streams"] += 1
            continue
        counts["refs"] += refs
        n = by_id[p, d][2]
        if n != "unavailable":
            counts["measured_refs"] += refs
            if n == 0:
                counts["zero_refs"] += refs
    return counts


def report(rows, geometry, targets):
    matched = True
    for name in ["all", *targets]:
        def select(row):
            return name == "all" or row[2].startswith(name) or row[3].startswith(name)
        c = coverage(filter(select, rows), filter(select, geometry))
        print(f"{name} measured {c['measured']}/{c['draws']} draws, {c['indirect']} indirect, "
              f"{c['zero']} zero; references {c['measured_refs']}/{c['refs']} measured, "
              f"{c['zero_refs']} zero, {c['missing_streams']} missing streams", file=sys.stderr)
        matched &= c["draws"] > 0 and c["measured"] == c["draws"]
    return matched


if __name__ == "__main__":
    from capture import records
    import geometry
    parser = argparse.ArgumentParser()
    parser.add_argument("capture")
    parser.add_argument("--require-complete", action="store_true",
                        help="fail on unavailable queries or absent target shaders")
    parser.add_argument("--target", action="append", default=[], help="VS or FS key prefix")
    args = parser.parse_args()
    with open(args.capture) as capture:
        rows = list(analyze(records(capture, {"query"})))
    with open(args.capture) as capture:
        indices = list(geometry.analyze(records(capture)))
    print("pass\tdraw\tvs\tfs\tindirect\tpassing_samples")
    for row in rows:
        print(*row, sep="\t")
    if not report(rows, indices, args.target) and args.require_complete:
        sys.exit("visibility coverage incomplete")
