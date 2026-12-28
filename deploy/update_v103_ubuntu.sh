#!/usr/bin/env bash
# DS Express V10.3: scoped fast-forward, source backup, online service restart.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
test -f README_SHOP_PICKER_V102.md || { echo "V10.2 is required."; exit 1; }
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_SHIPPER_FAST_PHOTO_V103.md" | grep -F 'DS Express V10.3' >/dev/null
while IFS= read -r file; do
  case "$file" in
    static/js/shipper_fast_photo_v103.js|static/css/shipper_fast_photo_v103.css|static/js/shipper_scanner_v9.js|static/js/rider_collection.js|static/js/rider_workflow.js|static/js/rider_report.js|static/js/report_photo_v91.js|shipdispatch/templatetags/shipper_language.py|shipdispatch/services.py|shipdispatch/test_shipper_fast_photo_v103.py|shipdispatch/templates/shipdispatch/home.html|shipdispatch/templates/shipdispatch/rider_workflow.html|shipdispatch/templates/shipdispatch/report_photo.html|shipdispatch/templates/shipdispatch/support_order.html|shipdispatch/templates/shipdispatch/scanner.html|shipdispatch/templates/shipdispatch/report_picker.html|shipdispatch/templates/shipdispatch/pickup_tasks.html|shipdispatch/templates/shipdispatch/fast_photo_camera.html|templates/shipdispatch/home.html|templates/shipdispatch/rider_workflow.html|templates/shipdispatch/report_photo.html|templates/shipdispatch/support_order.html|templates/shipdispatch/scanner.html|templates/shipdispatch/report_picker.html|templates/shipdispatch/pickup_tasks.html|templates/shipdispatch/fast_photo_camera.html|README_SHIPPER_FAST_PHOTO_V103.md|deploy/update_v103_ubuntu.sh) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before service changes."; exit 1 ;;
  esac
  if [[ -n "$file" && -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Server file has local changes: $file. Update stopped."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
BACKUP="$(mktemp -d /root/dsexpress_v103_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
git rev-parse HEAD > "$BACKUP/previous_commit.txt"
git status --short > "$BACKUP/local_status.txt"
git diff --binary > "$BACKUP/local_changes.patch"
echo "Source recovery information: $BACKUP"
trap 'echo "UPDATE STOPPED. Source recovery information: $BACKUP. Send the full output; do not reset or delete any data."' ERR
# V10.3 is source-only: no migration or database rewrite required.
git merge --ff-only "$TARGET"
venv/bin/python manage.py check
venv/bin/python manage.py migrate --check
venv/bin/python manage.py collectstatic --noinput
if systemctl is-active --quiet dsexpress.service; then
  systemctl restart dsexpress.service
  systemctl is-active dsexpress.service
else
  echo "Web service was not active; left unchanged."
fi
git log -1 --oneline
echo "DS EXPRESS V10.3 UPDATE SUCCESSFUL"
