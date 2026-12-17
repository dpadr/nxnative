#!/usr/bin/env python3
"""
Claude Code SessionStart hook: inject live ctx_query.py dashboard-bundle snapshot.
"""
import json
import subprocess

CTX_QUERY = "/Users/d/Games/OOT/0400486024DEC000-work/harness/ctx_query.py"
MAX_BUNDLE_LINES = 35


def fetch_dashboard_bundle() -> str:
    try:
        res = subprocess.run(
            ["python3", CTX_QUERY, "dashboard-bundle"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return ""
        lines = res.stdout.strip().splitlines()[:MAX_BUNDLE_LINES]
        return "\n".join(lines)
    except Exception:
        return ""


def main() -> None:
    bundle = fetch_dashboard_bundle()
    if not bundle:
        print("{}")
        return
    print(json.dumps({"systemMessage": "Live OoT Dashboard:\n" + bundle}))


if __name__ == "__main__":
    main()
