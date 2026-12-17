#!/usr/bin/env python3
"""
Claude Code statusLine command: shows role + live context usage vs role cap.
"""
import json
import os
import sys

CAP = int(os.environ.get("CLAUDE_ROLE_CAP", "65000"))
ROLE = os.environ.get("CLAUDE_ROLE", "worker")


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        print(f"[{ROLE}]")
        return

    cw = data.get("context_window") or {}
    cur = cw.get("current_usage") or {}
    toks = (
        int(cur.get("input_tokens", 0) or 0)
        + int(cur.get("cache_creation_input_tokens", 0) or 0)
        + int(cur.get("cache_read_input_tokens", 0) or 0)
    )
    if toks == 0:
        toks = int(cw.get("total_input_tokens", 0) or 0)

    k = toks // 1000
    cap_k = CAP // 1000
    if toks >= CAP:
        status = "\033[31mCLEAR NEEDED\033[0m"
    elif toks >= int(CAP * 0.8):
        status = "\033[33mWRAP UP\033[0m"
    else:
        status = "\033[32mOK\033[0m"
    print(f"[{ROLE} | {k}k/{cap_k}k {status}]")


if __name__ == "__main__":
    main()
