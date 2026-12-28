# DS Express V10.6 — compact phone assignment cards and clearer scan feedback

Requires the V10.5 source update. This is a source-only update; it does not
reset the database, recalculate stock, edit COD amounts, or change assignment
confirmation rules.

## Changes
- Phone scan overlays (office and shipper) show a large green tick for an
  accepted scan and a large red X with the actual error reason for rejection.
  Errors remain until Next scan. The scan radar moves up and down while reading.
  PC numbering, flash when supported, close button and duplicate protection
  remain intact. A staged code is not an assignment or confirmed inbound.
- PP Delivery, PP Clear, Province, Province COD, verification and return
  lists show compact cards on screens up to 768px. Batch summary prioritizes
  date/time, courier/carrier, total and status; tap Orders to open the batch
  and See more for other fields. Parcel cards prioritize shop, location,
  phone, price, COD and status. Unavailable fields are not invented. Existing
  remove/edit actions use accessible icon buttons where present. The original
  forms, selections, confirmation dialogs, and sort links are preserved.
- Verification summary counts active items only (not removed parcels).
  Province COD phone cards display the original price separately from COD;
  the existing COD calculation is unchanged.
- Desktop tables, print columns, report workflow, Khmer and English remain.
  Complex tables that cannot be safely compacted retain their original layout.

## Windows
Stop the local runserver, extract the ZIP, run UPDATE_AND_PUSH_V106.bat
and type PUSH when prompted. Wait for DS EXPRESS V10.6 GIT PUSH SUCCESSFUL.
The installer checks source hashes and backs up changed source before writing.
If it reports a mismatch, send the full error; do not force overwrite.

## Ubuntu
SSH into the server first, then at the Ubuntu shell:
    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v106_ubuntu.sh > /root/update_v106_ubuntu.sh && bash /root/update_v106_ubuntu.sh

Wait for DS EXPRESS V10.6 UPDATE SUCCESSFUL. Refresh the phone browser.
The updater fast-forwards only the scoped source files, checks Django and
pending migrations, collects static files and restarts the active web service.
No database migration is required.

## Verify on actual devices
1. Open each camera scanner via HTTPS. Scan valid, duplicate, wrong-batch and
   unknown parcels. Check tick/X, reason, count and Next scan.
2. Test flash, close, camera-to-photo flow and final submission on iPhone and
   Android. The V10.5 proof rules and confirmation steps stay unchanged.
3. Verify phone and desktop PP, Province, Clear PP, Province COD and Verify
   lists, More/Orders, selection/print, original confirmation and edit/remove
   actions. Test short and long Khmer location and shop names.
4. Check multi-device live review after scanning or removing rows.
5. If a device's camera permission or flash is unsupported, retain the
   existing PC/manual scan method.

Verification: 36 targeted Django tests, four Node test suites (scanner,
retry/queue, rider and compact DOM behavior), Django system/migration checks.
Actual phone layout, physical camera and torch were not verified here because
the browser executable is unavailable. Test these in a staff session before
rolling the update out to all shippers.
