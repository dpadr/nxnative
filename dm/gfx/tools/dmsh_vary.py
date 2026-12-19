#!/usr/bin/env python3
"""Bit-exact linked varying stripping for paired vertex/fragment shaders (T-407).

Narrowing or dropping dead [[user(locnN)]] varyings between a vertex shader and
its paired fragment shaders requires bipartite graph safety: Metal requires the
VS output type/qualifier and FS input type/qualifier on every locnN to match
for every PSO pair.

This pass computes connected components over the VS<->FS pair graph from
shader_pairs.tsv / pso_pairs.tsv:
  - A component is eligible ONLY if every VS and every FS in the component is
    available and parses cleanly, and no VS has non-fragment consumers (tf/tess/gs).
  - For each locnN in an eligible component, the live component mask is the
    conservative union across every FS in the component declaring locnN.
  - Locations with conflicting scalar base types (float/uint/int) or mismatched
    qualifiers (e.g. flat vs smooth, center_no_perspective vs default) stay at
    full original width.
  - Dead locations (declared by no FS, or read by zero FSes in the component)
    are dropped from the VS linked_out struct and removed from FS main0_in.
  - Any missing paired FS, unparseable struct, or non-scalar/aliased `in` usage
    falls back cleanly to no-op for the affected component/location.

Controlled by DMSH_VARY_STRIP (default '0', opt-in '1' for A/B testing).
"""
from __future__ import annotations

import collections
import os
import re

_FIELD_RE = re.compile(
    r"((?:flat\s+)?(?:float|uint|int)(?:[234])?)\s+(m_\d+|dm_pad\d+)\s*\[\[user\(locn(\d+)\)([^\]]*)\]\];"
)
_STRUCT_RE_CACHE: dict[str, re.Pattern[str]] = {}
_QUAL_INTERP_WORDS = ("flat", "center_no_perspective", "center_perspective", "centroid_no_perspective", "centroid_perspective", "sample_no_perspective", "sample_perspective")


def enabled() -> bool:
    """Opt-in via DMSH_VARY_STRIP=1 (default OFF until A/B validated)."""
    return os.environ.get("DMSH_VARY_STRIP", "0") == "1"


def _find_fn_body_end(src: str, brace_start: int) -> int:
    depth = 0
    for i in range(brace_start, len(src)):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    raise ValueError("unmatched brace in function body")


def parse_struct_fields(src: str, struct_name: str) -> dict[int, tuple[str, str, str]] | None:
    """Return {loc: (decl_type, field_name, qualifier_tail)} or None if missing/unparseable."""
    pat = _STRUCT_RE_CACHE.get(struct_name)
    if pat is None:
        pat = re.compile(rf"struct\s+{re.escape(struct_name)}\s*\{{(.*?)\}};", re.S)
        _STRUCT_RE_CACHE[struct_name] = pat
    m = pat.search(src)
    if not m:
        return None
    body = m.group(1)
    fields: dict[int, tuple[str, str, str]] = {}
    for ty, name, loc_s, qual in _FIELD_RE.findall(body):
        loc = int(loc_s)
        if loc in fields:
            return None  # duplicate location
        fields[loc] = (ty.strip(), name, qual)
    if body.count("[[user(locn") != len(fields):
        return None  # unrecognized user(locnN) field syntax
    return fields


def _base_scalar(ty: str) -> tuple[str, int, bool]:
    """Return (scalar_name, width, is_flat) for a Metal vector/scalar type."""
    is_flat = ty.startswith("flat ")
    core = ty[5:].strip() if is_flat else ty.strip()
    m = re.fullmatch(r"(float|uint|int)([234])?", core)
    if not m:
        raise ValueError(f"unsupported varying type: {ty}")
    scalar = m.group(1)
    width = int(m.group(2)) if m.group(2) else 1
    return scalar, width, is_flat


def _norm_qual(ty: str, qual: str) -> tuple[bool, str]:
    """Return (is_flat, normalized_interpolation_qualifier_tail)."""
    is_flat = ty.startswith("flat ") or ("flat" in qual.replace(",", " ").split())
    qnorm = re.sub(r"\s+", " ", qual.strip())
    return is_flat, qnorm


