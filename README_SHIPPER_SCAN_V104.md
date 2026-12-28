# DS Express V10.4 — scan counter, exact errors and camera flash

Requires DS Express V10.3.

## Changes

- Barcode scanning: PC 1, PC 2, PC 3, ... in the top-left; X in the
  top-right; centered camera frame; flash button centered below the camera.
  The number is the next parcel to save in this scan session. Only successful,
  distinct saves increment it, and a rejected scan leaves the number unchanged.
- A failed scan shows a persistent red cross, tracking number and actual
  rejection reason. Tap Next scan to keep scanning. No timed auto-dismiss.
  Reasons include already scanned by you, another shipper's active assignment
  (with the shipper's display name), previous collection still open when trying
  to start a new one, closed/expired collection, and the existing server errors.
  No other rider's customer details or photo are exposed. Existing valid
  collections can still accept additional parcels; the update does not force
  a rider to close an otherwise valid current collection.
- On the photo screen, the same PC number is top-left, and the top-right X,
  tracking, location, phone and COD are retained. The normal camera screen
  has no gallery/select-image button. Flash toggles the actual rear-camera
  torch when exposed by the phone/browser. The photo is captured while the
  torch is on. A device-camera fallback is shown only if the live camera or
  capture fails; a device may offer its native picker in that emergency.
- The photo still requires a confirmation tap; capture alone cannot save.
  The V10.3 upload compression, COD-entry requirements, and post-save scan
  continuation stay unchanged. After a rejected photo submission, the rider
  can retry without losing the photo, or choose Next scan.
- Scan Report: assigned parcels still use their existing proof without
  requesting a new photo; available unassigned parcels still require proof.
  A previously saved report may be opened through the support case.
- Khmer and English UI. No DB migrations, stock corrections, COD changes,
  stored proof changes or production data rewrite.

## Windows install

Stop local runserver, extract this ZIP, and open UPDATE_AND_PUSH_V104.bat.
Type PUSH when prompted. Wait for DS EXPRESS V10.4 GIT PUSH SUCCESSFUL.
If any file differs from the verified V10.3 baseline, installation stops
before changing source. Send the exact error rather than forcing it.

## Ubuntu server

Connect via SSH, then stay in the Ubuntu prompt and run:

    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v104_ubuntu.sh > /root/update_v104_ubuntu.sh && bash /root/update_v104_ubuntu.sh

Wait for DS EXPRESS V10.4 UPDATE SUCCESSFUL. Close and reopen the shipper app,
or refresh to obtain the cache-busted JS/CSS. The deploy script guards against
unrelated incoming or local source changes, verifies Django and migrations,
collects static files and restarts the active web service.

## Phone acceptance tests

1. Start Scan Deliver: PC 1 at left, X at right and flash below. Successful
   scan opens photo PC 1; after explicit save the next starts at PC 2.
2. Scan already collected parcel, another rider's active parcel, and a
   fresh parcel while explicitly trying to start a new collection with the
   previous one open. Confirm the correct red reason, unchanged PC number,
   and Next scan. Correct the previous collection if it is still open.
3. Enable actual camera flash, take a photo, review and submit. Check that
   the image was illuminated. Flash is unavailable on browsers/devices
   that do not expose camera torch; never shows a fake flash.
4. Test assigned reports (no new photo), unassigned reports (photo required),
   Done (actual COD if required), Inbound and denied camera permission.

Verification: 26 targeted Django tests and simulated JavaScript tests of
PC numbering, error hold/Next, count de-duplication and torch/lit capture
passed. Physical iPhone torch and scanning require a real-device smoke test;
the tests do not assert physical hardware compatibility.
