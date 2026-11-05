#!/usr/bin/env python3
"""PostToolUse hook for Edit/Write: after a .py file in backend/ changes, runs ruff and fast tests.

Fast means without the `slow` and `media` markers, about 15 s; the full suite stays in /verify.

A failure exits with 2, which sends stderr to Claude so it can fix the problem. Nothing runs for
other files, or while backend/ isn't initialized or uv and its tools aren't available.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

PYTEST_TIMEOUT = 60
RUFF_TIMEOUT = 30
MAX_OUTPUT = 6000
PYTEST_NO_TESTS = 5
NOT_READY = ("Failed to spawn", "No such file or directory", "Unable to determine which files",
             "does not appear to be a Python project", "Failed to build")


def run(cmd: list[str], cwd: Path, timeout: int) -> tuple[int | None, str]:
    """Run a command in its own process group, so that a timeout also stops its children."""
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, start_new_session=True)
    try:
        output, _ = proc.communicate(timeout=timeout)
        return proc.returncode, output
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        output, _ = proc.communicate()
        return None, output


def trimmed(output: str) -> str:
    return output if len(output) <= MAX_OUTPUT else "[...]\n" + output[-MAX_OUTPUT:]


def not_ready(code: int | None, output: str) -> bool:
    """uv couldn't start the tool: the environment isn't ready, the code isn't at fault."""
    return code not in (None, 0) and any(text in output for text in NOT_READY)


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
        target = (data.get("tool_input") or {}).get("file_path") or ""
    except ValueError:
        return 0
    if not target.endswith(".py"):
        return 0
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
    backend = (root / "backend").resolve()
    path = Path(os.path.join(data.get("cwd") or root, target)).resolve()
    if backend not in path.parents or (backend / ".venv") in path.parents or not path.exists():
        return 0
    initialized = (backend / "pyproject.toml").exists() and (backend / "src" / "studio").is_dir()
    if not initialized or shutil.which("uv") is None:
        return 0

    problems: list[str] = []

    code, output = run(["uv", "run", "ruff", "check", str(path)], backend, RUFF_TIMEOUT)
    if code is None:
        problems.append(f"ruff did not finish in {RUFF_TIMEOUT} s.\n{trimmed(output)}")
    elif code != 0 and not not_ready(code, output):
        problems.append(f"ruff check failed for {path.name}:\n{trimmed(output)}")

    code, output = run(["uv", "run", "pytest", "-q", "-x", "-m", "not slow and not media"], backend,
                       PYTEST_TIMEOUT)
    if code is None:
        problems.append(f"pytest did not finish in {PYTEST_TIMEOUT} s, so the result is unknown."
                        f"\n{trimmed(output)}")
    elif code not in (0, PYTEST_NO_TESTS) and not not_ready(code, output):
        problems.append(f"pytest failed:\n{trimmed(output)}")

    if problems:
        print("Fix these before continuing.\n\n" + "\n\n".join(problems), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
