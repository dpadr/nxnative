#!/usr/bin/env python3
"""Bit-exact loop-pressure lowering pass for AGX (T-401 Wave 4A).

R11: sink_post_loop_defs() — zero-cost post-loop sink/rematerialization of
PRE variables read only after the main top-level loop (or nested `do` loops),
gated so zero textures live inside the loop are ever duplicated
(`dup_live_tex == 0`).
"""
from __future__ import annotations

import re
from collections import defaultdict

_VAR_PAT = r"_\d+(?:_rm\d*)*|_dmw\d+(?:_\w+)?(?:_rm\d*)*"
_VAR_RE = re.compile(rf"\b({_VAR_PAT})\b")
_VAR_WRITE_RE = re.compile(
    rf"\b({_VAR_PAT})(?:\.[xyzw]+|\[[^\]]*\])*\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)"
    rf"|\b({_VAR_PAT})(?:\.[xyzw]+|\[[^\]]*\])*\s*(?:\+\+|--)"
    rf"|(?:\+\+|--)\s*({_VAR_PAT})\b"
    rf"|(?<![&A-Za-z0-9_])&\s*({_VAR_PAT})\b"
)
_DECL_ASSIGN_RE = re.compile(
    r"^(?:(?:const\s+)?(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+)?"
    r"(_\d+|_dmw\d+(?:_\w+)?)\s*=(?!=)\s*(.*);$"
)
_DECL_ONLY_RE = re.compile(
    r"^(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+(_\d+|_dmw\d+(?:_\w+)?)\s*;$"
)
_TYPED_DEF_RE = re.compile(
    r"^(?:const\s+)?(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+(_\d+|_dmw\d+(?:_\w+)?)\b"
)
_SSBO_STORE_RE = re.compile(
    r"spvDescriptorSet\d+\.[^;]+\._m0\[[^\]]*\](?:\.\w+|->\w+)*\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)"
    r"|spvDescriptorSet\d+\.[^;]+->\w+\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)"
)
_TOP_BLOCK_RE = re.compile(r"^(if\s*\(|else\b|do\b|for\s*\(|while\s*\(|switch\s*\(|\{)")
_DO_RE = re.compile(r"^\s*do\b")
_LOOP_KW_RE = re.compile(r"\b(do|for|while)\b")
_ARRAY_WRITE_RE = re.compile(r"\b_\d+\s*\[[^\]]*\]\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)")
_TEX_DEF_RE = re.compile(r"^\w+\s+(_\d+)\s*=")
_TG_VAR_RE = re.compile(r"\bthreadgroup\s+[^=;]*\b([A-Za-z_]\w*)\s*(?:\[|=|;)")
_TG_PTR_RE = re.compile(r"\bthreadgroup\s+(?:const\s+)?\w+\s*[\*&]\s*(_\w+)")
_RETURN_RE = re.compile(r"\breturn\b")
_BREAK_CONT_RE = re.compile(r"\b(?:break|continue)\b")

_BARRIER_TOKENS = (
    "threadgroup_barrier",
    "simdgroup_barrier",
    "dmsh_tg_fence",
    "atomic_thread_fence",
)
_RAW_STORE_TOKENS = ("dmsh_raw_store", "dmsh_sparse_storage_store")
_LOOP_SIDEFX_TOKENS = ("atomic_", ".write(")
_PRE_SIDEFX_TOKENS = (
    ("discard_fragment", "atomic_", ".write(")
    + _BARRIER_TOKENS
    + _RAW_STORE_TOKENS
    + ("spvUnsafeArray",)
)
_READ_SIDEFX_TOKENS = (
    "_s",
    ".read(",
    "spvDescriptorSet",
    "._m0[",
    "dmsh_raw_load",
    "dmsh_sparse_storage_load",
)
_SUBGROUP_TOKENS = ("simd_", "quad_", "spvSubgroup", "spvQuad")
_TEX_OP_TOKENS = (".sample(", ".read(", ".gather(")
_DERIV_TOKENS = ("dfdx(", "dfdy(", "fwidth(")


def _has_any(text: str, tokens: tuple[str, ...]) -> bool:
    return any(tok in text for tok in tokens)


def _iter_var_writes(line: str):
    for m in _VAR_WRITE_RE.finditer(line):
        v = m.group(1) or m.group(2) or m.group(3) or m.group(4)
        if v is not None:
            yield v


