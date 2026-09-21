"""Save each file's current contents, retaining its two latest prior versions."""
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def backup(names):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    for name in names:
        source = (ROOT / name).resolve()
        relative = source.relative_to(ROOT)
        if relative.parts[0] in {".backups", ".git", "instance"}:
            raise ValueError("Use a database backup tool for databases; do not back up metadata recursively")
        if not source.is_file():
            raise ValueError(f"Not an existing file: {name}")
        target = ROOT / ".backups" / stamp / relative
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copy2(source, target)
        os.chmod(target, 0o600)
        versions = sorted(
            p / relative for p in (ROOT / ".backups").iterdir()
            if p.is_dir() and (p / relative).is_file()
        )
        for old in versions[:-2]:
            old.unlink()
        print(target.relative_to(ROOT))


if __name__ == "__main__":
    backup(sys.argv[1:])
