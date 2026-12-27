#!/usr/bin/env bash
# DS Express V10.1: scoped fast-forward and verified SQLite backup.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in the Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_INVENTORY_V101.md" | grep -F 'DS Express V10.1' >/dev/null
git show "$TARGET:README_SHIPPER_V91.md" >/dev/null
# Only this verified V10.1 + V9.1 cumulative source scope is allowed.
while IFS= read -r file; do
  case "$file" in
    README_INVENTORY_V101.md|README_SHIPPER_V91.md|accounts/ds_khmer_catalog.json|accounts/migrations/0005_personal_navigation_qr_login.py|accounts/models.py|accounts/personal_tools.py|accounts/test_personal_tools.py|accounts/urls.py|config/urls.py|deploy/update_shipper_v91_ubuntu.sh|deploy/update_v101_ubuntu.sh|inventory/ledger_v10.py|inventory/services.py|inventory/signals.py|inventory/test_ledger_v10.py|inventory/urls.py|inventory/views.py|orders/import_service.py|orders/models.py|orders/views.py|provincecod/services.py|provincecod/views.py|reports/views.py|shipdispatch/reporting.py|shipdispatch/support.py|shipdispatch/templates/shipdispatch/base.html|shipdispatch/templates/shipdispatch/report_photo.html|shipdispatch/templates/shipdispatch/support_order.html|shipdispatch/templatetags/shipper_language.py|shipdispatch/test_shipper_v9.py|static/css/ds_ui_v10.css|static/css/personal_nav_v91.css|static/css/report_photo_v91.css|static/fonts/NotoSansKhmer-Bold.ttf|static/fonts/NotoSansKhmer-LICENSE.txt|static/fonts/NotoSansKhmer-Regular.ttf|static/js/ds_picker_v10.js|static/js/personal_nav_v91.js|static/js/report_photo_v91.js|static/js/staff_support_alert_v91.js|templates/accounts/qr_login.html|templates/accounts/qr_login_generate.html|templates/accounts/user_list.html|templates/base.html|templates/customerportal/base.html|templates/customerportal/computer/base.html|templates/customerportal/orders.html|templates/customerportal/seller_report.html|templates/customerportal/stock.html|templates/customerportal/tracking.html|templates/includes/ds_ui_v10.html|templates/inventory/adjust_stock.html|templates/inventory/base_inventory.html|templates/inventory/confirm_stock.html|templates/inventory/daily_shop_summary.html|templates/inventory/history.html|templates/inventory/list.html|templates/inventory/stock_in.html|templates/inventory/stock_ledger_v10.html|templates/orders/create_order.html|templates/orders/order_edit.html|templates/registration/login.html|templates/shipdispatch/base.html|templates/shipdispatch/report_photo.html|templates/shipdispatch/support_order.html ) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before services changed."; exit 1 ;;
  esac
  if [[ -n "$file" ]] && [[ -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Local server changes in $file. Review before applying V10.1."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
venv/bin/python manage.py shell -c "from django.conf import settings; assert settings.DATABASES['default']['ENGINE']=='django.db.backends.sqlite3'; from pathlib import Path; assert Path(settings.DATABASES['default']['NAME']).resolve()==Path('/var/www/dsexpress/db.sqlite3')"
BACKUP="$(mktemp -d /root/dsexpress_v101_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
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
# Permit only the verified V9.1 additive migration (or no migrations).
venv/bin/python manage.py shell -c "from django.db import connection; from django.db.migrations.executor import MigrationExecutor; e=MigrationExecutor(connection); p=e.migration_plan(e.loader.graph.leaf_nodes()); assert all(not backwards and migration.app_label=='accounts' and migration.name=='0005_personal_navigation_qr_login' for migration,backwards in p), 'Unexpected pending migration; stop for review'"
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py migrate --check
venv/bin/python manage.py collectstatic --noinput
if (( WEB_RUNNING )); then systemctl start dsexpress.service; systemctl is-active dsexpress.service; else echo "Web was stopped before update; left stopped."; fi
if (( BOT_RUNNING )); then systemctl start dsexpress-cod-bot.service; systemctl is-active dsexpress-cod-bot.service; fi
git log -1 --oneline
echo "DS EXPRESS V10.1 UPDATE SUCCESSFUL"
