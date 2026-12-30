#!/usr/bin/env bash
# DS Express V10.8: scoped fast-forward and verified SQLite backup.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in the Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_STOCK_PRODUCT_GROUPS_V108.md" | grep -F 'DS Express V10.8' >/dev/null
test -f README_MOBILE_ALIGNMENT_V107.md || { echo "V10.7 is required."; exit 1; }
# Only V10.8 paths are allowed.
while IFS= read -r file; do
  case "$file" in
    README_STOCK_PRODUCT_GROUPS_V108.md|customerportal/views.py|customerportal/views_computer.py|deploy/migrate_stock_groups_v108.py|deploy/update_v108_ubuntu.sh|inventory/history_views.py|inventory/ledger_v10.py|inventory/migrations/0002_product_groups.py|inventory/models.py|inventory/product_groups.py|inventory/services.py|inventory/test_product_groups_v108.py|inventory/urls.py|inventory/views.py|orders/views_sheet.py|static/css/portal_stock_v108.css|static/css/stock_groups_v108.css|static/js/ds_picker_v10.js|static/js/portal_stock_v108.js|templates/customerportal/computer/inventory.html|templates/customerportal/includes/stock_list_v108.html|templates/customerportal/includes/stock_variant_v108.html|templates/customerportal/stock.html|templates/includes/ds_ui_v10.html|templates/inventory/base_inventory.html|templates/inventory/choose_order_stock.html|templates/inventory/customer_stock_png.html|templates/inventory/group_summary_v108.html|templates/inventory/list.html|templates/inventory/product_edit.html|templates/inventory/product_groups.html|templates/inventory/search_js.html|templates/inventory/stock_in.html|templates/inventory/stock_ledger_v10.html|templates/orders/create_order.html|templates/orders/order_edit.html|templates/orders/sheet_script_v11.html) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before services changed."; exit 1 ;;
  esac
  if [[ -n "$file" ]] && [[ -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Local server changes in $file. Review before applying V10.8."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
test -f db.sqlite3
venv/bin/python manage.py shell -c "from django.conf import settings; assert settings.DATABASES['default']['ENGINE']=='django.db.backends.sqlite3'; from pathlib import Path; assert Path(settings.DATABASES['default']['NAME']).resolve()==Path('/var/www/dsexpress/db.sqlite3')"
BACKUP="$(mktemp -d /root/dsexpress_v108_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
git rev-parse HEAD > "$BACKUP/previous_commit.txt"
git diff --binary > "$BACKUP/local_changes.patch"
git status --short > "$BACKUP/local_status.txt"
BOT_RUNNING=0
if systemctl is-active --quiet dsexpress-cod-bot.service; then BOT_RUNNING=1; fi
WEB_RUNNING=0
if systemctl is-active --quiet dsexpress.service; then WEB_RUNNING=1; fi
printf 'WEB_RUNNING=%s\nBOT_RUNNING=%s\n' "$WEB_RUNNING" "$BOT_RUNNING" > "$BACKUP/services.txt"
trap 'echo "UPDATE STOPPED. Backup: $BACKUP. Inspect the error. Do not reset or delete data; services may be stopped."' ERR
echo "Backup: $BACKUP"
if (( BOT_RUNNING )); then systemctl stop dsexpress-cod-bot.service; fi
if (( WEB_RUNNING )); then systemctl stop dsexpress.service; fi
venv/bin/python - "$BACKUP/db.sqlite3" <<'PY'
import sqlite3,sys
with sqlite3.connect("file:/var/www/dsexpress/db.sqlite3?mode=ro",uri=True) as src:
    with sqlite3.connect(sys.argv[1]) as dst:
        src.backup(dst)
        assert dst.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
print("DATABASE BACKUP SUCCESSFUL")
PY
git merge --ff-only "$TARGET"
venv/bin/python manage.py check
venv/bin/python manage.py makemigrations --check --dry-run
# Permit only the verified V10.8 additive migration (or no migrations).
venv/bin/python manage.py shell -c "from django.db import connection; from django.db.migrations.executor import MigrationExecutor; e=MigrationExecutor(connection); p=e.migration_plan(e.loader.graph.leaf_nodes()); assert all(not backwards and migration.app_label=='inventory' and migration.name=='0002_product_groups' for migration,backwards in p), 'Unexpected pending migration; stop for review'"
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py migrate --check
venv/bin/python manage.py collectstatic --noinput
if (( WEB_RUNNING )); then systemctl start dsexpress.service; systemctl is-active dsexpress.service; else echo "Web was stopped before update; left stopped."; fi
if (( BOT_RUNNING )); then systemctl start dsexpress-cod-bot.service; systemctl is-active dsexpress-cod-bot.service; fi
git log -1 --oneline
echo "DS EXPRESS V10.8 UPDATE SUCCESSFUL"
