from django.conf import settings
from django.db import models
from django.utils import timezone

class ParcelPhoto(models.Model):
    order = models.ForeignKey('orders.Order', on_delete=models.PROTECT)
    captured_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    captured_at = models.DateTimeField(default=timezone.now, db_index=True)
    jpeg = models.BinaryField(editable=False)

class Assignment(models.Model):
    shipper = models.ForeignKey('masterdata.Shipper', on_delete=models.PROTECT)
    date = models.DateField(db_index=True)
    period = models.CharField(max_length=2, choices=[('AM','Morning'),('PM','Afternoon'),('EV','Evening')])
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='dispatch_opened')
    assisted_reason = models.CharField(max_length=250, blank=True, default="")
    opened_at = models.DateTimeField()
    closes_at = models.DateTimeField(db_index=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='dispatch_verified')
    pp_batch = models.OneToOneField('deliverpp.PPDeliveryBatch', null=True, blank=True, on_delete=models.PROTECT)
    work_finished_at = models.DateTimeField(null=True, blank=True)
    work_finished_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="dispatch_finished_runs")
    telegram_summary_id = models.BigIntegerField(null=True, blank=True)
    telegram_sent_photos = models.PositiveIntegerField(default=0)
    telegram_final_updated = models.BooleanField(default=False)
    telegram_error = models.CharField(max_length=250, blank=True, default='')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['shipper','date'], condition=models.Q(closed_at__isnull=True), name='dispatch_one_open_per_day')]

class AssignmentItem(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name='items')
    order = models.ForeignKey('orders.Order', on_delete=models.PROTECT)
    photo = models.ForeignKey(ParcelPhoto, on_delete=models.PROTECT)
    reused_photo = models.BooleanField(default=False)
    route_position = models.PositiveIntegerField(null=True, blank=True)
    added_at = models.DateTimeField(default=timezone.now)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='dispatch_removed')
    removal_reason = models.CharField(max_length=250, blank=True, default='')

class Reservation(models.Model):
    order = models.OneToOneField('orders.Order', on_delete=models.PROTECT, primary_key=True)
    item = models.OneToOneField(AssignmentItem, on_delete=models.PROTECT)

class ControlScan(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name='control_scans')
    code = models.CharField(max_length=50)
    scanned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    scanned_at = models.DateTimeField(default=timezone.now)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='dispatch_control_voided')
    void_reason = models.CharField(max_length=250, blank=True, default='')

class DeliveryUpdate(models.Model):
    DELIVERED = 'DELIVERED'
    REMARK = 'REMARK'
    item = models.ForeignKey(AssignmentItem, on_delete=models.PROTECT, related_name='delivery_updates')
    kind = models.CharField(max_length=12, choices=[(DELIVERED,'Delivery draft'),(REMARK,'Remark')])
    note = models.TextField(blank=True, default='')
    support_queue = models.PositiveSmallIntegerField(default=0, choices=[(0,'Unassigned'),(1,'Left'),(2,'Right')], db_index=True)
    support_voice_reason = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='dispatch_delivery_updates')
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    jpeg = models.BinaryField(null=True, editable=False)
    has_photo = models.BooleanField(default=False)
    telegram_message_id = models.BigIntegerField(null=True, blank=True)
    telegram_chat_id = models.CharField(max_length=80, blank=True, default='')
    telegram_error = models.CharField(max_length=250, blank=True, default='')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='dispatch_reviewed_updates')
    review_status = models.CharField(max_length=10, choices=[('PENDING','Pending'),('APPROVED','Approved'),('REJECTED','Rejected')], default='PENDING')
    review_reason = models.CharField(max_length=250, blank=True, default='')
    purged_at = models.DateTimeField(null=True, blank=True)
    shipper_seen_message_id = models.PositiveBigIntegerField(default=0)
    cash_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    cash_khr = models.PositiveBigIntegerField(null=True, blank=True)
    aba_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    aba_khr = models.PositiveBigIntegerField(null=True, blank=True)
    payment_rate = models.PositiveIntegerField(null=True, blank=True)
    expected_cod = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    staff_reason = models.CharField(max_length=250, blank=True, default='')
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='dispatch_voided_deliveries')
    void_reason = models.CharField(max_length=250, blank=True, default='')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['item'], condition=models.Q(kind='DELIVERED', voided_at__isnull=True), name='dispatch_active_delivery_draft')]


class ReturnRecord(models.Model):
    # Records a shipper's physical return only. Never changes Order or PP statuses.
    item = models.ForeignKey(AssignmentItem, on_delete=models.PROTECT, related_name='return_records')
    photo = models.ForeignKey(ParcelPhoto, on_delete=models.PROTECT, related_name='return_records')
    note = models.CharField(max_length=500, blank=True, default='')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='dispatch_return_records')
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    staff_reason = models.CharField(max_length=250, blank=True, default='')
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='dispatch_voided_returns')
    void_reason = models.CharField(max_length=250, blank=True, default='')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['item'], condition=models.Q(voided_at__isnull=True), name='dispatch_active_return_record')]



class SupportMessage(models.Model):
    case = models.ForeignKey(DeliveryUpdate, on_delete=models.PROTECT, related_name='support_messages')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    text = models.TextField(blank=True, default='')
    audio = models.BinaryField(null=True, editable=False)
    audio_type = models.CharField(max_length=40, blank=True, default='')
    image = models.BinaryField(null=True, editable=False)
    has_image = models.BooleanField(default=False)
    from_staff = models.BooleanField(default=False)
    system = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
