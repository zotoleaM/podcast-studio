#!/usr/bin/env python3
"""PreToolUse hook for file tools: blocks any write to a file inside samples/."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
        tool_input = data.get("tool_input") or {}
        target = tool_input.get("file_path") or tool_input.get("notebook_path")
        if not target:
            return 0
        root = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).resolve().parents[2])
        cwd = data.get("cwd") or root
        path = os.path.realpath(os.path.join(cwd, os.path.expanduser(target)))
        samples = os.path.realpath(os.path.join(root, "samples"))
    except Exception as exc:  # fail closed only when samples/ is involved
        if "samples" in raw:
            print(f"protect_samples hook could not check this call: {exc}", file=sys.stderr)
            return 2
        return 0
    if path == samples or path.startswith(samples + os.sep):
        print(
            f"Blocked: {target} is inside samples/, the original footage, which must never be "
            "modified (CLAUDE.md). Write generated files to work/<job_id>/ instead.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
