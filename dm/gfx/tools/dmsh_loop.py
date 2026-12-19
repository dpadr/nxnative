#!/usr/bin/env python3
"""Bit-exact loop-pressure lowering passes for AGX (T-401 Wave 4A).

Two sound, zero-regression fragment-shader passes:
  - R10: prune_guarded_join_phis() — break phantom loop-top phis whose uses are
    provably unreachable under 1-level or 2-level chained skip guards.
  - R11: sink_post_loop_defs() — zero-cost post-loop sink/rematerialization of
    PRE variables read only after the main top-level loop, gated so zero
    textures live inside the loop are ever duplicated (`dup_live_tex == 0`).
"""
from __future__ import annotations

import re
from collections import defaultdict

_VAR_RE = re.compile(r"\b(_\d+|_dmw\d+(?:_\w+)?)\b")
_DECL_ASSIGN_RE = re.compile(
    r"^(?:(?:const\s+)?(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+)?"
    r"(_\d+|_dmw\d+(?:_\w+)?)\s*=\s*(.*);$"
)
_DECL_ONLY_RE = re.compile(
    r"^(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+(_\d+|_dmw\d+(?:_\w+)?)\s*;$"
)
_TYPED_DEF_RE = re.compile(
    r"^(?:const\s+)?(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+(_\d+|_dmw\d+(?:_\w+)?)\b"
)
_PURE_COPY_RE = re.compile(
    r"^\s*(?:(?:float|int|uint|bool|half)\s+)?(_\d+)\s*=\s*(?:as_type<\w+>\()?(_\d+)\)?;\s*$"
)
_PHI_COPY_RE = re.compile(
    r"^\s*(float|int|uint|bool|half)\s+(_\d+)\s*=\s*(?:as_type<\w+>\()?(_\d+)\)?;\s*$"
)
_IF_GUARD_RE = re.compile(r"^\s*if\s*\((!)?(_\d+)\)\s*(?:\{\s*)?$")


def _find_body(lines: list[str]) -> tuple[int, int] | None:
    body_s = None
    for i, l in enumerate(lines):
        if "dm_body_main0(" in l or "fragment main0_out main0(" in l:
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


def _match_block_end(lines: list[str], start: int, limit: int) -> int:
    d = 0
    opened = False
    for j in range(start, limit + 1):
        if "{" in lines[j]:
            d += lines[j].count("{")
            opened = True
        if "}" in lines[j]:
            d -= lines[j].count("}")
        if opened and d == 0:
            return j
    return limit