def _scan_def_use_line(
    st: str,
    defs: set[str],
    uses: set[str],
    *,
    track_mut: bool = False,
    decl_only_def: bool = True,
    subtract_defs: bool = False,
) -> None:
    m = _DECL_ASSIGN_RE.match(st)
    if m:
        rhs_u = set(_VAR_RE.findall(m.group(2)))
        uses |= (rhs_u - defs) if subtract_defs else rhs_u
        defs.add(m.group(1))
    else:
        m2 = _DECL_ONLY_RE.match(st) if decl_only_def else None
        if m2:
            defs.add(m2.group(1))
        else:
            line_u = set(_VAR_RE.findall(st))
            uses |= (line_u - defs) if subtract_defs else line_u
    if track_mut:
        defs.update(_iter_var_writes(st))


def _find_body(lines: list[str]) -> tuple[int, int] | None:
    body_s = None
    for i, l in enumerate(lines):
        if "dm_body_main0(" in l or "fragment main0_out main0(" in l or "kernel void main0(" in l:
            body_s = i
            break
    if body_s is None:
        return None
    while body_s < len(lines) and "{" not in lines[body_s]:
        body_s += 1
    if body_s >= len(lines):
        return None
    d = 0
    for i in range(body_s, len(lines)):
        d += lines[i].count("{") - lines[i].count("}")
        if d == 0:
            return body_s, i
    return None


def _parse_top_units(lines: list[str], start_l: int, end_l: int) -> list[tuple[int, int]]:
    units: list[tuple[int, int]] = []
    i = start_l
    while i < end_l:
        s = lines[i].strip()
        if not s or s.startswith("//"):
            i += 1
            continue
        if _TOP_BLOCK_RE.match(s):
            start = i
            j = i
            d = 0
            opened = False
            while j < end_l:
                sj = lines[j].strip()
                if "{" in sj:
                    d += sj.count("{")
                    opened = True
                if "}" in sj:
                    d -= sj.count("}")
                j += 1
                if opened and d == 0:
                    if re.match(r"^do\b", s):
                        # Keep a trailing `while (...);` attached to its `do { ... }` unit.
                        if not re.search(r"\bwhile\s*\(", lines[j - 1]):
                            k = j
                            while k < end_l and not lines[k].strip():
                                k += 1
                            if k < end_l and re.match(r"^while\s*\(", lines[k].strip()):
                                j = k + 1
                                while j < end_l and ";" not in lines[j - 1]:
                                    j += 1
                        break
                    k = j
                    while k < end_l and not lines[k].strip():
                        k += 1
                    if k < end_l and lines[k].strip().startswith("else"):
                        opened = False
                        j = k
                        continue
                    break
            units.append((start, j))
            i = j
        else:
            units.append((i, i + 1))
            i += 1
    return units


def _make_tg_write_re(tg_vars: set[str]) -> re.Pattern[str] | None:
    if not tg_vars:
        return None
    tg_alt = "|".join(re.escape(v) for v in sorted(tg_vars))
    return re.compile(
        r"\b(?:" + tg_alt + r")\b(?:\s*\[[^\]]*\]|\.\w+|->\w+)*\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)"
        r"|\b(?:" + tg_alt + r")\b(?:\s*\[[^\]]*\]|\.\w+|->\w+)*\s*(?:\+\+|--)"
        r"|(?:\+\+|--)\s*\b(?:" + tg_alt + r")\b"
    )


