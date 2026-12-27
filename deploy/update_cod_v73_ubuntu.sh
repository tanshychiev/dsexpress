#!/usr/bin/env bash
# DS Express V7.3 deploy only the reviewed COD source update.
set -euo pipefail
umask 077
cd /var/www/dsexpress
test "$(id -u)" = 0 || { echo "Run in the root Ubuntu SSH session."; exit 1; }
test "$(git branch --show-current)" = main
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
TARGET="$(git rev-parse origin/main)"
git show "$TARGET:README_COD_SMART_V7.md" | grep -F 'DS Express V7.3' >/dev/null
test -f /etc/dsexpress-cod-bot.env
test -x venv/bin/python
# Only this release may deploy; refuse unrelated incoming server changes.
while IFS= read -r file; do
  case "$file" in
    README_COD_SMART_V7.md|accounts/ds_khmer_catalog.json|reports/cod_reconciliation.py|reports/cod_reconciliation_views.py|reports/management/commands/cod_transfer_bot.py|reports/test_cod_reconciliation.py|templates/reports/cod_matched_alert.html|templates/reports/cod_reconciliation_row.html|templates/reports/cod_transfer_reconciliation.html|deploy/update_cod_v73_ubuntu.sh) ;;
    '') ;;
    *) echo "Unexpected incoming file: $file. Update stopped before services changed."; exit 1 ;;
  esac
  if [[ -n "$file" ]] && [[ -n "$(git status --porcelain -- "$file")" ]]; then
    echo "Local server changes in $file. Review before applying V7.3."; exit 1
  fi
done < <(git diff --name-only HEAD "$TARGET")
BACKUP="/root/dsexpress_v73_backup_$(date +%Y%m%d_%H%M%S)"
mkdir -m 700 "$BACKUP"
git rev-parse HEAD > "$BACKUP/previous_commit.txt"
git diff --binary > "$BACKUP/local_changes.patch"
cp -p /etc/dsexpress-cod-bot.env "$BACKUP/bot.env"
chmod 600 "$BACKUP/bot.env"
trap 'echo "UPDATE STOPPED. Backup: $BACKUP. Check the error above; do not reset or delete data."' ERR
echo "Backup: $BACKUP"
systemctl stop dsexpress-cod-bot.service
systemctl stop dsexpress.service
venv/bin/python - "$BACKUP/db.sqlite3" <<'PY'
import sqlite3,sys
with sqlite3.connect("file:/var/www/dsexpress/db.sqlite3?mode=ro", uri=True) as src:
    with sqlite3.connect(sys.argv[1]) as dst:
        src.backup(dst)
        assert dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
print("DATABASE BACKUP SUCCESSFUL")
PY
git merge --ff-only "$TARGET"
venv/bin/python manage.py check
venv/bin/python manage.py makemigrations --check --dry-run
venv/bin/python manage.py collectstatic --noinput
sed -i -E '/^DS_COD_AUTO_MATCH(_HISTORY)?=/d' /etc/dsexpress-cod-bot.env
printf '\nDS_COD_AUTO_MATCH=1\nDS_COD_AUTO_MATCH_HISTORY=1\n' >> /etc/dsexpress-cod-bot.env
chmod 600 /etc/dsexpress-cod-bot.env
systemctl start dsexpress.service
systemctl start dsexpress-cod-bot.service
systemctl is-active dsexpress.service
systemctl is-active dsexpress-cod-bot.service
git log -1 --oneline
grep -E '^DS_COD_AUTO_MATCH(_HISTORY)?=' /etc/dsexpress-cod-bot.env
echo "DS EXPRESS V7.3 UPDATE SUCCESSFUL"
