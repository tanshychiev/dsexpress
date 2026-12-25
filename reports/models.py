from django.conf import settings
from django.db import models
from django.db.models import Q


class CODBankAlert(models.Model):
    """Immutable parsed incoming notification, not a bank statement."""
    transaction_id = models.CharField(max_length=80, unique=True)
    currency = models.CharField(max_length=3, choices=[("USD","USD"),("KHR","KHR")])
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    payer_name = models.CharField(max_length=200)
    account_suffix = models.CharField(max_length=8, blank=True)
    route = models.CharField(max_length=180)
    merchant = models.CharField(max_length=180)
    paid_at = models.DateTimeField(db_index=True)
    source = models.CharField(max_length=12, choices=[("telegram","Telegram"),("manual","Manual paste")], default="manual")
    telegram_chat = models.CharField(max_length=32, blank=True)
    telegram_sender = models.CharField(max_length=32, blank=True)
    telegram_message = models.CharField(max_length=32, blank=True)
    needs_review = models.BooleanField(default=False)
    conflict_reason = models.CharField(max_length=180, blank=True)
    imported_at = models.DateTimeField(auto_now_add=True)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    class Meta:
        ordering = ["-paid_at", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="cod_bank_amount_positive")]


class CODPayerAlias(models.Model):
    shipper = models.ForeignKey("masterdata.Shipper", on_delete=models.PROTECT)
    payer_key = models.CharField(max_length=64)
    payer_name = models.CharField(max_length=200)
    account_suffix = models.CharField(max_length=8)
    route = models.CharField(max_length=180)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    active = models.BooleanField(default=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["shipper","payer_key"], name="cod_payer_alias_unique")]


class CODAllocation(models.Model):
    alert = models.ForeignKey(CODBankAlert, on_delete=models.PROTECT, related_name="allocations")
    shipper = models.ForeignKey("masterdata.Shipper", on_delete=models.PROTECT)
    report_date = models.DateField()
    shift = models.CharField(max_length=12)
    currency = models.CharField(max_length=3)
    fingerprint = models.CharField(max_length=64)
    expected_amount = models.DecimalField(max_digits=14, decimal_places=2)
    method = models.CharField(max_length=12, choices=[("auto","Automatic recognized payer"),("amount","Automatic amount only"),("manual","Staff approval")])
    reason = models.CharField(max_length=240, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="approved_cod_allocations")
    approved_at = models.DateTimeField(auto_now_add=True)
    active = models.BooleanField(default=True)
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="released_cod_allocations")
    release_reason = models.CharField(max_length=240, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["alert"], condition=Q(active=True), name="one_active_cod_allocation")]
        indexes = [models.Index(fields=["report_date","shipper","shift","currency","active"], name="cod_match_group_idx")]


class CODReconState(models.Model):
    """One row: transaction serialization, polling cursor and feed health."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    revision = models.PositiveBigIntegerField(default=0)
    bot_id = models.CharField(max_length=32, blank=True)
    offset = models.PositiveBigIntegerField(default=0)
    first_connected_at = models.DateTimeField(null=True, blank=True)
    last_poll_at = models.DateTimeField(null=True, blank=True)
    last_received_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=240, blank=True)
    rejected_count = models.PositiveBigIntegerField(default=0)
    last_rejected_at = models.DateTimeField(null=True, blank=True)
    merchant = models.CharField(max_length=180, default="DailyShip by S.TAN")
    grace_hours = models.PositiveSmallIntegerField(default=12)


class CODOverdueNotice(models.Model):
    claim_fingerprint = models.CharField(max_length=64, unique=True)
    sent_at = models.DateTimeField(auto_now_add=True)
