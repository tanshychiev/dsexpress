# DS Express V7.3 – assignment-time COD reconciliation

Cumulative source update for V6 through V7.2; no database schema changes.

## Payment timing

* Use the actual bank notification payment timestamp, including the original date/time of imported history. It is independent of installation date, Telegram bot activation, alert receipt/import date and Clear COD save time.
* An eligible on-time transfer is **at or after original assignment** and **at or before Clear COD finalization + 12 hours**. Never allocate a receipt made before assignment, even manually. Within a same-rider/day/shift/currency grouped report, the earliest contributing assignment is the start, and the last contributing finalization sets the deadline.
* On-time exact known payer, unique recognized splits, unique exact unknown/family payer, unique two-transfer combined totals and clearly attributable overpayments have priority. USD and KHR stay separate. No payment ID can be reused.
* Late fallback (existing seven-day review limit): only a unique exact recognized payer may be auto-matched after the on-time phases, and only if not competing with another on-time or newer unfinalized assignment. Anonymous late payments, late partial amounts and late excess amounts are not guessed. Exact explicitly verified late evidence can still be manually reviewed. Late different-amount receipts are no longer suggested as overpayment candidates against old reports.
* Existing active, manual, conflicting and released allocations retain their audit history. The update does not forcibly unmatch earlier allocations or modify Clear COD balances, orders, inventory, bank records or cash.

## Dashboard

The default view shows missing payments after 12 hours, genuine matching errors and overpayment exceptions. A separate collapsed **History unavailable** section shows overdue reports without a candidate whose assignment predates confirmed live feed coverage; their amounts remain visible in historical and full totals but are not labeled missing merely because the bot had not started. Import original historical notifications from the **Import existing bank alerts** panel. The date/time of assignment, finalization and deadline are now displayed for each detail row. Matched and normally waiting rows stay under Payment details. A transfer notification is not independent bank-statement confirmation, and an unmatched transfer is not proof of non-payment; investigate feed gaps.

The bot cannot automatically recover chat history from before it joined. Export the bank-notification group from Telegram Desktop as JSON and use the included offline helper to copy original notifications into the historical import form. Import all relevant batches before enabling historical amount-only auto matching. Imported evidence stays labeled historical, and ambiguous matches stay for review. Importing a receipt does not assert complete historical coverage: without a match, pre-live accounts remain in History unavailable until reviewed. Prior date ranges and older records remain available for manual review. The worker automatically revisits the last 30 days, including payments made before the bot started or software was deployed.

## Server activation

Use the included Windows source installer and selected-file Git push script. On the Ubuntu server in SSH, run:

    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_cod_v73_ubuntu.sh > /root/update_cod_v73_ubuntu.sh && bash /root/update_cod_v73_ubuntu.sh

The server script checks the target version, refuses other incoming files, preserves unrelated local configuration and customer portal changes, backs up SQLite and private bot settings, then fast-forwards main, checks Django, enables the existing worker settings, and starts both services. Existing archive matching is enabled per the owner's request. For an incomplete new historical export, temporarily disable DS_COD_AUTO_MATCH_HISTORY before importing multiple batches and enable it again once complete. Do not print or commit the root-only bot environment file.

The worker uses:
- DS_COD_AUTO_MATCH=1
- DS_COD_AUTO_MATCH_HISTORY=1

If any deployment step stops, read the error and the backup path. Do not run git reset --hard. Confirm both services are active and read the worker's latest logs (never display the token). A fresh page should show the new assignment-time description and the history section when needed. This code does not create replacement payment evidence; it cannot match a missing original notification.

## Verification

41 focused automated reconciliation tests passed, covering pre-finalization and pre-bot historical receipts, pre-assignment rejection, newer report priority, older wrong-amount suggestions, late exact fallback, missing-history separation, exact combined amounts, overpayment, source trust, permissions, duplicate IDs, and unchanged Clear COD. Django checks and migration drift checks passed. Production records and service activation must be verified on the server after deployment.
