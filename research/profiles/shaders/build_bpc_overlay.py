#!/usr/bin/env python3
"""Generate and (optionally) compile Tier C1 coalesced vertex-pulling shaders (<key>_bpc.metallib).

Extracts the top 12 OoT VS keys from b-b8e43bbd5791.img, transforms each `_b.metal` into a
coalesced pulling shader with entry points `main0_c` (and `main0_c_z` when present), and stages
them into `ovl_tierc1/b-b8e43bbd5791/` stacked on `ovl_opus8` + `b-b8e43bbd5791.img`.

Usage:
  python3 build_bpc_overlay.py --dry-run   # emit .metal files & stage symlinks (no xcrun metal)
  python3 build_bpc_overlay.py             # emit .metal, compile to .metallib via xcrun metal
"""
from __future__ import annotations
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

WT = Path('/Users/d/Games/OOT/0400486024DEC000-work/scratch/oot-ceiling-profile/wt-t477-rphoist')
IMG = Path('/Volumes/2TB/nxnative-external/OoT/p12-b8e43bbd5791/lib/b-b8e43bbd5791.img')
OPUS8 = Path('/Users/d/Games/OOT/0400486024DEC000-work/scratch/oot-ceiling-profile/live-ab-opus/ovl_opus8')
OUT_OVL = Path('/Users/d/Games/OOT/0400486024DEC000-work/scratch/oot-ceiling-profile/live-ab-tierc1/ovl_tierc1')
HERE = Path(__file__).resolve().parent
MSL_DIR = HERE / 'msl'

TOP12_VS_KEYS = [
    'ab00a7150d4383ac', 'd14e32c25680db7b', '47893a8615a3dc0f', '0ae367c6d9c92dbe',
    'fbc55ea8f49e4772', '9b1e86f3733415da', 'f95b01d0f64e68c1', '18bb69fe162feca9',
    '007cb92faff90780', '80d35d4f71f83e37', 'ce79042449cdbff6', '6528d5d45a192c99',
]

PULL_SLOT = 16
COAL_SLOT = 17

COAL_REC_MSL = """
struct dm_coal_rec {
    uint vs_ab_off;
    uint vlay_idx;
    uint inst_id;
    int  base_vtx;
    uint base_inst;
    uint _pad;
};
"""


def _params(rest: str) -> list[str]:
    out, depth, cur = [], 0, ''
    for ch in rest:
        if ch in '<(':
            depth += 1
        elif ch in '>)':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _drop_entries(msl: str, keep: tuple[str, ...]) -> str:
    out, lines, i = [], msl.split('\n'), 0
    while i < len(lines):
        m = re.match(r'vertex \S+ (\w+)\(', lines[i])
        if m and m.group(1) not in keep:
            j = i
            while j < len(lines) and lines[j] != '}':
                j += 1
            i = j + 1
            continue
        out.append(lines[i])
        i += 1
    return '\n'.join(out)


def transform_coal(msl: str, fetch_msl: str) -> tuple[str, list[str]]:
    m = re.search(r'\nstruct main0_in\n\{\n(.*?)\n\};', msl, re.S)
    if not m:
        raise ValueError('no struct main0_in')
    members: list[tuple[str, str, int]] = []
    for ln in m.group(1).split('\n'):
        mm = re.fullmatch(r'    (float4|uint4|int4) (m_\d+(?:_\d+)*) \[\[attribute\((\d+)\)\]\];', ln)
        if not mm:
            raise ValueError(f'unrecognized input: {ln.strip()}')
        loc = int(mm.group(3))
        if loc >= 32:
            raise ValueError(f'attribute >= 32: {loc}')
        members.append((mm.group(1), mm.group(2), loc))

    head = msl[:m.start()] + '\nstruct main0_in\n{\n' + '\n'.join(
        f'    {t} {n};' for t, n, _ in members
    ) + '\n};'
    body = _drop_entries(msl[m.end():], ('main0', 'main0_z'))

    entries_out: list[str] = []
    for entry, out_entry in (('main0', 'main0_c'), ('main0_z', 'main0_c_z')):
        hdr = re.search(
            r'\nvertex main0_out %s\(main0_in in \[\[stage_in\]\]((?:, [^\n]*)?)\)\n\{\n' % entry,
            body,
        )
        if not hdr:
            if entry == 'main0':
                raise ValueError('main0 signature not recognized')
            continue
        rest = hdr.group(1)
        raw_params = _params(rest[2:]) if rest else []
        new_params: list[str] = []
        ab_type = None
        ab_name = None
        vid_name = iid_name = bi_name = bv_name = None

        for p in raw_params:
            mb = re.fullmatch(r'constant (\w+)&\s+(\w+)\s+\[\[buffer\(0\)\]\]', p)
            if mb:
                ab_type, ab_name = mb.group(1), mb.group(2)
                new_params.append('const device uchar* dm_ab_slab [[buffer(0)]]')
                continue
            mv = re.fullmatch(r'(?:u?int) (\w+) \[\[(vertex_id|instance_id|base_instance|base_vertex)\]\]', p)
            if mv:
                kind = mv.group(2)
                if kind == 'vertex_id':
                    vid_name = mv.group(1)
                elif kind == 'instance_id':
                    iid_name = mv.group(1)
                elif kind == 'base_instance':
                    bi_name = mv.group(1)
                elif kind == 'base_vertex':
                    bv_name = mv.group(1)
                continue
            new_params.append(p)

        if ab_type is None or ab_name is None:
            raise ValueError(f'{entry}: missing [[buffer(0)]] argument buffer parameter')

        new_params.append(f'const device dm_vlayout* dm_lays [[buffer({PULL_SLOT})]]')
        new_params.append(f'const device dm_coal_rec* dm_coal [[buffer({COAL_SLOT})]]')
        new_params.append('uint dm_vid_packed [[vertex_id]]')

        pro_lines = [
            '    uint dm_rec_id = dm_vid_packed >> 20u;',
            '    uint dm_raw_vid = dm_vid_packed & 0xfffffu;',
            '    dm_coal_rec dm_r = dm_coal[dm_rec_id];',
            '    uint dm_vid = uint(int(dm_raw_vid) + dm_r.base_vtx);',
            '    uint dm_iid = dm_r.inst_id;',
            '    uint dm_bi = dm_r.base_inst;',
            '    uint dm_bv = uint(dm_r.base_vtx);',
        ]
        if vid_name:
            pro_lines.append(f'    uint {vid_name} = dm_vid;')
        if iid_name:
            pro_lines.append(f'    uint {iid_name} = dm_iid;')
        if bi_name:
            pro_lines.append(f'    uint {bi_name} = dm_bi;')
        if bv_name:
            pro_lines.append(f'    uint {bv_name} = dm_bv;')
        pro_lines.append(
            f'    const device {ab_type}& {ab_name} = *(const device {ab_type}*)(dm_ab_slab + dm_r.vs_ab_off);'
        )
        pro_lines.append('    main0_in in;')
        for t, n, loc in members:
            pro_lines.append(
                f'    in.{n} = as_type<{t}>(dm_fetch(dm_lays[dm_r.vlay_idx], {loc}u, dm_vid, dm_iid, dm_bi));'
            )

        pro = '\n'.join(pro_lines) + '\n'
        body = (
            body[:hdr.start()]
            + f'\nvertex main0_out {out_entry}(' + ', '.join(new_params) + ')\n{\n'
            + pro
            + body[hdr.end():]
        )
        entries_out.append(out_entry)

    ui = head.find('using namespace metal;')
    if ui < 0:
        raise ValueError('no "using namespace metal;"')
    ui += len('using namespace metal;')
    fetch_dev = fetch_msl.replace('constant dm_vlayout &L', 'const device dm_vlayout &L')
    assert 'const device dm_vlayout &L' in fetch_dev, 'dm_fetch signature not updated'
    head = head[:ui] + '\n\n' + fetch_dev + '\n' + COAL_REC_MSL + head[ui:]
    return head + body, entries_out


