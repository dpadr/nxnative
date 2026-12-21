"""Stream one capture. Completion records may follow the window end."""
def records(lines):
    frame = end = None
    for line in lines:
        if not line.endswith("\n"):
            raise ValueError("partial capture row")
        if line.startswith("frame ") and frame is None:
            frame = int(line.split()[1])
        elif line.startswith("end ") and end is None:
            end = int(line.split()[1])
        elif frame is None or (end is not None and not line.startswith("samples ")):
            raise ValueError("record outside capture")
        else:
            yield line
    if frame is None or end != frame:
        raise ValueError("incomplete capture, run through the next frame")
