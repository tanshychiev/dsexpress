from __future__ import annotations

import json
import ast
from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from masterdata.models import Seller, Shipper


# ============================================================
# IMPORT BATCH
# ============================================================

class ImportBatch(models.Model):
    filename = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"ImportBatch {self.id} - {self.filename}"


# ============================================================
# BULK UPDATE BATCH
# ============================================================

class BulkUpdateBatch(models.Model):
    filename = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"BulkUpdateBatch {self.id} - {self.filename}"


# ============================================================
# ORDER SETTINGS
# ============================================================

class OrderSetting(models.Model):
    usd_to_khr = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("4100"),
        help_text="Exchange rate: 1 USD = ? KHR",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Order Setting"
        verbose_name_plural = "Order Settings"

    def __str__(self) -> str:
        return f"Rate: 1$ = {self.usd_to_khr}៛"

    @staticmethod
    def get_rate() -> Decimal:
        obj = OrderSetting.objects.first()
        if not obj:
            obj = OrderSetting.objects.create(usd_to_khr=Decimal("4100"))
        return obj.usd_to_khr


# ============================================================
# ORDER
# ============================================================

class Order(models.Model):
    STATUS_CREATED = "CREATED"
    STATUS_INBOUND = "INBOUND"
    STATUS_OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    STATUS_DELIVERED = "DELIVERED"
    STATUS_RETURNING = "RETURNING"
    STATUS_RETURNED = "RETURNED"
    STATUS_PROVINCE_ASSIGNED = "PROVINCE_ASSIGNED"
    STATUS_RETURN_ASSIGNED = "RETURN_ASSIGNED"
    STATUS_VOID = "VOID"

    STATUS_CHOICES = [
        (STATUS_CREATED, "CREATED"),
        (STATUS_INBOUND, "INBOUND"),
        (STATUS_OUT_FOR_DELIVERY, "DELIVERING"),
        (STATUS_DELIVERED, "DELIVERED"),
        (STATUS_RETURNING, "RETURNING"),
        (STATUS_RETURNED, "RETURNED"),
        (STATUS_PROVINCE_ASSIGNED, "PROVINCE_ASSIGNED"),
        (STATUS_RETURN_ASSIGNED, "RETURN_ASSIGNED"),
        (STATUS_VOID, "VOID"),
    ]

    tracking_no = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
    )

    seller = models.ForeignKey(
        Seller,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    seller_code = models.CharField(max_length=50, blank=True, default="")
    seller_name = models.CharField(max_length=255, blank=True, null=True)
    seller_order_code = models.CharField(max_length=100, blank=True, null=True)

    product_desc = models.CharField(max_length=255, blank=True, null=True)
    quantity = models.IntegerField(default=1)

    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    cod = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    additional_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    province_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    receiver_name = models.CharField(max_length=200, blank=True, null=True)
    receiver_phone = models.CharField(max_length=50, blank=True, null=True)
    receiver_address = models.TextField(blank=True, null=True)

    remark = models.TextField(blank=True, null=True)
    reason = models.TextField(blank=True, null=True)

    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_CREATED,
        db_index=True,
    )

    delivery_shipper = models.ForeignKey(
        Shipper,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="delivery_orders",
    )

    import_batch = models.ForeignKey(
        ImportBatch,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="orders",
    )

    print_count = models.PositiveIntegerField(default=0)

    # soft delete
    is_deleted = models.BooleanField(default=False, db_index=True)
    deleted_at = models.DateTimeField(blank=True, null=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deleted_orders",
    )

    # lock protection
    is_locked = models.BooleanField(default=False, db_index=True)
    locked_at = models.DateTimeField(blank=True, null=True)
    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="locked_orders",
    )

    # report / operation fields
    done_at = models.DateField(blank=True, null=True, db_index=True)
    clear_delivery = models.BooleanField(default=False, db_index=True)

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(blank=True, null=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="updated_orders",
    )

    class Meta:
        ordering = ["-id"]

    def soft_delete(self, user=None):
        self.is_deleted = True
        self.deleted_at = timezone.now()
        self.deleted_by = user
        self.save(update_fields=["is_deleted", "deleted_at", "deleted_by"])

    def restore(self):
        self.is_deleted = False
        self.deleted_at = None
        self.deleted_by = None
        self.save(update_fields=["is_deleted", "deleted_at", "deleted_by"])

    def lock(self, user=None):
        self.is_locked = True
        self.locked_at = timezone.now()
        self.locked_by = user
        self.save(update_fields=["is_locked", "locked_at", "locked_by"])

    def unlock(self):
        self.is_locked = False
        self.locked_at = None
        self.locked_by = None
        self.save(update_fields=["is_locked", "locked_at", "locked_by"])

    def save(self, *args, **kwargs):
        """
        done_at is used by Delivery Report.

        DELIVERED and RETURNED are done statuses.
        Other statuses should not keep done_at, otherwise they may wrongly appear
        in the done/return-done report.
        """
        done_statuses = [
            self.STATUS_DELIVERED,
            self.STATUS_RETURNED,
            "DONE", "SENT",
        ]

        old_done_at = self.done_at
        if self.status in done_statuses and not self.done_at:
            self.done_at = timezone.localdate()

        if self.status not in done_statuses and self.done_at:
            self.done_at = None

        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "status" in update_fields and old_done_at != self.done_at:
            kwargs["update_fields"] = set(update_fields) | {"done_at"}
        # Keep ordinary order saves and inventory signal writes in one transaction.
        # Explicit inventory callers suppress the signal for just this save.
        try:
            with transaction.atomic(using=kwargs.get("using") or self._state.db):
                super().save(*args, **kwargs)
        finally:
            self._skip_stock_signal = False

    def __str__(self) -> str:
        return self.tracking_no or f"Order {self.id}"