def fs_read_lanes(fs_src: str, in_fields: dict[int, tuple[str, str, str]]) -> dict[int, str] | None:
    """Return {loc: 'xyzw'-ordered lane string} read by fs_src, or None if unsafe to analyze."""
    # Reject bare `in` passed as a whole value/reference (outside `in.<member>`).
    # Allow parameter declarations (`main0_in in`), `[[stage_in]]`, and the
    # `dmsh_side.shared_body` forwarding call `dm_body_main0(in, ...)`.
    for m in re.finditer(r"\bin\b(?!\s*\.\s*(?:m_\d+|dm_pad\d+)\b)(?!\s*\[\[stage_in\]\])", fs_src):
        prefix = fs_src[max(0, m.start() - 24):m.start()]
        if "main0_in " in prefix or prefix.rstrip().endswith("dm_body_main0("):
            continue
        return None

    reads: dict[int, str] = {}
    for loc, (ty, name, _qual) in in_fields.items():
        _scalar, width, _flat = _base_scalar(ty)
        all_lanes = "xyzw"[:width]
        src_ref = f"in.{name}"
        matches = list(re.finditer(r"\b" + re.escape(src_ref) + r"\b(?:\.([xyzw]+))?", fs_src))
        if not matches:
            reads[loc] = ""
            continue
        used: set[str] = set()
        for m in matches:
            swiz = m.group(1)
            if not swiz:
                used.update(all_lanes)
            else:
                # Non-scalar swizzle (e.g. .xy, .xyz) or scalar swizzle (.x): collect all referenced lanes.
                for ch in swiz:
                    used.add(ch)
        reads[loc] = "".join(c for c in "xyzw" if c in used)
    return reads


def has_non_fragment_consumer(vs_src: str, *, has_tf: bool = False, has_tess: bool = False, has_gs: bool = False) -> bool:
    """Return True if a vertex shader has non-fragment consumers that preclude stripping."""
    if has_tf or has_tess or has_gs:
        return True
    if "vertex void main0_tf(" in vs_src:
        return True
    return False


def _build_components(pairs: dict[str, set[str] | list[str] | tuple[str, ...]]) -> list[tuple[set[str], set[str]]]:
    """Build bipartite connected components (vs_set, fs_set) from forward VS->FS pairs."""
    fwd: dict[str, set[str]] = collections.defaultdict(set)
    rev: dict[str, set[str]] = collections.defaultdict(set)
    for vs, fss in pairs.items():
        for fs in fss:
            fwd[vs].add(fs)
            rev[fs].add(vs)
    seen_vs: set[str] = set()
    seen_fs: set[str] = set()
    comps: list[tuple[set[str], set[str]]] = []
    for start_vs in sorted(fwd):
        if start_vs in seen_vs:
            continue
        q: collections.deque[tuple[str, str]] = collections.deque([("vs", start_vs)])
        seen_vs.add(start_vs)
        cvs: set[str] = {start_vs}
        cfs: set[str] = set()
        while q:
            kind, key = q.popleft()
            if kind == "vs":
                for fs in sorted(fwd.get(key, ())):
                    if fs not in seen_fs:
                        seen_fs.add(fs)
                        cfs.add(fs)
                        q.append(("fs", fs))
            else:
                for vs in sorted(rev.get(key, ())):
                    if vs not in seen_vs:
                        seen_vs.add(vs)
                        cvs.add(vs)
                        q.append(("vs", vs))
        if cvs and cfs:
            comps.append((cvs, cfs))
    return comps


