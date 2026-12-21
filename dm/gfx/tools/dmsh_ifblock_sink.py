#!/usr/bin/env python3
"""
General pure read-only top-level if-block sinking pass for Metal shaders (MSL).

Identifies pure read-only top-level `if`-clusters (single `if (P)` or contiguous
chain of `if (!P){...}` zero-inits + `bool Q = !P;` + `if (!Q){...}` compute +
immediate output copies) whose outputs are unused across a subsequent heavy
region (>= 80 lines or containing .read()/.sample()), and sinks the cluster down
to immediately before its first output use when:
  len(outputs) - len(new_live_inputs) >= min_net_savings (default 6).

Strictly bit-exact:
- Zero writes/side-effects inside cluster (no out./buffer/atomic/barrier/discard)
- Zero buffer writes/atomics/barriers in the bypassed middle region
- No input of the cluster is modified in the middle region
- No variable mutated by the cluster (ext_mut) is read or written in the middle region
- No variable declared by the cluster is read or written in the middle region
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from typing import List, Optional, Set, Tuple

# Matches top-level shader entry points produced by SPIRV-Cross / dmsh
ENTRY_RE = re.compile(r"^(?:vertex|fragment|kernel)\s+\S+\s+\w+\s*\(")

# Matches simple local variable declaration (optionally with initializer)
DECL_RE = re.compile(
    r"^\s*(?:const\s+)?(?:float|half|int|uint|bool|short|ushort|char|uchar|"
    r"float[234]|half[234]|int[234]|uint[234]|bool[234]|short[234]|ushort[234]|"
    r"float[234]x[234]|half[234]x[234])\s+([A-Za-z_]\w*)\s*(?:=|;)"
)

# Matches simple local variable assignment (not comparison, not member write)
ASSIGN_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)")

# Matches top-level if statement header
IF_HDR_RE = re.compile(r"^\s*if\s*\(\s*(!?)\s*([A-Za-z_]\w*)\s*\)\s*$")
IF_INLINE_RE = re.compile(r"^\s*if\s*\(\s*(.+)\s*\)\s*$")

# Matches `bool Q = !P;` or `bool Q = P;`
BOOL_NEG_RE = re.compile(r"^\s*(?:const\s+)?bool\s+([A-Za-z_]\w*)\s*=\s*(!?)\s*([A-Za-z_]\w*)\s*;\s*$")

# Local identifier reference (not preceded by '.' or '->', not followed by '(')
# Note: in Python regex, lookbehind must be fixed width, so check char before manually.
ID_RE = re.compile(r"\b([A-Za-z_]\w*)\b")

# Side-effect / impure markers (conservative)
SIDE_EFFECT_RE = re.compile(
    r"\b(?:out\s*\.|atomic_|threadgroup_barrier|simdgroup_barrier|"
    r"discard_fragment|dm_gs\b|return\b|break\b|continue\b|goto\b|"
    r"do\s*\{|while\s*\(|for\s*\()\b"
    r"|\.write\s*\("
    r"|^\s*\(\s*\*\s*spvDescriptorSet\d+\.[^)]+\)[^;]*(?<![=!<>])=(?!=)",
    re.MULTILINE,
)

# Memory write / sync markers for the bypassed middle region
MEM_WRITE_RE = re.compile(
    r"\b(?:atomic_|threadgroup_barrier|simdgroup_barrier|discard_fragment)\b"
    r"|\.write\s*\("
    r"|^\s*\(\s*\*\s*spvDescriptorSet\d+\.[^)]+\)[^;]*(?<![=!<>])=(?!=)",
    re.MULTILINE,
)

# Control flow keywords we don't want to sink across blindly
CTRL_KW = {
    "if", "else", "for", "while", "do", "switch", "case", "default",
    "return", "break", "continue", "goto", "struct", "const", "constexpr",
    "thread", "device", "constant", "threadgroup", "true", "false",
    "float", "half", "int", "uint", "bool", "short", "ushort", "char", "uchar",
    "float2", "float3", "float4", "half2", "half3", "half4",
    "int2", "int3", "int4", "uint2", "uint3", "uint4",
    "bool2", "bool3", "bool4", "void", "auto", "as_type", "select",
    "min", "max", "clamp", "fma", "rsqrt", "sqrt", "abs", "floor", "ceil",
    "trunc", "round", "fract", "saturate", "mix", "dot", "cross", "normalize",
    "length", "sin", "cos", "tan", "exp", "exp2", "log", "log2", "pow",
    "isnan", "isinf", "in", "out", "spvDescriptorSet0", "spvDescriptorSet1",
    "gl_InstanceIndex", "gl_BaseInstance", "gl_VertexIndex", "dm_vid", "dm_gs",
}

# Only treat SPIRV-Cross local SSA/temp names (`_123`) or declared locals as trackable variables.
LOCAL_NAME_RE = re.compile(r"^_\d+$")


@dataclass
class Stmt:
    start: int       # 0-based line index (inclusive)
    end: int         # 0-based line index (exclusive)
    kind: str        # 'if', 'simple', 'other'
    lines: List[str]
    decls: Set[str]
    assigns: Set[str]
    reads: Set[str]
    if_guard: Optional[Tuple[bool, str]] = None  # (is_negated, varname)
    has_side_effect: bool = False
    has_heavy_op: bool = False
    has_mem_write: bool = False

    @property
    def nlines(self) -> int:
        return self.end - self.start


def extract_refs(text: str, lhs_var: Optional[str] = None) -> Set[str]:
    """Extract referenced local variable names (excluding member names and function calls)."""
    refs: Set[str] = set()
    n = len(text)
    for m in ID_RE.finditer(text):
        name = m.group(1)
        if name in CTRL_KW:
            continue
        s, e = m.start(), m.end()
        # Skip member access (.foo or ->foo)
        j = s - 1
        while j >= 0 and text[j] in " \t":
            j -= 1
        if j >= 0 and text[j] == ".":
            continue
        if j >= 1 and text[j - 1 : j + 1] == "->":
            continue
        # Skip function call (foo(...)
        k = e
        while k < n and text[k] in " \t":
            k += 1
        if k < n and text[k] == "(":
            continue
        # Skip literal suffixes like 1.0f, 32u
        if s > 0 and text[s - 1].isdigit():
            continue
        if name == lhs_var and m.start() == text.find(lhs_var):
            continue
        # Track SPIRV-Cross locals (_NNN) or non-trivial locals
        if LOCAL_NAME_RE.match(name):
            refs.add(name)
    return refs


def analyze_stmt(lines: List[str], start: int, end: int) -> Stmt:
    chunk = lines[start:end]
    joined = "\n".join(chunk)
    first = chunk[0].strip()

    kind = "other"
    if_guard: Optional[Tuple[bool, str]] = None
    if first.startswith("if ("):
        kind = "if"
        mg = IF_HDR_RE.match(first)
        if mg:
            if_guard = (mg.group(1) == "!", mg.group(2))
    elif end - start == 1 and first.endswith(";") and not first.startswith("}"):
        kind = "simple"

    decls: Set[str] = set()
    assigns: Set[str] = set()
    reads: Set[str] = set()

    has_side_effect = bool(SIDE_EFFECT_RE.search(joined))
    has_heavy_op = (".read(" in joined) or (".sample(" in joined)
    has_mem_write = bool(MEM_WRITE_RE.search(joined))

    for raw in chunk:
        s = raw.strip()
        if not s or s in ("{", "}") or s.startswith("//"):
            continue
        # Check for compound side-effects on non-local targets
        if s.startswith("out.") or "out." in s.split("=")[0]:
            if "=" in s and "==" not in s.split("=")[0]:
                has_side_effect = True
        md = DECL_RE.match(s)
        if md:
            var = md.group(1)
            decls.add(var)
            # reads from RHS
            eq = s.find("=")
            if eq >= 0:
                reads.update(extract_refs(s[eq + 1 :]))
            continue
        ma = ASSIGN_RE.match(s)
        if ma:
            var = ma.group(1)
            assigns.add(var)
            # For compound assignment (+= etc.), LHS is also read
            eq = s.find("=")
            if eq > 0 and s[eq - 1] in "+-*/%&|^<>":
                reads.add(var)
            if eq >= 0:
                reads.update(extract_refs(s[eq + 1 :]))
            continue
        reads.update(extract_refs(s))

    # Reject any if-block that contains `else` for simplicity/safety
    if kind == "if" and any(re.match(r"^\s*else\b", l) for l in chunk):
        has_side_effect = True

    return Stmt(
        start=start,
        end=end,
        kind=kind,
        lines=chunk,
        decls=decls,
        assigns=assigns,
        reads=reads,
        if_guard=if_guard,
        has_side_effect=has_side_effect,
        has_heavy_op=has_heavy_op,
        has_mem_write=has_mem_write,
    )


def parse_top_level_stmts(lines: List[str], body_start: int, body_end: int) -> List[Stmt]:
    """
    Parse top-level statements inside a function body.
    body_start: line index of the line immediately after the function's opening '{'
    body_end: line index of the function's closing '}'
    """
    stmts: List[Stmt] = []
    i = body_start
    while i < body_end:
        s = lines[i].strip()
        if not s:
            stmts.append(Stmt(i, i + 1, "blank", [lines[i]], set(), set(), set()))
            i += 1
            continue
        if s.startswith("if (") and (i + 1 < body_end and lines[i + 1].strip() == "{"):
            # Multi-line if block
            depth = 0
            j = i + 1
            while j < body_end:
                depth += lines[j].count("{") - lines[j].count("}")
                j += 1
                if depth == 0:
                    break
            # Include trailing else / else if if present
            while j < body_end and lines[j].strip().startswith("else"):
                if j + 1 < body_end and lines[j + 1].strip() == "{":
                    depth = 0
                    j += 1
                    while j < body_end:
                        depth += lines[j].count("{") - lines[j].count("}")
                        j += 1
                        if depth == 0:
                            break
                else:
                    j += 1
            stmts.append(analyze_stmt(lines, i, j))
            i = j
            continue
        if lines[i].count("{") > lines[i].count("}"):
            depth = lines[i].count("{") - lines[i].count("}")
            j = i + 1
            while j < body_end and depth > 0:
                depth += lines[j].count("{") - lines[j].count("}")
                j += 1
            stmts.append(analyze_stmt(lines, i, j))
            i = j
            continue
        stmts.append(analyze_stmt(lines, i, i + 1))
        i += 1
    return stmts


def find_functions(lines: List[str]) -> List[Tuple[str, int, int]]:
    """Return list of (entry_name, body_start_line, body_end_line) for shader entry points."""
    funcs: List[Tuple[str, int, int]] = []
    i = 0
    n = len(lines)
    while i < n:
        if ENTRY_RE.match(lines[i]):
            m = re.search(r"\b(main\w*)\s*\(", lines[i])
            name = m.group(1) if m else f"fn_{i}"
            # Find opening '{'
            j = i
            while j < n and "{" not in lines[j]:
                j += 1
            if j >= n:
                break
            depth = 0
            k = j
            while k < n:
                depth += lines[k].count("{") - lines[k].count("}")
                if depth == 0:
                    funcs.append((name, j + 1, k))
                    i = k + 1
                    break
                k += 1
            else:
                break
        else:
            i += 1
    return funcs


def is_pure_copy_decl(stmt: Stmt) -> bool:
    """True for `<type> _x = _y;` or `<type> _x = 0.0;` style pure local statements."""
    if stmt.kind != "simple" or stmt.has_side_effect or stmt.has_heavy_op:
        return False
    if len(stmt.decls) != 1 or stmt.assigns:
        return False
    raw = stmt.lines[0].strip()
    # Allow simple literal init or single-variable copy
    if re.match(
        r"^(?:const\s+)?(?:float|half|int|uint|bool)\s+_\d+\s*=\s*"
        r"(?:_\d+|-?\d+(?:\.\d+)?[fu]?|true|false)\s*;\s*$",
        raw,
    ):
        return True
    return False


def is_pure_bool_neg(stmt: Stmt) -> Optional[Tuple[str, bool, str]]:
    if stmt.kind != "simple" or stmt.has_side_effect:
        return None
    m = BOOL_NEG_RE.match(stmt.lines[0].strip())
    if m:
        return (m.group(1), m.group(2) == "!", m.group(3))
    return None


@dataclass
class SinkPlan:
    func_name: str
    lo: int              # stmt index (inclusive)
    hi: int              # stmt index (exclusive)
    sink_idx: int        # stmt index to insert before
    orig_lines: Tuple[int, int]   # 1-based inclusive
    sink_line: int       # 1-based
    outputs: List[str]
    ext_inputs: List[str]
    new_live_inputs: List[str]
    net_savings: int
    region_lines: int
    region_reads: int


def _guard_polarity(stmt: Stmt, neg_map: dict[str, Tuple[bool, str]]) -> Optional[Tuple[str, bool]]:
    """Canonicalize `if (g)` / `if (!g)` to `(root_var, is_negated)` using `bool q = !p;` map."""
    if stmt.kind != "if" or not stmt.if_guard:
        return None
    neg, var = stmt.if_guard
    seen: Set[str] = set()
    while var in neg_map and var not in seen:
        seen.add(var)
        p_neg, p_var = neg_map[var]
        neg = (neg != p_neg)
        var = p_var
    return (var, neg)


def compute_cluster_live_in(stmts: List[Stmt], lo: int, hi: int, live_out: Set[str]) -> Set[str]:
    """
    Exact conservative live-in set for pure cluster stmts[lo:hi], seeded with live_out.
    Tracks:
    - dead-assignment elimination on straight-line pure statements (only propagate RHS uses if LHS is live)
    - complementary-guard kills: `if (P)` vs `if (!P)` on the same canonical guard.
      For `c35bbfda`/`d20bc822`, `if (!P){_276=0.0;}` + `_378=_276;` + `_382=_378;` + `if (P){_382=...;}`
      kills `_276` on both branches so only the true 5-6 inputs are live-in!
    """
    # Map bool aliases within cluster: `bool q = !p;`
    neg_map: dict[str, Tuple[bool, str]] = {}
    for s in stmts[lo:hi]:
        bn = is_pure_bool_neg(s)
        if bn:
            neg_map[bn[0]] = (bn[1], bn[2])

    roots = set()
    for s in stmts[lo:hi]:
        gp = _guard_polarity(s, neg_map)
        if gp:
            roots.add(gp[0])
    dom_root = next(iter(roots)) if len(roots) == 1 else None

    live_t: Set[str] = set(live_out)
    live_f: Set[str] = set(live_out)

    def _stmt_uses_and_must_defs(s: Stmt) -> Tuple[Set[str], Set[str]]:
        if s.kind == "simple":
            return (set(s.reads), set(s.decls) | set(s.assigns))
        if s.kind == "if":
            # Track vars declared/assigned at depth == 1 (unconditionally executed on this branch)
            # and reads at any depth (including nested ifs). Sound even with nested control flow!
            depth = 0
            body_reads: Set[str] = set()
            must_defs: Set[str] = set()
            for raw in s.lines[1:]:
                t = raw.strip()
                if t == "{":
                    depth += 1
                    continue
                if t == "}":
                    depth -= 1
                    continue
                if depth == 1:
                    md = DECL_RE.match(t)
                    if md:
                        v = md.group(1)
                        eq = t.find("=")
                        if eq >= 0:
                            body_reads.update(extract_refs(t[eq + 1 :]) - must_defs)
                        must_defs.add(v)
                        continue
                    ma = ASSIGN_RE.match(t)
                    if ma:
                        v = ma.group(1)
                        eq = t.find("=")
                        if eq >= 0:
                            body_reads.update(extract_refs(t[eq + 1 :]) - must_defs)
                        if v not in body_reads:
                            must_defs.add(v)
                        continue
                    body_reads.update(extract_refs(t) - must_defs)
                elif depth >= 2:
                    # Conservative: nested decls/assigns don't kill outer live vars;
                    # nested reads still count as uses if not already must-defined at depth 1.
                    md = DECL_RE.match(t)
                    if md:
                        eq = t.find("=")
                        if eq >= 0:
                            body_reads.update(extract_refs(t[eq + 1 :]) - must_defs)
                        continue
                    ma = ASSIGN_RE.match(t)
                    if ma:
                        eq = t.find("=")
                        if eq >= 0:
                            body_reads.update(extract_refs(t[eq + 1 :]) - must_defs)
                        continue
                    body_reads.update(extract_refs(t) - must_defs)
            # Remove variables declared anywhere inside the if body from body_reads
            uses = (body_reads - s.decls)
            return (uses, must_defs)
        return (set(s.reads), set())

    for s in reversed(stmts[lo:hi]):
        if s.kind == "blank":
            continue
        gp = _guard_polarity(s, neg_map) if dom_root else None
        if gp and gp[0] == dom_root:
            is_neg = gp[1]
            uses, must_defs = _stmt_uses_and_must_defs(s)
            if is_neg:
                # Executes when root is false
                live_f = (live_f - must_defs) | uses | {dom_root}
                live_t = live_t | {dom_root}
            else:
                # Executes when root is true
                live_t = (live_t - must_defs) | uses | {dom_root}
                live_f = live_f | {dom_root}
        else:
            uses, must_defs = _stmt_uses_and_must_defs(s)
            if s.kind == "simple" and len(must_defs) == 1 and not s.has_side_effect:
                # Only propagate RHS uses into a branch where the LHS is actually live!
                if live_t & must_defs:
                    live_t = (live_t - must_defs) | uses
                if live_f & must_defs:
                    live_f = (live_f - must_defs) | uses
            else:
                live_t = (live_t - must_defs) | uses
                live_f = (live_f - must_defs) | uses

    return live_t | live_f


def evaluate_cluster(
    func_name: str,
    stmts: List[Stmt],
    lo: int,
    hi: int,
    min_region_lines: int,
    min_net_savings: int,
) -> Optional[SinkPlan]:
    # Collect cluster dataflow
    c_decls: Set[str] = set()
    c_assigns: Set[str] = set()
    for s in stmts[lo:hi]:
        if s.has_side_effect:
            return None
        c_decls.update(s.decls)
        c_assigns.update(s.assigns)

    # All variables modified/defined inside the cluster
    c_written = c_decls | c_assigns

    # Find first statement >= hi that reads OR writes any variable in c_written
    sink_idx = None
    for idx in range(hi, len(stmts)):
        st = stmts[idx]
        if st.kind == "blank":
            continue
        if (st.reads & c_written) or (st.assigns & c_written) or (st.decls & c_written):
            sink_idx = idx
            break
    if sink_idx is None:
        return None

    # Check middle region [hi, sink_idx)
    mid_stmts = stmts[hi:sink_idx]
    region_lines = stmts[sink_idx].start - stmts[hi].start
    region_reads = sum(
        sum(l.count(".read(") + l.count(".sample(") for l in s.lines)
        for s in mid_stmts
    )
    if region_lines < min_region_lines and region_reads == 0:
        return None

    # Outputs are variables defined/assigned in the cluster that are read at or after sink_idx
    after_reads: Set[str] = set()
    for s in stmts[sink_idx:]:
        after_reads.update(s.reads)
    outputs_set = c_written & after_reads

    # Exact conservative live-in set (kills overwritten ext_mut vars across complementary guards)
    ext_inputs = compute_cluster_live_in(stmts, lo, hi, outputs_set)

    for s in mid_stmts:
        # No memory writes / barriers / atomics in the bypassed middle region
        if s.has_mem_write:
            return None
        # No input of the cluster may be modified in the middle region
        if (s.decls | s.assigns) & ext_inputs:
            return None
        # No variable declared or mutated by the cluster may be touched in the middle region
        if (s.reads | s.decls | s.assigns) & c_written:
            return None

    def _vkey(x: str) -> Tuple[int, int, str]:
        return (0, int(x[1:]), x) if x.startswith("_") and x[1:].isdigit() else (1, 0, x)

    outputs = sorted(outputs_set, key=_vkey)

    # New live inputs are ext_inputs that are NOT already read at or after sink_idx
    # (if an ext_input is already used >= sink_idx, keeping it live costs 0 extra regs)
    new_live_inputs = sorted(ext_inputs - after_reads, key=_vkey)
    ext_inputs_sorted = sorted(ext_inputs, key=_vkey)

    net_savings = len(outputs) - len(new_live_inputs)
    if net_savings < min_net_savings:
        return None

    # Also sanity-check: if ext_mut is used in after_reads, make sure it wasn't read in mid
    # (already guaranteed above). Check that we don't sink past a blank-only tail.
    return SinkPlan(
        func_name=func_name,
        lo=lo,
        hi=hi,
        sink_idx=sink_idx,
        orig_lines=(stmts[lo].start + 1, stmts[hi - 1].end),
        sink_line=stmts[sink_idx].start + 1,
        outputs=outputs,
        ext_inputs=ext_inputs_sorted,
        new_live_inputs=new_live_inputs,
        net_savings=net_savings,
        region_lines=region_lines,
        region_reads=region_reads,
    )


def build_cluster_bounds(stmts: List[Stmt], if_idx: int) -> Optional[Tuple[int, int]]:
    """Expand a big pure top-level if-block into its contiguous [lo, hi) cluster."""
    main_if = stmts[if_idx]
    if main_if.kind != "if" or main_if.has_side_effect or main_if.nlines < 40:
        return None

    guards: Set[str] = set()
    if main_if.if_guard:
        guards.add(main_if.if_guard[1])

    # Step 1: expand forward through immediate pure output copies reading from main_if
    cluster_written: Set[str] = set(main_if.decls) | set(main_if.assigns)
    hi = if_idx + 1
    while hi < len(stmts):
        nxt = stmts[hi]
        if is_pure_copy_decl(nxt) and (nxt.reads & cluster_written):
            cluster_written.update(nxt.decls)
            hi += 1
            continue
        break

    # Step 2: expand backward through contiguous pure copy/decl, bool neg, and matching guard ifs
    lo = if_idx
    while lo > 0:
        prev = stmts[lo - 1]
        if prev.kind == "blank":
            break
        neg = is_pure_bool_neg(prev)
        if neg and neg[0] in guards:
            guards.add(neg[2])
            lo -= 1
            continue
        if prev.kind == "if" and not prev.has_side_effect and prev.if_guard:
            if prev.if_guard[1] in guards:
                lo -= 1
                continue
        if is_pure_copy_decl(prev):
            # Include if its declared var is read OR assigned anywhere in [lo, hi)
            used_or_assigned: Set[str] = set()
            for s in stmts[lo:hi]:
                used_or_assigned.update(s.reads)
                used_or_assigned.update(s.assigns)
            if prev.decls & used_or_assigned:
                lo -= 1
                continue
        break

    return (lo, hi)


def sink_function(
    lines: List[str],
    func_name: str,
    body_start: int,
    body_end: int,
    min_region_lines: int,
    min_net_savings: int,
) -> Tuple[List[str], List[SinkPlan]]:
    """Apply sinking iteratively inside a single function body."""
    body_lines = lines[body_start:body_end]
    plans: List[SinkPlan] = []
    attempted_ranges: Set[Tuple[int, int]] = set()

    while True:
        stmts = parse_top_level_stmts(body_lines, 0, len(body_lines))
        chosen: Optional[SinkPlan] = None
        # Find the first qualifying cluster
        for idx, st in enumerate(stmts):
            if st.kind != "if" or st.has_side_effect or st.nlines < 40:
                continue
            bounds = build_cluster_bounds(stmts, idx)
            if not bounds:
                continue
            lo, hi = bounds
            # Signature to avoid re-processing an already-sunk cluster
            key = (stmts[lo].lines[0].strip(), stmts[hi - 1].lines[-1].strip(), hi - lo)
            if key in attempted_ranges:
                continue
            plan = evaluate_cluster(func_name, stmts, lo, hi, min_region_lines, min_net_savings)
            if plan:
                # Re-base line numbers to full file for reporting
                plan.orig_lines = (body_start + plan.orig_lines[0], body_start + plan.orig_lines[1])
                plan.sink_line = body_start + plan.sink_line
                chosen = plan
                attempted_ranges.add(key)
                break
        if not chosen:
            break

        # Apply the sink: move body_lines[lo_line:hi_line] to just before sink_line
        lo_line = stmts[chosen.lo].start
        hi_line = stmts[chosen.hi - 1].end
        sink_line = stmts[chosen.sink_idx].start
        cluster_lines = body_lines[lo_line:hi_line]
        comment_hdr = [
            f"    // [R11-ifblock] sunk {hi_line - lo_line} lines "
            f"(orig L{chosen.orig_lines[0]}..L{chosen.orig_lines[1]}, "
            f"{len(chosen.outputs)} outs, {len(chosen.new_live_inputs)} new live ins, "
            f"net +{chosen.net_savings}r)"
        ]
        body_lines = (
            body_lines[:lo_line]
            + body_lines[hi_line:sink_line]
            + comment_hdr
            + cluster_lines
            + body_lines[sink_line:]
        )
        plans.append(chosen)

    return body_lines, plans


def sink_msl(
    src: str,
    min_region_lines: int = 80,
    min_net_savings: int = 6,
) -> Tuple[str, List[SinkPlan]]:
    """Apply pure read-only top-level if-block sinking to an MSL source string."""
    lines = src.splitlines()
    funcs = find_functions(lines)
    all_plans: List[SinkPlan] = []

    # Process from bottom to top so earlier line indices remain valid
    out_lines = list(lines)
    for func_name, body_start, body_end in reversed(funcs):
        new_body, plans = sink_function(
            out_lines, func_name, body_start, body_end, min_region_lines, min_net_savings
        )
        if plans:
            out_lines = out_lines[:body_start] + new_body + out_lines[body_end:]
            all_plans.extend(reversed(plans))

    all_plans.reverse()
    if not all_plans:
        return src, []
    trailing_nl = "\n" if src.endswith("\n") else ""
    return "\n".join(out_lines) + trailing_nl, all_plans


def process_file(
    src_path: str,
    dst_path: str,
    min_region_lines: int = 80,
    min_net_savings: int = 6,
) -> List[SinkPlan]:
    with open(src_path, "r", encoding="utf-8") as f:
        src = f.read()

    out_src, all_plans = sink_msl(
        src,
        min_region_lines=min_region_lines,
        min_net_savings=min_net_savings,
    )
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    with open(dst_path, "w", encoding="utf-8") as f:
        f.write(out_src)
    return all_plans


def main() -> int:
    ap = argparse.ArgumentParser(description="General pure read-only if-block sinking pass")
    ap.add_argument("src", help="Input .metal file")
    ap.add_argument("dst", help="Output .metal file")
    ap.add_argument("--min-region-lines", type=int, default=80)
    ap.add_argument("--min-net-savings", type=int, default=6)
    args = ap.parse_args()

    plans = process_file(
        args.src,
        args.dst,
        min_region_lines=args.min_region_lines,
        min_net_savings=args.min_net_savings,
    )
    base = os.path.basename(args.src)
    if not plans:
        print(f"{base}: no qualifying clusters sunk")
    else:
        print(f"{base}: sunk {len(plans)} cluster(s):")
        for p in plans:
            print(
                f"  [{p.func_name}] L{p.orig_lines[0]}..L{p.orig_lines[1]} -> L{p.sink_line} "
                f"(region={p.region_lines}L, reads={p.region_reads}, "
                f"outs={len(p.outputs)}, ext_in={len(p.ext_inputs)}, "
                f"new_live_in={len(p.new_live_inputs)}, net={p.net_savings})"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
