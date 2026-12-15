from __future__ import annotations

import json
import re
from typing import Optional

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from masterdata.models import Seller

from .models import (
    InventorySellerSetting,
    OrderStockItem,
    OrderStockLink,
    StockAlias,
    StockMovement,
    StockProduct,
    StockSnapshot,
)


DONE_STOCK_STATUSES = {
    "DELIVERED",
    "DONE",
}

CLOSED_STOCK_STATUSES = {
    "DELIVERED",
    "DONE",
    "RETURNED",
    "VOID",
    "CANCELLED",
    "CANCELED",
}


def order_stock_is_done(order) -> bool:
    return str(getattr(order, "status", "") or "").upper() in DONE_STOCK_STATUSES


def order_stock_is_closed(order) -> bool:
    return str(getattr(order, "status", "") or "").upper() in CLOSED_STOCK_STATUSES


def normalize_text(text: str | None) -> str:
    return " ".join((text or "").strip().lower().split())


def get_seller_inventory_setting(seller: Seller) -> InventorySellerSetting:
    setting, _ = InventorySellerSetting.objects.get_or_create(seller=seller)
    return setting


def current_available_qty(product: StockProduct) -> int:
    """
    Current available stock.

    Formula:
    last confirmed qty
    + all stock movements after last confirm date

    If no confirmed stock yet:
    all movements from beginning.
    """
    last_snapshot = (
        StockSnapshot.objects
        .filter(product=product)
        .order_by("-confirmed_at", "-id")
        .first()
    )

    qs = StockMovement.objects.filter(product=product)
    base_qty = 0

    if last_snapshot:
        base_qty = int(last_snapshot.confirmed_qty or 0)
        qs = qs.filter(created_at__gt=last_snapshot.confirmed_at)

    movement_total = qs.aggregate(total=Sum("qty_delta"))["total"] or 0

    return int(base_qty) + int(movement_total)


def reserved_qty(product: StockProduct) -> int:
    """
    Qty currently reserved by active/pending orders only.

    IMPORTANT:
    Delivered / Done / Returned / Void / Cancelled / Deleted orders
    must not show in reserved display.
    """
    link_reserved = (
        OrderStockLink.objects
        .filter(
            product=product,
            reserved_qty__gt=0,
            order__is_deleted=False,
        )
        .exclude(order__status__in=CLOSED_STOCK_STATUSES)
        .aggregate(total=Sum("reserved_qty"))
        .get("total")
        or 0
    )

    item_reserved = (
        OrderStockItem.objects
        .filter(
            product=product,
            reserved_qty__gt=0,
            order__is_deleted=False,
        )
        .exclude(order__status__in=CLOSED_STOCK_STATUSES)
        .aggregate(total=Sum("reserved_qty"))
        .get("total")
        or 0
    )

    return int(link_reserved) + int(item_reserved)


def last_confirmed(product: StockProduct):
    return (
        StockSnapshot.objects
        .filter(product=product)
        .order_by("-confirmed_at", "-id")
        .first()
    )


def get_seller_current_stock(seller: Seller):
    """
    Safe data for seller portal.
    Seller can see current stock only, not internal history.
    """
    rows = []

    products = (
        StockProduct.objects
        .filter(seller=seller, is_active=True)
        .order_by("name")
    )

    for product in products:
        available = current_available_qty(product)
        reserved = reserved_qty(product)
        snapshot = last_confirmed(product)

        rows.append(
            {
                "product": product,
                "product_id": product.id,
                "photo_url": product.photo.url if product.photo else "",
                "name": product.name,
                "sku": product.sku,
                "product_type": product.product_type,
                "location": product.location,
                "current_qty": available + reserved,
                "reserved_qty": reserved,
                "available_qty": available,
                "last_confirmed_at": snapshot.confirmed_at if snapshot else None,
            }
        )

    return rows


def match_product(seller: Seller, raw_text: str | None, *, allow_single_fallback=True) -> Optional[StockProduct]:
    """
    Match order product text to stock product.

    Match rule:
    1. SKU exact
    2. Alias exact
    3. Product name exact
    4. Product type exact, only if seller has one product in that type
    5. If seller has only one stock product, choose it
    """
    raw = (raw_text or "").strip()

    if not raw:
        return None

    raw_norm = normalize_text(raw)

    product = (
        StockProduct.objects
        .filter(seller=seller, is_active=True, sku__iexact=raw)
        .first()
    )
    if product:
        return product

    alias = (
        StockAlias.objects
        .select_related("product")
        .filter(seller=seller, alias_text__iexact=raw)
        .first()
    )
    if alias and alias.product and alias.product.is_active:
        return alias.product

    exact_name_products = list(
        StockProduct.objects
        .filter(seller=seller, is_active=True, name__iexact=raw)
        [:2]
    )
    if len(exact_name_products) == 1:
        return exact_name_products[0]

    exact_type_products = list(
        StockProduct.objects
        .filter(seller=seller, is_active=True, product_type__iexact=raw)
        [:2]
    )
    if len(exact_type_products) == 1:
        return exact_type_products[0]

    all_products = list(
        StockProduct.objects
        .filter(seller=seller, is_active=True)
        .order_by("name")
    )

    name_matches = [
        p for p in all_products
        if normalize_text(p.name) == raw_norm
    ]
    if len(name_matches) == 1:
        return name_matches[0]

    type_matches = [
        p for p in all_products
        if normalize_text(p.product_type) == raw_norm
    ]
    if len(type_matches) == 1:
        return type_matches[0]

    if allow_single_fallback and len(all_products) == 1:
        return all_products[0]

    return None


