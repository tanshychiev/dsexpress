"""Transfer an existing SKU's available pieces into seller-scoped variants.

No historical movements or order links are rewritten. Both sides of each
transfer use ADJUSTMENT (not new receipts, dispatches or returns).
"""
from collections import OrderedDict
from uuid import uuid4
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from masterdata.models import Seller
from .models import StockAlias, StockMovement, StockProduct, StockProductGroup
from .services import current_available_qty, reserved_qty, last_confirmed, normalize_text

ORIGINAL_LABEL = "Unallocated (original SKU)"
MAX_VARIANTS = 50
MAX_QTY = 2147483647


def _parse_rows(post):
    labels = post.getlist("variant_name")
    quantities = post.getlist("variant_qty")
    if len(labels) != len(quantities) or not 1 <= len(labels) <= MAX_VARIANTS:
        raise ValidationError("Enter between 1 and 50 variant rows.")
    result = OrderedDict()
    for label, qty in zip(labels, quantities):
        label = " ".join(label.split())
        qty = qty.strip()
        if not label and not qty:
            continue
        if not label or len(label) > 120:
            raise ValidationError("Enter a variant name (up to 120 characters) on every filled row.")
        if not qty.isascii() or not qty.isdigit() or len(qty) > 10 or not 0 < int(qty) <= MAX_QTY:
            raise ValidationError("Each variant quantity must be a positive whole number.")
        key = normalize_text(label)
        if key in result:
            raise ValidationError("Each variant name must be unique. Combine duplicate rows.")
        result[key] = (label, int(qty))
    if not result:
        raise ValidationError("Enter at least one variant and its quantity.")
    return list(result.values())


def _expected(post, key):
    value = post.get(key, "")
    if not isinstance(value, str) or len(value) > 19:
        raise ValidationError("Stock preview expired. Reload the page.")
    try:
        return int(value)
    except (ValueError, OverflowError):
        raise ValidationError("Stock preview expired. Reload the page.")


@transaction.atomic
def split_product(source_id, seller_id, post, actor):
    allocations = _parse_rows(post)
    quantity = sum(qty for _, qty in allocations)
    # Serialize against grouping and existing order/stock edits. SQLite's
    # transaction and final balance verification also protect concurrent writes.
    seller = Seller.objects.select_for_update().get(pk=seller_id, is_active=True)
    products = list(StockProduct.objects.select_for_update().filter(seller=seller).order_by("pk"))
    source = next((p for p in products if p.pk == source_id and p.is_active), None)
    if source is None:
        raise ValidationError("The source product is no longer active.")
    available = current_available_qty(source)
    reserved = reserved_qty(source)
    if (available != _expected(post, "expected_available")
            or reserved != _expected(post, "expected_reserved")
            or (source.parent_group_id or 0) != _expected(post, "expected_group")):
        raise ValidationError("Stock or its product group changed. Reload and check the latest quantities before splitting.")
    if quantity > available:
        raise ValidationError(f"Only {max(0, available)} pieces are available to split. Reserved stock cannot be moved.")
    if source.parent_group_id:
        group = StockProductGroup.objects.select_for_update().filter(pk=source.parent_group_id, seller=seller).first()
        if group is None:
            raise ValidationError("The source parent is invalid.")
    else:
        target = post.get("parent_group_id", "new")
        if target == "new":
            name = " ".join(post.get("parent_name", "").split())
            if not name or len(name) > 255:
                raise ValidationError("Enter a valid parent product name.")
            if StockProductGroup.objects.filter(seller=seller, name__iexact=name).exists():
                raise ValidationError("That parent already exists. Choose it from the parent list.")
            group = StockProductGroup.objects.create(seller=seller, name=name)
        else:
            if not target.isdigit() or len(target) > 18:
                raise ValidationError("Choose a parent from the same shop.")
            group = StockProductGroup.objects.select_for_update().filter(pk=int(target), seller=seller).first()
            if group is None:
                raise ValidationError("Choose a parent from the same shop.")

    # Identify all destinations before recording any movement. Existing variants
    # may receive stock, but unrelated or duplicate products must not be merged.
    siblings = [p for p in products if p.parent_group_id == group.pk and p.is_active]
    if not source.parent_group_id:
        source_label = ORIGINAL_LABEL
        if any(normalize_text(p.variant_label) == normalize_text(source_label) for p in siblings):
            source_label = f"Unallocated (original SKU {source.pk})"
        source.parent_group = group
        source.variant_name = source_label
        source.save(update_fields=["parent_group", "variant_name"])

    destinations = []
    seen_ids = set()
    for label, qty in allocations:
        key = normalize_text(label)
        if key.startswith("unallocated (original sku"):
            raise ValidationError("Choose a real variant name rather than the original unallocated stock label.")
        matches = [p for p in siblings if normalize_text(p.variant_label) == key]
        if len(matches) > 1:
            raise ValidationError(f"More than one existing variant is named {label}. Resolve duplicate variant names first.")
        if matches:
            product = matches[0]
            if product.pk == source.pk:
                raise ValidationError("A product cannot be transferred to itself.")
        else:
            # The original SKU is intentionally not renamed, and newly created
            # children receive distinct identifiers and names.
            name = f"{group.name} {label}"
            if len(name) > 255:
                raise ValidationError("The combined parent and variant name is too long.")
            if (any(normalize_text(p.name) == normalize_text(name) or normalize_text(p.sku) == normalize_text(name)
                    for p in products)
                    or StockAlias.objects.filter(seller=seller, alias_text__iexact=name).exists()):
                raise ValidationError(f"{name} already exists as a product, code or alias. Group the existing product instead.")
            product = StockProduct.objects.create(
                seller=seller, name=name, parent_group=group, variant_name=label,
                product_type=label[:80], location=source.location, created_by=actor,
            )
            # The model generates the SKU in a separate queryset update.
            product.refresh_from_db(fields=["sku"])
            products.append(product)
            siblings.append(product)
        if product.pk in seen_ids:
            raise ValidationError("Choose each destination only once.")
        seen_ids.add(product.pk)
        destinations.append((product, qty))

    now = timezone.now()
    for product in [source, *(p for p, _ in destinations)]:
        snapshot = last_confirmed(product)
        if snapshot and snapshot.confirmed_at >= now:
            raise ValidationError("A stock confirmation has a future date. Correct it before transferring stock.")

    # Capture both sides. The available balance must change by the exact delta,
    # not just the sum of ledger rows (which could be hidden by a confirmation).
    before = {product.pk: current_available_qty(product) for product, _ in destinations}
    batch = uuid4().hex[:16].upper()
    remark = " ".join(post.get("remark", "").split())[:300]
    base_note = f"Variant transfer {batch}: {source.name} ({source.sku})"
    for product, qty in destinations:
        note = f"{base_note} → {product.name} ({product.sku}), {qty} pcs"
        if remark:
            note += f" · {remark}"
        StockMovement.objects.create(
            seller=seller, product=source, movement_type=StockMovement.ADJUSTMENT,
            qty_delta=-qty, note=note, created_at=now, created_by=actor,
        )
        StockMovement.objects.create(
            seller=seller, product=product, movement_type=StockMovement.ADJUSTMENT,
            qty_delta=qty, note=note, created_at=now, created_by=actor,
        )
    if current_available_qty(source) != available - quantity or reserved_qty(source) != reserved:
        raise ValidationError("Source balance changed unexpectedly. Nothing was saved.")
    for product, qty in destinations:
        if current_available_qty(product) != before[product.pk] + qty:
            raise ValidationError("Destination balance changed unexpectedly. Nothing was saved.")
    return group, quantity


