# DS Express V10.2 — shop picker hotfix

Requires the successful V10.1 installation. This is a narrowly scoped UI and
read-only search API fix. It does not change inventory, orders, migrations, or
the database.

- Correct the legacy API response mismatch (items versus results).
- Automatically load the first 40 shops, with paging; find shops by name,
  code, phone, or a pasted combined label. Orders can also find inactive
  historical shops. Creation and stock-entry pickers default to active shops.
- Reject paginated directory requests from nonstaff accounts.
- Preserve original autocomplete behavior, improve retry/paging, and cache-bust
  the shared picker so existing browsers receive the new JS.

Windows: stop local runserver; extract the ZIP, open UPDATE_AND_PUSH_V102.bat,
and type PUSH at its confirmation. Wait for GIT PUSH SUCCESSFUL.
Ubuntu: after SSH login and successful Git push:

    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v102_ubuntu.sh > /root/update_v102_ubuntu.sh && bash /root/update_v102_ubuntu.sh

Wait for UPDATE SUCCESSFUL, then Ctrl+F5 on the Orders page. Click Shop,
search H or a real shop name/code/phone, select a shop and use Search.