def create_movement(
    *,
    seller: Seller,
    product: StockProduct | None,
    movement_type: str,
    qty_delta: int,
    order=None,
    actor=None,
    note: str = "",
) -> StockMovement:
    return StockMovement.objects.create(
        seller=seller,
        product=product,
        order=order,
        movement_type=movement_type,
        qty_delta=int(qty_delta or 0),
        created_by=actor,
        note=note or "",
    )


def add_stock_in(
    *,
    product: StockProduct,
    qty: int,
    actor=None,
    note: str = "",
) -> StockMovement:
    qty = int(qty or 0)

    if qty <= 0:
        raise ValueError("Stock in quantity must be greater than 0.")

    return create_movement(
        seller=product.seller,
        product=product,
        movement_type=StockMovement.STOCK_IN,
        qty_delta=qty,
        actor=actor,
        note=note or "Stock in",
    )


def adjust_stock(
    *,
    product: StockProduct,
    real_qty: int | None = None,
    diff_qty: int | None = None,
    actor=None,
    note: str = "",
):
    """
    Staff can fix wrong stock.

    Use one of:
    - real_qty = physical count
    - diff_qty = add/minus difference
    """
    if real_qty is None and diff_qty is None:
        raise ValueError("Please enter real qty or diff qty.")

    if diff_qty is None:
        diff_qty = int(real_qty) - current_available_qty(product)

    diff_qty = int(diff_qty or 0)

    if diff_qty == 0:
        return None

    return create_movement(
        seller=product.seller,
        product=product,
        movement_type=StockMovement.ADJUSTMENT,
        qty_delta=diff_qty,
        actor=actor,
        note=note or "Stock adjustment",
    )


def confirm_stock(
    *,
    product: StockProduct,
    real_qty: int,
    actor=None,
    note: str = "",
) -> StockSnapshot:
    """
    Confirm today stock is correct.

    If system stock and real stock are different:
    - create adjustment first
    - then save snapshot
    """
    real_qty = int(real_qty or 0)

    with transaction.atomic():
        current_qty = current_available_qty(product)
        diff = real_qty - current_qty

        if diff != 0:
            adjust_stock(
                product=product,
                diff_qty=diff,
                actor=actor,
                note=note or f"Auto adjustment before stock confirm. Real qty: {real_qty}",
            )

        snapshot = StockSnapshot.objects.create(
            seller=product.seller,
            product=product,
            confirmed_qty=real_qty,
            confirmed_by=actor,
            note=note or "Stock confirmed",
        )

        create_movement(
            seller=product.seller,
            product=product,
            movement_type=StockMovement.CONFIRM,
            qty_delta=0,
            actor=actor,
            note=note or f"Stock confirmed = {real_qty}",
        )

        return snapshot


def _get_or_create_order_link(order) -> OrderStockLink:
    link, _ = OrderStockLink.objects.get_or_create(
        order=order,
        defaults={
            "seller": order.seller,
            "raw_product_text": order.product_desc or "",
            "quantity": int(order.quantity or 1),
        },
    )
    return link


def release_order_stock(order, actor=None, note: str = ""):
    """
    Order cancelled / void / product changed.
    Add reserved stock back for single-product stock link.
    """
    link = getattr(order, "stock_link", None)

    if not link or not link.product or link.reserved_qty <= 0:
        return None

    qty = int(link.reserved_qty or 0)

    movement = create_movement(
        seller=link.seller,
        product=link.product,
        order=order,
        movement_type=StockMovement.ORDER_RELEASED,
        qty_delta=qty,
        actor=actor,
        note=note or f"Released stock from order {order.tracking_no}",
    )

    link.reserved_qty = 0
    link.released_at = timezone.now()
    link.updated_by = actor
    link.save(
        update_fields=[
            "reserved_qty",
            "released_at",
            "updated_by",
            "updated_at",
        ]
    )

    return movement


def release_order_stock_items(order, actor=None, note: str = ""):
    """
    Release all mixed-product stock items for one order.
    """
    items = (
        OrderStockItem.objects
        .select_related("product", "seller")
        .filter(order=order, reserved_qty__gt=0)
    )

    for item in items:
        create_movement(
            seller=item.seller,
            product=item.product,
            order=order,
            movement_type=StockMovement.ORDER_RELEASED,
            qty_delta=item.reserved_qty,
            actor=actor,
            note=note or f"Released mixed stock from order {order.tracking_no}",
        )

        item.reserved_qty = 0
        item.save(update_fields=["reserved_qty"])

    link = getattr(order, "stock_link", None)
    if link:
        link.reserved_qty = 0
        link.released_at = timezone.now()
        link.updated_by = actor
        link.save(
            update_fields=[
                "reserved_qty",
                "released_at",
                "updated_by",
                "updated_at",
            ]
        )