def compute_bipartite_plan(
    vs_msls: dict[str, str],
    fs_msls: dict[str, str],
    pairs: dict[str, set[str] | list[str] | tuple[str, ...]],
    *,
    skip_vs: set[str] | frozenset[str] = frozenset(),
) -> dict:
    """Compute a 100% type-compatible varying strip plan per bipartite connected component.

    Returns dict with:
      'vs': {vs_key: {loc: (decl_ty, lanes, qual)}}   (lanes == '' means drop loc)
      'fs': {fs_key: {loc: (decl_ty, lanes, qual)}}   (lanes == '' means drop loc)
      'skipped_components': list of (sorted_vs, sorted_fs, reason)
    Only VS/FS keys in eligible connected components appear in 'vs'/'fs'.
    """
    vs_plans: dict[str, dict[int, tuple[str, str, str]]] = {}
    fs_plans: dict[str, dict[int, tuple[str, str, str]]] = {}
    skipped: list[tuple[list[str], list[str], str]] = []

    for cvs, cfs in _build_components(pairs):
        svs, sfs = sorted(cvs), sorted(cfs)
        # Completeness & safety checks across the entire connected component.
        vs_fields_map: dict[str, dict[int, tuple[str, str, str]]] = {}
        fs_fields_map: dict[str, dict[int, tuple[str, str, str]]] = {}
        fs_reads_map: dict[str, dict[int, str]] = {}
        reason = ""

        for v in svs:
            if v in skip_vs:
                reason = f"vs {v} marked skip (non-fragment consumer)"
                break
            src = vs_msls.get(v)
            if not src:
                reason = f"missing vs MSL {v}"
                break
            if has_non_fragment_consumer(src):
                reason = f"vs {v} has non-fragment consumer"
                break
            fields = parse_struct_fields(src, "main0_out")
            if fields is None:
                reason = f"unparseable main0_out in vs {v}"
                break
            vs_fields_map[v] = fields

        if not reason:
            for f in sfs:
                src = fs_msls.get(f)
                if not src:
                    reason = f"missing fs MSL {f}"
                    break
                fields = parse_struct_fields(src, "main0_in")
                if fields is None:
                    reason = f"unparseable main0_in in fs {f}"
                    break
                reads = fs_read_lanes(src, fields)
                if reads is None:
                    reason = f"unsafe `in` usage in fs {f}"
                    break
                fs_fields_map[f] = fields
                fs_reads_map[f] = reads

        if reason:
            skipped.append((svs, sfs, reason))
            continue

        # Collect all locations across the component and compute conservative union.
        all_locs: set[int] = set()
        for fields in vs_fields_map.values():
            all_locs.update(fields)
        for fields in fs_fields_map.values():
            all_locs.update(fields)

        comp_plan: dict[int, tuple[str, str, str]] = {}
        for loc in sorted(all_locs):
            v_decls = [vs_fields_map[v][loc] for v in svs if loc in vs_fields_map[v]]
            f_decls = [fs_fields_map[f][loc] for f in sfs if loc in fs_fields_map[f]]

            # Compute conservative union of lanes actually read by any FS declaring loc.
            used_lanes_set: set[str] = set()
            for f in sfs:
                if loc in fs_reads_map[f]:
                    used_lanes_set.update(fs_reads_map[f][loc])
            lanes = "".join(c for c in "xyzw" if c in used_lanes_set)

            if not f_decls or not lanes:
                # Dead across the entire connected component.
                comp_plan[loc] = ("", "", "")
                continue

            # Check scalar type consistency across VS & FS, and interpolation qualifier
            # consistency across FS declarations (Metal places flat/center_no_perspective
            # on the fragment input, while the vertex output carries bare [[user(locnN)]]).
            scalars: set[str] = set()
            flats: set[bool] = set()
            quals: set[str] = set()
            for ty, _name, _qual in v_decls + f_decls:
                sc, _wd, _ = _base_scalar(ty)
                scalars.add(sc)
            for ty, _name, qual in f_decls:
                fl, qn = _norm_qual(ty, qual)
                flats.add(fl)
                quals.add(qn)

            if len(scalars) != 1 or len(flats) != 1 or len(quals) != 1:
                # Conflict across connected component: keep original full width, untouched.
                continue

            scalar = next(iter(scalars))
            is_flat = next(iter(flats))
            qual_tail = next(iter(quals))
            fmt_qual = qual_tail if (not qual_tail or qual_tail.startswith(",")) else ", " + qual_tail
            nty = scalar + (str(len(lanes)) if len(lanes) > 1 else "")
            qual_has_flat = "flat" in fmt_qual.replace(",", " ").split()
            decl_ty = ("flat " if (is_flat and not qual_has_flat) else "") + nty
            comp_plan[loc] = (decl_ty, lanes, fmt_qual)

        for v in svs:
            vs_plans[v] = comp_plan
        for f in sfs:
            fs_plans[f] = comp_plan

    return {"vs": vs_plans, "fs": fs_plans, "skipped_components": skipped}