def prune_guarded_join_phis(src: str) -> tuple[str, dict]:
    """R10: Sound guarded-join phantom loop phi prune (1- and 2-level chained guards)."""
    lines = src.splitlines()
    body = _find_body(lines)
    if body is None:
        return src, {"r10_broken": 0, "r10_loops": 0}
    body_s, body_e = body

    total_broken = 0
    loops_touched = 0
    do_starts = [
        i for i in range(body_s + 1, body_e) if re.match(r"^\s*do\s*(?:\{\s*)?$", lines[i])
    ]

    for ls in do_starts:
        le = _match_block_end(lines, ls, body_e)
        if le <= ls + 5:
            continue

        pairs: list[tuple[str, str, str, int]] = []
        first_line = ls + 1 if "{" in lines[ls] else ls + 2
        for k in range(first_line, min(first_line + 120, le)):
            m = _PHI_COPY_RE.match(lines[k])
            if m:
                pairs.append((m.group(3), m.group(2), m.group(1), k))
            elif pairs:
                break
        if len(pairs) < 2:
            continue

        post_loop_vars: set[str] = set()
        for k in range(le + 1, body_e + 1):
            post_loop_vars |= set(_VAR_RE.findall(lines[k]))

        pure_copy_at: dict[int, tuple[str, str]] = {}
        for k in range(ls + 1, le + 1):
            mp = _PURE_COPY_RE.match(lines[k].strip())
            if mp:
                pure_copy_at[k] = (mp.group(1), mp.group(2))

        # 1. Collect single-polarity `if (G)` / `if (!G)` blocks (no else) inside the loop.
        guard_consumers: dict[tuple[str, bool], list[tuple[int, int]]] = defaultdict(list)
        for k in range(ls + 1, le):
            m = _IF_GUARD_RE.match(lines[k])
            if m:
                pol = m.group(1) is None
                gvar = m.group(2)
                bend = _match_block_end(lines, k, le)
                nxt = bend + 1
                while nxt < le and not lines[nxt].strip():
                    nxt += 1
                if nxt < le and lines[nxt].strip().startswith("else"):
                    continue
                guard_consumers[(gvar, pol)].append((k, bend))

        # 2. Direct skip-ranges for each guard (gvar, pol): innermost `{ ... }` blocks before
        #    first consumer containing `gvar = !pol;`.
        skip_ranges: dict[tuple[str, bool], list[tuple[int, int]]] = defaultdict(list)
        for (gvar, pol), cons_list in guard_consumers.items():
            skip_val = "false" if pol else "true"
            pat_skip = re.compile(rf"^\s*{re.escape(gvar)}\s*=\s*{skip_val};\s*$")
            first_cons = min(c[0] for c in cons_list)
            for k in range(ls + 1, first_cons):
                if pat_skip.match(lines[k]):
                    dep = 0
                    bs = k
                    for b in range(k - 1, ls, -1):
                        dep += lines[b].count("}") - lines[b].count("{")
                        if dep < 0:
                            bs = b
                            break
                    if bs > ls:
                        be = _match_block_end(lines, bs, le)
                        if be < first_cons:
                            skip_ranges[(gvar, pol)].append((bs, be))

        # 3. 2-level chained bool guard propagation:
        #    if `if (G1) { ... G2 = !pol2; ... }` (or `if (!G1)`) sets G2 to skip polarity
        #    for `(G2, pol2)`, then any block setting `G1 = pol1;` before `if (G1)` also
        #    provably skips `(G2, pol2)` on that iteration (even when no `if (!G1)` exists).
        for (g2, pol2), cons2 in guard_consumers.items():
            skip_val2 = "false" if pol2 else "true"
            pat_skip2 = re.compile(rf"^\s*{re.escape(g2)}\s*=\s*{skip_val2};\s*$")
            first_cons2 = min(c[0] for c in cons2)
            for (g1, pol1), cons1 in guard_consumers.items():
                if g1 == g2:
                    continue
                for cs1, ce1 in cons1:
                    if ce1 >= first_cons2:
                        continue
                    if any(pat_skip2.match(lines[k]) for k in range(cs1 + 1, ce1)):
                        set_val1 = "true" if pol1 else "false"
                        pat_set1 = re.compile(rf"^\s*{re.escape(g1)}\s*=\s*{set_val1};\s*$")
                        for k in range(ls + 1, cs1):
                            if pat_set1.match(lines[k]):
                                dep = 0
                                bs = k
                                for b in range(k - 1, ls, -1):
                                    dep += lines[b].count("}") - lines[b].count("{")
                                    if dep < 0:
                                        bs = b
                                        break
                                if bs > ls:
                                    be = _match_block_end(lines, bs, le)
                                    if be < cs1:
                                        skip_ranges[(g2, pol2)].append((bs, be))

        line_skips: dict[int, frozenset[tuple[str, bool]]] = {}
        line_in_cons: dict[int, frozenset[tuple[str, bool]]] = {}
        for k in range(ls + 1, le + 1):
            sk = frozenset(gp for gp, srs in skip_ranges.items() if any(bs <= k <= be for bs, be in srs))
            if sk:
                line_skips[k] = sk
            ic = frozenset(gp for gp, cs in guard_consumers.items() if any(cs_i <= k <= ce_i for cs_i, ce_i in cs))
            if ic:
                line_in_cons[k] = ic

        phi_to_copy = {phi: (copy, idx) for phi, copy, _typ, idx in pairs}
        copy_edges: dict[str, list[tuple[int, str]]] = defaultdict(list)
        real_reads: dict[str, list[int]] = defaultdict(list)
        for k in range(ls + 1, le + 1):
            if k in pure_copy_at:
                dst, src_v = pure_copy_at[k]
                copy_edges[src_v].append((k, dst))
            else:
                st = lines[k].strip()
                m = _DECL_ASSIGN_RE.match(st)
                if m:
                    rvs = set(_VAR_RE.findall(m.group(2)))
                elif _DECL_ONLY_RE.match(st):
                    rvs = set()
                else:
                    rvs = set(_VAR_RE.findall(st))
                for rv in rvs:
                    real_reads[rv].append(k)

        def is_phantom_copy(phi: str, copy: str, idx: int) -> bool:
            if phi in post_loop_vars or copy in post_loop_vars:
                return False
            if real_reads.get(phi):
                return False
            if any(k != idx for k, _ in copy_edges.get(phi, ())):
                return False

            visited: set[tuple[str, frozenset[tuple[str, bool]]]] = set()
            q: list[tuple[str, frozenset[tuple[str, bool]]]] = [(copy, frozenset())]
            while q:
                u, sg = q.pop()
                if (u, sg) in visited:
                    continue
                visited.add((u, sg))
                if u in post_loop_vars:
                    return False
                for rl in real_reads.get(u, ()):
                    in_c = line_in_cons.get(rl, frozenset())
                    if not (sg & in_c):
                        return False
                for kl, dst in copy_edges.get(u, ()):
                    in_c = line_in_cons.get(kl, frozenset())
                    if sg & in_c:
                        continue
                    if dst in phi_to_copy:
                        next_copy, next_idx = phi_to_copy[dst]
                        if real_reads.get(dst) or any(ek != next_idx for ek, _ in copy_edges.get(dst, ())):
                            return False
                        if dst in post_loop_vars:
                            return False
                        q.append((next_copy, frozenset()))
                    else:
                        new_sg = sg | line_skips.get(kl, frozenset())
                        q.append((dst, new_sg))
            return True

        broken = 0
        for phi, copy, typ, idx in pairs:
            if is_phantom_copy(phi, copy, idx):
                zero = "0.0" if typ == "float" else ("0.0h" if typ == "half" else ("false" if typ == "bool" else "0"))
                indent = re.match(r"^(\s*)", lines[idx]).group(1)
                lines[idx] = f"{indent}{typ} {copy} = {zero}; // R10 guarded-join phi broken (was {phi})"
                broken += 1

        if broken:
            total_broken += broken
            loops_touched += 1

    if not total_broken:
        return src, {"r10_broken": 0, "r10_loops": 0}
    return "\n".join(lines) + ("\n" if src.endswith("\n") else ""), {
        "r10_broken": total_broken,
        "r10_loops": loops_touched,
    }