def mark_order_delivered(order, actor=None, note: str = ""):
    """
    Delivered order.

    Stock was already deducted when order was reserved.
    Delivery only clears reserved display.
    """
    link = getattr(order, "stock_link", None)

    if link and link.product and not link.delivered_at:
        create_movement(
            seller=link.seller,
            product=link.product,
            order=order,
            movement_type=StockMovement.ORDER_DELIVERED,
            qty_delta=0,
            actor=actor,
            note=note or f"Order delivered {order.tracking_no}",
        )

        link.reserved_qty = 0
        link.delivered_at = timezone.now()
        link.updated_by = actor
        link.save(
            update_fields=[
                "reserved_qty",
                "delivered_at",
                "updated_by",
                "updated_at",
            ]
        )

    OrderStockItem.objects.filter(order=order).update(reserved_qty=0)


def return_order_stock_good(order, actor=None, note: str = ""):
    """
    Return stock back to available stock.
    """
    link = getattr(order, "stock_link", None)

    if link and link.product and not link.returned_at:
        qty = int(link.reserved_qty or link.quantity or 0)

        if qty > 0:
            create_movement(
                seller=link.seller,
                product=link.product,
                order=order,
                movement_type=StockMovement.RETURN_GOOD,
                qty_delta=qty,
                actor=actor,
                note=note or f"Returned good stock from order {order.tracking_no}",
            )

        link.reserved_qty = 0
        link.returned_at = timezone.now()
        link.updated_by = actor
        link.save(
            update_fields=[
                "reserved_qty",
                "returned_at",
                "updated_by",
                "updated_at",
            ]
        )

    items = (
        OrderStockItem.objects
        .select_related("product", "seller")
        .filter(order=order)
    )

    for item in items:
        create_movement(
            seller=item.seller,
            product=item.product,
            order=order,
            movement_type=StockMovement.RETURN_GOOD,
            qty_delta=item.quantity,
            actor=actor,
            note=f"Returned mixed stock: {item.product.name} x{item.quantity}",
        )
        item.reserved_qty = 0
        item.save(update_fields=["reserved_qty"])


def return_order_stock_damaged(order, actor=None, note: str = ""):
    """
    Return damaged.
    Do not add to available stock.
    """
    link = getattr(order, "stock_link", None)

    if link and link.product and not link.returned_at:
        create_movement(
            seller=link.seller,
            product=link.product,
            order=order,
            movement_type=StockMovement.RETURN_DAMAGED,
            qty_delta=0,
            actor=actor,
            note=note or f"Returned damaged stock from order {order.tracking_no}",
        )

        link.reserved_qty = 0
        link.returned_at = timezone.now()
        link.updated_by = actor
        link.save(
            update_fields=[
                "reserved_qty",
                "returned_at",
                "updated_by",
                "updated_at",
            ]
        )

    OrderStockItem.objects.filter(order=order).update(reserved_qty=0)


def clear_closed_order_reserved_display(order, actor=None):
    """
    Returned / void / cancelled orders should not reserve again when edited.
    If there is still reserved qty, release it safely.
    """
    with transaction.atomic():
        release_order_stock(
            order,
            actor=actor,
            note="Closed order edited: release old reserved stock",
        )
        release_order_stock_items(
            order,
            actor=actor,
            note="Closed order edited: release old mixed reserved stock",
        )

        link = _get_or_create_order_link(order)
        link.seller = order.seller
        link.raw_product_text = order.product_desc or ""
        link.quantity = int(order.quantity or 1)
        link.reserved_qty = 0
        link.shortage_qty = 0
        link.updated_by = actor

        if not link.product_id:
            link.status = OrderStockLink.UNMATCHED

        link.save()

        OrderStockItem.objects.filter(order=order).update(reserved_qty=0)

        return link


def _put_back_current_done_order_stock(order, actor=None, note: str = ""):
    """
    For delivered/done order edit.

    Example:
    Old done goods = A
    New goods = B + C

    Correct movement:
    A +1 back
    B -1
    C -1
    Reserved = 0
    """
    link = getattr(order, "stock_link", None)

    items = list(
        OrderStockItem.objects
        .select_related("product", "seller")
        .filter(order=order)
    )

    if items:
        for item in items:
            qty = int(item.quantity or 0)

            if item.product and qty > 0:
                create_movement(
                    seller=item.seller,
                    product=item.product,
                    order=order,
                    movement_type=StockMovement.ADJUSTMENT,
                    qty_delta=qty,
                    actor=actor,
                    note=note or f"Done order goods edited: put back old item {item.product.name} x{qty}",
                )

        OrderStockItem.objects.filter(order=order).delete()

    elif link and link.product:
        qty = int(link.quantity or 0)

        if qty > 0:
            create_movement(
                seller=link.seller,
                product=link.product,
                order=order,
                movement_type=StockMovement.ADJUSTMENT,
                qty_delta=qty,
                actor=actor,
                note=note or f"Done order goods edited: put back old item {link.product.name} x{qty}",
            )

    if link:
        link.reserved_qty = 0
        link.shortage_qty = 0
        link.updated_by = actor
        link.save(
            update_fields=[
                "reserved_qty",
                "shortage_qty",
                "updated_by",
                "updated_at",
            ]
        )


