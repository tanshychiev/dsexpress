# DS Express V10.9 — split existing stock into child variants

Requires the V10.8 compatible customer-portal update (parent product groups
and compact customer stock view).

Open Inventory > Product groups, choose the shop, and click "Split into variants"
beside an existing product. Alternatively, use the product's Inventory or Edit
page action. Example: existing Prom available 20; create parent Prom, enter
S with 10 and X with 10, then confirm. The parent total is 20, not 40.

This creates distinct child SKUs and transfers the exact available pieces using
matched negative/positive ADJUSTMENT movements with a shared transfer ID, actor,
timestamp and optional note. It does not record a new receipt, delivery or return.
Historical movement and order link IDs are retained. The original SKU remains
as an unallocated child; zero-only original stock is collapsed in staff view
and hidden in the customer summary, but is retained in the full stock table,
ledger and Excel SKU list. It reappears in the customer summary if old returns
or reserved stock remain. New orders requiring a size must use its child SKU.
Existing generic order imports and aliases continue to recognize the original
SKU, rather than guessing sizes.

Only currently available units can be transferred; reservations are never
automatically reclassified. Partial splits are allowed. Repeating a split on
the remaining source stock can create more variants or transfer into matching
existing variants in the same parent. New children inherit the source location,
but have their own names, SKUs and editable photos. Existing photos are not
copied or shared. Cross-shop destinations, duplicate labels, SKU/name collisions,
stale stock previews, self-transfers, negative/excess quantities, and future-dated
confirmations are rejected atomically.

## Install
Windows: stop local runserver, extract the new ZIP, and run
UPDATE_AND_PUSH_V109.bat. Type PUSH when asked.
The installer verifies V10.8 compatible source, backs up changed files,
runs Django checks and verifies migrations; no schema change is needed.

Ubuntu: connect with SSH, then run:
    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v109_ubuntu.sh > /root/update_v109_ubuntu.sh && bash /root/update_v109_ubuntu.sh

Wait for DS EXPRESS V10.9 UPDATE SUCCESSFUL. Reload the inventory page.
The update itself never splits any live stock: staff must choose quantities and
confirm the transfer. If the installer stops, send the full error; do not reset
or overwrite the database or existing local source changes.

Validation: 66 targeted Django tests passed, including transfer totals,
historical pending reservations and later returns, partial splits, repeat-submit
protection, invalid/stale/cross-seller selections, portal visibility, inventory
ledger and order import tests. Real phone rendering is not verified here.