def _parse_top_units(lines: list[str], start_l: int, end_l: int) -> list[tuple[int, int]]:
    units: list[tuple[int, int]] = []
    i = start_l
    while i < end_l:
        s = lines[i].strip()
        if not s or s.startswith("//"):
            i += 1
            continue
        if re.match(r"^(if\s*\(|else\b|do\b|for\s*\(|while\s*\(|switch\s*\()", s):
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


def sink_post_loop_defs(
    src: str, max_slice_lines: int = 512, min_only_after: int = 1
) -> tuple[str, dict]:
    """R11: Zero-cost post-loop sink gated on `dup_live_tex == 0`.

    Only sinks PRE slices whose texture reads are NOT live inside the loop
    (so LLVM DCE eliminates the PRE texture completely and zero extra texture
    samples are ever duplicated).
    """
    lines = src.splitlines()
    body = _find_body(lines)
    if body is None:
        return src, {"r11_applied": False, "reason": "no_body"}
    body_s, body_e = body

    top_units = _parse_top_units(lines, body_s + 1, body_e)
    loop_unit_idx = None
    best_span = 0
    for ui, (s_i, e_i) in enumerate(top_units):
        txt = "\n".join(lines[s_i:e_i])
        if re.search(r"\b(do|for|while)\b", txt) and (e_i - s_i) > best_span:
            best_span = e_i - s_i
            loop_unit_idx = ui

    if loop_unit_idx is None:
        return src, {"r11_applied": False, "reason": "no_top_loop"}

    loop_s, loop_e = top_units[loop_unit_idx]
    loop_txt = "\n".join(lines[loop_s:loop_e])
    has_discard_in_loop = "discard_fragment" in loop_txt
    has_sidefx_in_loop = ("atomic_" in loop_txt) or (".write(" in loop_txt)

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
                "discard_fragment" in st
                or "atomic_" in st
                or ".write(" in st
                or "threadgroup_barrier" in st
                or "return " in st
                or st == "return;"
            ):
                sidefx = True
            if has_sidefx_in_loop and ("_s" in st or ".read(" in st):
                sidefx = True
            if ".sample(" in st or ".read(" in st or ".gather(" in st:
                mt = re.match(r"^\w+\s+(_\d+)\s*=", st)
                texs.append(mt.group(1) if mt else f"tex@{li}")
                if has_discard_in_loop and ".sample(" in st and "level(" not in st and "gradient" not in st:
                    sidefx = True
            if has_discard_in_loop and ("dfdx(" in st or "dfdy(" in st or "fwidth(" in st):
                sidefx = True
            m = _DECL_ASSIGN_RE.match(st)
            if m:
                defs.add(m.group(1))
                uses |= set(_VAR_RE.findall(m.group(2)))
            else:
                m2 = _DECL_ONLY_RE.match(st)
                if m2:
                    defs.add(m2.group(1))
                else:
                    uses |= set(_VAR_RE.findall(st))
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
        st = lines[li].strip()
        m = _DECL_ASSIGN_RE.match(st)
        if m:
            loop_defs.add(m.group(1))
            loop_uses |= set(_VAR_RE.findall(m.group(2)))
        else:
            loop_uses |= set(_VAR_RE.findall(st))

    post_defs: set[str] = set()
    post_uses: set[str] = set()
    for li in range(loop_e, body_e + 1):
        st = lines[li].strip()
        m = _DECL_ASSIGN_RE.match(st)
        if m:
            rhs_u = set(_VAR_RE.findall(m.group(2)))
            post_uses |= rhs_u - post_defs
            post_defs.add(m.group(1))
        else:
            m2 = _DECL_ONLY_RE.match(st)
            if m2:
                post_defs.add(m2.group(1))
            else:
                post_uses |= set(_VAR_RE.findall(st)) - post_defs

    loop_live = {v for v in pre_vars if v in loop_uses and v not in loop_defs}
    only_after = sorted(
        v for v in pre_vars if v in post_uses and v not in loop_uses and v not in loop_defs
    )

    if len(only_after) < min_only_after:
        return src, {"r11_applied": False, "reason": "few_only_after", "only_after": len(only_after)}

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
        return src, {"r11_applied": False, "reason": "no_zero_cost_sink", "only_after": len(only_after)}

    sel_sorted = sorted(chosen_units)
    stop_at = set(loop_live) | (set(only_after) - set(chosen_targets))

    renamed_vars: set[str] = set()
    for ui in sel_sorted:
        renamed_vars |= u_defs[ui]
    renamed_vars -= stop_at

    chosen_targets = [t for t in chosen_targets if t in renamed_vars]
    if not chosen_targets:
        return src, {"r11_applied": False, "reason": "no_renamed_targets", "only_after": len(only_after)}

    def rename_line(line: str) -> str:
        return _VAR_RE.sub(lambda m: f"{m.group(1)}_rm" if m.group(1) in renamed_vars else m.group(0), line)

    remat_lines = ["    // === R11: zero-cost post-loop sink (dup_live_tex == 0) ==="]
    for ui in sel_sorted:
        s_i, e_i = pre_units[ui]
        for li in range(s_i, e_i):
            remat_lines.append(rename_line(lines[li]))
    remat_lines.append("    // === end R11 ===")

    tgt_set = set(chosen_targets)
    post_lines = [
        _VAR_RE.sub(lambda m: f"{m.group(1)}_rm" if m.group(1) in tgt_set else m.group(0), lines[li])
        for li in range(loop_e, body_e + 1)
    ]

    out_lines = lines[:loop_e] + remat_lines + post_lines + lines[body_e + 1 :]
    return "\n".join(out_lines) + ("\n" if src.endswith("\n") else ""), {
        "r11_applied": True,
        "only_after": len(only_after),
        "remat_targets": len(chosen_targets),
        "dup_live_tex": 0,
        "dup_tex": len(chosen_texs),
        "remat_lines": len(remat_lines) - 2,
    }