def replace_done_order_stock_single(
    *,
    order,
    product: StockProduct | None,
    qty: int,
    raw_text: str = "",
    actor=None,
    note: str = "",
):
    """
    Delivered/done order edited to one product.
    Do not reserve. Transfer sold stock.

    Example:
    Old done goods = A
    New goods = B

    Correct movement:
    A +1 back
    B -1
    Reserved = 0
    """
    qty = max(int(qty or 1), 1)

    with transaction.atomic():
        _put_back_current_done_order_stock(
            order,
            actor=actor,
            note="Done order single goods edited",
        )

        link = _get_or_create_order_link(order)
        link.seller = order.seller
        link.raw_product_text = raw_text or order.product_desc or ""
        link.quantity = qty
        link.product = product
        link.reserved_qty = 0
        link.shortage_qty = 0
        link.updated_by = actor

        if not product:
            link.status = OrderStockLink.UNMATCHED
            link.save()
            return link

        available_before = current_available_qty(product)
        shortage = max(qty - available_before, 0)

        link.status = (
            OrderStockLink.STOCK_LACK
            if shortage > 0
            else OrderStockLink.LINKED
        )
        link.shortage_qty = shortage
        link.save()

        create_movement(
            seller=order.seller,
            product=product,
            order=order,
            movement_type=StockMovement.ADJUSTMENT,
            qty_delta=-qty,
            actor=actor,
            note=note or f"Done order goods changed to {product.name} x{qty}. Available before: {available_before}",
        )

        return link


def replace_done_order_stock_items(order, items_data, actor=None):
    """
    Delivered/done order edited to mixed products.
    Do not reserve. Transfer sold stock.

    Example:
    Old done goods = A
    New goods = B + C

    Correct movement:
    A +1 back
    B -1
    C -1
    Reserved = 0
    """
    with transaction.atomic():
        _put_back_current_done_order_stock(
            order,
            actor=actor,
            note="Done order mixed goods edited",
        )

        link = _get_or_create_order_link(order)
        link.seller = order.seller
        link.product = None
        link.quantity = int(order.quantity or 1)
        link.reserved_qty = 0
        link.shortage_qty = 0
        link.updated_by = actor

        total_qty = 0
        total_shortage = 0
        product_desc_parts = []

        for item in items_data:
            product_id = item.get("product_id") or item.get("id")
            qty = int(item.get("qty") or item.get("quantity") or 1)
            qty = max(qty, 1)

            product = StockProduct.objects.filter(
                id=product_id,
                seller=order.seller,
                is_active=True,
            ).first()

            if not product:
                continue

            available_before = current_available_qty(product)
            shortage = max(qty - available_before, 0)

            item_status = (
                OrderStockItem.STOCK_LACK
                if shortage > 0
                else OrderStockItem.LINKED
            )

            OrderStockItem.objects.create(
                order=order,
                link=link,
                seller=order.seller,
                product=product,
                quantity=qty,
                reserved_qty=0,
                shortage_qty=shortage,
                status=item_status,
                raw_product_text=product.name,
            )

            create_movement(
                seller=order.seller,
                product=product,
                order=order,
                movement_type=StockMovement.ADJUSTMENT,
                qty_delta=-qty,
                actor=actor,
                note=f"Done order mixed goods changed to {product.name} x{qty}. Available before: {available_before}",
            )

            total_qty += qty
            total_shortage += shortage
            product_desc_parts.append(f"{product.name} x{qty}")

        if total_qty <= 0:
            link.status = OrderStockLink.UNMATCHED
            link.reserved_qty = 0
            link.shortage_qty = 0
            link.raw_product_text = order.product_desc or ""
            link.save()
            return link

        link.status = (
            OrderStockLink.STOCK_LACK
            if total_shortage > 0
            else OrderStockLink.LINKED
        )
        link.reserved_qty = 0
        link.shortage_qty = total_shortage
        link.raw_product_text = " + ".join(product_desc_parts)
        link.quantity = total_qty
        link.save()

        order.product_desc = " + ".join(product_desc_parts)
        order.quantity = total_qty
        order._skip_stock_signal = True
        order.save(update_fields=["product_desc", "quantity"])

        return link


