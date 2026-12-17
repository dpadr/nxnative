#!/usr/bin/env python3
"""
Claude Code Stop hook: token-cap tripwire to enforce handoff + /clear before compaction.
Reads hook JSON from stdin (transcript_path, session_id, etc.) and checks the last
assistant usage entry in the transcript JSONL.
"""
import json
import os
import sys

DEFAULT_CAP = int(os.environ.get("CLAUDE_ROLE_CAP", "65000"))
WORK_DIR = os.environ.get("OOT_WORK_DIR", "/Users/d/Games/OOT/0400486024DEC000-work")


def latest_context_tokens(transcript_path: str) -> int:
    if not transcript_path or not os.path.exists(transcript_path):
        return 0
    tokens = 0
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            sz = f.tell()
            f.seek(max(0, sz - 250000))
            chunk = f.read().decode("utf-8", "replace")
        for line in reversed(chunk.splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if isinstance(usage, dict):
                inp = int(usage.get("input_tokens", 0) or 0)
                cc = int(usage.get("cache_creation_input_tokens", 0) or 0)
                cr = int(usage.get("cache_read_input_tokens", 0) or 0)
                total = inp + cc + cr
                if total > 0:
                    tokens = total
                    break
    except OSError:
        return 0
    return tokens


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tp = payload.get("transcript_path", "")
    sid = payload.get("session_id", "unknown")
    toks = latest_context_tokens(tp)
    if toks <= DEFAULT_CAP:
        sys.exit(0)

    # Write rotate marker for tmux/outer wrapper loops
    marker_dir = os.path.join(WORK_DIR, "harness", "state")
    try:
        os.makedirs(marker_dir, exist_ok=True)
        with open(os.path.join(marker_dir, f"rotate-{sid}.flag"), "w") as f:
            json.dump({"session_id": sid, "tokens": toks, "cap": DEFAULT_CAP}, f)
    except OSError:
        pass

    # Warn cleanly via stderr/JSON without trapping the user in an infinite stop loop
    msg = (
        f"[CONTEXT CAP {toks // 1000}k / {DEFAULT_CAP // 1000}k] "
        f"Write a short handoff note to notes/<T-###>-handoff.md (or upsert-task) and /clear before continuing."
    )
    print(json.dumps({"systemMessage": msg}))


if __name__ == "__main__":
    main()
