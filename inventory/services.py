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
    "DONE_RETURN",
    "DONE RETURN",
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
        .select_related("parent_group", "seller")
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
                "display_name": product.display_name,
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


def match_product(seller: Seller, raw_text: str | None, *, allow_single_fallback=False) -> Optional[StockProduct]:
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
    if alias and alias.product and alias.product.is_active and alias.product.seller_id == seller.pk:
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


@transaction.atomic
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


@transaction.atomic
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
    StockProduct.objects.select_for_update().get(pk=product.pk)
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


@transaction.atomic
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
    StockProduct.objects.select_for_update().get(pk=product.pk)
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
    link = OrderStockLink.objects.filter(order=order).select_related("product", "seller").first()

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

    link = OrderStockLink.objects.filter(order=order).select_related("product", "seller").first()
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


@transaction.atomic
def mark_order_delivered(order, actor=None, note: str = ""):
    link = OrderStockLink.objects.select_for_update().filter(order=order).first()
    if not link:
        return
    if not link.delivered_at:
        items = list(OrderStockItem.objects.filter(order=order).select_related("product", "seller"))
        allocations = [(i.seller, i.product, i.quantity) for i in items] if items else (
            [(link.seller, link.product, link.quantity)] if link.product_id else [])
        for seller, product, qty in allocations:
            create_movement(seller=seller, product=product, order=order,
                            movement_type=StockMovement.ORDER_DELIVERED, qty_delta=0,
                            actor=actor, note=f"{note or 'Order delivered'} | {qty} pcs (already deducted)")
    link.reserved_qty = 0
    link.delivered_at = timezone.now()
    link.updated_by = actor
    link.save(update_fields=["reserved_qty", "delivered_at", "updated_by", "updated_at"])
    OrderStockItem.objects.filter(order=order).update(reserved_qty=0)

@transaction.atomic
def return_order_stock_good(order, actor=None, note: str = ""):
    link = OrderStockLink.objects.select_for_update().filter(order=order).first()
    if not link or link.returned_at:
        return
    items = list(OrderStockItem.objects.filter(order=order).select_related("product", "seller"))
    allocations = [(i.seller, i.product, i.quantity) for i in items] if items else (
        [(link.seller, link.product, link.quantity)] if link.product_id else [])
    for seller, product, qty in allocations:
        if qty > 0:
            create_movement(seller=seller, product=product, order=order,
                            movement_type=StockMovement.RETURN_GOOD, qty_delta=qty,
                            actor=actor, note=note or "Returned good stock")
    OrderStockItem.objects.filter(order=order).update(reserved_qty=0)
    link.reserved_qty = 0
    link.returned_at = timezone.now()
    link.updated_by = actor
    link.save(update_fields=["reserved_qty", "returned_at", "updated_by", "updated_at"])


@transaction.atomic
def return_order_stock_damaged(order, actor=None, note: str = ""):
    """Record damaged goods without adding to available stock (single or mixed)."""
    link = OrderStockLink.objects.select_for_update().filter(order=order).first()
    if not link or link.returned_at:
        return
    items = list(OrderStockItem.objects.filter(order=order).select_related("seller","product"))
    allocations = [(i.seller, i.product, i.quantity) for i in items] if items else (
        [(link.seller, link.product, link.quantity)] if link.product_id else [])
    for seller, product, qty in allocations:
        create_movement(seller=seller,product=product,order=order,movement_type=StockMovement.RETURN_DAMAGED,
                        qty_delta=0,actor=actor,note=f"{note or 'Damaged return'}: {qty} pcs")
    link.reserved_qty=0
    link.returned_at=timezone.now()
    link.updated_by=actor
    link.save(update_fields=["reserved_qty","returned_at","updated_by","updated_at"])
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


def validated_stock_items(order, items_data):
    """Validate every product first, merge duplicates, never silently skip a bad row."""
    if not isinstance(items_data, list) or not items_data:
        raise ValueError("Choose at least one stock product.")
    quantities = {}
    for row in items_data:
        try:
            product_id = int(row.get("product_id") or row.get("id"))
            qty = int(row.get("qty") if row.get("qty") is not None else row.get("quantity"))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("Invalid stock product or quantity.")
        if qty <= 0:
            raise ValueError("Stock quantity must be greater than zero.")
        quantities[product_id] = quantities.get(product_id, 0) + qty
    products = StockProduct.objects.filter(pk__in=quantities, seller_id=order.seller_id, is_active=True)
    if products.count() != len(quantities):
        raise ValueError("A stock product does not belong to this shop or is inactive. Choose goods again.")
    return [{"product_id": pk, "qty": qty} for pk, qty in quantities.items()]


