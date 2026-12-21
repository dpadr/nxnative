"""Emit an instrumented nvn_mtl.m on stdout. Never edit the input."""
from pathlib import Path
import sys

HERE = Path(__file__).parent


def insert(source, anchor, code):
    if source.count(anchor) != 1:
        raise ValueError(f"unsupported host revision at {anchor}")
    return source.replace(anchor, code + "\n" + anchor)


def instrument(source):
    source = insert(source, "static id<MTL4RenderCommandEncoder> rp_begin_ex(int clear_only);",
                    (HERE / "capture.inc").read_text())
    return insert(source, "    // A draw with 0 primitives", """
    if (gw_active()) {
        gw_geometry(di, prim, pr);
    }""")


if __name__ == "__main__":
    sys.stdout.write(instrument(Path(sys.argv[1]).read_text()))