def apply_vs_strip(vs_src: str, loc_plan: dict[int, tuple[str, str, str]]) -> tuple[str, int, int, list[int]]:
    """Emit a narrowed linked_out struct for vertex main0 (leaving main0_out intact for main0_gs/main0_l).

    Returns (new_vs_src, old_bytes, new_bytes, dead_locs).
    """
    out_f = parse_struct_fields(vs_src, "main0_out")
    if out_f is None or not out_f:
        return vs_src, 0, 0, []

    old_bytes = 0
    for ty, _name, _qual in out_f.values():
        _, w, _ = _base_scalar(ty)
        old_bytes += w * 4

    linked_fields: list[str] = []
    pack_lines: list[str] = [
        "linked_out result;",
        "result.gl_Position = out.gl_Position;",
    ]
    m_out = re.search(r"struct\s+main0_out\s*\{(.*?)\};", vs_src, re.S)
    out_body = m_out.group(1) if m_out else ""
    has_point_size = "gl_PointSize" in out_body and "[[point_size]]" in out_body
    if has_point_size:
        pack_lines.append("result.gl_PointSize = out.gl_PointSize;")
    if "[[render_target_array_index]]" in out_body:
        # Leave shaders with layer output on main0_out untouched to avoid dropping built-in.
        return vs_src, old_bytes, old_bytes, []

    dead_locs: list[int] = []
    new_bytes = 0
    changed = False

    for loc in sorted(out_f):
        vty, vname, vqual = out_f[loc]
        _, orig_w, _ = _base_scalar(vty)
        orig_lanes = "xyzw"[:orig_w]
        if loc not in loc_plan:
            linked_fields.append(f"    {vty} {vname} [[user(locn{loc}){vqual}]];")
            pack_lines.append(f"result.{vname} = out.{vname};")
            new_bytes += orig_w * 4
            continue
        decl_ty, lanes, qual_tail = loc_plan[loc]
        if not lanes:
            dead_locs.append(loc)
            changed = True
            continue
        if len(lanes) < orig_w:
            changed = True
        new_bytes += len(lanes) * 4
        vs_decl_ty = decl_ty[5:].strip() if decl_ty.startswith("flat ") else decl_ty
        linked_fields.append(f"    {vs_decl_ty} {vname} [[user(locn{loc}){vqual}]];")
        pack_lines.append(f"result.{vname} = out.{vname}.{lanes};")

    if not changed:
        return vs_src, old_bytes, old_bytes, []

    pos_line = "    float4 gl_Position [[position, invariant]];"
    ps_line = "\n    float gl_PointSize [[point_size]];" if has_point_size else ""
    linked_struct = "struct linked_out\n{\n" + "\n".join(linked_fields) + ("\n" if linked_fields else "") + pos_line + ps_line + "\n};\n"

    marker = "vertex main0_out main0("
    if marker not in vs_src:
        return vs_src, old_bytes, old_bytes, []
    vstart = vs_src.index(marker)
    bstart = vs_src.index("{", vstart)
    bend = _find_fn_body_end(vs_src, bstart)
    v_sig = vs_src[vstart:bstart].replace(marker, "vertex linked_out main0(", 1)
    v_body = vs_src[bstart:bend + 1]
    pack_block = "\n    ".join(pack_lines) + "\n    return result;"
    v_body = v_body.replace("return out;", pack_block)
    new_src = vs_src[:vstart] + linked_struct + v_sig + v_body + vs_src[bend + 1:]
    return new_src, old_bytes, new_bytes, dead_locs


def apply_fs_strip(fs_src: str, loc_plan: dict[int, tuple[str, str, str]]) -> str:
    """Narrow/drop main0_in fields and remap `in.<field>.<lane>` swizzles according to loc_plan."""
    in_f = parse_struct_fields(fs_src, "main0_in")
    if in_f is None or not in_f:
        return fs_src

    fs_new = fs_src
    for loc in sorted(in_f):
        if loc not in loc_plan:
            continue
        fty, fname, fqual = in_f[loc]
        _, orig_w, _ = _base_scalar(fty)
        decl_ty, lanes, qual_tail = loc_plan[loc]
        src_ref = f"in.{fname}"
        if not lanes:
            # Remove unused field declaration line from main0_in.
            fs_new = re.sub(
                rf"^\s*{re.escape(fty)}\s+{re.escape(fname)}\s*\[\[user\(locn{loc}\){re.escape(fqual)}\]\];\s*\n",
                "",
                fs_new,
                flags=re.M,
            )
            continue
        if len(lanes) == orig_w and lanes == "xyzw"[:orig_w]:
            continue
        use_qual = qual_tail if qual_tail else fqual
        fs_new = re.sub(
            rf"{re.escape(fty)}\s+{re.escape(fname)}\s*\[\[user\(locn{loc}\){re.escape(fqual)}\]\]",
            f"{decl_ty} {fname} [[user(locn{loc}){use_qual}]]",
            fs_new,
        )
        mapping = {c: ("" if len(lanes) == 1 else "." + "xyzw"[i]) for i, c in enumerate(lanes)}
        # Remap swizzles on in.<fname>.<swiz> (handles both single-lane .x and multi-lane .xy/.xyz).
        fs_new = re.sub(
            r"\b" + re.escape(src_ref) + r"\.([xyzw]+)\b",
            lambda m, mp=mapping: src_ref + (
                mp[m.group(1)] if len(m.group(1)) == 1
                else "." + "".join(mp[ch].lstrip(".") for ch in m.group(1))
            ),
            fs_new,
        )
    return fs_new