@transaction.atomic
def _apply_stock_plan(order, plan, *, mixed, actor=None, raw_text="", note=""):
    """Apply only the difference between old and new allocations, atomically.

    Available stock is debited on reservation, not on delivery. For a delivered
    edit, old item quantity is the sold allocation. For a pending edit, use
    the actually reserved amount. This avoids inflating daily stock in/out
    with a full release and re-reserve every time an order is edited.
    """
    from collections import Counter
    from orders.models import Order

    Order.objects.select_for_update().get(pk=order.pk)
    if order_stock_is_closed(order) and not order_stock_is_done(order):
        return clear_closed_order_reserved_display(order, actor=actor)
    done = order_stock_is_done(order)
    setting = get_seller_inventory_setting(order.seller)
    if setting.stock_mode == InventorySellerSetting.NO_STOCK:
        plan = {}
    link = OrderStockLink.objects.select_for_update().filter(order=order).first()
    old_items = list(OrderStockItem.objects.select_for_update().filter(order=order))
    old = Counter()
    if old_items:
        for item in old_items:
            old[item.product_id] += item.quantity if done else item.reserved_qty
    elif link and link.product_id:
        old[link.product_id] = link.quantity if done else link.reserved_qty
    ids = sorted(set(old) | set(plan))
    products = {p.pk:p for p in StockProduct.objects.select_for_update().filter(pk__in=ids).order_by("pk").select_related("seller")}
    if any(pk not in products or products[pk].seller_id != order.seller_id or not products[pk].is_active for pk in plan):
        raise ValueError("Selected product is not active or belongs to a different shop.")

    before = {pk:current_available_qty(product) for pk,product in products.items()}
    for pk in ids:
        change = old.get(pk,0) - plan.get(pk,0)
        if change < 0 and not done and setting.stock_mode == InventorySellerSetting.STRICT and before[pk]+change < 0:
            raise ValueError(f"Not enough stock for {products[pk].name}: additional {-change} required; available {before[pk]}.")
        if change:
            movement_type = StockMovement.ADJUSTMENT if done else (
                StockMovement.ORDER_RELEASED if change > 0 else
                (StockMovement.STOCK_LACK if before[pk]+change < 0 else StockMovement.ORDER_RESERVED))
            create_movement(seller=products[pk].seller, product=products[pk], order=order,
                            movement_type=movement_type, qty_delta=change, actor=actor,
                            note=f"{note or 'Order stock allocation updated'}: {products[pk].name} x{old.get(pk,0)} → x{plan.get(pk,0)}")

    link = link or _get_or_create_order_link(order)
    was_status, was_raw = link.status, link.raw_product_text
    link.seller = order.seller
    link.product_id = next(iter(plan)) if plan and not mixed else None
    link.quantity = sum(plan.values()) if plan else order.quantity
    link.raw_product_text = raw_text or order.product_desc or ""
    link.reserved_qty = 0 if done else sum(plan.values())
    shortage_by_product = {pk:min(qty,max(0,-(before[pk]+old.get(pk,0)-qty))) for pk,qty in plan.items()}
    link.shortage_qty = sum(shortage_by_product.values())
    link.status = (OrderStockLink.STOCK_LACK if link.shortage_qty else OrderStockLink.LINKED) if plan else (
        OrderStockLink.NO_STOCK_REQUIRED if setting.stock_mode == InventorySellerSetting.NO_STOCK else OrderStockLink.UNMATCHED)
    link.released_at = link.returned_at = None
    link.delivered_at = (link.delivered_at or timezone.now()) if done else None
    link.updated_by = actor
    link.save()
    OrderStockItem.objects.filter(order=order).delete()
    if mixed and plan:
        OrderStockItem.objects.bulk_create([
            OrderStockItem(order=order, link=link, seller=order.seller, product=products[pk],
                           quantity=qty, reserved_qty=0 if done else qty,
                           shortage_qty=shortage_by_product[pk],
                           status=OrderStockItem.STOCK_LACK if shortage_by_product[pk] else OrderStockItem.LINKED,
                           raw_product_text=products[pk].name)
            for pk,qty in plan.items()])
        order.product_desc = " + ".join(f"{products[pk].name} x{qty}" for pk,qty in plan.items())
        order.quantity = sum(plan.values())
        link.raw_product_text = order.product_desc
        link.save(update_fields=["raw_product_text","updated_at"])
        order._skip_stock_signal = True
        order.save(update_fields=["product_desc","quantity"])
    if link.status == OrderStockLink.UNMATCHED and (was_status != link.status or was_raw != link.raw_product_text or not old):
        create_movement(seller=order.seller, product=None, order=order, movement_type=StockMovement.IMPORT_UNMATCHED,
                        qty_delta=0, actor=actor, note=f"Unmatched product: {link.raw_product_text}")
    return link


