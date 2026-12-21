"""Rank measured passes and optionally join the same frame's host pass dump."""
import argparse
from collections import Counter, defaultdict
import json
import re

import capture
import geometry
import visibility


def read_dump(lines, frame):
    passes = defaultdict(list)
    for line in lines:
        match = re.search(r'\[pass\] F(\d+) ([PDdR]) (\d+) (.*)', line)
        if match and match[1] == frame:
            passes[match[3]].append((match[2], match[4]))
    return passes


def summarize(rows, indices, dump=None):
    queries, streams = defaultdict(list), defaultdict(list)
    for row in rows:
        queries[row[0]].append(row)
    for row in indices:
        streams[row[0]].append(row)
    if not queries or streams.keys() - queries.keys():
        raise ValueError("empty queries or unmatched streams")
    results = []
    for p, draws in queries.items():
        totals = visibility.coverage(draws, streams[p])
        if totals["draws"] != totals["measured"]:
            raise ValueError(f"unavailable query in pass {p}")
        shaders = Counter((r[2], r[3]) for r in draws)
        out = dict(render_pass=int(p), all_measured_zero=totals["zero"] == len(draws),
                   counts=dict(totals), shaders=[(*k, v) for k, v in shaders.most_common()])
        if dump is not None:
            events = dump.get(p, [])
            attachments = [v for k, v in events if k == "P"]
            first = [v for k, v in events if k == "D"]
            states = [dict(x.split("=", 1) for x in v.split() if "=" in x)
                      for k, v in events if k == "d"]
            if not attachments or not states:
                raise ValueError(f"missing attachment or draw records for pass {p}")
            # PASSDUMP records logical draws before issue. Anchor both ends
            # and require every measured shader pair at its exact ID offset.
            base = int(draws[0][1])
            offsets = [int(r[1]) - base for r in draws]
            if offsets != sorted(set(offsets)) or offsets[-1] + 1 != len(states):
                raise ValueError(f"draw span differs in pass {p}, inspect raw dump")
            measured = set(offsets)
            out["unmeasured_draws"] = [
                dict(draw=base+i, vs=s["vs"], fs=s["fs"])
                for i, s in enumerate(states) if i not in measured]
            states = [states[i] for i in offsets]
            if [(s["vs"], s["fs"]) for s in states] != [(r[2], r[3]) for r in draws]:
                raise ValueError(f"draw sequence differs in pass {p}, inspect raw dump")
            serials = set(re.findall(r'\bser=(\d+)', ' '.join(attachments)))
            reads = sorted({int(q) for q, records in dump.items() if int(q) > int(p)
                            for k, v in records if k == "R" and
                            serials.intersection(re.findall(r'\bser=(\d+)', v))})
            keys = "dt dw df st sop smask cmask cull blend".split()
            out.update(attachments=attachments, first_draw=first, later_sample_passes=reads,
                       state_values={k: sorted({s.get(k, "?") for s in states}) for k in keys})
        results.append(out)
    return sorted(results, key=lambda x: -x["counts"].get("zero_refs", 0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work")
    parser.add_argument("--dump", help="same-run PASSDUMP_ALL log")
    parser.add_argument("--pass-id", help="inspect a single pass from this capture")
    args = parser.parse_args()
    with open(args.work) as f:
        frame = f.readline().strip().split()[-1]
        f.seek(0)
        rows = list(visibility.analyze(capture.records(f, {"query"})))
        f.seek(0)
        indices = list(geometry.analyze(capture.records(f)))
    if args.pass_id:
        rows = [r for r in rows if r[0] == args.pass_id]
        indices = [r for r in indices if r[0] == args.pass_id]
    dump = None
    if args.dump:
        with open(args.dump, errors="replace") as f:
            dump = read_dump(f, frame)
    for result in summarize(rows, indices, dump):
        print(json.dumps(result))
