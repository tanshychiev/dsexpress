"""Back up the configured local SQLite database and apply only the V11.0 migration."""
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()
from django.core.management import call_command
from django.db import connection, connections
from django.db.migrations.executor import MigrationExecutor

if connection.vendor != "sqlite" or Path(connection.settings_dict["NAME"]).resolve() != ROOT / "db.sqlite3":
    raise SystemExit("Expected this project's SQLite database. Stop and review.")
source = ROOT / "db.sqlite3"
if not source.is_file():
    raise SystemExit("Database not found. No migration applied.")
executor = MigrationExecutor(connection)
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
if any(backwards or migration.app_label != "inventory" or migration.name != "0003_parent_cover_photo"
       for migration, backwards in plan):
    raise SystemExit("Unexpected pending migrations. Stop and review.")
if plan:
    connections.close_all()
    backup = ROOT / "backups" / ("product_organizer_v110_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    backup.mkdir(mode=0o700, parents=True, exist_ok=False)
    with sqlite3.connect(source.as_uri()+"?mode=ro", uri=True) as src, sqlite3.connect(backup / "db.sqlite3") as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("Backup integrity check failed. No migration applied.")
    print("DATABASE BACKUP SUCCESSFUL:", backup, flush=True)
    call_command("migrate", interactive=False)
else:
    print("V11.0 database migration already applied.")
call_command("migrate", check_unapplied=True)
