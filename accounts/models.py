from django.conf import settings
from django.db import models


class Account(models.Model):
    ACCOUNT_TYPE_STAFF = "staff"
    ACCOUNT_TYPE_SELLER = "seller"
    ACCOUNT_TYPE_SHIPPER = "shipper"

    ACCOUNT_TYPE_CHOICES = [
        (ACCOUNT_TYPE_STAFF, "Staff"),
        (ACCOUNT_TYPE_SELLER, "Seller"),
        (ACCOUNT_TYPE_SHIPPER, "Shipper"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="account",
    )

    account_type = models.CharField(
        max_length=20,
        choices=ACCOUNT_TYPE_CHOICES,
        default=ACCOUNT_TYPE_STAFF,
    )

    seller = models.ForeignKey(
        "masterdata.Seller",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="account_rows",
    )

    shipper = models.ForeignKey(
        "masterdata.Shipper",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="account_rows",
    )

    # Seller-specific role. It is intentionally separate from Django Group,
    # because every shop owns its own roles and permissions.
    seller_role = models.ForeignKey(
        "customerportal.SellerPortalRole",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="accounts",
    )

    # True only for Seller.portal_user. The owner always has full access.
    is_seller_owner = models.BooleanField(default=False)

    # Optional handwritten signature used on operational receipts created by this user.
    signature = models.ImageField(
        upload_to="user_signatures/",
        blank=True,
        null=True,
    )

    # Soft-delete fields. Archived accounts keep their history and audit trail.
    is_archived = models.BooleanField(default=False)
    archived_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["seller", "account_type", "is_archived"]),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.get_account_type_display()}"

    def save(self, *args, **kwargs):
        if self.account_type == self.ACCOUNT_TYPE_STAFF:
            self.seller = None
            self.shipper = None
            self.seller_role = None
            self.is_seller_owner = False

        elif self.account_type == self.ACCOUNT_TYPE_SELLER:
            self.shipper = None
            if self.seller_id is None:
                self.seller_role = None
                self.is_seller_owner = False

        elif self.account_type == self.ACCOUNT_TYPE_SHIPPER:
            self.seller = None
            self.seller_role = None
            self.is_seller_owner = False

        super().save(*args, **kwargs)


class LiveScanDraft(models.Model):
    """One persistent, isolated scan queue per staff user and workflow."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    workflow = models.CharField(max_length=16, choices=[
        ("pp", "Assign PP"), ("province", "Assign Province"), ("cod", "Province COD"),
    ])
    data = models.JSONField(default=dict)
    revision = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "workflow"], name="unique_staff_live_scan_workflow"),
        ]


class NavigationPin(models.Model):
    """Personal shortcuts; do not grant access to a page."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    path = models.CharField(max_length=250)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'path'], name='unique_ds_user_navigation_pin')]
        ordering = ['created_at', 'pk']


class OneTimeLoginCode(models.Model):
    """Short-lived bearer credential; only the SHA-256 digest is persisted."""
    digest = models.CharField(max_length=64, unique=True)
    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ds_qr_login_codes')
    issuer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ds_issued_qr_codes')
    fingerprint = models.CharField(max_length=64)
    issuer_fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
