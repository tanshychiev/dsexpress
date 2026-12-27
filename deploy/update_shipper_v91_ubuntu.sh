#!/usr/bin/env bash
# DS Express V9.1: scoped fast-forward, database backup and additive migrations.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in the Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_SHIPPER_V91.md" | grep -F 'DS Express V9.1' >/dev/null
# Only V9.1 plus earlier known V9, V8 and COD update files are allowed. Protect server-only
# settings and customer portal integration from any unexpected incoming changes.
while IFS= read -r file; do
  case "$file" in
    README_COD_SMART_V7.md|README_SHIPPER_V8.md|README_SHIPPER_V9.md|README_SHIPPER_V91.md|accounts/ds_khmer_catalog.json|accounts/migrations/0005_personal_navigation_qr_login.py|accounts/models.py|accounts/personal_tools.py|accounts/test_personal_tools.py|accounts/urls.py|config/urls.py|deploy/update_cod_v73_ubuntu.sh|deploy/update_shipper_v8_ubuntu.sh|deploy/update_shipper_v91_ubuntu.sh|deploy/update_shipper_v9_ubuntu.sh|reports/cod_reconciliation.py|reports/cod_reconciliation_views.py|reports/management/commands/cod_transfer_bot.py|reports/test_cod_reconciliation.py|shipdispatch/delivery.py|shipdispatch/delivery_telegram.py|shipdispatch/management/commands/process_delivery_updates.py|shipdispatch/migrations/0012_preassignment_return_verify.py|shipdispatch/migrations/0013_pickup_tasks.py|shipdispatch/models.py|shipdispatch/pickups.py|shipdispatch/pp_verification.py|shipdispatch/reasons.py|shipdispatch/reporting.py|shipdispatch/rider_services.py|shipdispatch/rider_views.py|shipdispatch/support.py|shipdispatch/templates/shipdispatch/base.html|shipdispatch/templates/shipdispatch/control.html|shipdispatch/templates/shipdispatch/home.html|shipdispatch/templates/shipdispatch/pickup_control.html|shipdispatch/templates/shipdispatch/pickup_tasks.html|shipdispatch/templates/shipdispatch/pp_verify.html|shipdispatch/templates/shipdispatch/quick_reason_fields.html|shipdispatch/templates/shipdispatch/remarks.html|shipdispatch/templates/shipdispatch/report_photo.html|shipdispatch/templates/shipdispatch/report_picker.html|shipdispatch/templates/shipdispatch/rider_nav.html|shipdispatch/templates/shipdispatch/rider_workflow.html|shipdispatch/templates/shipdispatch/scanner.html|shipdispatch/templates/shipdispatch/staff_support_queue_card.html|shipdispatch/templates/shipdispatch/support_inbox.html|shipdispatch/templates/shipdispatch/support_nav.html|shipdispatch/templates/shipdispatch/support_order.html|shipdispatch/templates/shipdispatch/support_thread.html|shipdispatch/templatetags/shipper_language.py|shipdispatch/test_shipper_v8.py|shipdispatch/test_shipper_v9.py|shipdispatch/urls.py|shipdispatch/views.py|static/css/personal_nav_v91.css|static/css/report_photo_v91.css|static/css/shipper_scanner_v9.css|static/css/shipper_v8.css|static/js/live_scan.js|static/js/personal_nav_v91.js|static/js/report_photo_v91.js|static/js/rider_collection.js|static/js/rider_report.js|static/js/rider_workflow.js|static/js/shipper_reasons_v8.js|static/js/shipper_scanner_v9.js|static/js/staff_support_alert_v91.js|templates/accounts/qr_login.html|templates/accounts/qr_login_generate.html|templates/accounts/user_list.html|templates/base.html|templates/includes/live_scan_panel.html|templates/includes/quick_operations.html|templates/pickupbooking/home.html|templates/reports/cod_matched_alert.html|templates/reports/cod_reconciliation_row.html|templates/reports/cod_transfer_reconciliation.html|templates/shipdispatch/base.html|templates/shipdispatch/control.html|templates/shipdispatch/home.html|templates/shipdispatch/pickup_control.html|templates/shipdispatch/pickup_tasks.html|templates/shipdispatch/pp_verify.html|templates/shipdispatch/quick_reason_fields.html|templates/shipdispatch/remarks.html|templates/shipdispatch/report_photo.html|templates/shipdispatch/report_picker.html|templates/shipdispatch/rider_nav.html|templates/shipdispatch/rider_workflow.html|templates/shipdispatch/scanner.html|templates/shipdispatch/staff_support_queue_card.html|templates/shipdispatch/support_inbox.html|templates/shipdispatch/support_nav.html|templates/shipdispatch/support_order.html|templates/shipdispatch/support_thread.html ) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before services changed."; exit 1 ;;
  esac
  if [[ -n "$file" ]] && [[ -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Local server changes in $file. Review before applying V9.1."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
venv/bin/python manage.py shell -c "from django.conf import settings; assert settings.DATABASES['default']['ENGINE']=='django.db.backends.sqlite3'; from pathlib import Path; assert Path(settings.DATABASES['default']['NAME']).resolve()==Path('/var/www/dsexpress/db.sqlite3')"
BACKUP="$(mktemp -d /root/dsexpress_v91_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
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
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py collectstatic --noinput
if (( WEB_RUNNING )); then systemctl start dsexpress.service; systemctl is-active dsexpress.service; else echo "Web was stopped before update; left stopped."; fi
if (( BOT_RUNNING )); then systemctl start dsexpress-cod-bot.service; systemctl is-active dsexpress-cod-bot.service; fi
git log -1 --oneline
echo "DS EXPRESS V9.1 UPDATE SUCCESSFUL"