def set_order_stock(*, order, product, qty=None, raw_text="", actor=None, note=""):
    qty = int(qty if qty is not None else order.quantity)
    if qty <= 0:
        raise ValueError("Stock quantity must be greater than zero.")
    plan = {product.pk:qty} if product else {}
    return _apply_stock_plan(order, plan, mixed=False, actor=actor, raw_text=raw_text, note=note)


def set_order_stock_items(order, items_data, actor=None):
    items = validated_stock_items(order,items_data)
    return _apply_stock_plan(order,{i["product_id"]:i["qty"] for i in items},mixed=True,actor=actor)


def set_order_stock_items_from_json(order, stock_items_json: str, actor=None):
    """
    Used by create/edit order view.
    """
    try:
        items_data = json.loads(stock_items_json or "[]")
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid selected stock products.") from exc

    if not isinstance(items_data, list) or not items_data:
        raise ValueError("Select stock products again.")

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

    raw = order.product_desc or ""
    product = match_product(order.seller, raw, allow_single_fallback=False)
    if product:
        return set_order_stock(order=order, product=product, qty=order.quantity, raw_text=raw, actor=actor)
    parsed = split_stock_description(raw)
    if parsed:
        quantities = {}
        for name, qty in parsed:
            matched = match_product(order.seller, name, allow_single_fallback=False)
            if not matched:
                break
            quantities[matched.pk] = quantities.get(matched.pk, 0) + qty
        else:
            if sum(quantities.values()) != order.quantity:
                raise ValueError("Order quantity and product description do not agree. Correct one before saving.")
            return set_order_stock_items(order, [{"product_id": pk, "qty": qty} for pk, qty in quantities.items()], actor=actor)
    if setting.stock_mode == InventorySellerSetting.STRICT:
        raise ValueError(f"Inventory product not found: {raw}. Choose the exact stock product.")
    return set_order_stock(order=order, product=None, qty=order.quantity, raw_text=raw, actor=actor,
                           note="Unmatched product: staff must review")


def split_stock_description(raw_text):
    """Recognize the same explicit Name xQty + Name xQty format used by the UI."""
    parts = re.split(r"\s*[+＋]\s*", (raw_text or "").strip())
    parsed = []
    for part in parts:
        match = re.fullmatch(r"(.+?)\s*[xX×*]\s*(\d+)\s*", part)
        if not match or int(match[2]) <= 0:
            return []
        parsed.append((match[1].strip(), int(match[2])))
    return parsed