def set_order_stock(
    *,
    order,
    product: StockProduct | None,
    qty: int | None = None,
    raw_text: str = "",
    actor=None,
    note: str = "",
) -> OrderStockLink:
    """
    Single-product stock for one order.

    Pending order:
    - release old reserved stock
    - reserve new stock

    Delivered/done order:
    - put old done stock back
    - deduct new done stock
    - reserved stays 0
    """
    qty = int(qty if qty is not None else (order.quantity or 1))
    qty = max(qty, 1)
    raw_text = raw_text or order.product_desc or ""

    if order_stock_is_done(order):
        return replace_done_order_stock_single(
            order=order,
            product=product,
            qty=qty,
            raw_text=raw_text,
            actor=actor,
            note=note,
        )

    if order_stock_is_closed(order):
        return clear_closed_order_reserved_display(order, actor=actor)

    with transaction.atomic():
        release_order_stock(
            order,
            actor=actor,
            note="Stock changed, old stock released",
        )
        release_order_stock_items(
            order,
            actor=actor,
            note="Stock changed, old mixed stock released",
        )
        OrderStockItem.objects.filter(order=order).delete()

        link = _get_or_create_order_link(order)
        link.seller = order.seller
        link.raw_product_text = raw_text
        link.quantity = qty
        link.product = product
        link.shortage_qty = 0
        link.updated_by = actor

        setting = get_seller_inventory_setting(order.seller)

        if setting.stock_mode == InventorySellerSetting.NO_STOCK:
            link.product = None
            link.status = OrderStockLink.NO_STOCK_REQUIRED
            link.reserved_qty = 0
            link.save()
            return link

        if product is None:
            link.product = None
            link.status = OrderStockLink.UNMATCHED
            link.reserved_qty = 0
            link.save()

            create_movement(
                seller=order.seller,
                product=None,
                order=order,
                movement_type=StockMovement.IMPORT_UNMATCHED,
                qty_delta=0,
                actor=actor,
                note=f"Unmatched stock text: {raw_text}",
            )
            return link

        available_before = current_available_qty(product)
        shortage = max(qty - available_before, 0)

        link.status = (
            OrderStockLink.STOCK_LACK
            if shortage > 0
            else OrderStockLink.LINKED
        )
        link.shortage_qty = shortage
        link.reserved_qty = qty
        link.save()

        create_movement(
            seller=order.seller,
            product=product,
            order=order,
            movement_type=(
                StockMovement.STOCK_LACK
                if shortage > 0
                else StockMovement.ORDER_RESERVED
            ),
            qty_delta=-qty,
            actor=actor,
            note=note or f"Reserved stock for order {order.tracking_no}. Available before: {available_before}",
        )

        return link


def set_order_stock_items(order, items_data, actor=None):
    """
    Mixed product stock.

    Pending order:
    - release old reserved stock
    - reserve new mixed stock

    Delivered/done order:
    - put old done stock back
    - deduct new mixed done stock
    - reserved stays 0
    """
    if order_stock_is_done(order):
        return replace_done_order_stock_items(
            order=order,
            items_data=items_data,
            actor=actor,
        )

    if order_stock_is_closed(order):
        return clear_closed_order_reserved_display(order, actor=actor)

    with transaction.atomic():
        release_order_stock(order, actor=actor, note="Changing to mixed stock")
        release_order_stock_items(order, actor=actor, note="Changing mixed stock")
        OrderStockItem.objects.filter(order=order).delete()

        link = _get_or_create_order_link(order)
        link.seller = order.seller
        link.product = None
        link.quantity = int(order.quantity or 1)
        link.shortage_qty = 0
        link.reserved_qty = 0
        link.updated_by = actor

        setting = get_seller_inventory_setting(order.seller)

        if setting.stock_mode == InventorySellerSetting.NO_STOCK:
            link.status = OrderStockLink.NO_STOCK_REQUIRED
            link.save()
            return link

        total_reserved = 0
        total_shortage = 0
        product_desc_parts = []

        for item in items_data:
            product_id = item.get("product_id") or item.get("id")
            qty = int(item.get("qty") or item.get("quantity") or 1)
            qty = max(qty, 1)

            product = StockProduct.objects.filter(
                id=product_id,
                seller=order.seller,
                is_active=True,
            ).first()

            if not product:
                continue

            available_before = current_available_qty(product)
            shortage = max(qty - available_before, 0)

            item_status = (
                OrderStockItem.STOCK_LACK
                if shortage > 0
                else OrderStockItem.LINKED
            )

            OrderStockItem.objects.create(
                order=order,
                link=link,
                seller=order.seller,
                product=product,
                quantity=qty,
                reserved_qty=qty,
                shortage_qty=shortage,
                status=item_status,
                raw_product_text=product.name,
            )

            create_movement(
                seller=order.seller,
                product=product,
                order=order,
                movement_type=(
                    StockMovement.STOCK_LACK
                    if shortage > 0
                    else StockMovement.ORDER_RESERVED
                ),
                qty_delta=-qty,
                actor=actor,
                note=(
                    f"Mixed order reserved: {product.name} x{qty}. "
                    f"Available before: {available_before}"
                ),
            )

            total_reserved += qty
            total_shortage += shortage
            product_desc_parts.append(f"{product.name} x{qty}")

        if total_reserved <= 0:
            link.status = OrderStockLink.UNMATCHED
            link.reserved_qty = 0
            link.shortage_qty = 0
            link.raw_product_text = order.product_desc or ""
            link.save()
            return link

        link.status = (
            OrderStockLink.STOCK_LACK
            if total_shortage > 0
            else OrderStockLink.LINKED
        )
        link.reserved_qty = total_reserved
        link.shortage_qty = total_shortage
        link.raw_product_text = " + ".join(product_desc_parts)
        link.save()

        order.product_desc = " + ".join(product_desc_parts)
        order.quantity = total_reserved
        order._skip_stock_signal = True
        order.save(update_fields=["product_desc", "quantity"])

        return link


