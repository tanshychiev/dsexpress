# DS Express V10.5 — phone camera scanning for office operations

Requires DS Express V10.4, with the same source baseline as the previous update.

## Changes
- Scan PP, Province, Province COD and independent shipper verification:
  Phone camera and PC Scanner open the same existing shared scan draft or
  verification batch. The camera uses the rear camera, full-screen UI, next
  code number, top-right X, centered flash if the device exposes torch, and
  persistent errors with Next scan. Accepted readings are counted only after
  server acknowledgement. Unknown, disallowed and extra verification scans
  remain in the normal review list so staff can remove/correct them; they do
  not count as successful camera readings. Return label aliases are not
  counted twice by phone. Failed network submissions are retained in the
  existing retry queue. Review the exact batch before confirming.
- PP Clear / Scan Inbound: the camera uses the existing batch-specific lookup
  and adds valid parcels to the existing preview. Duplicate, wrong-batch and
  already-confirmed scans are refused. Closing the scanner does not confirm
  inbound. The existing Confirm Scanned Items action remains necessary.
- Add codes to an existing PP/Province/COD/Return batch, and new return batch:
  the phone stages codes in the existing text field; press Add Codes/Preview
  to run the normal server-side review. Counts here are captured codes, not
  completed assignments. Pickup booking, return master history, order search,
  carrier tracking and assisted staff scanning support a single camera read.
  No camera read submits or updates an order automatically.
- Assignment lists and simple detail tables display cards at phone widths
  while retaining all real controls (including select all). Complex tables
  fall back to their existing horizontal scroll rather than dropping data.
- Rider collection, Scan Done, Scan Report, and rider inbound retain their
  V10.4 scan-to-photo workflow and proof rules.
- Khmer/English, existing keyboard/manual scanner retained. No DB migration,
  stock adjustment, COD modification, data reset, photo rewrite or change to
  assignment confirmation business logic.

## Windows
Stop local runserver. Extract the ZIP; run UPDATE_AND_PUSH_V105.bat.
Type PUSH when asked. Wait for DS EXPRESS V10.5 GIT PUSH SUCCESSFUL.
The installer checks source hashes before altering any file and backs up
changed source. If it stops because source differs, send the error; do not force.

## Ubuntu
SSH into the server and stay at the Ubuntu prompt:
    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v105_ubuntu.sh > /root/update_v105_ubuntu.sh && bash /root/update_v105_ubuntu.sh

Wait for DS EXPRESS V10.5 UPDATE SUCCESSFUL, then refresh the phone browser.
The update fast-forwards only the scoped V10.5 files, runs Django checks and
collects static files; no migration or production DB rewrite.

## Test on phones before full rollout
1. Open Scan PP with a staff account on HTTPS. Tap Phone camera. Allow camera
   access. Scan two known parcels, an unknown code and duplicate. Check the
   count, red reason, Next scan, and actual live review list on PC.
2. In Province and Province COD, scan eligible and ineligible parcels.
   Confirm only chosen valid rows using existing confirmation controls.
3. In PP Clear, open Scan Inbound. Scan correct, duplicate and wrong-batch
   parcels. Ensure only valid preview rows are present; no inbound status
   changes until the separate Confirm Scanned Items button.
4. View PP/Province/COD/Return/verification assignment lists on phone and PC.
   Check selection, filters, print, editing, and large table fallbacks.
5. Test camera permission denied, weak internet, retry queue, rear camera
   flash on each actual device. Camera needs HTTPS, browser permission and
   the same Html5Qrcode decoder library/CDN already used by the rider app.
   Unsupported torch is disabled; PC/manual scanning remains available.

Verification: 34 targeted Django tests passed, plus Node tests of the office
camera state machine and live retry queue, including original keyboard scanner.
Actual device scan/torch and final mobile layout have not been verified because
the installed Chromium wrapper points to a missing executable. An additional
Playwright smoke test was attempted but could not launch in this environment.
