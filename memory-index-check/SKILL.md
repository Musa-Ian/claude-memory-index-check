---
name: memory-index-check
description: Checks a Claude Code auto-memory folder for silent failures, namely MEMORY.md past the 200-line or 25 KB load limit, index links to files that do not exist, and memory files no index links to. Use after writing or reorganising memories, when MEMORY.md is getting long, or when asked to audit, tidy or check memory.
license: MIT
---

# Memory index check

Claude Code loads only the first 200 lines or 25 KB of `MEMORY.md` at session start. Other
memory files are read on demand, so a file no index points at is effectively never found.
None of this produces an error: a memory past the limit, or one nothing links to, just stops
existing for every later session. This skill finds those cases.

## Run the check

Your memory folder is the one your system prompt names (usually
`~/.claude/projects/<project>/memory/`). Run:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_memory_index.py" <memory folder>
```

It prints `FAIL <problem>` per problem and exits 1, or `check_memory_index: ok` and exits 0.
It reads only; it never changes a file.

An index is `MEMORY.md` plus any file named `INDEX-*.md`. If this folder uses another name for
its secondary indexes, pass `--index 'GLOB'` (repeatable), for example `--index 'TOPICS*.md'`.

## Fix what it reports

- **MEMORY.md over a limit.** Keep the most-used rules in `MEMORY.md`. Move groups of
  lines (finished projects, detail, reference pointers) into a secondary index such as
  `INDEX-PROJECTS.md`, and leave one line in `MEMORY.md` that points to it. Shorten long lines;
  the byte limit usually bites before the line limit.
- **A link to a file that does not exist.** Find out whether the memory was renamed (fix the
  link) or deleted on purpose (remove the line). Do not create an empty file to satisfy the link.
- **A memory no index links to.** Read it. If it still holds, add a one-line pointer to the index
  it belongs in. If it is stale or duplicated, say so to the user before deleting it.

Run the check again after fixing, and report what you changed.

## Optional: check every edit as it happens

The script also runs as a `PostToolUse` hook. It judges only the edit that just happened, so
several sessions sharing a folder never blame each other. It never blocks. When an index edit
adds a broken link or pushes `MEMORY.md` over a limit, Claude gets a note. Only set this up if
the user asks. It goes in `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          { "type": "command", "command": "python3 ~/.claude/skills/memory-index-check/scripts/check_memory_index.py --after-edit" }
        ]
      }
    ]
  }
}
```

With no folder argument, the hook acts on any index file inside a folder named `memory` that
holds a `MEMORY.md`, so one entry covers every project. Add `--index 'GLOB'` to match the plain
check if the folder uses other index names.
