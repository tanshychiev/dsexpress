# DS Express V7.2 – smart COD matching / missing-payment queue

Requires DS Express V6 (production base commit 0b8cdf6) or V7/V7.1. No model or migration changes.

## Matching order

1. Same currency, exact outstanding amount and a unique recognized payer (name or staff-approved alias). A second unidentified payment of the same amount cannot block the uniquely identified one. Duplicate/conflicting identities or multiple receipts remain for review.
2. Unique exact total of two or more on-time receipts from the same known payer, only when no other outstanding report can use those components (bounded to 12 candidates; ambiguous sums stay for staff).
3. Unknown/family account: only an exact same-currency amount, within the assignment-to-finalization-plus-12-hour window, with one eligible unallocated payment and one outstanding report; an unresolved known-payer candidate blocks amount-only guessing.
4. Two different transfers can form an exact combined amount (e.g. USD 108.63 + 66.00 = 174.63), even with different payer names, if both are within the payment window, at most 60 minutes apart, and the pair and components are unique across outstanding settlements. Exact single receipts and recognized splits have priority; conflicting identities, alternative pairs, excessive search size and other direct uses are blocked. Amount-only combined matching does not independently establish the payer's identity. The bank alerts, not rider screenshots, are the evidence.
5. Overpayment: associate one known-payer receipt or two close known-payer receipts totaling more than the outstanding amount only when uniquely attributable to one eligible settlement and no alternative exact candidate competes. Keep the actual total and overpaid excess separately in the exception queue. Anonymous different-amount deposits cannot be safely attributed automatically; an authorized reviewer may explicitly record confirmed excess. Extra receipts after a report already balances remain unallocated for review rather than being assumed to be overpayments.

One receipt can have only one active allocation. Previously released transfers/rows remain for manual review. Both the reconciliation record and receipt are preserved, including the reason and source. Original Clear COD, inventory, orders, cash, expenses, and bank transactions are unchanged. An alert match is not independent bank-statement confirmation. Auto matching scans the last 30 days. Late unknown-payer deposits, ambiguous amounts, unsupported/conflicting messages and older reports still require review. Recognized payers may match up to the existing seven-day late review window if unique.

Live positive receipt matching is not blocked by the report's assignment occurring before the bot started. Lack of live coverage still prevents automatic missing-payment Telegram notifications for that earlier period; the screen flags the coverage gap. Missing means no matching evidence after 12 hours, not proof that money was not transferred.

## Server activation

After the V7.2 source is deployed, the service is stopped/restarted, and code checks pass, edit the existing root-only `/etc/dsexpress-cod-bot.env` without displaying its token:

* `DS_COD_AUTO_MATCH=1`: continuously match eligible official alerts (including those already received).
* `DS_COD_AUTO_MATCH_HISTORY=1`: owner-authorized matching from the previously imported original history. This also includes later staff imports with an attributed importer. Only paste genuine exported notifications; history remains labeled as imported, not upgraded to authenticated live evidence. Set this to 0 when importing incomplete/multiple archive batches, then to 1 after the full archive has been imported. Unattributed manual evidence is not auto-matched. Conflicting staff-imported IDs are blocked.

Do not publish this configuration file or the token. Restart `dsexpress-cod-bot.service` after changing settings. The worker matches automatically after each poll, including when no new message is returned, so later finalized Clear COD can be picked up automatically. Review `journalctl -u dsexpress-cod-bot.service -n 25 --no-pager` (no payment text or token).

The default COD reconciliation screen shows only overdue missing amounts, overpayments and unresolved matching/bank/settlement errors. Successful matches, normal waiting rows, full totals, historical import and other audit details are inside the closed Payment details disclosure. Tap a row to see expected/allocated evidence. Full currency totals reflect the selected dates and shipper. The page is not a bank statement. For Telegram alerts, use only a confirmed separate management/private chat ID in `DS_COD_ALERT_CHAT`; blank means no outgoing alerts.