def set_order_stock_items_from_json(order, stock_items_json: str, actor=None):
    """
    Used by create/edit order view.
    """
    try:
        items_data = json.loads(stock_items_json or "[]")
    except Exception:
        items_data = []

    if not isinstance(items_data, list) or not items_data:
        return None

    return set_order_stock_items(
        order=order,
        items_data=items_data,
        actor=actor,
    )


def auto_link_order_stock(order, actor=None) -> OrderStockLink:
    """
    Use after order create/import/edit.
    It never blocks order creation.
    If cannot match stock, it marks UNMATCHED.
    """
    setting = get_seller_inventory_setting(order.seller)

    if setting.stock_mode == InventorySellerSetting.NO_STOCK:
        return set_order_stock(
            order=order,
            product=None,
            qty=order.quantity,
            raw_text=order.product_desc or "",
            actor=actor,
            note="Seller does not require stock",
        )

    product = match_product(order.seller, order.product_desc or "")

    if product:
        return set_order_stock(
            order=order,
            product=product,
            qty=order.quantity,
            raw_text=order.product_desc or "",
            actor=actor,
            note="Auto linked stock from order product description",
        )

    return set_order_stock(
        order=order,
        product=None,
        qty=order.quantity,
        raw_text=order.product_desc or "",
        actor=actor,
        note="Could not auto match stock",
    )


def split_stock_description(raw_text):
    """Recognize the same explicit Name xQty + Name xQty format used by the UI."""
    parts = (raw_text or "").strip().split(" + ")
    parsed = []
    for part in parts:
        match = re.fullmatch(r"(.+?)\s*[xX×]\s*(\d+)\s*", part)
        if not match or int(match[2]) <= 0:
            return []
        parsed.append((match[1].strip(), int(match[2])))
    return parsed


def sync_excel_order_stock(order, old_product_desc, old_quantity, actor=None, old_seller_id=None):
    """Apply an edited Excel row using the existing ledger services, atomically.

    Never guess how to distribute a changed total across mixed products.
    Never silently replace a tracked product with an unmatched description.
    """
    if order.is_deleted:
        raise ValueError("Cannot update a deleted order.")
    if order.quantity <= 0:
        raise ValueError("Qty must be greater than zero.")
    setting = get_seller_inventory_setting(order.seller)
    link = OrderStockLink.objects.filter(order=order).select_related("product").first()
    old_items = list(OrderStockItem.objects.filter(order=order).select_related("product"))
    raw = (order.product_desc or "").strip()
    shop_changed = (old_seller_id is not None and old_seller_id != order.seller_id)
    # Do not reuse another shop's product IDs even when description is unchanged.
    same_text = raw == (old_product_desc or "").strip()
    if order_stock_is_closed(order) and not order_stock_is_done(order):
        if shop_changed and (old_items or (link and link.product_id)):
            raise ValueError("Cannot transfer a returned/void order with historical stock links. Reconcile stock first.")
        return clear_closed_order_reserved_display(order, actor=actor)
    if setting.stock_mode == InventorySellerSetting.NO_STOCK:
        return set_order_stock(order=order, product=None, actor=actor)

    # Lock products involved in the ledger change in a stable order.
    # SQLite serializes writes; databases with row locks also lock the products.
    list(StockProduct.objects.select_for_update().filter(seller_id__in=[order.seller_id, old_seller_id or order.seller_id]).order_by("pk").values_list("pk", flat=True))
    if same_text and old_items and not shop_changed:
        if order.quantity != sum(item.quantity for item in old_items):
            raise ValueError("Mixed order: edit Product Desc with each product quantity (A x2 + B x3), not Qty alone.")
        return link

    # Prefer an exact product match, so a literal product name ending in x2 is safe.
    product = None
    if same_text and link and link.product_id and not shop_changed and link.product.seller_id == order.seller_id:
        product = link.product
    elif raw:
        product = match_product(order.seller, raw, allow_single_fallback=False)
    parsed = split_stock_description(raw) if not product else []
    if parsed:
        total = sum(qty for _, qty in parsed)
        if order.quantity != total and order.quantity != old_quantity:
            raise ValueError("Qty does not equal the quantities in Product Desc.")
        if same_text and order.quantity != total:
            raise ValueError("Edit Product Desc to change explicit product quantities.")
        items = {}
        for name, qty in parsed:
            matched = match_product(order.seller, name, allow_single_fallback=False)
            if not matched:
                raise ValueError(f"Inventory product not found: {name}")
            items[matched.pk] = items.get(matched.pk, 0) + qty
        return set_order_stock_items(order, [{"product_id": pk, "qty": qty} for pk, qty in items.items()], actor=actor)
    if not product and (old_items or (link and link.product_id) or setting.stock_mode == InventorySellerSetting.STRICT):
        raise ValueError(f"Inventory product not found: {raw or '(blank)'}. Use the stock product name or SKU.")
    return set_order_stock(order=order, product=product, qty=order.quantity, raw_text=raw, actor=actor,
                           note="Stock synchronized from Excel bulk update")