def _sink_in_region(
    lines: list[str],
    reg_s: int,
    reg_e: int,
    tg_vars: set[str],
    max_slice_lines: int = 512,
    min_only_after: int = 1,
    is_nested: bool = False,
    rm_suffix: str = "_rm",
) -> tuple[list[str] | None, dict]:
    """Run R11 post-loop sink on the largest loop unit directly inside lines[reg_s:reg_e]."""
    top_units = _parse_top_units(lines, reg_s, reg_e)
    loop_unit_idx = None
    best_span = 0
    for ui, (s_i, e_i) in enumerate(top_units):
        span = e_i - s_i
        if span <= best_span:
            continue
        if is_nested:
            # For nested regions, only target `do { ... } while` loops.
            matched = bool(_DO_RE.match(lines[s_i]))
        else:
            matched = bool(_LOOP_KW_RE.search("\n".join(lines[s_i:e_i])))
        if matched:
            best_span = span
            loop_unit_idx = ui

    if loop_unit_idx is None:
        return None, {"r11_applied": False, "reason": "no_top_loop"}

    loop_s, loop_e = top_units[loop_unit_idx]
    loop_txt = "\n".join(lines[loop_s:loop_e])
    has_discard_in_loop = "discard_fragment" in loop_txt
    has_early_exit_in_loop = has_discard_in_loop or bool(_RETURN_RE.search(loop_txt))
    has_ssbo_store_in_loop = bool(_SSBO_STORE_RE.search(loop_txt)) or _has_any(loop_txt, _RAW_STORE_TOKENS)
    tg_write_re = _make_tg_write_re(tg_vars)
    has_tg_write_in_loop = bool(tg_write_re and tg_write_re.search(loop_txt))
    has_barrier_in_loop = _has_any(loop_txt, _BARRIER_TOKENS)
    has_sidefx_in_loop = (
        _has_any(loop_txt, _LOOP_SIDEFX_TOKENS)
        or has_barrier_in_loop
        or has_tg_write_in_loop
        or has_ssbo_store_in_loop
    )
    if is_nested and (has_sidefx_in_loop or has_early_exit_in_loop):
        return None, {"r11_applied": False, "reason": "nested_sidefx"}
    if has_barrier_in_loop:
        return None, {"r11_applied": False, "reason": "loop_barrier"}

    pre_units = top_units[:loop_unit_idx]
    u_defs: list[set[str]] = []
    u_typed_defs: list[set[str]] = []
    u_uses: list[set[str]] = []
    u_texs: list[list[str]] = []
    u_sidefx: list[bool] = []
    var_to_units: dict[str, list[int]] = defaultdict(list)
    var_to_decl_units: dict[str, list[int]] = defaultdict(list)

    for ui, (s_i, e_i) in enumerate(pre_units):
        defs: set[str] = set()
        uses: set[str] = set()
        typed_defs: set[str] = set()
        texs: list[str] = []
        sidefx = False
        for li in range(s_i, e_i):
            st = lines[li].strip()
            if (
                _has_any(st, _PRE_SIDEFX_TOKENS)
                or "return " in st
                or st == "return;"
                or _SSBO_STORE_RE.search(st)
                or (tg_write_re and tg_write_re.search(st))
                or bool(_ARRAY_WRITE_RE.search(st))
            ):
                sidefx = True
            if is_nested and _BREAK_CONT_RE.search(st):
                sidefx = True
            if has_sidefx_in_loop and (
                _has_any(st, _READ_SIDEFX_TOKENS)
                or (tg_vars and any(v in st for v in tg_vars))
            ):
                sidefx = True
            if has_early_exit_in_loop and _has_any(st, _SUBGROUP_TOKENS):
                sidefx = True
            if _has_any(st, _TEX_OP_TOKENS):
                mt = _TEX_DEF_RE.match(st)
                texs.append(mt.group(1) if mt else f"tex@{li}")
                if has_early_exit_in_loop and ".sample(" in st and "level(" not in st and "gradient" not in st:
                    sidefx = True
            if has_early_exit_in_loop and _has_any(st, _DERIV_TOKENS):
                sidefx = True
            _scan_def_use_line(st, defs, uses, track_mut=True, decl_only_def=True, subtract_defs=False)
            mt2 = _TYPED_DEF_RE.match(st)
            if mt2:
                typed_defs.add(mt2.group(1))
        u_defs.append(defs)
        u_typed_defs.append(typed_defs)
        u_uses.append(uses - typed_defs)
        u_texs.append(texs)
        u_sidefx.append(sidefx)
        for v in defs:
            var_to_units[v].append(ui)
        for v in typed_defs:
            var_to_decl_units[v].append(ui)

    pre_vars = set(var_to_units.keys())

    loop_defs: set[str] = set()
    loop_uses: set[str] = set()
    for li in range(loop_s, loop_e):
        _scan_def_use_line(lines[li].strip(), loop_defs, loop_uses, track_mut=True, decl_only_def=False, subtract_defs=False)

    post_defs: set[str] = set()
    post_uses: set[str] = set()
    for li in range(loop_e, reg_e):
        _scan_def_use_line(lines[li].strip(), post_defs, post_uses, track_mut=False, decl_only_def=True, subtract_defs=True)

    loop_live = {v for v in pre_vars if v in loop_uses and v not in loop_defs}
    only_after = sorted(
        v for v in pre_vars if v in post_uses and v not in loop_uses and v not in loop_defs
    )

    if len(only_after) < min_only_after:
        return None, {"r11_applied": False, "reason": "few_only_after", "only_after": len(only_after)}

    # Transitive closure: which PRE textures are needed by any `loop_live` variable
    # (catches unpacked `.x/.y/.z/.w` consumers of pre-loop `.sample()` results).
    loop_needed_units: set[int] = set()
    q_live = list(loop_live)
    seen_live: set[str] = set()
    while q_live:
        lv = q_live.pop()
        if lv in seen_live:
            continue
        seen_live.add(lv)
        for ui in var_to_units.get(lv, ()):
            if ui not in loop_needed_units:
                loop_needed_units.add(ui)
                for dep in u_uses[ui]:
                    if dep not in seen_live:
                        q_live.append(dep)
    loop_live_texs = {tx for ui in loop_needed_units for tx in u_texs[ui]}

    def get_slice(t_var: str):
        sel: set[int] = set()
        q = [t_var]
        seen = set(loop_live)
        bad = False
        while q:
            v = q.pop()
            if v in seen:
                continue
            seen.add(v)
            us = var_to_units.get(v, ())
            if not us:
                continue
            for ui in us:
                if u_sidefx[ui]:
                    bad = True
                    break
                if is_nested and (u_defs[ui] - u_typed_defs[ui]):
                    bad = True
                    break
                if ui not in sel:
                    sel.add(ui)
                    for dv in u_defs[ui] - u_typed_defs[ui]:
                        for dui in var_to_decl_units.get(dv, ()):
                            if dui not in sel:
                                if u_sidefx[dui]:
                                    bad = True
                                    break
                                sel.add(dui)
                                for dep in u_uses[dui]:
                                    if dep in loop_defs:
                                        bad = True
                                        break
                                    if dep not in seen:
                                        q.append(dep)
                    if bad:
                        break
                    for dep in u_uses[ui]:
                        if dep in loop_defs:
                            bad = True
                            break
                        if dep not in seen:
                            q.append(dep)
            if bad:
                break
        if bad or not sel:
            return None
        n_lines = sum(pre_units[ui][1] - pre_units[ui][0] for ui in sel)
        texs = {tx for ui in sel for tx in u_texs[ui]}
        # True-sink gate: reject any slice containing a texture transitively needed by LOOP
        # (including unpacked .x/.y/.z/.w consumers) or defining a loop_live var alongside a tex op.
        dup_live_tex = len(texs & loop_live_texs)
        dup_live_tex += sum(1 for ui in sel if u_texs[ui] and (u_defs[ui] & loop_live))
        if dup_live_tex > 0:
            return None
        return sel, n_lines, texs

    cand_slices = []
    for t in only_after:
        res = get_slice(t)
        if res is not None:
            sel, n_lines, texs = res
            cand_slices.append((len(texs), n_lines, t, sel, texs))

    cand_slices.sort(key=lambda x: (x[0], x[1], x[2]))
    chosen_targets: list[str] = []
    chosen_units: set[int] = set()
    chosen_texs: set[str] = set()
    total_lines = 0

    for _, _, t, sel, texs in cand_slices:
        new_units = sel - chosen_units
        new_texs = texs - chosen_texs
        add_lines = sum(pre_units[ui][1] - pre_units[ui][0] for ui in new_units)
        if (total_lines + add_lines) <= max_slice_lines:
            chosen_targets.append(t)
            chosen_units |= new_units
            chosen_texs |= new_texs
            total_lines += add_lines

    if not chosen_targets:
        return None, {"r11_applied": False, "reason": "no_zero_cost_sink", "only_after": len(only_after)}

    sel_sorted = sorted(chosen_units)
    stop_at = set(loop_live) | (set(only_after) - set(chosen_targets))

    renamed_vars: set[str] = set()
    for ui in sel_sorted:
        renamed_vars |= u_defs[ui]
    renamed_vars -= stop_at

    chosen_targets = [t for t in chosen_targets if t in renamed_vars]
    if not chosen_targets:
        return None, {"r11_applied": False, "reason": "no_renamed_targets", "only_after": len(only_after)}

    def rename_line(line: str) -> str:
        return _VAR_RE.sub(lambda m: f"{m.group(1)}{rm_suffix}" if m.group(1) in renamed_vars else m.group(0), line)

    remat_lines = ["    // === R11: zero-cost post-loop sink (dup_live_tex == 0) ==="]
    for ui in sel_sorted:
        if (u_defs[ui] & loop_live) or (u_typed_defs[ui] & loop_live):
            return None, {"r11_applied": False, "reason": "redecl_loop_live", "only_after": len(only_after)}
        s_i, e_i = pre_units[ui]
        for li in range(s_i, e_i):
            st = lines[li].strip()
            mt = _TYPED_DEF_RE.match(st)
            if mt and mt.group(1) not in u_defs[ui]:
                return None, {"r11_applied": False, "reason": "unrecognized_decl", "only_after": len(only_after)}
            remat_lines.append(rename_line(lines[li]))
    remat_lines.append("    // === end R11 ===")

    tgt_set = set(chosen_targets)
    post_lines = [
        _VAR_RE.sub(lambda m: f"{m.group(1)}{rm_suffix}" if m.group(1) in tgt_set else m.group(0), lines[li])
        for li in range(loop_e, reg_e)
    ]

    out_lines = lines[:loop_e] + remat_lines + post_lines + lines[reg_e:]
    return out_lines, {
        "r11_applied": True,
        "only_after": len(only_after),
        "remat_targets": len(chosen_targets),
        "dup_live_tex": 0,
        "dup_tex": len(chosen_texs),
        "remat_lines": len(remat_lines) - 2,
    }


