#!/usr/bin/env python3
"""
Claude Code PreToolUse hook: enforce Coordinator discipline when CLAUDE_ROLE=coordinator.

Blocks Read/Edit/Write on raw shader/C/Objective-C/Metal/ASM/SPV files or large TSVs (>100 KB)
so the Coordinator delegates code/shader/trace inspection to ephemeral subagents or uses ctx_query.py.
"""
import json
import os
import sys

BLOCKED_EXTS = (".metal", ".c", ".m", ".mm", ".cpp", ".h", ".asm", ".spv")
MAX_TSV_BYTES = 100 * 1024


def main() -> None:
    if os.environ.get("CLAUDE_ROLE", "").strip().lower() != "coordinator":
        sys.exit(0)

    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("path") or ""
    if not path:
        sys.exit(0)

    low = path.lower()
    if low.endswith(BLOCKED_EXTS):
        print(
            "Coordinator discipline: delegate code/shader/large-TSV inspection to an ephemeral worker or query via ctx_query.py",
            file=sys.stderr,
        )
        sys.exit(2)

    if low.endswith(".tsv"):
        try:
            if os.path.exists(path) and os.path.getsize(path) > MAX_TSV_BYTES:
                print(
                    "Coordinator discipline: delegate code/shader/large-TSV inspection to an ephemeral worker or query via ctx_query.py",
                    file=sys.stderr,
                )
                sys.exit(2)
        except OSError:
            pass

    sys.exit(0)


if __name__ == "__main__":
    main()
