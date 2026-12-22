# memory-index-check

An [Agent Skill](https://agentskills.io) for Claude Code that catches the silent ways an
auto-memory folder loses memories.

Claude Code loads only the first **200 lines or 25 KB** of `MEMORY.md` at the start of a
session, and reads other memory files only when something points to them. So when:

- `MEMORY.md` grows past either limit, the lines at the end stop loading;
- an index links to a file that was renamed or deleted, the link leads nowhere;
- a memory file is written but no index links to it, no later session finds it;

nothing warns you. The memory just stops being used. This skill checks for all three.

## Install

Copy the skill folder into your personal skills:

```bash
git clone https://github.com/Musa-Ian/claude-memory-index-check.git
cp -R claude-memory-index-check/memory-index-check ~/.claude/skills/
```

Or put it in a project's `.claude/skills/` to share it with that project's collaborators. It
needs Python 3.10 or newer and nothing else.

## Use

Ask Claude to "check my memory index", or run it yourself:

```bash
python3 ~/.claude/skills/memory-index-check/scripts/check_memory_index.py ~/.claude/projects/<project>/memory
```

```
FAIL MEMORY.md has 214 lines; only the first 200 load. Shorten it, or move lines to a secondary index file
FAIL notes_on_deploys.md is linked from no index, so no session will find it. Add a line for it to MEMORY.md or a secondary index
check_memory_index: FAILED
```

It exits 0 when clean, 1 on a problem and 2 on a usage error, so it also works in CI or a cron job.

### Secondary indexes

Large memories often keep `MEMORY.md` short and point to more index files. Files named
`INDEX-*.md` count as indexes by default. Use `--index 'GLOB'` (repeatable) for other names.

### Check each edit as it happens (optional)

Add a `PostToolUse` hook to `~/.claude/settings.json`:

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

The hook judges only the edit it was called for: a link that edit added to a missing file, or
`MEMORY.md` pushed over a limit by that edit. That way several sessions sharing one folder never
get blamed for each other's lines. It never blocks a tool call. It exits 2 so Claude sees the
note, and it exits 0 and stays quiet whenever it cannot run.

## Tests

```bash
python3 -m unittest discover tests
```

## Licence

MIT. See [LICENSE](LICENSE).