def sync_order_status_stock(
    *,
    order,
    old_status: str | None,
    new_status: str | None,
    actor=None,
):
    """
    Call when order status changes.

    VOID = stock back
    RETURNED = stock back
    DELIVERED = stock not back, only clear reserved
    """
    old_status = str(old_status or "").upper()
    new_status = str(new_status or "").upper()

    if old_status == new_status:
        return None

    if new_status in ["VOID", "CANCELLED", "CANCELED"]:
        release_order_stock(
            order,
            actor=actor,
            note=f"Order status changed to {new_status}",
        )
        release_order_stock_items(
            order,
            actor=actor,
            note=f"Order status changed to {new_status}",
        )
        return None

    if new_status in ["RETURNED"]:
        return_order_stock_good(
            order,
            actor=actor,
            note=f"Order status changed to {new_status}",
        )
        return None

    if new_status in ["DELIVERED", "DONE"]:
        mark_order_delivered(
            order,
            actor=actor,
            note=f"Order status changed to {new_status}",
        )
        return None

    return None


def save_alias_from_order_link(link: OrderStockLink, actor=None):
    """
    After staff manually chooses product for imported unmatched order,
    save alias so next import can auto match.
    """
    if not link.product or not link.raw_product_text:
        return None

    raw = link.raw_product_text.strip()

    if not raw:
        return None

    alias, created = StockAlias.objects.get_or_create(
        seller=link.seller,
        alias_text=raw,
        defaults={
            "product": link.product,
            "created_by": actor,
        },
    )

    if not created and alias.product_id != link.product_id:
        alias.product = link.product
        alias.created_by = actor
        alias.save(update_fields=["product", "created_by"])

    return alias


def delete_order_stock(order, actor=None, note: str = ""):
    """
    Soft delete order / move to trash.

    CREATED / PROCESSING / OUT_FOR_DELIVERY:
    - stock was deducted when order was created
    - add stock back by releasing reserved stock

    DELIVERED / DONE:
    - reserved_qty is already 0
    - add sold qty back to stock

    RETURNED / VOID / CANCELLED:
    - normally stock already returned/released
    - only clear leftover reserved qty if any
    """
    if getattr(order, "is_deleted", False):
        return None

    status = str(getattr(order, "status", "") or "").upper()
    link = getattr(order, "stock_link", None)

    with transaction.atomic():
        # Returned / Void / Cancelled should not add stock twice.
        if status in ["RETURNED", "VOID", "CANCELLED", "CANCELED"]:
            release_order_stock(
                order,
                actor=actor,
                note=note or f"Deleted closed order {order.tracking_no}: release leftover stock",
            )
            release_order_stock_items(
                order,
                actor=actor,
                note=note or f"Deleted closed mixed order {order.tracking_no}: release leftover stock",
            )
            return None

        # Delivered / Done: stock was already sold, reserved_qty = 0.
        # So add back by quantity, but keep item rows for restore.
        if order_stock_is_done(order):
            items = (
                OrderStockItem.objects
                .select_related("product", "seller")
                .filter(order=order)
            )

            has_items = False

            for item in items:
                has_items = True
                qty = int(item.quantity or 0)

                if item.product and qty > 0:
                    create_movement(
                        seller=item.seller,
                        product=item.product,
                        order=order,
                        movement_type=StockMovement.ADJUSTMENT,
                        qty_delta=qty,
                        actor=actor,
                        note=note or f"Deleted done mixed order {order.tracking_no}: put back {item.product.name} x{qty}",
                    )

                item.reserved_qty = 0
                item.save(update_fields=["reserved_qty"])

            if not has_items and link and link.product:
                qty = int(link.quantity or order.quantity or 0)

                if qty > 0:
                    create_movement(
                        seller=link.seller,
                        product=link.product,
                        order=order,
                        movement_type=StockMovement.ADJUSTMENT,
                        qty_delta=qty,
                        actor=actor,
                        note=note or f"Deleted done order {order.tracking_no}: put back {link.product.name} x{qty}",
                    )

            if link:
                link.reserved_qty = 0
                link.shortage_qty = 0
                link.released_at = timezone.now()
                link.updated_by = actor
                link.save(
                    update_fields=[
                        "reserved_qty",
                        "shortage_qty",
                        "released_at",
                        "updated_by",
                        "updated_at",
                    ]
                )

            return None

        # Normal active/pending order.
        release_order_stock(
            order,
            actor=actor,
            note=note or f"Deleted order {order.tracking_no}: stock released",
        )
        release_order_stock_items(
            order,
            actor=actor,
            note=note or f"Deleted mixed order {order.tracking_no}: stock released",
        )

        return None


