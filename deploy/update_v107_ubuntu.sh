#!/usr/bin/env bash
# DS Express V10.7: scoped fast-forward, source backup, online service restart.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
test -f README_MOBILE_COMPACT_V106.md || { echo "V10.6 is required."; exit 1; }
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_MOBILE_ALIGNMENT_V107.md" | grep -F 'DS Express V10.7' >/dev/null
while IFS= read -r file; do
  case "$file" in
    README_MOBILE_ALIGNMENT_V107.md|deploy/update_v107_ubuntu.sh|shipdispatch/js_tests/mobile_compact_v107.test.js|shipdispatch/templates/shipdispatch/base.html|shipdispatch/templates/shipdispatch/control.html|shipdispatch/templates/shipdispatch/detail.html|shipdispatch/test_mobile_v107.py|static/css/mobile_compact_v107.css|static/css/mobile_refresh.css|static/css/office_phone_scan_v105.css|static/js/mobile_compact_v107.js|templates/base.html|templates/deliverpp/clearpp_list.html|templates/deliverpp/list.html|templates/includes/phone_scan_assets.html|templates/provincecod/batch_list.html|templates/provinceops/province_list.html|templates/returnshop/returnshop_list.html|templates/shipdispatch/base.html|templates/shipdispatch/control.html|templates/shipdispatch/detail.html) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before service changes."; exit 1 ;;
  esac
  if [[ -n "$file" && -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Server file has local changes: $file. Update stopped."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
BACKUP="$(mktemp -d /root/dsexpress_v107_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
git rev-parse HEAD > "$BACKUP/previous_commit.txt"
git status --short > "$BACKUP/local_status.txt"
git diff --binary > "$BACKUP/local_changes.patch"
echo "Source recovery information: $BACKUP"
trap 'echo "UPDATE STOPPED. Source recovery information: $BACKUP. Send the full output; do not reset or delete any data."' ERR
# V10.7 is source-only: no migration or database rewrite required.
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
echo "DS EXPRESS V10.7 UPDATE SUCCESSFUL"
