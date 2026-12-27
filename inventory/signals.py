"""Synchronize ordinary model edits; explicit create/import services remain authoritative."""
from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver
from orders.models import Order
from .services import sync_order_status_stock, sync_excel_order_stock, CLOSED_STOCK_STATUSES


@receiver(pre_save, sender=Order)
def remember_old_order(sender, instance, raw=False, using=None, **kwargs):
    instance._old_stock_order = None
    if not raw and instance.pk and not getattr(instance, "_skip_stock_signal", False):
        instance._old_stock_order = (Order.objects.using(using).select_for_update()
            .filter(pk=instance.pk).values("status", "seller_id", "product_desc", "quantity", "is_deleted").first())


@receiver(post_save, sender=Order)
def sync_stock_after_order_save(sender, instance, created, raw=False, using=None, **kwargs):
    if raw or created or getattr(instance, "_skip_stock_signal", False):
        return
    old = getattr(instance, "_old_stock_order", None)
    if not old or old["is_deleted"] or instance.is_deleted:
        return
    # Use persisted fields, not other unsaved attributes on update_fields saves.
    saved = Order.objects.using(using).get(pk=instance.pk)
    actor = saved.updated_by
    changed = any(old[key] != getattr(saved, key) for key in ("seller_id", "product_desc", "quantity"))
    if changed:
        new_status = saved.status
        if old["status"] != new_status and old["status"] in CLOSED_STOCK_STATUSES:
            raise ValueError("Reopen the order before changing its goods in a separate edit.")
        saved.status = old["status"]
        sync_excel_order_stock(saved, old["product_desc"], old["quantity"], actor=actor, old_seller_id=old["seller_id"])
        saved.status = new_status
        instance.product_desc, instance.quantity = saved.product_desc, saved.quantity
    if old["status"] != saved.status:
        sync_order_status_stock(order=saved, old_status=old["status"], new_status=saved.status, actor=actor)
