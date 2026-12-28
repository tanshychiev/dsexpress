# DS Express V10.3 — faster shipper scanning and proof photos

Requires V10.2 (shop picker fix). Does not migrate or rewrite the database,
inventory, COD data, orders, credentials, settings or existing media.

- Scan Deliver, Scan Done and Scan to Inbound: successful scan shows the
  success tick, releases the barcode scanner and automatically opens a rear
  camera proof screen. The top shows tracking, address, phone and COD.
- Capture, preview, retake, and explicitly confirm. No order is saved by
  merely scanning or taking a photo. COD deliveries still need actual
  payment entered, and normal reasons and staff override rules remain.
- Scan & Report Problem: assigned parcels use their assignment photo and
  do not request a new photo. Unassigned parcels MUST have a photo and
  reason (or voice); a scanned available parcel opens the camera automatically.
  A previously saved report photo is not requested again.
- Resize JPEG photo proof on-device to at most 1600 pixels, targeting 400 KB
  when possible; avoid sending the original multi-megabyte native photo
  when the browser supports conversion. The server still validates every
  image before accepting it. Unsupported formats retain the old upload path.
- Collection/delivery/inbound scans continue on the same page after the
  server confirms success. Closing the scanner refreshes the saved list.
  The first parcel creates the batch and subsequent scans use that batch.
  A failed upload permits retry, but does not increment the saved count.
- Khmer and English controls, camera permissions fallback, no forced zoom.
  Pickup uploads are compressed too; office verification scans do not request
  photos, and staff corrections retain their existing proof-reuse rule.

## Update on Windows
1. Stop local runserver. Extract the ZIP.
2. Run UPDATE_AND_PUSH_V103.bat. The installer verifies every replaced
   file against the V10.2 baseline, backs up source, and runs Django checks.
3. Type PUSH when prompted. Wait for GIT PUSH SUCCESSFUL. If a file differs,
   stop and send the exact message rather than forcing the update.

## Update on Ubuntu
Stay inside SSH, not Windows Command Prompt:

    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v103_ubuntu.sh > /root/update_v103_ubuntu.sh && bash /root/update_v103_ubuntu.sh

Wait for DS EXPRESS V10.3 UPDATE SUCCESSFUL. The deploy script checks incoming
paths and local changes, backs up source recovery information, fast-forwards,
runs Django checks and migration consistency checks, collects static assets,
and restarts the active DS service. No migrations are applied.

## Smoke test on a real phone
- Use a test parcel. Scan Deliver -> success tick -> camera -> capture ->
  preview -> confirm. Verify the saved count increments only once and the
  scanner opens for the next parcel without reloading the entire list.
- Use assigned Scan Report: verify no camera/photo input, enter a reason.
- Use an unassigned test parcel: verify camera opens; no report without
  photo and reason; confirm only after capture.
- Scan Done with COD: verify actual payment still required; try non-COD
  and inbound. Confirm actual records in the normal office verification flow.
- Deny camera access, ensure the native photo picker still works.
- Simulate slow connection: progress should display, no double submission.

Automated Django: 19 targeted shipper tests passed, including new regression
tests. Five unrelated legacy tests fail identically on V10.2 (old Telegram
mock assumptions and collection-window assumptions). Real iPhone camera
permission, physical barcode scanning and live upload latency must be tested
on the deployed system; they were not verified in this environment.
