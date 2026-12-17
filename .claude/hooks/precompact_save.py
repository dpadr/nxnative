#!/usr/bin/env python3
"""
Claude Code PreCompact hook: seatbelt snapshot of git branch/worktree + ctx_query bundle
before any fallback auto-compaction runs.
"""
import datetime
import json
import os
import subprocess
import sys

WORK_DIR = os.environ.get("OOT_WORK_DIR", "/Users/d/Games/OOT/0400486024DEC000-work")
CTX_CLI = os.path.join(WORK_DIR, "harness", "ctx_query.py")


def run_cmd(cmd):
    try:
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=5).strip()
    except Exception:
        return ""


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    cwd = payload.get("cwd") or os.getcwd()
    sid = payload.get("session_id", "unknown")
    branch = run_cmd(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"])
    sha = run_cmd(["git", "-C", cwd, "rev-parse", "--short", "HEAD"])
    bundle = run_cmd(["python3", CTX_CLI, "dashboard-bundle"]) if os.path.exists(CTX_CLI) else ""

    snap_dir = os.path.join(WORK_DIR, "notes")
    os.makedirs(snap_dir, exist_ok=True)
    snap_path = os.path.join(snap_dir, "precompact-snapshot.md")
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    content = (
        f"# PreCompact Snapshot ({ts})\n\n"
        f"- session: `{sid}`\n"
        f"- cwd: `{cwd}`\n"
        f"- branch: `{branch}` @ `{sha}`\n\n"
        f"## Bundle\n```\n{bundle}\n```\n"
    )
    try:
        with open(snap_path, "w") as f:
            f.write(content)
    except OSError:
        pass
    print(json.dumps({
        "systemMessage": f"PreCompact snapshot saved to {snap_path}. After compaction, reload via ctx_query.py task <T-###>."
    }))


if __name__ == "__main__":
    main()
