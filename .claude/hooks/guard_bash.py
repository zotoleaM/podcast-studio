#!/usr/bin/env python3
"""PreToolUse hook for Bash.

Blocks commands that move, delete or overwrite anything in samples/, and commands that read or
display .env or .env.* files (.env.example stays allowed). It parses the shell text, so it stops mistakes, not a
deliberately obfuscated command: see "Hooks" in GETTING_STARTED.md for the limits.
"""
from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path

ENV_RE = re.compile(r"(?<![\w.-])\.env(?!\.example(?![\w.-]))(?:\.[\w.-]+)?(?![\w.*?\[-])")
# What a glob such as .en* or .env.l* could expand to, even if the file doesn't exist yet.
ENV_NAMES = (".env", ".env.local", ".env.development", ".env.production", ".env.staging",
             ".env.test")
SUBSTITUTION_RE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
HEREDOC_RE = re.compile(
    r"^(?P<line>[^\n]*<<-?\s*(?P<q>['\"]?)(?P<tag>[\w.-]+)(?P=q)[^\n]*)\n(?P<body>.*?)^\s*(?P=tag)[ \t]*$",
    re.DOTALL | re.MULTILINE,
)

KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{", "}", "done", "fi"}
WRAPPERS = {"sudo", "command", "builtin", "exec", "nohup", "time", "nice", "ionice"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INTERPRETERS = {"python", "python3", "node", "perl", "ruby", "php"}

# Any path argument inside samples/ is a modification.
MODIFIERS = {"rm", "rmdir", "unlink", "shred", "truncate", "chmod", "chown", "chgrp", "touch",
             "mkdir", "tee", "mv", "srm"}
# Only the last argument (the destination) is a modification.
COPIERS = {"cp", "ln", "install", "rsync", "scp", "ffmpeg"}
RECURSIVE_ON_ANCESTOR = {"rm", "chmod", "chown", "chgrp"}
IN_PLACE = {"sed", "perl", "ruby", "gsed"}
XARGS_DESTRUCTIVE = MODIFIERS | COPIERS

ENV_SAFE = {"ls", "test", "[", "[[", "stat", "touch", "echo", "printf", "true", ":"}
ENV_SAFE_GIT = {"commit", "status", "check-ignore", "log", "add"}
GREP_LIKE = {"grep", "egrep", "fgrep", "rg", "ag", "ack"}
GREP_VALUE_FLAGS = {"-A", "-B", "-C", "-m", "-d", "-D", "-e", "-f", "-g", "-t", "--include",
                    "--exclude", "--exclude-dir", "--regexp", "--file"}

SAMPLES_MSG = ("Blocked: this command would move, delete or overwrite something in samples/, the "
               "original footage, which must never be modified (CLAUDE.md). Offending part: {}. "
               "Reading from samples/ is fine; write generated files to work/<job_id>/.")
ENV_MSG = ("Blocked: this command would read or display .env or a .env.* file, which hold "
           "secrets. Offending part: {}. .env.example is allowed. Ask the user if a value is "
           "really needed.")


@dataclass
class Segment:
    words: list[str] = field(default_factory=list)
    write_targets: list[str] = field(default_factory=list)
    read_targets: list[str] = field(default_factory=list)


class Blocked(Exception):
    pass


def newlines_to_separators(text: str) -> str:
    """Turn unquoted newlines into ';' and drop backslash-newline continuations."""
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and quote != "'" and i + 1 < len(text):
            if text[i + 1] != "\n":
                out.append(text[i:i + 2])
            i += 2
            continue
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "\n":
            out.append(" ; ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_segments(text: str) -> list[Segment]:
    lexer = shlex.shlex(newlines_to_separators(text), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    segments = [Segment()]
    tokens = list(lexer)
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok and all(c in "();<>|&" for c in tok):
            if "(" in tok or ")" in tok or ";" in tok or (("<" not in tok) and (">" not in tok)):
                segments.append(Segment())
            elif "<" in tok:
                if tok == "<" and i + 1 < len(tokens):
                    segments[-1].read_targets.append(tokens[i + 1])
                i += 1  # skip the target, or the heredoc delimiter / here-string word
            else:
                if i + 1 < len(tokens) and not re.fullmatch(r"&?\d+|&-", tokens[i + 1]):
                    segments[-1].write_targets.append(tokens[i + 1])
                i += 1
        else:
            segments[-1].words.append(tok)
        i += 1
    return [s for s in segments if s.words or s.write_targets or s.read_targets]


def extract_nested(text: str) -> tuple[str, list[str]]:
    """Return the text without $(...) and backticks, plus the commands that were inside them."""
    nested: list[str] = []

    def take(match: re.Match[str]) -> str:
        nested.append(match.group(1) if match.group(1) is not None else match.group(2))
        return "_"

    while True:
        text, count = SUBSTITUTION_RE.subn(take, text)
        if not count:
            return text, nested


def head_and_args(seg: Segment) -> tuple[str, list[str]]:
    words = list(seg.words)
    while words and (
        words[0] in KEYWORDS or words[0] in WRAPPERS
        or re.fullmatch(r"[A-Za-z_]\w*=.*", words[0])
    ):
        words.pop(0)
    if not words:
        return "", []
    return os.path.basename(words[0]), words[1:]


def refers_to_env(word: str) -> bool:
    if ENV_RE.search(word):
        return True
    base = os.path.basename(word)
    return (
        base.startswith(".")
        and any(c in base for c in "*?[")
        and any(fnmatch.fnmatch(name, base) for name in ENV_NAMES)
    )


def grep_reads_env(head: str, args: list[str], cwd: str) -> bool:
    flags: list[str] = []
    positional: list[str] = []
    has_pattern_flag = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("-") and arg != "-":
            flags.append(arg)
            name = arg.split("=", 1)[0]
            if name in ("-e", "--regexp") or (name.startswith("-e") and not name.startswith("--")):
                has_pattern_flag = True
            if name in ("-f", "--file") and i + 1 < len(args) and refers_to_env(args[i + 1]):
                return True
            if name in GREP_VALUE_FLAGS and "=" not in arg:
                i += 1
        else:
            positional.append(arg)
        i += 1
    paths = positional if has_pattern_flag else positional[1:]
    if any(refers_to_env(p) for p in paths):
        return True
    short = "".join(f[1:] for f in flags if not f.startswith("--"))
    if head == "rg":
        recursive = "u" in short or "--no-ignore" in flags
    else:
        recursive = "r" in short or "R" in short or "--recursive" in flags
    if not recursive:
        return False
    excluded = [f.split("=", 1)[1] for f in flags if f.startswith("--exclude=")]
    for directory in paths or ["."]:
        for found in glob.glob(os.path.join(cwd, directory, ".env*")):
            name = os.path.basename(found)
            if ENV_RE.fullmatch(name) and not any(fnmatch.fnmatch(name, x) for x in excluded):
                return True
    return False


def check_env(seg: Segment, cwd: str) -> None:
    head, args = head_and_args(seg)
    if any(refers_to_env(t) for t in seg.read_targets):
        raise Blocked(ENV_MSG.format(" ".join(seg.words) + " < .env"))
    if head in GREP_LIKE:
        if grep_reads_env(head, args, cwd):
            raise Blocked(ENV_MSG.format(" ".join(seg.words)))
        return
    if not any(refers_to_env(w) for w in seg.words):
        return
    if head in ENV_SAFE:
        return
    if head == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub in ENV_SAFE_GIT:
            return
    if head in ("cp", "mv", "install"):  # .env as the destination only, e.g. cp .env.example .env
        operands = [a for a in args if not a.startswith("-")]
        if not any(refers_to_env(a) for a in operands[:-1]):
            return
    raise Blocked(ENV_MSG.format(" ".join(seg.words)))


def expand(word: str, cwd: str) -> list[str]:
    word = os.path.expandvars(os.path.expanduser(word))
    base = os.path.join(cwd, word)
    found = glob.glob(base) if any(c in word for c in "*?[") else []
    return [os.path.realpath(p) for p in found] + [os.path.realpath(base)]


def inside(word: str, cwd: str, samples: str) -> bool:
    return any(p == samples or p.startswith(samples + os.sep) for p in expand(word, cwd))


def covers(word: str, cwd: str, samples: str) -> bool:
    """True if the word is a directory that contains samples/."""
    return any(samples.startswith(p.rstrip(os.sep) + os.sep) for p in expand(word, cwd))


def path_args(args: list[str]) -> list[str]:
    paths = []
    for arg in args:
        if arg.startswith("-"):
            if "=" in arg:
                paths.append(arg.split("=", 1)[1])
        else:
            paths.append(arg)
    return paths


def is_recursive(args: list[str]) -> bool:
    short = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))
    return "r" in short or "R" in short or "--recursive" in args


def check_samples(seg: Segment, cwd: str, samples: str, raw: str) -> None:
    text = " ".join(seg.words)
    for target in seg.write_targets:
        if inside(target, cwd, samples):
            raise Blocked(SAMPLES_MSG.format(f"{text} > {target}"))
    head, args = head_and_args(seg)
    if not head:
        return
    paths = path_args(args)
    mentions_samples = "samples" in raw or inside(".", cwd, samples)
    bad = False
    if head in MODIFIERS:
        bad = any(inside(p, cwd, samples) for p in paths)
        if head == "mv" or (head in RECURSIVE_ON_ANCESTOR and is_recursive(args)):
            bad = bad or any(covers(p, cwd, samples) for p in paths)
        bad = bad or (mentions_samples and any("$" in p for p in paths))
    elif head in COPIERS:
        bad = bool(paths) and inside(paths[-1], cwd, samples)
        bad = bad or (mentions_samples and bool(paths) and "$" in paths[-1])
        if "-t" in args and args.index("-t") + 1 < len(args):
            bad = bad or inside(args[args.index("-t") + 1], cwd, samples)
    elif head == "dd":
        bad = any(a.startswith("of=") and inside(a[3:], cwd, samples) for a in args)
    elif head in IN_PLACE:
        in_place = any(
            a.startswith("--in-place") or (a.startswith("-") and not a.startswith("--") and "i" in a)
            for a in args
        )
        bad = in_place and any(inside(p, cwd, samples) for p in paths)
    elif head == "find":
        destructive = any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for a in args)
        first_expr = next((i for i, a in enumerate(args) if a.startswith("-")), len(args))
        starts = args[:first_expr] or ["."]
        bad = destructive and any(
            inside(p, cwd, samples) or (covers(p, cwd, samples) and "samples" not in " ".join(args))
            for p in starts
        )
    elif head == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub in ("rm", "mv"):
            bad = any(inside(p, cwd, samples) for p in paths[1:])
        elif sub == "clean":
            bad = any(a.startswith("-") and ("x" in a or "X" in a) for a in args)
    elif head == "xargs":
        sub = next((os.path.basename(a) for a in args if not a.startswith("-")), "")
        bad = sub in XARGS_DESTRUCTIVE and mentions_samples
    if not bad:  # generic output flag: sort -o, curl -o, wget -O, ...
        for i, arg in enumerate(args):
            if arg in ("-o", "-O", "--output") and i + 1 < len(args):
                bad = bad or inside(args[i + 1], cwd, samples)
            elif arg.startswith("--output="):
                bad = bad or inside(arg.split("=", 1)[1], cwd, samples)
    if bad:
        raise Blocked(SAMPLES_MSG.format(text))


