# DS Express — Mobile & Live Scan update
Release: 2026-12-23

## What changed

- Retains DS Express's green brand, existing navigation, business logic, forms and print layouts.
- Common responsive styles for internal staff, seller/customer portal, computer portal and shipper pages; mobile assignment previews display as parcel cards, other wide tables can be scrolled.
- Staff Quick actions floating button opens a DS Express bottom sheet on mobile and a dialog on desktop, with PP, Province and Province COD shortcuts.
- Live scan drafts are stored in the database separately per **authenticated staff account AND workflow**.
- Duplicate codes are deduplicated by the existing operations. Existing lookup and status validations remain in place.
- Phone refreshes the review list approximately every 1.6 seconds while visible and connected. The selected shipper, entered remark and previous checkbox choices are kept during live updates.
- Scanner station accepts a USB/Bluetooth keyboard-wedge barcode scanner configured with an Enter suffix. New scans go directly into the shared draft; they do not create a delivery batch or change order statuses by themselves.
- Confirming, clearing or removing from a stale view is rejected when a newer scan arrives. The user must review the updated draft. Province/COD keep unselected codes in the draft after confirming selected orders; PP retains its original confirm-all-eligible behavior.
- Unknown PP and Province codes can now be removed directly from the review list.
- The scanner keeps unsent codes in a browser queue when the server/network fails. Retry explicitly. Do not close the scanner page before the pending queue is empty; pending codes are not persisted locally.

## Install on your existing server

**Back up the current source and production database first.** If possible, test the update in staging with a copy of your database.

The update-only ZIP is designed to be extracted into the existing Django project directory (the directory containing manage.py). It contains only changed/new files. The full-source ZIP contains the active source tree; it intentionally excludes your databases, media uploads, virtualenv, Git history, generated staticfiles, and historical backup folders. Do not overwrite live database, media, environment variables or deployment-specific settings.

1. Stop the application or put it into maintenance mode before deploying.
2. Extract the update ZIP over the existing source. Run from the project root in your normal Python environment:

   ```bash
   python manage.py check
   python manage.py migrate
   python manage.py collectstatic --noinput
   python manage.py test accounts.test_live_scan
   ```

3. Restart your normal Django service (for example `sudo systemctl restart dsexpress` if your service is named dsexpress).
4. On the production HTTPS site, test two independently logged-in sessions using the same staff account and verify a different staff account has an independent list.
5. Review responsive layouts on actual iPhone/Android devices and test with your real barcode scanner before use in live operations.

The migration adds only the new accounts.LiveScanDraft table and its constraint. Your existing session-only scanner drafts are not copied to the new shared lists. Finish or clear old drafts before deploying; scan them again after the update when necessary.

## How to use

1. Log in to DS Express internal on the PC and phone using the **same individual staff account**.
2. On both, open the **same workflow** via Quick actions: Assign PP, Assign Province, or Province COD.
3. On the PC press **PC Scanner**. Keep that dialog open, with its input focused.
4. Scan a parcel with your keyboard-wedge scanner. If the scanner does not submit automatically, configure its Enter/CR suffix or press Send/Enter manually.
5. On the phone, the scan appears in the list. Review the tracking, status, errors, and selection. Choose shipper/carrier, enter remark if needed, then use the existing Save / Save & Complete / Complete Sent action.
6. PC and phone reflect the cleared or remaining shared draft. Switch to another workflow by opening that same page on both devices.
7. If you see a stale-list warning, review the new scans and confirm again.

No new accounts, network ports, WebSocket service, or additional libraries are required. Both devices must be online and able to reach the same deployed DS Express server. Live updates use authenticated short polling, not WebSockets. Different staff accounts are isolated; devices sharing an account intentionally share the draft.

## Verification performed

- Django 6 system check: passed.
- New migration matches model: passed.
- All 162 root templates compile: passed.
- JavaScript syntax checks for new scripts: passed.
- Django automated integration tests: 4 passed (separate sessions and accounts, workflow isolation, duplicates, remove/clear, stale confirmation, PP confirmation, selected Province/COD confirmation, invalid input and CSRF).
- Physical scanner, live deployment and actual browser/device visual tests: not verified in this environment (browser executable could not launch). Use staging and real devices before rollout.

## Update-only files
- accounts/models.py
- accounts/live_scan.py
- accounts/migrations/0004_livescandraft.py
- accounts/test_live_scan.py
- deliverpp/views.py
- provinceops/views.py
- provincecod/views.py
- static/css/mobile_refresh.css
- static/js/mobile_refresh.js
- static/js/live_scan.js
- templates/base.html
- templates/registration/login.html
- templates/customerportal/base.html
- templates/customerportal/computer/base.html
- templates/customerportal/orders.html
- templates/customerportal/seller_report.html
- templates/customerportal/stock.html
- templates/customerportal/tracking.html
- templates/shipdispatch/base.html
- shipdispatch/templates/shipdispatch/base.html
- templates/invoices/detail.html
- templates/deliverpp/create.html
- templates/provinceops/province_create.html
- templates/provincecod/batch_create.html
- templates/includes/live_scan_panel.html
- templates/includes/live_scan_revision.html
- templates/includes/quick_operations.html
