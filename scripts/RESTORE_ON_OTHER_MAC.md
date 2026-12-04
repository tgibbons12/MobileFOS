# Moving MobileCCI to another Mac

Two things move separately: **the build** (a git clone plus a few local-only
files) and **the Claude Code conversation** (memory and transcripts).

## The path gotcha — read this first

Claude Code stores a project's transcripts under a directory named after the
project's **absolute path**, with every `/` turned into `-`:

    /Users/tobygibbons/Downloads/fos-backend
    -> ~/.claude/projects/-Users-tobygibbons-Downloads-fos-backend

If the other Mac has a different username or you clone somewhere else, that
name no longer matches and Claude Code will not find the history — it opens a
brand-new project with no memory. Two ways out:

1. **Easiest:** clone to the identical path. Same username, same
   `~/Downloads/fos-backend`.
2. **Different path:** rename the restored folder to match the new path. If
   the repo lands at `/Users/toby/dev/fos-backend`, the folder must be
   `-Users-toby-dev-fos-backend`.

## Restore

```bash
# 1. the code
git clone https://github.com/tgibbons12/MobileFOS.git ~/Downloads/fos-backend
cd ~/Downloads/fos-backend
git checkout "$(cat BUNDLED_AT_COMMIT.txt)"   # only if you want the exact commit

# 2. the local-only files
tar -xzf ~/Desktop/fos-local-<date>.tgz -C ~/Downloads/fos-backend

# 3. any work that was uncommitted when the bundle was made
git apply UNCOMMITTED.patch     # then delete it and BUNDLED_AT_COMMIT.txt

# 4. a fresh venv — do NOT copy the old one, its paths are absolute
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 5. the Claude Code project state
tar -xzf ~/Desktop/fos-claude-<date>.tgz -C ~/.claude/projects/
#    then rename that folder if the repo path differs — see above

# 6. Claude Code's own settings — a LOCAL file, not synced with the account.
#    Signing in restores auth but not this, so the auto-mode default is lost
#    without it. Copy from the old Mac:
#      ~/.claude/settings.json
```

## What is not in the bundle, and why

| | Why |
|---|---|
| `.venv/` | Absolute paths are baked into the scripts. Recreate it. |
| `~/.claude.json` | Holds OAuth tokens. Sign in on the new Mac instead — the same account restores auth, and the only thing lost is usage counters. Note this is *not* the same file as `~/.claude/settings.json`, which you do want (step 6). |
| `SECRET_KEY`, `DATABASE_URL`, `ADMIN_USERNAMES`, `SIMBRIEF_USER` | Environment variables, set in Railway. Only needed locally if running against a real database. |
| `instance/fos.db` | *Is* included, but it is the local dev SQLite DB only. Production is Postgres via `DATABASE_URL`, and nothing in it is authoritative. |
| `SimBrief_APIv1/` | Included, but gitignored on purpose: SimBrief's terms prohibit redistributing it. Moving your own copy between your own machines is fine; do not put it in git or share it. |

## Trimming the Claude bundle

The transcripts are large — one session alone is 77 MB, mostly tool output.
If you only want continuity of *facts* rather than the full conversation,
bundle just the memory directory:

```bash
tar -czf ~/Desktop/fos-memory.tgz \
  -C ~/.claude/projects "-Users-tobygibbons-Downloads-fos-backend/memory"
```

That is 64 KB and carries the twelve saved memories plus `MEMORY.md`, which
is what actually loads at the start of each session. The `.jsonl` transcripts
are the scrollback — useful for `--resume`, not required for Claude to pick
up where it left off.
