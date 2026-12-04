# Project working rules

## Backups

- Before modifying or deleting an existing project file, save its current contents in a local backup. Retain the two most recent prior versions of each changed file, in addition to the working version.
- Store backups under `.backups/`, preserving relative paths and using timestamped version directories. Keep backups out of Git. Never overwrite the only recoverable previous version during rotation.
- New files have no previous version to back up. Record their creation in the change log.
- Before database schema changes or data migrations, create a consistent database backup using the database's supported backup mechanism; retain the two most recent prior backups. Do not rely on copying a running SQLite database file.
- Backups can contain private data or credentials: keep them local, preserve appropriate access permissions, and do not publish them.
- Preserve the user's unrelated working changes. A Git commit is useful history but does not replace these backups.

## Documentation

- Document every project change in `CHANGELOG.md`: date, purpose, affected files, backup locations (or why no prior backup applies), validation performed and its outcome, and material limitations or rollback instructions.
- Update setup and workflow documentation when behavior or operating procedures change.
- Distinguish inspected code, verified behavior, and proposed work. Do not describe an untested change as verified.
- Keep documentation factual and concise; do not record secrets or private account data.

## Deployment

- Deploy completed runtime changes to the linked Railway production service as part of each change. Verify the deployment and public health before reporting success. Record the exact blocker and staged bundle when deployment cannot complete.
