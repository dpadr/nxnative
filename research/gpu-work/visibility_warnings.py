"""Compare warnings with a control, allowing only shared pre-capture timing noise."""
import argparse
from collections import Counter
import re


def warnings(lines, frame):
    counts = Counter()
    pending = []
    reached = False
    issues = []
    for line in lines:
        marker = re.search(r'\[gpuprof\] F(\d+)\b', line)
        if marker:
            reached |= int(marker[1]) >= frame
            if reached:
                issues.extend(pending)
            pending.clear()
        if "[RED]" not in line:
            continue
        msg = line.split("[RED]", 1)[1].strip()
        kind = msg.partition(":")[0]
        counts[kind] += 1
        if not reached and kind in ("freeze", "slow residency commit"):
            pending.append(msg)
        else:
            issues.append(msg)
    return counts, issues + pending


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame", type=int)
    parser.add_argument("control")
    parser.add_argument("probe")
    args = parser.parse_args()
    runs = []
    for path in (args.control, args.probe):
        with open(path, errors="replace") as f:
            counts, issues = warnings(f, args.frame)
        print(path, dict(counts), issues)
        runs.append((counts, issues))
    if any(i for _, i in runs) or runs[1][0].keys() - runs[0][0].keys():
        raise SystemExit("review warnings")
