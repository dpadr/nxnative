"""Stream one capture. Completion records may follow the window end."""

WIDTHS = {"index": 12, "copy": 6, "attachment": 16, "query": 7, "samples": 4}


def records(lines, required=()):
    frame = end = None
    found = False
    for line in lines:
        if not line.endswith("\n"):
            raise ValueError("partial capture row")
        kind, _, rest = line.rstrip("\n").partition(" ")
        if kind == "failed":
            raise ValueError("GPU submission failed")
        if frame is None:
            if kind != "frame" or not rest.isdecimal():
                raise ValueError("missing frame header")
            frame = int(rest)
        elif kind == "end" and end is None and rest.isdecimal():
            end = int(rest)
        elif kind not in WIDTHS or (end is not None and kind != "samples"):
            raise ValueError(f"unexpected record {kind!r}")
        elif len(line.split()) != WIDTHS[kind]:
            raise ValueError(f"malformed {kind} row")
        else:
            found |= not required or kind in required
            yield line
    if frame is None or end != frame:
        raise ValueError("incomplete capture, run through the next frame")
    if not found:
        raise ValueError("no requested records in capture")
