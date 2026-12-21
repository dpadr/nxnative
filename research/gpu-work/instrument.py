"""Emit an instrumented nvn_mtl.m on stdout. Never edit the input."""
from pathlib import Path
import sys
import re

HERE = Path(__file__).parent


def insert(source, anchor, code):
    if source.count(anchor) != 1:
        raise ValueError(f"unsupported host revision at {anchor}")
    return source.replace(anchor, code + "\n" + anchor)


def instrument(source):
    source = insert(source, "static id<MTL4RenderCommandEncoder> rp_begin_ex(int clear_only);",
                    (HERE / "capture.inc").read_text())
    source = insert(source, "    g_enc = enc_r_begin_pass(pd);", "    gw_prepare(pd);")
    source = insert(source, "static id<MTL4RenderCommandEncoder> rp_begin_ex(int clear_only);",
                    (HERE / "visibility.inc").read_text())
    source = insert(source, "    gw_prepare(pd);", "    gw_bandwidth(pd);")
    source = insert(source, "static id<MTL4RenderCommandEncoder> rp_begin_ex(int clear_only);",
                    (HERE / "bandwidth.inc").read_text())
    source = insert(source, "static inline void enc_b_copy_buffer(",
                    "static int gw_active(void);")
    source = insert(source, "[e copyFromBuffer:s sourceOffset:so toBuffer:d destinationOffset:doff size:n];",
                    r"""if (gw_active() && getenv("DM_WORK_BYTES"))
        fprintf(gw_file, "copy %llu %lu %llu %lu %lu\\n", (unsigned long long)s.gpuAddress, so,
                (unsigned long long)d.gpuAddress, doff, n);""")
    start = source.index("    // A draw with 0 primitives")
    end = source.index("\n}", start)
    body, count = re.subn(r"(enc_r_draw\w*\(en,[^;]+\));", r"GW_DRAW(\1);", source[start:end])
    if count != 11:
        raise ValueError(f"unexpected draw site count {count}")
    source = source[:start] + body + source[end:]
    return insert(source, "    // A draw with 0 primitives", """
    if (gw_active()) {
        gw_geometry(di, prim, pr);
    }""")


if __name__ == "__main__":
    sys.stdout.write(instrument(Path(sys.argv[1]).read_text()))