def _find_nested_do_regions(lines: list[str], body_s: int, body_e: int) -> list[tuple[int, int]]:
    """Find inner braced block ranges (open+1, close) that contain a `do { ... } while` loop."""
    regions: list[tuple[int, int]] = []
    stack: list[int] = []
    for i in range(body_s + 1, body_e):
        ln = lines[i]
        for ch in ln:
            if ch == "{":
                stack.append(i)
            elif ch == "}" and stack:
                bs = stack.pop()
                if bs > body_s and i - bs >= 5:
                    inner_s = bs + 1
                    inner_e = i
                    units = _parse_top_units(lines, inner_s, inner_e)
                    if any(_DO_RE.match(lines[us]) for us, _ue in units):
                        regions.append((inner_s, inner_e))
    return regions


def sink_post_loop_defs(
    src: str, max_slice_lines: int = 512, min_only_after: int = 1
) -> tuple[str, dict]:
    """R11: Zero-cost post-loop sink gated on `dup_live_tex == 0`.

    Only sinks PRE slices whose texture reads are NOT live inside the loop
    (so LLVM DCE eliminates the PRE texture completely and zero extra texture
    samples are ever duplicated). Handles both the main top-level loop and
    nested `do { ... } while` loops without side effects or unsafe control flow.
    """
    lines = src.splitlines()
    body = _find_body(lines)
    if body is None:
        return src, {"r11_applied": False, "reason": "no_body"}
    body_s, body_e = body

    full_src = "\n".join(lines)
    tg_vars = set(_TG_VAR_RE.findall(full_src))
    tg_vars |= set(_TG_PTR_RE.findall(full_src))

    out_lines, stats = _sink_in_region(
        lines, body_s + 1, body_e + 1, tg_vars, max_slice_lines=max_slice_lines, min_only_after=min_only_after, is_nested=False
    )
    if out_lines is not None:
        stats["r11_nested"] = 0
        return "\n".join(out_lines) + ("\n" if src.endswith("\n") else ""), stats

    # Fallback: try nested `do { ... } while` loops (innermost first, up to 4 sinks).
    nested_applied = 0
    total_only_after = stats.get("only_after", 0)
    total_remat = 0
    total_dup_tex = 0
    total_remat_lines = 0
    for _ in range(4):
        body = _find_body(lines)
        if body is None:
            break
        bs, be = body
        applied_round = False
        for reg_s, reg_e in _find_nested_do_regions(lines, bs, be):
            n_out, n_st = _sink_in_region(
                lines,
                reg_s,
                reg_e,
                tg_vars,
                max_slice_lines=max_slice_lines,
                min_only_after=min_only_after,
                is_nested=True,
                rm_suffix=f"_rm{nested_applied}",
            )
            if n_out is not None:
                lines = n_out
                nested_applied += 1
                total_only_after += n_st.get("only_after", 0)
                total_remat += n_st.get("remat_targets", 0)
                total_dup_tex += n_st.get("dup_tex", 0)
                total_remat_lines += n_st.get("remat_lines", 0)
                applied_round = True
                break
        if not applied_round:
            break

    if nested_applied:
        return "\n".join(lines) + ("\n" if src.endswith("\n") else ""), {
            "r11_applied": True,
            "r11_nested": nested_applied,
            "only_after": total_only_after,
            "remat_targets": total_remat,
            "dup_live_tex": 0,
            "dup_tex": total_dup_tex,
            "remat_lines": total_remat_lines,
        }
    return src, stats
