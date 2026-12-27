# DS Express V10.1

DS EXPRESS V10.1 — COMPATIBLE SMART SEARCH + DAILY STOCK LEDGER
Built from the supplied dsexpress_2(3).zip (December 27, 2026). Preserves the existing History V4, search-first inventory, Khmer interface, mobile app local files and V9.1 features. The supplied Git snapshot had V9.1 locally installed but not committed; this package includes the verified V9.1 dependencies for the same push. Other local edits (including mobile API) are not staged.

WINDOWS (E:\dsexpress_2)
1. Extract this ZIP into a new folder. Stop local runserver (Ctrl+C).
2. Double-click APPLY_V101.bat. It verifies exact source versions, backs up changed source and rolls back partial writes. No database, media or settings overwrite.
3. Test locally in Windows CMD:
   cd /d E:\dsexpress_2
   venv\Scripts\python.exe manage.py check
   venv\Scripts\python.exe manage.py test inventory.test_ledger_v10 inventory.test_history_v4 inventory.tests orders.tests_bulk_changes orders.tests_sheet provincecod --noinput
   venv\Scripts\python.exe manage.py runserver
4. Stop runserver after checking the interface, double-click PUSH_V101.bat and type PUSH. This stages only listed V10.1 and verified V9.1 source files, checks that local and remote main match and refuses unrelated staged edits.
   Do not use git add . or git reset --hard. If a check stops, send its exact output.

UBUNTU — after Git push succeeds
ssh root@5.223.90.183
cd /var/www/dsexpress
git fetch origin main
git show origin/main:deploy/update_v101_ubuntu.sh > /root/update_v101_ubuntu.sh && bash /root/update_v101_ubuntu.sh

Wait for DS EXPRESS V10.1 UPDATE SUCCESSFUL. The script scopes the incoming paths, checks server state, makes a verified SQLite backup and applies only the existing V9.1 additive accounts migration if pending. V10.1 itself adds no migration. It does not copy the local database, settings, or media. It restarts previously active services. If stopped, send the printed error and backup path; do not reset or delete files.

INVENTORY
Inventory > Stock Ledger. Select 260038 - Jee Neth, then Prom (not VIP Prom). Select beginning and ending dates, click Show ledger, then Export Excel. V4 history remains available with its original filters and Excel button, plus a daily ledger shortcut and product chooser.

Opening = latest confirmation before the first day + subsequent movements before that day.
Ending = opening + stock in - stock out + releases/returns + adjustments + confirmation residual.
Stock out means signed inventory postings (normally reservation), not a second deduction at delivery. Current physical-accounted stock = available + active reserved quantity. Count basis matters when confirming.
The order audit compares current description/quantity with links/reservations and lifetime signed movement net. It is current-state, not a historical reconstruction. Admin repairs require explicit review, an exact unambiguous product/quantity, and no intervening stock count. No bulk automatic historical replay.
The supplied December 27 local database has no seller 260038 or Jee Neth orders, so it cannot establish the cause of the live 77 pcs. Use the live report to verify the actual ledger before adjusting stock.
The shared picker enhances common select fields and known seller/product search controls; custom DS Sheets, mobile camera flows and existing specialized pickers remain in place. Mobile text inputs use at least 16px to avoid automatic focus zoom. User-controlled pinch zoom remains available for accessibility.
