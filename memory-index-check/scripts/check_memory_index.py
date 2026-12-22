#!/usr/bin/env python3
"""Check a Claude Code auto-memory folder: what loads, and that no memory is unreachable.

Claude Code loads only the first 200 lines or 25 KB of MEMORY.md at session start; a line
past either limit is never seen. Other memory files are read on demand, which in practice
means only when an index points at them, so a file no index links to is never found either.
Both failures are silent. This script makes them loud.

    check_memory_index.py [--index GLOB ...] <memory dir>
        Check the whole folder. Exit 1 on a problem, 0 when clean.

    check_memory_index.py --after-edit [--index GLOB ...] [<memory dir>]
        Run as a Claude Code PostToolUse hook on Write|Edit|MultiEdit. Judges only the edit
        it is called for. Without a folder, it judges any index file inside a folder named
        `memory` that holds a MEMORY.md, so one global hook covers every project.

An index is MEMORY.md plus any file matching --index (default: INDEX-*.md), so a large
memory can keep MEMORY.md short and point to secondary index files.
"""
import argparse
import json
import re
import sys
from fnmatch import fnmatch
from pathlib import Path

MAX_LINES = 200
MAX_BYTES = 25_000  # Claude Code documents the limit as 25KB; stay at or under 25,000 bytes.
DEFAULT_INDEX_GLOBS = ("INDEX-*.md",)
# [t](name.md), [t](./name.md#anchor), [t](<name.md>), [t](name.md "title")
LINK_RE = re.compile(r'\]\(\s*<?([^)<>\s#]+\.md)(?:#[^)<>\s]*)?>?(?:\s+"[^"]*")?\s*\)')


def is_index(name: str, globs=DEFAULT_INDEX_GLOBS) -> bool:
    return name == "MEMORY.md" or any(fnmatch(name, g) for g in globs)


def links(text: str) -> set[str]:
    """Memory files a text links to; a link outside the folder is not a memory."""
    found = {t.removeprefix("./") for t in LINK_RE.findall(text)}
    return {t for t in found if "/" not in t}


def count_lines(text: str) -> int:
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def limits(text: str, grew_lines: int | None = None, grew_bytes: int | None = None) -> list[str]:
    """MEMORY.md's limits it is over; given an edit's growth, only those that edit took it across."""
    found = []
    lines, size = count_lines(text), len(text.encode("utf-8"))
    if lines > MAX_LINES and (grew_lines is None or 0 < grew_lines and lines - grew_lines <= MAX_LINES):
        found.append(f"MEMORY.md has {lines} lines; only the first {MAX_LINES} load. "
                     "Shorten it, or move lines to a secondary index file")
    if size > MAX_BYTES and (grew_bytes is None or 0 < grew_bytes and size - grew_bytes <= MAX_BYTES):
        found.append(f"MEMORY.md is {size} bytes, over {MAX_BYTES}; what is past the limit never loads. "
                     "Shorten lines, or move them to a secondary index file")
    return found


def problems(mem: Path, globs=DEFAULT_INDEX_GLOBS) -> list[str]:
    index = mem / "MEMORY.md"
    if not index.is_file():
        return [f"{index} does not exist"]
    found = limits(index.read_text(encoding="utf-8"))
    others = sorted(p for p in mem.glob("*.md") if p.name != "MEMORY.md" and is_index(p.name, globs))
    linked = set()
    for f in [index, *others]:
        for target in sorted(links(f.read_text(encoding="utf-8"))):
            linked.add(target)
            if not (mem / target).is_file():
                found.append(f"{f.name} links {target}, which does not exist")
    memories = [p.name for p in mem.glob("*.md") if not is_index(p.name, globs)]
    if not memories:
        found.append(f"found no memory files in {mem}: wrong folder?")
    for name in sorted(set(memories) - linked):
        found.append(f"{name} is linked from no index, so no session will find it. "
                     "Add a line for it to MEMORY.md or a secondary index")
    return found


def memory_folder_of(path: Path) -> Path | None:
    """The memory folder an edited file belongs to, when no folder was given."""
    parent = path.parent
    return parent if parent.name == "memory" and (parent / "MEMORY.md").is_file() else None


def after_edit(mem: Path | None, event: dict, globs=DEFAULT_INDEX_GLOBS) -> list[str]:
    """PostToolUse hook: what this one Write or Edit of an index file did wrong.

    Several sessions can share one memory folder, so the hook judges only the edit it was
    called for, from the hook's own input, never the folder's history: a link that edit added
    to a file that is not there, or MEMORY.md taken across a limit by what that edit added.
    Problems that build up across sessions, such as a memory no index links to, are for the
    plain check. The tool has already run, so a finding is a note to Claude, never a block.
    """
    if isinstance(event.get("tool_response"), str):
        return []  # a failed call: Claude Code passes its error text, and nothing was written
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    path = Path(str(args.get("file_path") or "")).expanduser()
    if tool not in ("Write", "Edit", "MultiEdit") or not is_index(path.name, globs):
        return []
    mem = mem or memory_folder_of(path)
    if mem is None or path.parent.resolve() != mem.resolve():
        return []
    if tool == "Write":
        pairs = [("", str(args.get("content") or ""))]
    else:
        edits = [args] if tool == "Edit" else [e for e in args.get("edits") or [] if isinstance(e, dict)]
        pairs = [(str(e.get("old_string") or ""), str(e.get("new_string") or "")) for e in edits]
    found = []
    added = set().union(*(links(new) for _, new in pairs)) - set().union(*(links(old) for old, _ in pairs))
    for target in sorted(added):
        if not (mem / target).is_file():
            found.append(f"{path.name} now links {target}, which does not exist")
    if path.name == "MEMORY.md" and path.is_file():
        # Counted once per pair, so a replace_all edit can only look smaller, never larger.
        grew_lines = sum(new.count("\n") - old.count("\n") for old, new in pairs)
        grew_bytes = sum(len(new.encode("utf-8")) - len(old.encode("utf-8")) for old, new in pairs)
        found += limits(path.read_text(encoding="utf-8"), grew_lines, grew_bytes)
    return found


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="check_memory_index.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--after-edit", action="store_true", help="run as a PostToolUse hook, reading its JSON on stdin")
    p.add_argument("--index", action="append", metavar="GLOB",
                   help="file names that count as an index besides MEMORY.md (default: INDEX-*.md); repeatable")
    p.add_argument("folder", nargs="?", help="the memory folder; required unless --after-edit")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    hook_mode = "--after-edit" in argv
    try:
        opts = parse(argv)
    except SystemExit as e:
        return 0 if hook_mode else (e.code if isinstance(e.code, int) else 2)
    globs = tuple(opts.index) if opts.index else DEFAULT_INDEX_GLOBS
    mem = Path(opts.folder).expanduser() if opts.folder else None
    if hook_mode:
        try:
            event = json.load(sys.stdin)
            found = after_edit(mem, event if isinstance(event, dict) else {}, globs)
        except Exception as e:  # a broken check must never get in a session's way
            print(f"check_memory_index: skipped ({e})", file=sys.stderr)
            return 0
        if found:
            print("Memory index check, after this edit:\n- " + "\n- ".join(found), file=sys.stderr)
            return 2  # PostToolUse: the tool already ran; exit 2 sends stderr to Claude as a note
        return 0
    if mem is None:
        print("check_memory_index.py: give the memory folder to check", file=sys.stderr)
        return 2
    found = list(dict.fromkeys(problems(mem, globs)))
    for msg in found:
        print(f"FAIL {msg}")
    print(f"check_memory_index: {'FAILED' if found else 'ok'}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
