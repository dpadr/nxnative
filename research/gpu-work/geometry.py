"""Count references and cross-pass stream matches in one frame."""
import struct
import sys


def analyze(lines, restart=False):
    seen = {}
    for line in lines:
        if not line.startswith("index "):
            continue
        _, p, draw, vs, fs, prim, base, first, instances, width, count, data = line.split()
        n, w = int(instances), int(width)
        if data == "-":
            yield p, draw, vs, fs, "missing", "-", "-"
            continue
        raw = bytes.fromhex(data)
        if len(raw) != int(count)*w or n < 1:
            raise ValueError(f"invalid draw {draw}")
        marker = (1 << (8*w))-1 if restart else -1
        indices = set()
        refs = 0
        for (i,) in struct.iter_unpack({1:"<B", 2:"<H", 4:"<I"}[w], raw):
            if i != marker:
                indices.add(i)
                refs += 1
        key = prim, base, first, n, w, raw
        previous = seen.setdefault(key, (p, draw))
        yield p, draw, vs, fs, refs*n, len(indices)*n, previous[1] if previous[0] != p else "-"


if __name__ == "__main__":
    from capture import records
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("capture", type=argparse.FileType())
    parser.add_argument("--restart", action="store_true", help="exclude all-ones restart indices")
    args = parser.parse_args()
    print("pass draw vs fs references distinct_per_instance_sum prior_draw".replace(" ", "\t"))
    for row in analyze(records(args.capture, {"index"}), args.restart):
        print(*row, sep="\t")
