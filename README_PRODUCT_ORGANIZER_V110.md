# DS Express V11.0 — visual product organizer and parent-sorted order pickers

Requires DS Express V10.9. No stock recalculation, movement deletion, or order
changes are made during installation.

## Inventory > Product groups
Choose a shop. All, Has parent and No parent tabs show which active SKUs are
grouped and which are still standalone. Search by parent name, child name, size,
or SKU. Parent cards show photos and child labels/SKUs; open a parent to add
existing products, rename variants, move a product, or remove it from the
parent. Group membership and display names do not change stock quantities.
Use Split into variants to transfer physical available units between SKUs
using the existing V10.9 audited transfer workflow. Reserved stock remains
on its original SKU. A parent is a summary, not a second stock holding.
Use Edit name / photo to upload a parent cover photo (optional). If not set,
the first active child photo is shown automatically. A renamed or removed
cover does not modify child photos. Replaced cover files remain in media
storage for recovery; they are not automatically deleted.

## Customer portal
Mobile and desktop parent/standalone cards show image, name and available
quantity by default. See more opens current and reserved totals and sizes.
The existing Excel export, full stock table, and stock history are unchanged.
Search and Expand all still work.

## Orders
DS Sheets, Create Order and Edit Order inventory pickers group children by
parent, with the ungrouped products last. Parent headings are not selectable.
Choose a specific child to keep order quantity and real SKU links accurate.
The Create/Edit picker provides Load more when there are more than 80
matching products. Existing description, strict-stock checks and quantity
selection rules are preserved.

## Installation
Stop Windows runserver. Extract the ZIP and run UPDATE_AND_PUSH_V110.bat
from the extracted directory. It verifies V10.9 source hashes, backs up
changed files, verifies Django, backs up the local SQLite database and applies
only inventory.0003_parent_cover_photo. Type PUSH when prompted.

On Ubuntu, connect with SSH and run:
    cd /var/www/dsexpress
    git fetch origin main
    git show origin/main:deploy/update_v110_ubuntu.sh > /root/update_v110_ubuntu.sh && bash /root/update_v110_ubuntu.sh

The server script checks incoming source paths, saves a SQLite backup and
prior commit, applies the additive cover-photo migration, collects static
files and restarts previously running services. Wait for DS EXPRESS V11.0
UPDATE SUCCESSFUL. Refresh pages. If any source differs or unexpected
migrations exist, stop and send the complete error; never reset live data.

Validation: 70 targeted Django tests passed, including the new organizer,
covers, separate seller stock, both picker APIs, existing splits, order edits,
stock ledger and customer reports. The update does not automatically regroup
existing items or split any live stock.
