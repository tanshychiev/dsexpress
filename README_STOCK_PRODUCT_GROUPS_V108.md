# DS Express V10.8 — parent product groups and variants

Requires V10.7. Existing stock products stay independent SKUs. A group parent is
a display-only record (no SKU, no quantity and no stock movements). Its Current,
Reserved and Available values sum the active children, including negative balances.
These are summaries, not additional stock. If the same physical stock is already
recorded twice in separate SKUs, grouping does not deduplicate it.

## Use
1. Inventory > Product groups (or Group products). Choose the shop and load items.
2. Create a parent name, or select an existing parent.
3. Search and check existing products. Each suggested variant uses its existing
   variant label, product type or product name. Edit labels if desired (e.g. S, M, XL).
4. Save selected variants. Existing product names, types, SKUs, quantities, photos,
   reservations, links, aliases and movement history are not changed.
5. The Inventory page displays one combined parent and an expandable list of
   its variants. Manage variants lets you move items between parents, rename the
   parent, or detach selected products without adjusting stock.
6. To add a newly received size, create its actual product through Stock In and
   group it afterwards. Select the individual SKU when receiving, ordering,
   confirming or adjusting. A parent is never a sellable/receivable SKU.
7. Group totals and child labels also appear in the seller stock views; order
   and inventory selectors search parent/variant names. Reports/ledger and
   Excel remain per real SKU so stock is not counted twice.
8. Parent groups cannot span shops. Inactive items are not included in live totals.

## Install
Windows: stop local runserver, extract ZIP, run UPDATE_AND_PUSH_V108.bat.
The source installer verifies V10.7 file contents, backs up changed source, then
checks Django and backs up the local SQLite database before applying the additive
inventory migration. Type PUSH to commit/push the scoped files. Do not overwrite
a mismatched installation or force push.

Ubuntu: connect to your server over SSH, then:
    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v108_ubuntu.sh > /root/update_v108_ubuntu.sh && bash /root/update_v108_ubuntu.sh

The server update verifies the incoming file scope, takes source recovery
information and a checked database backup, stops running DS web/COD bot services,
fast-forwards the source, applies the verified migration, collects static files
and restarts only services that were running. If it stops, send the full output;
do not reset the source, database or unrelated changes manually.

This is an additive database migration. No historical movement or stock count
is rewritten. Grouping is opt-in; all existing SKUs remain standalone until
you explicitly select them. A parent total is the sum of real, distinct child
stock balances, not a separate stock item.

## V10.8 compatible installer / customer portal refresh
- Mobile and computer seller inventory use the same compact parent/variant list,
  with current, reserved and available aligned in columns. Expand/collapse and
  search keep a matching parent's full set of variants and its full total.
- The mobile warehouse summary counts each SKU once; computer search and Excel
  export use the same filtered real SKUs. Excel includes a separate parent
  summaries sheet, not extra stock rows. Hidden inventory cannot be exported.
- The original stock table remains accessible on the computer portal, including
  sorting, print and PDF. Parent summary cards are not repeated in the printed
  stock table.
- The compatible Windows installer applies two narrow display-label edits to a
  locally modified picker file only when the corresponding expressions match
  uniquely. If not, it preserves the custom picker intact (its original labels
  may remain, but parent/SKU search and the portal continue to work). It updates
  the picker cache version only when the relevant script tag is identifiable.
  Unrecognized changes to all other files still stop the installation before
  writing anything. The installer excludes preserved files from its Git staging.
