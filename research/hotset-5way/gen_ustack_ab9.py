#!/usr/bin/env python3
"""Generate `ustack` (raw P9 + Full U-stack U1-U6) and `ab9` (+bit-exact
unhoistable discard on top of `ustack`) MSL arms for a shader hotset.

Transforms applied to each key in `<dir>/keys_by_stage.tsv` (reading
`<dir>/arms/base/src/<key>_b.metal` and `<dir>/arms/base/lib/<key>_b.json`):
  - U1: delete dmsh_raw_find + P9 bounded direct VA on raw helpers;
        switch dm_lg_read_abort and dm_atomic_add_f32 from noinline to always_inline.
  - U2: rewrite raw store (void) and raw atomics (int) to OOB-guarded bounded direct VA
        (never writing to desc349[3]); handle device/const device uint/uint2/uint4* reads.
  - U3: dynamically strip K range-cache thread uint& params from raw helpers and pass-through
        wrappers, strip K call-site args, delete caller `uint _XX = 0u;` decls only after
        asserting zero remaining references, and ensure always_inline on grouped-load consumers.
  - U4: unconditionally stub dmsh_sparse_storage_{load,address,store} and strip dead sparse
        else blocks.
  - U5: records VS [[stage_in]] vs software pull status in manifest summary.
  - U6: U6a-clamp (strip dm_pool_mark + pool->n clamps on texture/sampler pools) +
        U6b-unguard (strip *_c25 bounds check + guarded select() on dynamic cbuf reads).
  - AB-9: applied on top of `ustack` to every PS containing `discard_fragment()` in its body:
        * dm_body_main0 shaders (color(0), any color(N), or [[depth(...)]] fallback)
        * fragment void main0 shaders: both single tail-discard and multi-discard (wrapped in
          always_inline dm_body_void_main0 with thread bool& dm_killed), injecting
          `float4 gl_FragCoord [[position]]` when absent and skipping 1-line stub bodies.

Outputs (under --dir):
  - arms/ustack/src/<key>_b.metal (+ <key>.metal) for every ustack-modified key
  - arms/ab9/src/<key>_b.metal (+ <key>.metal) for every ab9-modified key
  - ustack_keys.txt, ab9_keys.txt
  - manifest.json (consumed by compare_5way.py)
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import re
import sys

# --- U1-U6 Regexes ---
RE_RAW_FIND_DEF = re.compile(
    r"^static (?:inline __attribute__\(\(always_inline\)\)|__attribute__\(\(noinline\)\))\n"
    r"int dmsh_raw_find\([^\n]+\)\n\{.*?\n\}",
    re.M | re.S,
)
RE_FN_DEF = re.compile(
    r"^((?:static[^\n]*\n)?(int|void)\s+(\w+)\(([^\n]+)\)\n\{)(.*?)\n\}",
    re.M | re.S,
)
RE_ANY_HELPER_DEF = re.compile(
    r"^((?:static[^\n]*\n)?(?:int|void|uint|float|float2|float3|float4|uint2|uint3|uint4|int2|int4|bool)\s+(\w+)\(([^\n]+)\)\n\{)(.*?)\n\}",
    re.M | re.S,
)
RE_LG_ABORT = re.compile(r"static __attribute__\(\(noinline\)\) uint dm_lg_read_abort\(")
RE_ATOMIC_F32 = re.compile(r"static __attribute__\(\(noinline\)\) void dm_atomic_add_f32\(")

RE_SPARSE_DEF = re.compile(
    r"^((?:static[^\n]*\n)?(uint|ulong|void)\s+dmsh_sparse_storage_(load|address|store)\(([^\n]+)\)\n\{)(.*?)\n\}",
    re.M | re.S,
)
RE_SPARSE_ELSE_VOID = re.compile(
    r"\n([ \t]*)else\n\1\{\n"
    r"[ \t]*ulong (_\d+) = dmsh_sparse_storage_address\([^\n]+\);\n"
    r"[ \t]*if \(\2 != 0ul\) [^\n]+;\n"
    r"\1\}",
)
RE_SPARSE_ELSE_VAL = re.compile(
    r"(\n([ \t]*)else\n\2\{\n)"
    r"[ \t]*ulong (_\d+) = dmsh_sparse_storage_address\([^\n]+\);\n"
    r"[ \t]*(uint|int|float) (_\d+);\n"
    r"[ \t]*if \(\3 != 0ul\)\n[ \t]*\{\n.*?\n[ \t]*\}\n"
    r"[ \t]*else\n[ \t]*\{\n"
    r"[ \t]*\5 = ([^;\n]+);\n"
    r"[ \t]*\}\n"
    r"([ \t]*(_\d+) = \5;\n)"
    r"(\2\})",
    re.S,
)

RE_C25_SELECT = re.compile(
    r"select\([^,]+,\s*(\(\*spvDescriptorSet0\.\w+_c\d+\)\._m0)\[(_\d+) \? (_\d+) : 0\](\[[^\]]+\]),\s*\2\)"
)

RE_IDENT = re.compile(r"\b[A-Za-z_]\w*\b")
RE_DESC_STRUCT = re.compile(r"struct spvDescriptorSetBuffer0\n\{.*?\n\};", re.S)
RE_FC219_LINE = re.compile(r"^.*\[\[function_constant\(219\)\]\].*$", re.M)

# --- AB-9 Regexes ---
RE_MAIN0_OUT = re.compile(r"(struct main0_out\n\{)(.*?)(\n\};)", re.S)
RE_COLOR0_FIELD = re.compile(r"^\s*([^\s]+)\s+(\w+)\s+\[\[color\(0\)\]\];", re.M)
RE_ANY_COLOR_FIELD = re.compile(r"^\s*([^\s]+)\s+(\w+)\s+\[\[color\(\d+\)\]\];", re.M)
RE_DEPTH_FIELD = re.compile(r"^\s*([^\s]+)\s+(\w+)\s+\[\[depth\([^\]]+\)\]\];", re.M)
RE_CALL_SITE = re.compile(r"^([ \t]*)main0_out out = dm_body_main0\(([^)\n]+)\);\s*$", re.M)
RE_VOID_TAIL_DISCARD = re.compile(
    r"^([ \t]*)if \(([^)\n]+)\)\n\1\{\n[ \t]*return;\n\1\}\n\1discard_fragment\(\);\s*$",
    re.M,
)
HOISTED_GUARD_LINE = "if (dm_killed && ((_dm_u * _dm_u) != 0xFFFFFFFFu)) { discard_fragment(); }"


def split_top_level_commas(text: str) -> list[str]:
    parts: list[str] = []
    depth_paren = depth_angle = depth_brack = 0
    start = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren -= 1
        elif ch == "<":
            depth_angle += 1
        elif ch == ">":
            if depth_angle > 0:
                depth_angle -= 1
        elif ch == "[":
            depth_brack += 1
        elif ch == "]":
            depth_brack -= 1
        elif ch == "," and depth_paren == 0 and depth_angle == 0 and depth_brack == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def find_matching_paren(s: str, open_idx: int) -> int:
    assert s[open_idx] == "("
    depth = 0
    for i in range(open_idx, len(s)):
        c = s[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def check_balanced(s: str) -> tuple[bool, str]:
    bc = pc = 0
    for ch in s:
        if ch == "{":
            bc += 1
        elif ch == "}":
            bc -= 1
            if bc < 0:
                return False, "negative brace depth"
        elif ch == "(":
            pc += 1
        elif ch == ")":
            pc -= 1
            if pc < 0:
                return False, "negative paren depth"
    if bc != 0:
        return False, f"unbalanced braces: {bc}"
    if pc != 0:
        return False, f"unbalanced parens: {pc}"
    return True, "ok"


def strip_call_args_by_indices(s: str, fn_name: str, remove_indices: set[int]) -> tuple[str, list[str], int]:
    pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(fn_name)}\(")
    out: list[str] = []
    pos = 0
    removed_exprs: list[str] = []
    n_calls = 0

    for m in pat.finditer(s):
        call_start = m.start()
        open_idx = m.end() - 1
        line_start = s.rfind("\n", 0, call_start) + 1
        prefix = s[line_start:call_start].strip()
        if re.match(r"^(?:static\b.*)?(?:int|void|uint|float\w*|bool)\s*$", prefix):
            continue
        close_idx = find_matching_paren(s, open_idx)
        assert close_idx != -1, f"unbalanced call to {fn_name}"
        raw_args = s[open_idx + 1 : close_idx]
        args = split_top_level_commas(raw_args)
        assert max(remove_indices) < len(args), (
            f"call to {fn_name} has {len(args)} args, need index {max(remove_indices)}: {raw_args[:80]}"
        )
        kept: list[str] = []
        for idx, a in enumerate(args):
            if idx in remove_indices:
                removed_exprs.append(a)
            else:
                kept.append(a)
        out.append(s[pos : open_idx + 1])
        out.append(", ".join(kept))
        pos = close_idx
        n_calls += 1

    out.append(s[pos:])
    return "".join(out), removed_exprs, n_calls


def rewrite_u1_u2_u3(s: str, meta: dict) -> tuple[str, dict]:
    info = {
        "u1_raw_find": False,
        "u1_lg_abort": False,
        "u1_atomic_f32": False,
        "u2_raw_write": False,
        "u2_helpers": [],
        "u3_raw_base": False,
        "u3_helpers_stripped": 0,
        "u3_passthrough_stripped": 0,
        "u3_cache_vars_deleted": [],
        "u3_consumers_inlined": 0,
    }

    if RE_LG_ABORT.search(s):
        s, n = RE_LG_ABORT.subn("static inline __attribute__((always_inline)) uint dm_lg_read_abort(", s)
        assert n == 1, f"expected 1 dm_lg_read_abort def, got {n}"
        info["u1_lg_abort"] = True

    if RE_ATOMIC_F32.search(s):
        s, n = RE_ATOMIC_F32.subn("static inline __attribute__((always_inline)) void dm_atomic_add_f32(", s)
        assert n == 1, f"expected 1 dm_atomic_add_f32 def, got {n}"
        info["u1_atomic_f32"] = True

    if "dmsh_raw_find(" not in s:
        return s, info

    info["u1_raw_find"] = True
    has_gmem_log = any(b.get("kind") == "gmem_log" for b in meta.get("bindings", []))

    if "int dmsh_raw_base(" in s:
        info["u3_raw_base"] = True
        widths = re.findall(r"= dmsh_raw_base\([^,]+, [^,]+, (\w+),", s)
        for w in set(widths):
            defs = re.findall(rf"\b{re.escape(w)} = ([^;\n]+);", s)
            assert defs and all(x.isdigit() and 0 < int(x) <= 4096 for x in defs), (
                f"unsupported width {w}: {defs}"
            )
        assert len(widths) == s.count("dmsh_raw_base(") - 1, "dmsh_raw_base call count mismatch"

    m_find = RE_RAW_FIND_DEF.search(s)
    assert m_find, "dmsh_raw_find definition not found"
    s = s[: m_find.start()] + s[m_find.end() :]

    helper_strip_map: dict[str, set[int]] = {}
    calls_transformed = 0

    def transform_raw_helper(m: re.Match) -> str:
        nonlocal calls_transformed
        head, ret_type, name, params_str, body = m.groups()
        if "dmsh_raw_find(" not in body:
            return m.group(0)
        calls_transformed += 1

        params = split_top_level_commas(params_str)
        pnames = [re.findall(r"\w+", p)[-1] for p in params]
        uint_ref_indices = [i for i, p in enumerate(params) if p.startswith("thread uint&")]

        is_group = name == "dmsh_raw_base"
        has_atomic = "atomic_" in body
        has_store = bool(re.search(r"\*\(reinterpret_cast.*?\)\s*=(?!=)", body))
        is_u2_write = (ret_type == "void") or has_atomic or has_store

        if is_group:
            assert ret_type == "int"
            assert body.count("dmsh_raw_find(") == 2
            assert len(uint_ref_indices) >= 6, f"dmsh_raw_base uint_ref_indices={uint_ref_indices}"
            k_cache = len(uint_ref_indices) - 6
            cache_indices = set(uint_ref_indices[:k_cache])
            out_indices = uint_ref_indices[-6:]
            lo, hi, width_var, table = pnames[0], pnames[1], pnames[2], pnames[3]
            assert table + "._m0[" in body
            a, b, c, d, e, f = [pnames[i] for i in out_indices]
            for x in (a, b, c, d, e, f):
                assert x + " = " in body
            new_body = (
                f"\n    const device ulong *desc349 = reinterpret_cast<const device ulong*>(&{table}) + 32768;\n"
                f"    ulong guest349 = as_type<ulong>(uint2(uint({lo}), uint({hi})));\n"
                f"    ulong gpu349 = (guest349 - desc349[1] <= desc349[2] - ulong({width_var})) ?\n"
                f"        guest349 + desc349[0] : desc349[3];\n"
                f"    {a} = uint(gpu349); {b} = uint(gpu349 >> 32);\n"
                f"    {c} = 0u; {d} = 0u; {e} = uint({width_var}); {f} = 0u;\n"
                f"    return -1;\n"
            )
        elif is_u2_write:
            assert has_gmem_log, f"unexpected write/atomic helper {name} without gmem_log"
            assert body.count("dmsh_raw_find(") == 1
            info["u2_raw_write"] = True
            info["u2_helpers"].append(name)
            cache_indices = set(uint_ref_indices)
            lo, hi, val, table = pnames[0], pnames[1], pnames[2], pnames[3]
            assert table + "._m0[" in body
            if ret_type == "void":
                assert has_store and "device uint*" in body
                new_body = (
                    f"\n    const device ulong *desc349 = reinterpret_cast<const device ulong*>(&{table}) + 32768;\n"
                    f"    ulong guest349 = as_type<ulong>(uint2(uint({lo}), uint({hi})));\n"
                    f"    if (guest349 - desc349[1] <= desc349[2] - 4ul)\n"
                    f"    {{\n"
                    f"        *(reinterpret_cast<device uint*>(guest349 + desc349[0])) = uint({val});\n"
                    f"    }}\n"
                )
            else:
                assert ret_type == "int" and has_atomic
                op_m = re.search(
                    r"(atomic_fetch_(?:add|max|min|and|or|xor|exchange)_explicit)\(\(device atomic_uint\*\)\(reinterpret_cast<device uint\*>",
                    body,
                )
                assert op_m, f"could not identify raw atomic op in {name}"
                atomic_op = op_m.group(1)
                new_body = (
                    f"\n    const device ulong *desc349 = reinterpret_cast<const device ulong*>(&{table}) + 32768;\n"
                    f"    ulong guest349 = as_type<ulong>(uint2(uint({lo}), uint({hi})));\n"
                    f"    if (guest349 - desc349[1] <= desc349[2] - 4ul)\n"
                    f"    {{\n"
                    f"        return int({atomic_op}(reinterpret_cast<device atomic_uint*>(guest349 + desc349[0]), uint({val}), memory_order_relaxed));\n"
                    f"    }}\n"
                    f"    return 0;\n"
                )
        else:
            assert ret_type == "int"
            assert body.count("dmsh_raw_find(") == 1
            cache_indices = set(uint_ref_indices)
            lo, hi, table = pnames[0], pnames[1], pnames[2]
            assert table + "._m0[" in body
            has_arr = "spvUnsafeArray<uint, 3>" in params_str
            if "device uint4*" in body:
                typ, width_bytes = "uint4", 16
            elif "device uint2*" in body:
                typ, width_bytes = "uint2", 8
            elif "device uint*" in body:
                typ, width_bytes = "uint", 4
            else:
                raise AssertionError(f"unsupported raw load type in {name}")
            new_body = (
                f"\n    const device ulong *desc349 = reinterpret_cast<const device ulong*>(&{table}) + 32768;\n"
                f"    ulong guest349 = as_type<ulong>(uint2(uint({lo}), uint({hi})));\n"
                f"    ulong gpu349 = (guest349 - desc349[1] <= desc349[2] - ulong({width_bytes})) ?\n"
                f"        guest349 + desc349[0] : desc349[3];\n"
                f"    {typ} value349 = *(reinterpret_cast<const device {typ}*>(gpu349));\n"
            )
            if typ == "uint4":
                assert has_arr
                out_arr = pnames[-1]
                assert out_arr + "[2]" in body
                new_body += (
                    f"    {out_arr}[0] = value349.y; {out_arr}[1] = value349.z; {out_arr}[2] = value349.w;\n"
                    f"    return as_type<int>(value349.x);\n"
                )
            elif typ == "uint2":
                assert has_arr
                out_arr = pnames[-1]
                assert out_arr + "[0]" in body
                new_body += (
                    f"    {out_arr}[0] = value349.y;\n"
                    f"    return as_type<int>(value349.x);\n"
                )
            else:
                new_body += "    return as_type<int>(value349);\n"

        kept_params = [p for i, p in enumerate(params) if i not in cache_indices]
        if cache_indices:
            helper_strip_map[name] = cache_indices
            info["u3_helpers_stripped"] += 1

        new_head = f"static inline __attribute__((always_inline))\n{ret_type} {name}({', '.join(kept_params)})\n{{"
        return new_head + new_body + "}"

    s = RE_FN_DEF.sub(transform_raw_helper, s)
    assert calls_transformed >= 1, "no raw helpers transformed"
    assert "dmsh_raw_find(" not in s, "dmsh_raw_find remains after transform"

    candidate_cache_vars: set[str] = set()
    for hname, remove_idx in helper_strip_map.items():
        s, removed_args, _ = strip_call_args_by_indices(s, hname, remove_idx)
        for arg in removed_args:
            if re.fullmatch(r"_\d+", arg):
                candidate_cache_vars.add(arg)

    while True:
        pt_strip_map: dict[str, set[int]] = {}

        def strip_passthrough(m: re.Match) -> str:
            head, name, params_str, body = m.groups()
            if name in helper_strip_map or name.startswith("dmsh_"):
                return m.group(0)
            params = split_top_level_commas(params_str)
            dead_idx: set[int] = set()
            body_idents = set(RE_IDENT.findall(body))
            for i, p in enumerate(params):
                if p.startswith("thread uint&"):
                    pname = re.findall(r"\w+", p)[-1]
                    if pname not in body_idents:
                        dead_idx.add(i)
            if not dead_idx:
                return m.group(0)
            pt_strip_map[name] = dead_idx
            kept_params = [p for i, p in enumerate(params) if i not in dead_idx]
            sig_line = head.splitlines()[-2]
            ret_prefix = sig_line[: sig_line.index(name)]
            return f"static inline __attribute__((always_inline))\n{ret_prefix}{name}({', '.join(kept_params)})\n{{{body}\n}}"

        s = RE_ANY_HELPER_DEF.sub(strip_passthrough, s)
        if not pt_strip_map:
            break
        info["u3_passthrough_stripped"] += len(pt_strip_map)
        for pname, remove_idx in pt_strip_map.items():
            s, removed_args, _ = strip_call_args_by_indices(s, pname, remove_idx)
            for arg in removed_args:
                if re.fullmatch(r"_\d+", arg):
                    candidate_cache_vars.add(arg)

    def ensure_consumer_inline(m: re.Match) -> str:
        head, name, params_str, body = m.groups()
        if name.startswith("dmsh_sparse_") or name in helper_strip_map:
            return m.group(0)
        if "reinterpret_cast<" in body and "always_inline" not in head:
            info["u3_consumers_inlined"] += 1
            return "static inline __attribute__((always_inline))\n" + m.group(0)
        return m.group(0)

    s = RE_ANY_HELPER_DEF.sub(ensure_consumer_inline, s)

    if candidate_cache_vars:
        lines = s.splitlines(keepends=True)
        decl_pat = re.compile(r"^[ \t]*uint (_\d+) = 0u;\r?\n?$")
        decl_line_indices: dict[str, list[int]] = {}
        for idx, line in enumerate(lines):
            dm = decl_pat.match(line)
            if dm and dm.group(1) in candidate_cache_vars:
                decl_line_indices.setdefault(dm.group(1), []).append(idx)

        all_ident_counts = Counter(RE_IDENT.findall(s))
        lines_to_drop: set[int] = set()
        deleted_vars: list[str] = []
        for var in sorted(decl_line_indices):
            n_decls = len(decl_line_indices[var])
            if all_ident_counts[var] == n_decls:
                lines_to_drop.update(decl_line_indices[var])
                deleted_vars.append(var)

        if lines_to_drop:
            s = "".join(line for idx, line in enumerate(lines) if idx not in lines_to_drop)
            post_idents = set(RE_IDENT.findall(s))
            for var in deleted_vars:
                assert var not in post_idents, f"dangling reference to deleted U3 cache var {var}"
            info["u3_cache_vars_deleted"] = deleted_vars

    return s, info


def rewrite_u6a_clamp(s: str) -> tuple[str, dict]:
    info = {"u6a_tex_clamps": 0, "u6a_samp_clamps": 0}
    if "dm_pool_mark(" not in s:
        return s, info

    prefix = "dm_pool_mark(spvDescriptorSet0."
    out: list[str] = []
    pos = 0
    while True:
        idx = s.find(prefix, pos)
        if idx == -1:
            break
        open_idx = idx + len("dm_pool_mark")
        close_idx = find_matching_paren(s, open_idx)
        assert close_idx != -1, "unbalanced dm_pool_mark("
        inner = s[open_idx + 1 : close_idx]
        args = split_top_level_commas(inner)
        assert len(args) == 2, f"unexpected dm_pool_mark args: {inner[:80]}"
        pool_expr, second_arg = args
        assert second_arg.startswith("min(") and second_arg.endswith(")"), f"unexpected 2nd arg: {second_arg[:80]}"
        min_args = split_top_level_commas(second_arg[4:-1])
        assert len(min_args) == 2 and min_args[1] == f"{pool_expr}->n", (
            f"unexpected min clamp inside dm_pool_mark: {second_arg[:80]}"
        )
        out.append(s[pos:idx])
        out.append(min_args[0])
        pos = close_idx + 1
        info["u6a_tex_clamps"] += 1
    out.append(s[pos:])
    s = "".join(out)

    re_pool_n = re.compile(r",\s*spvDescriptorSet0\.\w+->n\)")
    while True:
        m = re_pool_n.search(s)
        if not m:
            break
        depth = 0
        i = m.start() - 1
        found_open = -1
        while i >= 0:
            c = s[i]
            if c == ")":
                depth += 1
            elif c == "(":
                if depth == 0:
                    found_open = i
                    break
                depth -= 1
            i -= 1
        assert found_open >= 3 and s[found_open - 3 : found_open] == "min", (
            f"expected min( before {m.group(0)}: {s[max(0, m.start() - 40):m.end()]}"
        )
        inner_idx = s[found_open + 1 : m.start()].strip()
        s = s[: found_open - 3] + inner_idx + s[m.end() :]
        info["u6a_samp_clamps"] += 1

    return s, info


def rewrite_u6b_unguard(s: str) -> tuple[str, dict]:
    info = {"u6b_selects": 0, "u6b_guards_dropped": 0}
    if "_c25)._m0[" not in s:
        return s, info

    lines = s.splitlines(keepends=True)
    re_guard = re.compile(
        r"^([ \t]*)bool (_\d+) = uint\((_\d+)\) < \(\(\*spvDescriptorSet0\.\w+_c25\)\._m0\[\d+\]\.[xyzw] >> 4u\);\r?\n?$"
    )

    guard_lines_by_var: dict[str, list[int]] = {}
    i = 0
    while i < len(lines):
        gm = re_guard.match(lines[i])
        if gm:
            gvar, ivar = gm.group(2), gm.group(3)
            j = i + 1
            matched_here = 0
            while j < len(lines):
                line = lines[j]
                if gvar not in line:
                    break
                new_line, n_sub = RE_C25_SELECT.subn(
                    lambda sm: f"{sm.group(1)}[{sm.group(3)}]{sm.group(4)}"
                    if (sm.group(2) == gvar and sm.group(3) == ivar)
                    else sm.group(0),
                    line,
                )
                if n_sub > 0:
                    lines[j] = new_line
                    info["u6b_selects"] += n_sub
                    matched_here += n_sub
                    j += 1
                else:
                    break
            if matched_here > 0:
                guard_lines_by_var.setdefault(gvar, []).append(i)
                i = j
                continue
        i += 1

    if not guard_lines_by_var:
        return s, info

    mid_src = "".join(lines)
    ident_counts = Counter(RE_IDENT.findall(mid_src))
    drop_indices: set[int] = set()
    for gvar, idxs in guard_lines_by_var.items():
        if ident_counts[gvar] == len(idxs):
            drop_indices.update(idxs)
            info["u6b_guards_dropped"] += len(idxs)

    if drop_indices:
        lines = [ln for idx, ln in enumerate(lines) if idx not in drop_indices]
    return "".join(lines), info


def rewrite_u4_sparse(s: str) -> tuple[str, dict]:
    info = {"u4_defs_stubbed": 0, "u4_else_stripped": 0}
    if "dmsh_sparse_storage_" not in s:
        return s, info

    def stub_sparse_def(m: re.Match) -> str:
        head, ret_type, kind, params_str, body = m.groups()
        info["u4_defs_stubbed"] += 1
        params = split_top_level_commas(params_str)
        pnames = [re.findall(r"\w+", p)[-1] for p in params]
        if kind == "load":
            assert len(pnames) == 4, f"unexpected sparse_load params: {params_str}"
            return f"{head}\n    return {pnames[3]};\n}}"
        elif kind == "address":
            return f"{head}\n    return 0ul;\n}}"
        else:
            return f"{head}\n}}"

    s = RE_SPARSE_DEF.sub(stub_sparse_def, s)
    s, n_void = RE_SPARSE_ELSE_VOID.subn("", s)
    info["u4_else_stripped"] += n_void

    def simplify_val_else(m: re.Match) -> str:
        indent = m.group(2)
        default_val = m.group(6)
        outer_var = m.group(8)
        return f"\n{indent}else\n{indent}{{\n{indent}    {outer_var} = {default_val};\n{indent}}}"

    s, n_val = RE_SPARSE_ELSE_VAL.subn(simplify_val_else, s)
    info["u4_else_stripped"] += n_val
    return s, info


def verify_ustack(orig: str, rewritten: str, tags: dict) -> list[str]:
    errs: list[str] = []
    ok_bal, msg_bal = check_balanced(rewritten)
    if not ok_bal:
        errs.append(f"balance: {msg_bal}")
    if tags.get("u1_raw_find") and "dmsh_raw_find" in rewritten:
        errs.append("u1_raw_find: dmsh_raw_find still present")
    if tags.get("u1_lg_abort") and RE_LG_ABORT.search(rewritten):
        errs.append("u1_lg_abort: noinline still present")
    if tags.get("u1_atomic_f32") and RE_ATOMIC_F32.search(rewritten):
        errs.append("u1_atomic_f32: noinline still present")
    if tags.get("u2_raw_write"):
        for hname in tags.get("u2_helpers", []):
            hm = re.search(rf"(?:int|void)\s+{re.escape(hname)}\([^\n]+\)\n\{{(.*?)\n\}}", rewritten, re.S)
            if not hm:
                errs.append(f"u2: helper {hname} missing")
            elif "desc349[3]" in hm.group(1):
                errs.append(f"u2: helper {hname} references desc349[3]")
    deleted_vars = tags.get("u3_cache_vars_deleted", [])
    if deleted_vars:
        idents = set(RE_IDENT.findall(rewritten))
        dangling = [v for v in deleted_vars if v in idents]
        if dangling:
            errs.append(f"u3: dangling refs {dangling}")
    if tags.get("u6a_tex_clamps", 0) > 0:
        if "dm_pool_mark(spvDescriptorSet0." in rewritten:
            errs.append("u6a: live dm_pool_mark remains")
        if re.search(r"spvDescriptorSet0\.\w+->n\b", rewritten):
            errs.append("u6a: pool->n clamp remains")
    if tags.get("u6b_selects", 0) > 0:
        if RE_C25_SELECT.search(rewritten):
            errs.append("u6b: guarded cbuf select() remains")
    m0 = RE_DESC_STRUCT.search(orig)
    m1 = RE_DESC_STRUCT.search(rewritten)
    if (m0 is None) != (m1 is None) or (m0 and m0.group(0) != m1.group(0)):
        errs.append("abi: spvDescriptorSetBuffer0 modified")
    if RE_FC219_LINE.findall(orig) != RE_FC219_LINE.findall(rewritten):
        errs.append("abi: function_constant(219) modified")
    return errs


# --- AB-9 Helpers ---
def find_func_span(src: str, pattern: str, name: str, *, required: bool = True) -> tuple[int, int, int, str] | None:
    m = re.search(pattern, src, re.M)
    if not m:
        if required:
            raise AssertionError(f"{name} signature not found")
        return None
    sig_start = m.start()
    sig_line = m.group(0)
    open_brace = src.find("{", m.end())
    assert open_brace != -1, f"{name} opening brace not found"
    depth = 0
    close_brace = -1
    for i in range(open_brace, len(src)):
        c = src[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                close_brace = i
                break
    assert close_brace != -1, f"{name} closing brace not found"
    return sig_start, open_brace, close_brace, sig_line


def find_out_anchor(src: str) -> tuple[str, str]:
    m_out = RE_MAIN0_OUT.search(src)
    assert m_out, "struct main0_out not found"
    out_body = m_out.group(2)
    m_fld = RE_COLOR0_FIELD.search(out_body) or RE_ANY_COLOR_FIELD.search(out_body) or RE_DEPTH_FIELD.search(out_body)
    assert m_fld, "no color/depth field found in main0_out"
    return m_fld.group(1), m_fld.group(2)


def out_uint_expr(c0_type: str, c0_field: str) -> str:
    if c0_type in ("float4", "float3", "float2", "int4", "int3", "int2"):
        return f"as_type<uint>(out.{c0_field}.x)"
    if c0_type in ("float", "int"):
        return f"as_type<uint>(out.{c0_field})"
    if c0_type in ("uint4", "uint3", "uint2"):
        return f"out.{c0_field}.x"
    if c0_type == "uint":
        return f"out.{c0_field}"
    if c0_type in ("half4", "half3", "half2"):
        return f"uint(as_type<ushort>(out.{c0_field}.x))"
    if c0_type == "half":
        return f"uint(as_type<ushort>(out.{c0_field}))"
    raise ValueError(f"Unsupported main0_out anchor type: {c0_type!r} (field {c0_field!r})")


def apply_ab9(key: str, src: str) -> tuple[str, dict] | None:
    """Apply bit-exact AB-9 unhoistable discard to a PS shader if its body contains discard_fragment().

    Handles:
      (A) dm_body_main0 shaders (color(0), any color(N), or [[depth(...)]] anchor)
      (B) fragment void main0 shaders (single tail discard OR multi-discard wrapped in dm_body_void_main0)
    """
    body_span = find_func_span(src, r"^[^\n]*\bdm_body_main0\([^\n]*\)\s*$", "dm_body_main0", required=False)

    if body_span is not None:
        sig_start, open_brace, close_brace, sig_line = body_span
        body = src[open_brace + 1 : close_brace]
        if "discard_fragment()" not in body:
            return None

        assert not re.search(r"\bdm_killed\b", src), f"{key}: dm_killed already present"
        assert not re.search(r"\b_dm_u\b", src), f"{key}: _dm_u already present"

        c0_type, c0_field = find_out_anchor(src)
        u_expr = out_uint_expr(c0_type, c0_field)
        has_main0_u = find_func_span(src, r"^(?:\[\[[^\]]+\]\]\s+)?fragment main0_out_u main0_u\([^\n]*\)\s*$", "main0_u", required=False) is not None
        has_main0_early = find_func_span(src, r"^(?:\[\[[^\]]+\]\]\s+)?fragment main0_out main0_early\([^\n]*\)\s*$", "main0_early", required=False) is not None

        assert sig_line.rstrip().endswith(")"), f"{key}: unexpected dm_body_main0 sig"
        new_sig = re.sub(r"\)\s*$", ", thread bool& dm_killed)", sig_line)

        body_lines = body.splitlines(keepends=True)
        out_decl_idxs = [i for i, ln in enumerate(body_lines) if ln.strip() == "main0_out out = {};"]
        assert len(out_decl_idxs) == 1, f"{key}: expected 1 main0_out out = {{}};, got {len(out_decl_idxs)}"

        discard_idxs = [i for i, ln in enumerate(body_lines) if "discard_fragment();" in ln]
        assert len(discard_idxs) >= 1, f"{key}: no discard_fragment() lines in dm_body_main0"

        for d_idx in discard_idxs:
            ln = body_lines[d_idx]
            if ln.strip() == "discard_fragment();":
                d_ind = re.match(r"^([ \t]*)", ln).group(1)
                body_lines[d_idx] = f"{d_ind}dm_killed = true;\n"
            else:
                body_lines[d_idx] = ln.replace("discard_fragment();", "dm_killed = true;")

        o_idx = out_decl_idxs[0]
        o_ind = re.match(r"^([ \t]*)", body_lines[o_idx]).group(1)
        body_lines.insert(o_idx + 1, f"{o_ind}dm_killed = false;\n")
        new_body = "".join(body_lines)
        assert "discard_fragment()" not in new_body, f"{key}: discard_fragment() remains in dm_body_main0"

        new_src = (
            src[:sig_start]
            + new_sig
            + src[sig_start + len(sig_line) : open_brace + 1]
            + new_body
            + src[close_brace:]
        )

        expected_calls = 1 + int(has_main0_u) + int(has_main0_early)
        calls = list(RE_CALL_SITE.finditer(new_src))
        assert len(calls) == expected_calls, (
            f"{key}: expected {expected_calls} dm_body_main0 call sites (u={has_main0_u}, early={has_main0_early}), got {len(calls)}"
        )

        def _repl_call(m: re.Match) -> str:
            ind, args = m.group(1), m.group(2)
            return "\n".join([
                f"{ind}bool dm_killed = false;",
                f"{ind}main0_out out = dm_body_main0({args}, dm_killed);",
                f"{ind}uint _dm_u = {u_expr};",
                f"{ind}{HOISTED_GUARD_LINE}",
            ])

        new_src, n_calls = RE_CALL_SITE.subn(_repl_call, new_src)
        assert n_calls == expected_calls

        ok_bal, msg_bal = check_balanced(new_src)
        assert ok_bal, f"{key}: ab9 unbalanced: {msg_bal}"

        return new_src, {
            "ab9_mode": "dm_body_main0",
            "ab9_color0": f"{c0_type} {c0_field}",
            "ab9_discards_rewritten": len(discard_idxs),
            "ab9_call_sites": n_calls,
            "ab9_has_main0_u": has_main0_u,
            "ab9_has_main0_early": has_main0_early,
        }

    # (B) fragment void main0 (no dm_body_main0)
    m0_span = find_func_span(src, r"^(?:\[\[[^\]]+\]\]\s+)?fragment void main0\([^\n]*\)\s*$", "fragment void main0", required=False)
    if m0_span is None:
        return None
    sig_start, open_brace, close_brace, sig_line = m0_span
    body = src[open_brace + 1 : close_brace]
    if "discard_fragment()" not in body:
        return None
    if body.strip() == "discard_fragment();":
        return None

    assert not re.search(r"\bdm_killed\b", src), f"{key}: dm_killed already present"
    assert not re.search(r"\b_dm_u\b", src), f"{key}: _dm_u already present"
    if "gl_FragCoord" not in sig_line:
        assert "[[position]]" not in sig_line, f"{key}: fragment void main0 has [[position]] without gl_FragCoord"
        p_open0 = sig_line.find("(")
        p_close0 = sig_line.rfind(")")
        assert p_open0 != -1 and p_close0 > p_open0, f"{key}: malformed fragment void main0 sig"
        inner = sig_line[p_open0 + 1 : p_close0].strip()
        if inner:
            new_sig_line = sig_line[:p_close0] + ", float4 gl_FragCoord [[position]]" + sig_line[p_close0:]
        else:
            new_sig_line = sig_line[:p_close0] + "float4 gl_FragCoord [[position]]" + sig_line[p_close0:]
    else:
        new_sig_line = sig_line
    sig_to_open = new_sig_line + src[sig_start + len(sig_line) : open_brace + 1]

    m_tail = RE_VOID_TAIL_DISCARD.search(body)
    if m_tail and body.count("discard_fragment()") == 1:
        ind, cond = m_tail.group(1), m_tail.group(2)
        repl = "\n".join([
            f"{ind}bool dm_killed = !({cond});",
            f"{ind}uint _dm_u = as_type<uint>(gl_FragCoord.x) ^ uint(dm_killed);",
            f"{ind}{HOISTED_GUARD_LINE}",
        ])
        new_body = body[: m_tail.start()] + repl + body[m_tail.end() :]
        new_src = src[:sig_start] + sig_to_open + new_body + src[close_brace:]

        ok_bal, msg_bal = check_balanced(new_src)
        assert ok_bal, f"{key}: ab9 void main0 unbalanced: {msg_bal}"

        return new_src, {
            "ab9_mode": "void_main0",
            "ab9_color0": "void",
            "ab9_discards_rewritten": 1,
            "ab9_call_sites": 1,
            "ab9_has_main0_u": False,
            "ab9_has_main0_early": False,
        }

    # Multi-discard fragment void main0: wrap body into always_inline dm_body_void_main0
    p_open = sig_line.find("(")
    p_close = sig_line.rfind(")")
    assert p_open != -1 and p_close > p_open, f"{key}: malformed fragment void main0 sig"
    raw_params = split_top_level_commas(sig_line[p_open + 1 : p_close])
    helper_params: list[str] = []
    arg_names: list[str] = []
    for p in raw_params:
        cleaned = re.sub(r"\s*\[\[[^\]]+\]\]", "", p).strip()
        helper_params.append(cleaned)
        arg_names.append(re.findall(r"\w+", cleaned)[-1])

    body_lines = body.splitlines(keepends=True)
    n_disc = 0
    for idx, ln in enumerate(body_lines):
        if "discard_fragment();" in ln:
            n_disc += 1
            if ln.strip() == "discard_fragment();":
                d_ind = re.match(r"^([ \t]*)", ln).group(1)
                body_lines[idx] = f"{d_ind}dm_killed = true;\n{d_ind}return;\n"
            else:
                body_lines[idx] = ln.replace("discard_fragment();", "{ dm_killed = true; return; }")
    assert n_disc >= 1
    new_helper_body = "".join(body_lines)
    assert "discard_fragment()" not in new_helper_body, f"{key}: discard_fragment() remains in dm_body_void_main0"

    helper_def = (
        f"static inline __attribute__((always_inline))\n"
        f"void dm_body_void_main0({', '.join(helper_params + ['thread bool& dm_killed'])})\n"
        f"{{{new_helper_body}}}\n\n"
    )
    wrapper_body = (
        f"\n    bool dm_killed = false;\n"
        f"    dm_body_void_main0({', '.join(arg_names + ['dm_killed'])});\n"
        f"    uint _dm_u = as_type<uint>(gl_FragCoord.x) ^ uint(dm_killed);\n"
        f"    {HOISTED_GUARD_LINE}\n"
    )
    new_src = src[:sig_start] + helper_def + sig_to_open + wrapper_body + src[close_brace:]

    ok_bal, msg_bal = check_balanced(new_src)
    assert ok_bal, f"{key}: ab9 void main0 multi unbalanced: {msg_bal}"

    return new_src, {
        "ab9_mode": "void_main0_multi",
        "ab9_color0": "void",
        "ab9_discards_rewritten": n_disc,
        "ab9_call_sites": 1,
        "ab9_has_main0_u": False,
        "ab9_has_main0_early": False,
    }


def main() -> None:
    env_dir = os.environ.get("HOTSET_DIR")
    ap = argparse.ArgumentParser(
        description="Generate ustack (P9 + U1-U6) and ab9 (+unhoistable discard) MSL arms for a shader hotset"
    )
    ap.add_argument(
        "--dir",
        type=Path,
        default=Path(env_dir) if env_dir else None,
        required=env_dir is None,
        help="Hotset directory containing keys_by_stage.tsv and arms/base/{src,lib} (or set HOTSET_DIR)",
    )
    ap.add_argument("--title", default=None, help="Optional label for summary output (default: --dir basename)")
    ap.add_argument("--dry-run", action="store_true", help="Verify transforms without writing output files")
    args = ap.parse_args()

    d: Path = args.dir
    title = args.title or d.name
    base_src_dir = d / "arms/base/src"
    base_lib_dir = d / "arms/base/lib"
    ustack_src_dir = d / "arms/ustack/src"
    ab9_src_dir = d / "arms/ab9/src"

    with (d / "keys_by_stage.tsv").open() as f:
        hot_rows = list(csv.DictReader(f, delimiter="\t"))

    if not args.dry_run:
        ustack_src_dir.mkdir(parents=True, exist_ok=True)
        ab9_src_dir.mkdir(parents=True, exist_ok=True)

    counts = Counter()
    ustack_keys: list[str] = []
    ab9_keys: list[str] = []
    manifest_keys: dict[str, dict] = {}
    errors: list[str] = []

    for hr in hot_rows:
        key = hr["key"]
        stage = hr["stage"]
        src_path = base_src_dir / f"{key}_b.metal"
        meta_path = base_lib_dir / f"{key}_b.json"
        stock = src_path.read_text()
        meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}

        if stage == "VS":
            if "dmsh_pull" in stock:
                counts["u5_pull"] += 1
            if "[[stage_in]]" in stock:
                counts["u5_stage_in"] += 1

        # Step 1: U-stack (P9 + U1-U6, including unconditional U4 sparse)
        s = stock
        tags: dict = {"stage": stage}

        s, u123 = rewrite_u1_u2_u3(s, meta)
        tags.update(u123)

        s, u6a = rewrite_u6a_clamp(s)
        tags.update(u6a)

        s, u6b = rewrite_u6b_unguard(s)
        tags.update(u6b)

        s, u4 = rewrite_u4_sparse(s)
        tags.update(u4)

        has_ustack = (
            tags["u1_raw_find"]
            or tags["u1_lg_abort"]
            or tags["u1_atomic_f32"]
            or tags["u2_raw_write"]
            or tags["u4_defs_stubbed"] > 0
            or tags["u4_else_stripped"] > 0
            or tags["u6a_tex_clamps"] > 0
            or tags["u6a_samp_clamps"] > 0
            or tags["u6b_selects"] > 0
        )

        tags["ustack_modified"] = has_ustack

        if has_ustack:
            errs = verify_ustack(stock, s, tags)
            if errs:
                errors.append(f"{key} (ustack): {errs}")
            ustack_keys.append(key)
            if not args.dry_run:
                (ustack_src_dir / f"{key}_b.metal").write_text(s)
                (ustack_src_dir / f"{key}.metal").write_text(s)

            if tags["u1_raw_find"]:
                counts["P9"] += 1
            if tags["u1_raw_find"] or tags["u1_lg_abort"] or tags["u1_atomic_f32"]:
                counts["U1"] += 1
            if tags["u1_lg_abort"]:
                counts["U1_lg_abort"] += 1
            if tags["u1_atomic_f32"]:
                counts["U1_atomic_f32"] += 1
            if tags["u2_raw_write"]:
                counts["U2"] += 1
            if (
                tags["u3_raw_base"]
                or tags["u3_helpers_stripped"] > 0
                or tags["u3_passthrough_stripped"] > 0
                or bool(tags["u3_cache_vars_deleted"])
                or tags["u3_consumers_inlined"] > 0
            ):
                counts["U3"] += 1
            if tags["u4_defs_stubbed"] > 0 or tags["u4_else_stripped"] > 0:
                counts["U4"] += 1
            if tags["u6a_tex_clamps"] > 0 or tags["u6a_samp_clamps"] > 0:
                counts["U6a"] += 1
            if tags["u6b_selects"] > 0 or tags["u6b_guards_dropped"] > 0:
                counts["U6b"] += 1

        # Step 2: AB-9 on top of ustack (PS only)
        tags["ab9"] = False
        tags["ab9_bucket"] = None
        if stage == "PS":
            ab9_res = apply_ab9(key, s)
            if ab9_res is not None:
                ab9_src, ab9_info = ab9_res
                tags["ab9"] = True
                bucket = "ab9_p9" if tags["u1_raw_find"] else "ab9_other"
                tags["ab9_bucket"] = bucket
                tags.update(ab9_info)
                ab9_keys.append(key)
                counts["AB9"] += 1
                counts[bucket] += 1
                counts[f"AB9_{ab9_info['ab9_mode']}"] += 1
                if not args.dry_run:
                    (ab9_src_dir / f"{key}_b.metal").write_text(ab9_src)
                    (ab9_src_dir / f"{key}.metal").write_text(ab9_src)

        manifest_keys[key] = tags

    summary = {
        "title": title,
        "total_hotset_keys": len(hot_rows),
        "ustack_keys": len(ustack_keys),
        "ab9_keys": len(ab9_keys),
        "ab9_p9": counts["ab9_p9"],
        "ab9_other": counts["ab9_other"],
        "ab9_dm_body_main0": counts["AB9_dm_body_main0"],
        "ab9_void_main0": counts["AB9_void_main0"],
        "ab9_void_main0_multi": counts["AB9_void_main0_multi"],
        "tags": {
            "P9": counts["P9"],
            "U1": counts["U1"],
            "U1_lg_abort": counts["U1_lg_abort"],
            "U1_atomic_f32": counts["U1_atomic_f32"],
            "U2": counts["U2"],
            "U3": counts["U3"],
            "U4": counts["U4"],
            "U5_vs_stage_in": counts["u5_stage_in"],
            "U5_vs_pull": counts["u5_pull"],
            "U6a": counts["U6a"],
            "U6b": counts["U6b"],
            "AB9": counts["AB9"],
        },
        "errors": len(errors),
    }

    if not args.dry_run:
        (d / "ustack_keys.txt").write_text("".join(f"{k}\n" for k in ustack_keys))
        (d / "ab9_keys.txt").write_text("".join(f"{k}\n" for k in ab9_keys))
        (d / "manifest.json").write_text(
            json.dumps({"summary": summary, "keys": manifest_keys}, indent=2) + "\n"
        )

    mode = "DRY-RUN" if args.dry_run else "GENERATED"
    print(f"gen_ustack_ab9.py ({title}) [{mode}]: {json.dumps(summary, indent=2)}")
    if errors:
        print("ERRORS:", file=sys.stderr)
        for e in errors:
            print(f"  ! {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
