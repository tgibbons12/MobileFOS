#!/usr/bin/env bash
# Bundle everything this Mac has that a `git clone` on another Mac won't.
#
# Two tarballs, deliberately separate:
#   fos-local-<date>.tgz    the build's local-only files
#   fos-claude-<date>.tgz   the Claude Code project state (memory + transcripts)
#
# Neither contains credentials. See the notes at the bottom for what is
# deliberately excluded and why.
set -euo pipefail

REPO="${1:-$HOME/Downloads/fos-backend}"
OUT="${2:-$HOME/Desktop}"
STAMP="$(date +%Y%m%d)"
PROJ_DIR="$HOME/.claude/projects/$(echo "$REPO" | sed 's|/|-|g')"

cd "$REPO"

# --- 1. the build's local-only files ---------------------------------------
# Everything else is in git. These are gitignored or untracked, so a clone
# on the other Mac comes up without them.
LOCAL_ITEMS=()
for p in \
  SimBrief_APIv1 \
  ourairports_airports.csv \
  instance/fos.db \
  config.json \
  "MASTERLOG FOS.py" \
  "NAC SMART ROUTES.xlsx" \
  data/DOCS/NAC_HAWAII_REF_GUIDE.pdf
do
  [ -e "$p" ] && LOCAL_ITEMS+=("$p")
done

# Uncommitted SOURCE work would otherwise be lost — carry it as a patch so it
# applies cleanly onto the same commit.
#
# Scoped to source deliberately. A plain `git diff HEAD` here is ~476k lines,
# almost all of it regenerated data/PBS packs and binary PDFs, and `git diff`
# writes binary files as "Binary files differ" with no content — so that patch
# would be enormous AND fail to apply. Data belongs in the repo via a commit,
# not smuggled through a patch file.
git diff HEAD -- '*.py' '*.md' '*.json' '*.txt' ':!data/**' > ./UNCOMMITTED.patch
if [ -s ./UNCOMMITTED.patch ]; then
  LOCAL_ITEMS+=(UNCOMMITTED.patch)
  echo "note: carrying source changes — $(git diff HEAD --stat -- '*.py' '*.md' '*.json' '*.txt' ':!data/**' | tail -1)"
else
  rm -f ./UNCOMMITTED.patch
fi

# Say plainly what is being left behind rather than letting it vanish quietly.
_data_dirty="$(git status --porcelain -- data/ | wc -l | tr -d ' ')"
if [ "$_data_dirty" != "0" ]; then
  echo "WARNING: $_data_dirty uncommitted files under data/ are NOT bundled."
  echo "         Commit them first if the other Mac needs them."
fi
git rev-parse HEAD > ./BUNDLED_AT_COMMIT.txt
LOCAL_ITEMS+=(BUNDLED_AT_COMMIT.txt)

tar -czf "$OUT/fos-local-$STAMP.tgz" "${LOCAL_ITEMS[@]}"
rm -f ./UNCOMMITTED.patch ./BUNDLED_AT_COMMIT.txt

# --- 2. the Claude Code project state --------------------------------------
# memory/ is the small, high-value half: the facts carried between sessions.
# The .jsonl transcripts are the conversation history and are large.
if [ -d "$PROJ_DIR" ]; then
  # The `--` matters: the directory name starts with a dash (it is the repo
  # path with / turned into -), so without it tar reads it as a flag and
  # fails with "Invalid replacement string".
  tar -czf "$OUT/fos-claude-$STAMP.tgz" -C "$(dirname "$PROJ_DIR")" -- "$(basename "$PROJ_DIR")"
else
  echo "warning: no Claude project dir at $PROJ_DIR" >&2
fi

echo
echo "Wrote:"
ls -lh "$OUT"/fos-local-"$STAMP".tgz "$OUT"/fos-claude-"$STAMP".tgz 2>/dev/null
echo
echo "This bundle assumes the repo lives at: $REPO"
echo "Restore it to the SAME path on the other Mac, or the transcripts"
echo "will not be found — see scripts/RESTORE_ON_OTHER_MAC.md"

# --- deliberately NOT bundled ----------------------------------------------
#  .venv/          absolute paths are baked into the scripts; recreate it
#  ~/.claude.json  holds OAuth tokens and credentials — never copy this
#  .env / secrets  SECRET_KEY, DATABASE_URL, ADMIN_USERNAMES, SIMBRIEF_USER
#                  live in Railway's env, not on disk; set them on the new
#                  Mac only if running against a real database