def restore_order_stock(order, actor=None, note: str = ""):
    """
    Restore order from trash.

    Because delete_order_stock() added stock back,
    restoring must deduct stock again.
    """
    if not getattr(order, "is_deleted", False):
        return None

    status = str(getattr(order, "status", "") or "").upper()
    link = getattr(order, "stock_link", None)

    with transaction.atomic():
        # Returned / Void / Cancelled should not reserve stock again.
        if status in ["RETURNED", "VOID", "CANCELLED", "CANCELED"]:
            return None

        items = list(
            OrderStockItem.objects
            .select_related("product", "seller")
            .filter(order=order)
        )

        # Delivered / Done restore: deduct sold qty again, reserved stays 0.
        if order_stock_is_done(order):
            if items:
                for item in items:
                    qty = int(item.quantity or 0)

                    if item.product and qty > 0:
                        create_movement(
                            seller=item.seller,
                            product=item.product,
                            order=order,
                            movement_type=StockMovement.ADJUSTMENT,
                            qty_delta=-qty,
                            actor=actor,
                            note=note or f"Restored done mixed order {order.tracking_no}: deduct {item.product.name} x{qty}",
                        )

                    item.reserved_qty = 0
                    item.save(update_fields=["reserved_qty"])

            elif link and link.product:
                qty = int(link.quantity or order.quantity or 0)

                if qty > 0:
                    create_movement(
                        seller=link.seller,
                        product=link.product,
                        order=order,
                        movement_type=StockMovement.ADJUSTMENT,
                        qty_delta=-qty,
                        actor=actor,
                        note=note or f"Restored done order {order.tracking_no}: deduct {link.product.name} x{qty}",
                    )

            if link:
                link.reserved_qty = 0
                link.shortage_qty = 0
                link.updated_by = actor
                link.save(
                    update_fields=[
                        "reserved_qty",
                        "shortage_qty",
                        "updated_by",
                        "updated_at",
                    ]
                )

            return None

        # Mixed pending order restore.
        if items:
            total_reserved = 0
            total_shortage = 0

            for item in items:
                qty = int(item.quantity or 0)

                if not item.product or qty <= 0:
                    continue

                available_before = current_available_qty(item.product)
                shortage = max(qty - available_before, 0)

                item.reserved_qty = qty
                item.shortage_qty = shortage
                item.status = (
                    OrderStockItem.STOCK_LACK
                    if shortage > 0
                    else OrderStockItem.LINKED
                )
                item.save(
                    update_fields=[
                        "reserved_qty",
                        "shortage_qty",
                        "status",
                    ]
                )

                create_movement(
                    seller=item.seller,
                    product=item.product,
                    order=order,
                    movement_type=(
                        StockMovement.STOCK_LACK
                        if shortage > 0
                        else StockMovement.ORDER_RESERVED
                    ),
                    qty_delta=-qty,
                    actor=actor,
                    note=note or f"Restored mixed order {order.tracking_no}: reserved {item.product.name} x{qty}. Available before: {available_before}",
                )

                total_reserved += qty
                total_shortage += shortage

            if link:
                link.reserved_qty = total_reserved
                link.shortage_qty = total_shortage
                link.status = (
                    OrderStockLink.STOCK_LACK
                    if total_shortage > 0
                    else OrderStockLink.LINKED
                )
                link.updated_by = actor
                link.save(
                    update_fields=[
                        "reserved_qty",
                        "shortage_qty",
                        "status",
                        "updated_by",
                        "updated_at",
                    ]
                )

            return None

        # Single pending order restore.
        if link and link.product:
            qty = int(link.quantity or order.quantity or 0)

            if qty > 0:
                available_before = current_available_qty(link.product)
                shortage = max(qty - available_before, 0)

                create_movement(
                    seller=link.seller,
                    product=link.product,
                    order=order,
                    movement_type=(
                        StockMovement.STOCK_LACK
                        if shortage > 0
                        else StockMovement.ORDER_RESERVED
                    ),
                    qty_delta=-qty,
                    actor=actor,
                    note=note or f"Restored order {order.tracking_no}: stock reserved again. Available before: {available_before}",
                )

                link.reserved_qty = qty
                link.shortage_qty = shortage
                link.status = (
                    OrderStockLink.STOCK_LACK
                    if shortage > 0
                    else OrderStockLink.LINKED
                )
                link.updated_by = actor
                link.save(
                    update_fields=[
                        "reserved_qty",
                        "shortage_qty",
                        "status",
                        "updated_by",
                        "updated_at",
                    ]
                )

        return None