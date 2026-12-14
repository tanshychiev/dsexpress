from decimal import Decimal, ROUND_HALF_UP
from django.db import models

MONEY = Decimal('0.01')


class InvoiceSequence(models.Model):
    year = models.PositiveIntegerField(unique=True)
    last_number = models.PositiveIntegerField(default=0)


class InvoiceCustomer(models.Model):
    name = models.CharField(max_length=255)
    name_key = models.CharField(max_length=255, unique=True, editable=False)
    phone = models.CharField(max_length=60, blank=True)
    vattin = models.CharField(max_length=60, blank=True)
    address = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.name_key = self.name.casefold()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Invoice(models.Model):
    STATUS = [('DRAFT', 'Draft'), ('ISSUED', 'Issued'), ('VOID', 'Void')]
    CURRENCIES = [('KHR', 'KHR'), ('USD', 'USD')]
    VAT_MODES = [('EXCLUDED', 'VAT Excluded (add 10%)'), ('INCLUDED', 'VAT Included (within amount)'), ('NONE', 'No VAT')]
    number = models.CharField(max_length=24, unique=True)
    date = models.DateField()
    due_date = models.DateField(blank=True, null=True)
    customer = models.ForeignKey(InvoiceCustomer, on_delete=models.SET_NULL, null=True, blank=True, related_name='invoices')
    customer_name = models.CharField(max_length=255)
    customer_address = models.TextField(blank=True)
    customer_phone = models.CharField(max_length=60, blank=True)
    customer_vattin = models.CharField(max_length=60, blank=True)
    currency = models.CharField(max_length=3, choices=CURRENCIES, default='KHR')
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('10.00'))
    vat_mode = models.CharField(max_length=8, choices=VAT_MODES, default='EXCLUDED')
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=STATUS, default='DRAFT')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-id']

    @property
    def entered_total(self):
        return sum((item.total for item in self.items.all()), Decimal('0.00'))

    @property
    def subtotal(self):
        gross = self.entered_total
        rate = self.vat_percent / Decimal('100')
        if self.vat_mode == 'INCLUDED' and rate:
            return (gross / (Decimal('1') + rate)).quantize(MONEY, rounding=ROUND_HALF_UP)
        return gross

    @property
    def tax(self):
        if self.vat_mode == 'NONE':
            return Decimal('0.00')
        if self.vat_mode == 'INCLUDED':
            return self.entered_total - self.subtotal
        return (self.subtotal * self.vat_percent / Decimal('100')).quantize(MONEY, rounding=ROUND_HALF_UP)

    @property
    def grand_total(self):
        return self.subtotal + self.tax

    def __str__(self):
        return self.number


class InvoiceItem(models.Model):
    invoice = models.ForeignKey(Invoice, related_name='items', on_delete=models.CASCADE)
    # Retained for old invoices / backward compatible database records.
    location = models.CharField(max_length=100, blank=True)
    receiver_phone = models.CharField(max_length=60, blank=True)
    description = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1)
    unit_fee = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    total_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0.00'))

    @property
    def total(self):
        return self.total_amount