@transaction.atomic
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
        if (old_items or (link and link.product_id)) and (not same_text or order.quantity != old_quantity):
            raise ValueError("Returned/void order stock is historical. Reopen and reconcile before changing goods.")
        return clear_closed_order_reserved_display(order, actor=actor)
    if setting.stock_mode == InventorySellerSetting.NO_STOCK:
        return set_order_stock(order=order, product=None, actor=actor)

    # Lock products involved in the ledger change in a stable order.
    # SQLite serializes writes; databases with row locks also lock the products.
    list(StockProduct.objects.select_for_update().filter(seller_id__in=[order.seller_id, old_seller_id or order.seller_id]).order_by("pk").values_list("pk", flat=True))
    if same_text and old_items and not shop_changed:
        if order.quantity == sum(item.quantity for item in old_items):
            return link
        if len(old_items) == 1:
            return set_order_stock_items(order, [{"product_id": old_items[0].product_id, "qty": order.quantity}], actor=actor)
        raise ValueError("Mixed order: edit each product quantity (A x2 + B x3), not Qty alone.")

    # Prefer an exact product match, so a literal product name ending in x2 is safe.
    product = None
    if same_text and link and link.product_id and not shop_changed and link.product.seller_id == order.seller_id and not split_stock_description(raw):
        product = link.product
    elif raw:
        product = match_product(order.seller, raw, allow_single_fallback=False)
    parsed = split_stock_description(raw) if not product else []
    if parsed:
        total = sum(qty for _, qty in parsed)
        if order.quantity != total and order.quantity != old_quantity:
            raise ValueError("Qty does not equal the quantities in Product Desc.")
        if same_text and order.quantity != total:
            if len(parsed) != 1:
                raise ValueError("Edit Product Desc to change explicit mixed product quantities.")
            parsed = [(parsed[0][0], order.quantity)]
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


@transaction.atomic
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

    inactive = CLOSED_STOCK_STATUSES - DONE_STOCK_STATUSES
    link = OrderStockLink.objects.filter(order=order).first()
    if new_status in inactive:
        if old_status in inactive:
            return None
        if new_status in {"RETURNED", "DONE_RETURN", "DONE RETURN"} or old_status in DONE_STOCK_STATUSES:
            return return_order_stock_good(order, actor=actor, note=f"Order status changed to {new_status}")
        release_order_stock(order, actor=actor, note=f"Order status changed to {new_status}")
        release_order_stock_items(order, actor=actor, note=f"Order status changed to {new_status}")
        return None

    if old_status in inactive:
        # Previously released/returned goods must be deducted again if reopened.
        if link:
            items = list(OrderStockItem.objects.filter(order=order))
            if items:
                plan = [{"product_id": i.product_id, "qty": i.quantity} for i in items]
                # New reservation is required; prior closed allocation was released.
                if new_status in DONE_STOCK_STATUSES:
                    original = order.status
                    order.status = "CREATED"
                    try:
                        set_order_stock_items(order, plan, actor=actor)
                    finally:
                        order.status = original
                else:
                    set_order_stock_items(order, plan, actor=actor)
            elif link.product_id:
                original = order.status
                order.status = "CREATED"
                try:
                    set_order_stock(order=order, product=link.product, qty=link.quantity, actor=actor)
                finally:
                    order.status = original
        if new_status in DONE_STOCK_STATUSES:
            mark_order_delivered(order, actor=actor)
        return None

    if new_status in DONE_STOCK_STATUSES:
        return mark_order_delivered(order, actor=actor, note=f"Order status changed to {new_status}")

    if old_status in DONE_STOCK_STATUSES and new_status not in CLOSED_STOCK_STATUSES and link:
        # Undo completion: the allocation is still deducted; restore reservation display only.
        items = list(OrderStockItem.objects.filter(order=order))
        for item in items:
            item.reserved_qty = item.quantity
            item.save(update_fields=["reserved_qty"])
        link.reserved_qty = sum(i.quantity for i in items) if items else (link.quantity if link.product_id else 0)
        link.delivered_at = None
        link.save(update_fields=["reserved_qty", "delivered_at", "updated_at"])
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
    link = OrderStockLink.objects.filter(order=order).select_related("product", "seller").first()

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
    link = OrderStockLink.objects.filter(order=order).select_related("product", "seller").first()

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

@transaction.atomic
def update_order_status_fields(order_id, **fields):
    """Province COD uses QuerySet.update to preserve carrier-specific done dates.
    Apply that exact write with an inventory transition in the same transaction.
    """
    from orders.models import Order
    order = Order.objects.select_for_update().get(pk=order_id)
    old_status = order.status
    Order.objects.filter(pk=order.pk).update(**fields)
    order.refresh_from_db()
    if not order.is_deleted and old_status != order.status:
        sync_order_status_stock(order=order, old_status=old_status, new_status=order.status,
                                actor=order.updated_by)
    return 1
