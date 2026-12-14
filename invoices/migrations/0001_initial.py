# Original invoices schema, already applied to your database.
# Restores migration HISTORY (does not run again when marked applied).
import decimal
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name='InvoiceSequence', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('year', models.PositiveIntegerField(unique=True)),
            ('last_number', models.PositiveIntegerField(default=0)),
        ]),
        migrations.CreateModel(name='Invoice', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('number', models.CharField(max_length=24, unique=True)),
            ('date', models.DateField()),
            ('due_date', models.DateField(blank=True, null=True)),
            ('customer_name', models.CharField(max_length=255)),
            ('customer_address', models.TextField(blank=True)),
            ('customer_phone', models.CharField(blank=True, max_length=60)),
            ('customer_vattin', models.CharField(blank=True, max_length=60)),
            ('currency', models.CharField(choices=[('KHR', 'KHR'), ('USD', 'USD')], default='KHR', max_length=3)),
            ('vat_percent', models.DecimalField(decimal_places=2, default=decimal.Decimal('0.00'), max_digits=5)),
            ('notes', models.TextField(blank=True)),
            ('status', models.CharField(choices=[('DRAFT','Draft'),('ISSUED','Issued'),('VOID','Void')], default='DRAFT', max_length=8)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
        ], options={'ordering':['-date', '-id']}),
        migrations.CreateModel(name='InvoiceItem', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('location', models.CharField(blank=True, max_length=100)),
            ('receiver_phone', models.CharField(blank=True, max_length=60)),
            ('description', models.CharField(max_length=255)),
            ('quantity', models.PositiveIntegerField(default=1)),
            ('unit_fee', models.DecimalField(decimal_places=2, max_digits=14)),
            ('invoice', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items', to='invoices.invoice')),
        ]),
    ]
