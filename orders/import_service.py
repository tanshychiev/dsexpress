"""Shared order import validation and persistence for Excel and DS Sheets."""
import re
from django.utils import timezone
from .models import AuditLog, ImportBatch, Order, OrderActivity
from .pricing import apply_pricing
from .audit import add_audit_log
from .activity import add_order_activity

def _parse_mixed_description(desc: str, excel_qty: int):
    """
    Supported:
    - matimum x2 + Enmum x1
    - matimum*2, Enmum*1
    - 260001-ITE-001 x2 + 260001-ITE-002 x1
    - single product name, qty from Excel quantity column
    """
    raw = (desc or "").strip()

    if not raw:
        return []

    normalized = (
        raw.replace("＋", "+")
        .replace("，", ",")
        .replace("；", ";")
        .replace("\n", "+")
        .replace(";", "+")
        .replace(",", "+")
    )

    parts = [p.strip() for p in normalized.split("+") if p.strip()]
    items = []

    for part in parts:
        name = part.strip()
        qty = 1

        # name x2 / name *2 / name ×2
        m = re.match(r"^(?P<name>.+?)\s*(?:x|X|×|\*)\s*(?P<qty>\d+)$", part)
        if m:
            name = m.group("name").strip()
            qty = int(m.group("qty"))
        else:
            # 2x name / 2 * name
            m = re.match(r"^(?P<qty>\d+)\s*(?:x|X|×|\*)\s*(?P<name>.+)$", part)
            if m:
                name = m.group("name").strip()
                qty = int(m.group("qty"))

        if name:
            items.append(
                {
                    "text": name,
                    "qty": max(int(qty or 1), 1),
                }
            )

    # Single product without x qty should use Excel quantity column.
    if len(items) == 1 and items[0]["qty"] == 1 and excel_qty > 1:
        items[0]["qty"] = excel_qty

    return items

def _inventory_check_and_prepare_items(
    *,
    seller,
    product_desc: str,
    excel_qty: int,
    strict_stock_used: dict,
    read_only=False,
):
    """
    Return:
    ok, error, stock_items_data, final_qty

    stock_items_data example:
    [
        {"product_id": 1, "qty": 2, "name": "matimum"},
        {"product_id": 2, "qty": 1, "name": "Enmum"},
    ]
    """
    try:
        from inventory.models import InventorySellerSetting
        from inventory.services import (
            current_available_qty,
            get_seller_inventory_setting,
            match_product,
        )
    except Exception:
        return True, "", [], excel_qty

    setting = (InventorySellerSetting.objects.filter(seller=seller).first()
               or InventorySellerSetting(seller=seller)) if read_only else get_seller_inventory_setting(seller)

    parsed_items = _parse_mixed_description(product_desc, excel_qty)
    final_qty = sum(int(x["qty"] or 0) for x in parsed_items) or excel_qty

    if setting.stock_mode == InventorySellerSetting.NO_STOCK:
        return True, "", [], final_qty

    matched_items = []
    unmatched_names = []
    stock_errors = []
    row_used = {}

    for item in parsed_items:
        product = match_product(seller, item["text"], allow_single_fallback=False)
        item_qty = int(item["qty"] or 1)

        if not product:
            unmatched_names.append(item["text"])
            continue

        available_qty = current_available_qty(product)
        already_used_qty = int(strict_stock_used.get(product.id, 0) or 0)
        already_used_qty += row_used.get(product.id, 0)
        remaining_qty = available_qty - already_used_qty
        row_used[product.id] = row_used.get(product.id, 0) + item_qty

        if setting.stock_mode == InventorySellerSetting.STRICT:
            if remaining_qty < item_qty:
                stock_errors.append(
                    f"{product.name}: need {item_qty}, available {remaining_qty} "
                    f"(current {available_qty}, already used in this import {already_used_qty})"
                )

        matched_items.append(
            {
                "product_id": product.id,
                "qty": item_qty,
                "name": product.name,
            }
        )

    if setting.stock_mode == InventorySellerSetting.STRICT:
        if unmatched_names:
            return (
                False,
                (
                    "Strict stock shop: Product not recognized: "
                    + ", ".join(unmatched_names)
                    + ". Please use correct inventory code/SKU, product name, or alias."
                ),
                [],
                final_qty,
            )

        if stock_errors:
            return (
                False,
                "Strict stock shop: Not enough stock. " + " | ".join(stock_errors),
                [],
                final_qty,
            )

        for item in matched_items:
            product_id = item["product_id"]
            strict_stock_used[product_id] = (
                int(strict_stock_used.get(product_id, 0) or 0)
                + int(item["qty"] or 0)
            )

        return True, "", matched_items, final_qty

    # OPTIONAL shop:
    # If all items are recognized, deduct them separately.
    # If some item cannot be recognized, import still works but does not auto deduct mixed stock.
    if unmatched_names:
        return True, "", [], final_qty

    return True, "", matched_items, final_qty



def create_import_batch(*, prepared_rows, filename, user, make_tracking_no, source="Excel", fail_on_stock_error=True):
    """Caller must wrap validation and persistence in a transaction."""
    success_count = 0
    batch = ImportBatch.objects.create(filename=filename)

    for idx, item in enumerate(prepared_rows, start=2):
        o = Order.objects.create(
            tracking_no=f"TEMP-{timezone.now().timestamp()}-{idx}",
            seller=item["seller"],
            seller_code=item["seller"].code or "",
            seller_name=item["seller_name"],
            seller_order_code=item["seller_order_code"],
            product_desc=item["product_desc"],
            quantity=item["quantity"],
            cod=item["cod"],
            delivery_fee=item["delivery_fee"],
            additional_fee=item["additional_fee"],
            price=item["price"],
            receiver_name=item["receiver_name"],
            receiver_phone=item["receiver_phone"],
            receiver_address=item["receiver_address"],
            remark=item["remark"],
            import_batch=batch,
            status=Order.STATUS_CREATED,
        )

        apply_pricing(o)

        o.tracking_no = make_tracking_no()
        o.save()

        try:
            from inventory.services import (
                auto_link_order_stock,
                set_order_stock_items,
                set_order_stock,
            )

            if item.get("skip_stock_selection"):
                set_order_stock(
                    order=o, product=None, qty=o.quantity,
                    raw_text=o.product_desc or "", actor=user,
                    note="DS Sheets: description skipped; no product stock reserved",
                )
            elif item.get("stock_items_data"):
                set_order_stock_items(
                    order=o,
                    items_data=item["stock_items_data"],
                    actor=user,
                )
            else:
                auto_link_order_stock(
                    o,
                    actor=user,
                )

        except Exception:
            if fail_on_stock_error:
                raise

        add_order_activity(
            order=o, action=OrderActivity.ACTION_CREATE,
            user=user, new_status=o.status,
            note=f"Created via {source} import: {filename} (batch #{batch.pk})",
        )
        add_audit_log(
            module=AuditLog.MODULE_ORDER, obj=o,
            action=AuditLog.ACTION_CREATE, user=user,
            note=f"Created via {source} import: {filename} (batch #{batch.pk})",
        )
        success_count += 1

    add_audit_log(
        module=AuditLog.MODULE_IMPORT,
        obj=batch,
        action=AuditLog.ACTION_IMPORT,
        user=user,
        note=f"Imported {success_count} order(s) from {filename}",
    )
    return batch, success_count
