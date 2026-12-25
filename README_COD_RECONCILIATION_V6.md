# DS Express V6 — COD transfer reconciliation

## Review in DS Express
Shipper COD Report → Verify bank transfers (staff with permission).
The screen uses finalized PP Clear COD records. It preserves the original
assignment-day/shift grouping, but expects only the ABA USD and ABA KHR
amounts, separately. Cash and expense columns are not bank transfers.
Deadline is 12 hours after the latest Clear COD finalization for the row.
The displayed match is a comparison to a bank notification, not a guarantee
of settlement or proof of payer identity. Existing order, accounting and
Clear COD records are read-only to this module.

### Allocation rules
- One transaction ID and one active allocation per incoming notification.
- Automatic exact amount matches require a unique one-to-one candidate in
  the same currency and eligible time window after assignment. Recognized
  payer matching considers exact name or approved name + masked suffix +
  route alias. An unknown payer can also auto-match if the exact amount is
  unique before the 12-hour deadline, but remains labelled Amount match.
- Known-payer conflicts, multiple exact matches, late unknown payers,
  historical periods before live feed coverage and manual pasted alerts
  need staff review. A recognized payer can match late within seven days.
- Staff may approve multiple partial transfers against one report row
  (sum cannot exceed outstanding amount), and may release an allocation
  with a reason. One transfer covering several report rows is not split
  automatically; review and reconcile separately rather than double-use it.
- If staff reopen or edit the underlying Clear COD, previous allocations
  remain reserved and flag for review. Duplicate conflicting official
  notification IDs and edited notifications are blocked.
- Alerts use exact original currency, Decimal arithmetic, transaction ID
  deduplication and an allowlisted Telegram chat and bank bot/channel
  sender. Manual paste is supported for existing historical messages.
- Telegram API polling health and last trusted alert appear on the page.
  Overdue alerts are sent once per unchanged finalized claim, only for
  assignments within live feed coverage and where the source has delivered
  a trusted notification in the last 24h. Missing notification is not
  proof of non-payment. Regular bank statement review remains necessary.

## Access
Superusers can view and review. For a finance staff account, grant appropriate
Django permissions on reports.CODBankAlert, CODAllocation and CODPayerAlias.
No public or shipper-level page exposes bank notification records.

## Deployment
Apply and push ONLY the package files from Windows. Back up Ubuntu SQLite
before running the new reports migration. No change to existing database
tables is required; migration reports.0001_initial adds reconciliation tables.
Test the dashboard with manual paste and a synthetic transaction before live use.

## Dedicated Telegram worker (Ubuntu)
Create a NEW bot in @BotFather, enable Bot-to-Bot Communication and disable
Group Privacy Mode (or grant group admin access as appropriate). Add it
to the source bank notification group and a separate management alert chat.
Telegram Bot Features: https://core.telegram.org/bots/features#bot-to-bot-communication
Use getUpdates with a dedicated bot (no webhook). It cannot fetch arbitrary
historical group messages; use manual import for old alerts.
Create /etc/dsexpress-cod-bot.env as root-only (0600), not inside the
repository. Use the example in the delivery. Do not send the token in chat.
From /var/www/dsexpress, after adding the bot to the groups, run:
    (set -a; . /etc/dsexpress-cod-bot.env; set +a; venv/bin/python manage.py cod_transfer_bot --discover)
Wait for a real new bank alert and note its chat and authenticated bot/channel
sender ID. Configure the exact source chat and sender IDs and the separate
management group ID. Verify the actual merchant in the official message.
Run one test poll:
    (set -a; . /etc/dsexpress-cod-bot.env; set +a; venv/bin/python manage.py cod_transfer_bot --once)
Inspect the reconciliation page and confirm new notification IDs, amount,
currency, merchant and date. Default DS_COD_AUTO_MATCH=0 keeps review-only
mode until you enable it by setting DS_COD_AUTO_MATCH=1.
Install only the COD observer's service:
    install -m 644 deploy/dsexpress-cod-bot.service /etc/systemd/system/dsexpress-cod-bot.service
    systemctl daemon-reload
    systemctl enable --now dsexpress-cod-bot.service
    systemctl is-active dsexpress-cod-bot.service
    journalctl -u dsexpress-cod-bot.service -n 30 --no-pager
No token is written to source or logs. The worker never initiates payments
or sends anything to the source payment group. API health does not prove
the bank source delivered every message; verify a real new notification.