# ============================================================
# BULK UPDATE ROW
# ============================================================

class BulkUpdateRow(models.Model):
    batch = models.ForeignKey(
        BulkUpdateBatch,
        on_delete=models.CASCADE,
        related_name="rows",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="bulk_update_rows",
    )

    tracking_no = models.CharField(max_length=50, blank=True, default="")
    status = models.CharField(max_length=30, blank=True, default="")

    before_json = models.TextField(null=True, blank=True)
    after_json = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    @staticmethod
    def _decode_snapshot(raw):
        # Older releases wrote str(dict) to TextField, not JSON.
        if not raw or len(raw) > 100000:
            return {}
        try:
            value = json.loads(raw)
        except (ValueError, TypeError):
            try:
                value = ast.literal_eval(raw)
            except (ValueError, SyntaxError, TypeError, RecursionError):
                return {}
        return value if isinstance(value, dict) else {}

    def before(self):
        return self._decode_snapshot(self.before_json)

    def after(self):
        return self._decode_snapshot(self.after_json)

    def __str__(self) -> str:
        return f"BulkUpdateRow #{self.id} - {self.tracking_no}"


# ============================================================
# ORDER ACTIVITY (TIMELINE)
# ============================================================

class OrderActivity(models.Model):
    ACTION_CREATE = "create"
    ACTION_EDIT = "edit"
    ACTION_INBOUND = "inbound"
    ACTION_ASSIGN = "assign"
    ACTION_OUT_FOR_DELIVERY = "out_for_delivery"
    ACTION_DELIVERED = "delivered"
    ACTION_RETURNED = "returned"
    ACTION_RETURN_ASSIGNED = "return_assigned"
    ACTION_VOID = "void"
    ACTION_DELETE = "delete"
    ACTION_RESTORE = "restore"
    ACTION_LOCK = "lock"
    ACTION_UNLOCK = "unlock"
    ACTION_PRINT = "print"

    ACTION_CHOICES = [
        (ACTION_CREATE, "Create"),
        (ACTION_EDIT, "Edit"),
        (ACTION_INBOUND, "Inbound"),
        (ACTION_ASSIGN, "Assign"),
        (ACTION_OUT_FOR_DELIVERY, "Out For Delivery"),
        (ACTION_DELIVERED, "Delivered"),
        (ACTION_RETURNED, "Returned"),
        (ACTION_RETURN_ASSIGNED, "Return Assigned"),
        (ACTION_VOID, "Void"),
        (ACTION_DELETE, "Delete"),
        (ACTION_RESTORE, "Restore"),
        (ACTION_LOCK, "Lock"),
        (ACTION_UNLOCK, "Unlock"),
        (ACTION_PRINT, "Print"),
    ]

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="activities",
    )

    action = models.CharField(max_length=50, choices=ACTION_CHOICES)
    old_status = models.CharField(max_length=30, blank=True, default="")
    new_status = models.CharField(max_length=30, blank=True, default="")

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_activity_actor",
    )

    shipper = models.ForeignKey(
        Shipper,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_activity_shipper",
    )

    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.order.tracking_no} | {self.action} | {self.created_at}"


# ============================================================
# AUDIT LOG
# ============================================================

