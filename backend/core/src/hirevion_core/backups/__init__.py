"""Backups on a schedule, and restores that are tested by themselves (C9, audit Q156; ADR-0139).

`python -m hirevion_core.backups serve` runs in a container of its own, beside the database's own
tools (`infrastructure/backup/Dockerfile`):

- **Once a day** it dumps the database from one snapshot, while people work, and adds every new
  file of the object storage. Everything is encrypted before it leaves (`crypto.py`) and put in
  the target, a folder or a storage account away from the database's machine (`targets.py`).
- **It keeps** the newest of each of the last days, weeks and months (`keeping.py`).
- **It restores** the newest backup into a scratch database and checks it (`restore.py`): a
  backup nobody has restored is a hope, not a backup.
- **It writes down** each run in `backup_runs`. The workers' sampler turns that into figures, and
  an alert goes out when a backup is late or a restore failed (docs/runbooks/observability.md).
"""