@login_required
def split_variants(request, product_id):
    if not request.user.is_staff:
        return redirect("portal:dashboard")
    source = get_object_or_404(
        StockProduct.objects.select_related("seller", "parent_group"),
        pk=product_id, is_active=True, seller__is_active=True,
    )
    if request.method == "POST":
        try:
            group, quantity = split_product(source.pk, source.seller_id, request.POST, request.user)
        except (ValidationError, IntegrityError, OperationalError, Seller.DoesNotExist) as exc:
            messages.error(request, exc.messages[0] if isinstance(exc, ValidationError) else
                           "Stock is busy or the selection changed. Nothing was saved; reload and try again.")
        else:
            messages.success(request, f"{quantity} pieces transferred into variants. Total stock is unchanged.")
            return redirect(reverse("inventory:list") + "?" + urlencode({"seller_id": source.seller_id, "q": group.name}))
        source.refresh_from_db()
    available = current_available_qty(source)
    reserved = reserved_qty(source)
    groups = StockProductGroup.objects.filter(seller=source.seller).order_by("name")
    existing = StockProduct.objects.filter(
        seller=source.seller, is_active=True, parent_group_id=source.parent_group_id,
    ).exclude(pk=source.pk).order_by("variant_name", "name") if source.parent_group_id else []
    options = []
    if request.method == "POST":
        labels = request.POST.getlist("variant_name")[:MAX_VARIANTS]
        quantities = request.POST.getlist("variant_qty")[:MAX_VARIANTS]
        options = list(zip(labels, quantities))
    if not options:
        options = [("", ""), ("", "")]
    return render(request, "inventory/split_variants_v109.html", {
        "source": source, "available": available, "reserved": reserved,
        "current": available + reserved, "groups": groups, "existing": existing,
        "options": options, "parent_name": request.POST.get("parent_name", source.name),
        "selected_parent": request.POST.get("parent_group_id", "new"),
        "remark": request.POST.get("remark", ""),
    })