class AuditLog(models.Model):
    MODULE_ORDER = "order"
    MODULE_IMPORT = "import"
    MODULE_BULK_UPDATE = "bulk_update"
    MODULE_CLEAR_PP = "clearpp"
    MODULE_RETURN = "return"

    MODULE_CHOICES = [
        (MODULE_ORDER, "Order"),
        (MODULE_IMPORT, "Import"),
        (MODULE_BULK_UPDATE, "Bulk Update"),
        (MODULE_CLEAR_PP, "Clear PP"),
        (MODULE_RETURN, "Return"),
    ]

    ACTION_CREATE = "create"
    ACTION_UPDATE = "update"
    ACTION_DELETE = "delete"
    ACTION_RESTORE = "restore"
    ACTION_LOCK = "lock"
    ACTION_UNLOCK = "unlock"
    ACTION_ASSIGN_SHIPPER = "assign_shipper"
    ACTION_CHANGE_STATUS = "change_status"
    ACTION_IMPORT = "import"
    ACTION_ROLLBACK_IMPORT = "rollback_import"
    ACTION_PRINT = "print"

    ACTION_CHOICES = [
        (ACTION_CREATE, "Create"),
        (ACTION_UPDATE, "Update"),
        (ACTION_DELETE, "Delete"),
        (ACTION_RESTORE, "Restore"),
        (ACTION_LOCK, "Lock"),
        (ACTION_UNLOCK, "Unlock"),
        (ACTION_ASSIGN_SHIPPER, "Assign Shipper"),
        (ACTION_CHANGE_STATUS, "Change Status"),
        (ACTION_IMPORT, "Import"),
        (ACTION_ROLLBACK_IMPORT, "Rollback Import"),
        (ACTION_PRINT, "Print"),
    ]

    module = models.CharField(max_length=50, choices=MODULE_CHOICES)
    object_id = models.PositiveIntegerField()
    object_repr = models.CharField(max_length=255)

    action = models.CharField(max_length=50, choices=ACTION_CHOICES)
    field_name = models.CharField(max_length=100, blank=True)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    note = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="order_audit_logs",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.module} | {self.action} | {self.object_repr}"

# ============================================================
# GLOBAL SYSTEM LOCK
# ============================================================
class SystemLock(models.Model):
    """
    Singleton lock used while a staff member is editing a downloaded Excel file.

    When active, staff can still view/search the internal system, but normal
    data-changing requests are blocked by SystemLockMiddleware. The locker
    (or a superuser) may upload the Bulk Update file and may unlock the system.
    """

    active = models.BooleanField(default=False, db_index=True)
    reason = models.TextField(blank=True, default="")
    locked_at = models.DateTimeField(blank=True, null=True)
    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="system_locks_created",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "System Lock"
        verbose_name_plural = "System Lock"

    def __str__(self) -> str:
        if not self.active:
            return "System unlocked"
        who = self.locked_by.username if self.locked_by_id else "Unknown"
        return f"System locked by {who}: {self.reason}"

    @classmethod
    def get_lock(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def activate(self, *, user, reason: str):
        self.active = True
        self.reason = (reason or "").strip()
        self.locked_by = user
        self.locked_at = timezone.now()
        self.save(update_fields=["active", "reason", "locked_by", "locked_at", "updated_at"])

    def release(self):
        self.active = False
        self.reason = ""
        self.locked_by = None
        self.locked_at = None
        self.save(update_fields=["active", "reason", "locked_by", "locked_at", "updated_at"])


class OrderWorksheet(models.Model):
    """Shared saved DS Sheets draft, separate from imported orders."""
    name = models.CharField(max_length=160)
    name_seed = models.CharField(max_length=160, blank=True, default="")
    state = models.JSONField(default=dict)
    revision = models.PositiveBigIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, related_name="created_order_worksheets")
    editors = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="edited_order_worksheets", blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    imported_batch = models.ForeignKey(ImportBatch, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="sheet_worksheets")
    imported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]

    def __str__(self):
        return self.name

    
class OrderWorksheetPresence(models.Model):
    """Short-lived foreground tab selection, independent of saved sheet edits."""
    worksheet = models.ForeignKey(OrderWorksheet, on_delete=models.CASCADE, related_name="presence")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    client_id = models.CharField(max_length=32)
    active_row = models.CharField(max_length=32)
    active_col = models.PositiveSmallIntegerField()
    anchor_row = models.CharField(max_length=32)
    anchor_col = models.PositiveSmallIntegerField()
    last_seen = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["worksheet", "user", "client_id"], name="unique_worksheet_presence_tab")]
        indexes = [models.Index(fields=["worksheet", "last_seen"], name="worksheet_presence_seen_idx")]
