#!/usr/bin/env bash
# DS Express V10.5: scoped fast-forward, source backup, online service restart.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
test -f README_SHIPPER_SCAN_V104.md || { echo "V10.4 is required."; exit 1; }
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_OFFICE_PHONE_SCAN_V105.md" | grep -F 'DS Express V10.5' >/dev/null
while IFS= read -r file; do
  case "$file" in
    README_OFFICE_PHONE_SCAN_V105.md|accounts/ds_khmer_catalog.json|accounts/live_scan.py|accounts/test_live_scan.py|deliverpp/views.py|provincecod/views.py|provinceops/views.py|shipdispatch/js_tests/office_live_queue_v105.test.js|shipdispatch/js_tests/office_phone_v105.test.js|shipdispatch/pp_verification.py|shipdispatch/templates/shipdispatch/base.html|shipdispatch/templates/shipdispatch/control.html|shipdispatch/templates/shipdispatch/scanner.html|static/css/office_phone_scan_v105.css|static/js/live_scan.js|static/js/office_phone_scan_v105.js|templates/base.html|templates/deliverpp/clearpp_detail.html|templates/deliverpp/clearpp_list.html|templates/deliverpp/detail.html|templates/deliverpp/list.html|templates/includes/live_scan_panel.html|templates/includes/phone_scan_assets.html|templates/orders/order_list.html|templates/orders/order_trash.html|templates/pickupbooking/home.html|templates/provincecod/batch_detail.html|templates/provincecod/batch_list.html|templates/provincecod/report.html|templates/provinceops/province_detail.html|templates/provinceops/province_list.html|templates/returnshop/returnshop_create.html|templates/returnshop/returnshop_detail.html|templates/returnshop/returnshop_history.html|templates/returnshop/returnshop_list.html|templates/shipdispatch/base.html|templates/shipdispatch/control.html|templates/shipdispatch/scanner.html|deploy/update_v105_ubuntu.sh) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before service changes."; exit 1 ;;
  esac
  if [[ -n "$file" && -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Server file has local changes: $file. Update stopped."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
BACKUP="$(mktemp -d /root/dsexpress_v105_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
git rev-parse HEAD > "$BACKUP/previous_commit.txt"
git status --short > "$BACKUP/local_status.txt"
git diff --binary > "$BACKUP/local_changes.patch"
echo "Source recovery information: $BACKUP"
trap 'echo "UPDATE STOPPED. Source recovery information: $BACKUP. Send the full output; do not reset or delete any data."' ERR
# V10.5 is source-only: no migration or database rewrite required.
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
echo "DS EXPRESS V10.5 UPDATE SUCCESSFUL"
