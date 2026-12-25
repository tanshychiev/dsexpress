# DS Express – Inventory History V4 (25 December 2026)

## Search-first flow
- Inventory: choose a shop or type a product/SKU/shop keyword. No inventory is shown until staff search. Results are paginated (50 products).
- History: search by product name, SKU, shop or shelf location. Select the exact stock item from suggestions or the matching inventory cards. History is not loaded for all stock by default. For an order-specific audit, search its tracking number (at least three characters) or follow the order timeline from a movement.
- Date presets: all dates, today, last 7 days, last 30 days or custom local calendar dates. Filter by movement group/type, quantity effect, staff and notes. Filter selection persists across pages and Excel downloads.
- Each selected product shows opening and closing available quantity for the entire selected period, current available and reserved amounts, and available quantity after each event. Those balances include underlying movements even if they are hidden by a movement filter.
- Stock receipts, increases, decreases, net available movements, delivery confirmations and historical issue events are shown separately. Clicking a receipt or tracking reference opens the original receipt or order timeline. Details retain the original notes and staff.
- Excel exports all matching movement records, not just the current page, with a summary and product ledger when applicable. Text is saved literally rather than as Excel formulas.
- English and Khmer labels and mobile-friendly history cards.

## Stock accounting
This update does not change the existing deduction or reservation logic. Preparing/reserving an order deducts available quantity immediately. Delivery confirmation records a zero-quantity event because the deduction has already happened. A released reservation or good return adds back available stock; damaged returns do not. Stock confirmations use the existing saved snapshot as an available-balance anchor. The reconstructed historical balance is based on records currently stored in the system, not a new physical stock count. Exceptions are past event records, not necessarily open issues.

## Update
Extract all files outside the project, stop the DS Express server and run UPDATE_DS_EXPRESS.bat. The cumulative package also contains previous mobile/live-scan/Khmer and Shipper V2/V3 updates. Existing database, media, settings and virtual environment are preserved; stock history requires no new database migration. The installer backs up source and SQLite data before applying changes. Later custom edits to included files are backed up, not automatically merged.