def check_command(command: str, cwd: str, samples: str, depth: int = 0) -> None:
    if depth > 4:
        return
    for match in HEREDOC_RE.finditer(command):
        if any(re.search(rf"\b{name}\b", match.group("line")) for name in SHELLS | INTERPRETERS):
            body = match.group("body")
            if "samples" in body or ENV_RE.search(body):
                raise Blocked(SAMPLES_MSG.format("a script given as a heredoc that mentions "
                                                 "samples/ or .env"))
    without_heredocs = HEREDOC_RE.sub(lambda m: m.group("line"), command)
    flat, nested = extract_nested(without_heredocs)
    for inner in nested:
        check_command(inner, cwd, samples, depth + 1)
    segments = split_segments(flat)
    has_xargs = any(head_and_args(s)[0] == "xargs" for s in segments)
    current = cwd
    for seg in segments:
        head, args = head_and_args(seg)
        check_env(seg, current)
        check_samples(seg, current, samples, without_heredocs)
        if has_xargs and any(refers_to_env(w) for w in seg.words):
            raise Blocked(ENV_MSG.format(" ".join(seg.words) + " | xargs"))
        if head in SHELLS | {"eval"}:
            script = " ".join(args) if head == "eval" else None
            if "-c" in args and args.index("-c") + 1 < len(args):
                script = args[args.index("-c") + 1]
            if script:
                check_command(script, current, samples, depth + 1)
        if head in INTERPRETERS and any(a in ("-c", "-e") for a in args):
            code = " ".join(args)
            if inside(".", current, samples) or "samples" in code:
                raise Blocked(SAMPLES_MSG.format(f"inline {head} code that mentions samples/"))
        if head in ("cd", "pushd") and args and args[0] != "-":
            current = os.path.realpath(
                os.path.join(current, os.path.expandvars(os.path.expanduser(args[0])))
            )


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
        command = (data.get("tool_input") or {}).get("command") or ""
        root = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).resolve().parents[2])
        samples = os.path.realpath(os.path.join(root, "samples"))
        check_command(command, data.get("cwd") or root, samples)
    except Blocked as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # fail closed only when samples/ or .env is involved
        if "samples" in raw or ENV_RE.search(raw):
            print(f"guard_bash hook could not parse this command, which mentions samples/ or "
                  f".env ({exc}). Rewrite it more simply.", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