def stage_overlay_links() -> Path:
    chain_dir = OUT_OVL / IMG.stem
    chain_dir.mkdir(parents=True, exist_ok=True)
    img_link = OUT_OVL / IMG.name
    if img_link.is_symlink() or img_link.exists():
        img_link.unlink()
    img_link.symlink_to(IMG)

    opus_chain = OPUS8 / IMG.stem
    if not opus_chain.is_dir():
        raise FileNotFoundError(opus_chain)
    linked = 0
    for src in sorted(opus_chain.glob('*.metallib')):
        dst = chain_dir / src.name
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        dst.symlink_to(src)
        linked += 1
    print(f'Staged {OUT_OVL}: img -> {IMG.name}, {linked} opus8 metallib symlinks')
    return chain_dir


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true', help='Emit .metal sources and overlay symlinks without compiling')
    args = ap.parse_args()

    sys.path.insert(0, str(WT / 'dm/tools'))
    sys.path.insert(0, str(WT / 'dm/gfx/tools'))
    import romfs
    import dmsh_chain

    fetch_msl = (WT / 'dm/gfx/tools/dmsh_pull.metal').read_text()
    img = romfs.Image(str(IMG))
    MSL_DIR.mkdir(parents=True, exist_ok=True)
    chain_dir = stage_overlay_links()

    msl_paths: list[tuple[str, Path]] = []
    with open(IMG, 'rb') as f:
        for k in TOP12_VS_KEYS:
            idx = img.find(f'{k}_b.metal')
            off, sz = img.entry(idx)[0], img.entry(idx)[1]
            f.seek(off)
            src = f.read(sz).decode('utf-8')
            out_msl, entries = transform_coal(src, fetch_msl)
            mp = MSL_DIR / f'{k}_bpc.metal'
            mp.write_text(out_msl)
            msl_paths.append((k, mp))
            print(f'  emitted {mp.name}: {len(out_msl)} bytes, entries={entries}')

    if args.dry_run:
        print(f'Dry-run complete: {len(msl_paths)} .metal files in {MSL_DIR}')
        return

    metal_cmd = list(dmsh_chain.MAC_METAL)
    metallib_cmd = ['xcrun', '-sdk', 'macosx', 'metallib']
    for k, mp in msl_paths:
        air = MSL_DIR / f'{k}_bpc.air'
        lib = chain_dir / f'{k}_bpc.metallib'
        subprocess.run(metal_cmd + [str(mp), '-o', str(air)], check=True)
        subprocess.run(metallib_cmd + [str(air), '-o', str(lib)], check=True)
        air.unlink(missing_ok=True)
        if not lib.read_bytes().startswith(b'MTLB'):
            raise RuntimeError(f'Invalid metallib: {lib}')
        print(f'  compiled {lib.name} ({lib.stat().st_size} bytes)')
    print(f'Done: {len(msl_paths)} _bpc.metallib files built in {chain_dir}')


if __name__ == '__main__':
    main()
