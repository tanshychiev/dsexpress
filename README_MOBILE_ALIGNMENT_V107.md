# DS Express V10.7 — compact aligned phone assignment cards

Requires DS Express V10.6. This update is for mobile assignment presentation
only. It does not modify inventory, orders, COD amounts, or database schema.

## Changes
- PP Delivery, Clear PP, Province, Province COD, Return and Verification lists
  use a common two-row summary for ordinary batch cards:
  name / date and time / total / selection (where available), then
  status / See more / Orders. The status and selection remain functional.
- Parcel details use the same compact grid: seller, location, status;
  phone, COD, See more. Price, tracking, reason, recipient and secondary
  edit/remove or print controls are available under See more. Scan review,
  clear/tick and verification controls plus relevant tracking are kept visible
  in operational lists; these may need an additional short row. Error rows
  remain readable and can expand. Long values wrap or expand instead of
  forcing a horizontal scroll.
- Clear PP prioritizes the actual clear state in its summary, with batch
  status under See more. The independent verification detail keeps its
  original photo link accessible under its own details.
- Old stacked card CSS no longer competes with enhanced compact cards.
  A malformed individual row no longer forces all valid rows into the tall
  layout. Actual spanning rows retain the older safe layout. New asset names
  and version parameters refresh the UI after static collection.
- Desktop/print keep the original table contents. Original selection inputs,
  forms, and confirmation behavior are preserved. The Orders button opens
  the same original batch URL. Quick actions reduces to a small + button.

## Update
1. Windows: stop local runserver, extract ZIP, run UPDATE_AND_PUSH_V107.bat.
   Type PUSH when prompted. Wait for DS EXPRESS V10.7 GIT PUSH SUCCESSFUL.
   The installer verifies V10.6 source hashes and backs up changed files.
   If it stops due to a mismatch, send the error; do not overwrite manually.
2. Ubuntu: connect via SSH, then run:
       cd /var/www/dsexpress
       git fetch origin main
       git show origin/main:deploy/update_v107_ubuntu.sh > /root/update_v107_ubuntu.sh && bash /root/update_v107_ubuntu.sh
   Wait for DS EXPRESS V10.7 UPDATE SUCCESSFUL. Reload Safari on the phone
   (close and reopen the tab if it was left open on an older page).
3. Check normal pending and cancelled assignments, long Khmer names and
   addresses, More, Orders, select all, edit/remove confirmations, and
   clearing/checking from a phone. Compare desktop and print. No migrations
   required and no stock changes.

Validation: 38 targeted Django tests and four JavaScript test suites passed,
including real server-rendered header/row matching in PP list and edit/detail
and simulated compact DOM expansion/selection/navigation/scan behavior.
Django system and migration checks passed. The actual iPhone rendering has
not been visually verified here because the browser executable is unavailable.
