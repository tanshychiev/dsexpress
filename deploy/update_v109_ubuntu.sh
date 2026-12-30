#!/usr/bin/env bash
# DS Express V10.9: scoped fast-forward, source backup, online service restart.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in Ubuntu root SSH session."; exit 1; }
test "$(git branch --show-current)" = main
test -x venv/bin/python
test -f README_STOCK_PRODUCT_GROUPS_V108.md || { echo "V10.8 is required."; exit 1; }
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_VARIANT_SPLIT_V109.md" | grep -F 'DS Express V10.9' >/dev/null
while IFS= read -r file; do
  case "$file" in
    README_VARIANT_SPLIT_V109.md|deploy/update_v109_ubuntu.sh|inventory/product_groups.py|inventory/test_variant_split_v109.py|inventory/urls.py|inventory/variant_split.py|static/css/variant_split_v109.css|static/js/variant_split_v109.js|templates/customerportal/includes/stock_list_v108.html|templates/inventory/group_summary_v108.html|templates/inventory/list.html|templates/inventory/product_edit.html|templates/inventory/product_groups.html|templates/inventory/split_variants_v109.html) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before service changes."; exit 1 ;;
  esac
  if [[ -n "$file" && -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Server file has local changes: $file. Update stopped."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
BACKUP="$(mktemp -d /root/dsexpress_v109_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX)"
git rev-parse HEAD > "$BACKUP/previous_commit.txt"
git status --short > "$BACKUP/local_status.txt"
git diff --binary > "$BACKUP/local_changes.patch"
echo "Source recovery information: $BACKUP"
trap 'echo "UPDATE STOPPED. Source recovery information: $BACKUP. Send the full output; do not reset or delete any data."' ERR
# V10.9 is source-only: no migration or database rewrite required.
git merge --ff-only "$TARGET"
venv/bin/python manage.py check
venv/bin/python manage.py makemigrations --check --dry-run
venv/bin/python manage.py migrate --check
venv/bin/python manage.py collectstatic --noinput
if systemctl is-active --quiet dsexpress.service; then
  systemctl restart dsexpress.service
  systemctl is-active dsexpress.service
else
  echo "Web service was not active; left unchanged."
fi
git log -1 --oneline
echo "DS EXPRESS V10.9 UPDATE SUCCESSFUL"
