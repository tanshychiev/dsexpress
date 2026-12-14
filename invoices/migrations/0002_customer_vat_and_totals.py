import decimal
from django.db import migrations, models
import django.db.models.deletion


def preserve_old_item_totals(apps, schema_editor):
    Item = apps.get_model('invoices', 'InvoiceItem')
    db = schema_editor.connection.alias
    for item in Item.objects.using(db).all().iterator():
        old_total = (decimal.Decimal(item.quantity) * item.unit_fee).quantize(decimal.Decimal('0.01'))
        Item.objects.using(db).filter(pk=item.pk).update(total_amount=old_total)


class Migration(migrations.Migration):
    dependencies = [('invoices', '0001_initial')]
    operations = [
        migrations.CreateModel(name='InvoiceCustomer', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=255)),
            ('name_key', models.CharField(editable=False, max_length=255, unique=True)),
            ('phone', models.CharField(blank=True, max_length=60)),
            ('vattin', models.CharField(blank=True, max_length=60)),
            ('address', models.TextField(blank=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
        ]),
        migrations.AddField(model_name='invoice', name='customer', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='invoices', to='invoices.invoicecustomer')),
        migrations.AddField(model_name='invoice', name='vat_mode', field=models.CharField(choices=[('EXCLUDED','VAT Excluded (add 10%)'),('INCLUDED','VAT Included (within amount)'),('NONE','No VAT')], default='EXCLUDED', max_length=8)),
        migrations.AlterField(model_name='invoice', name='vat_percent', field=models.DecimalField(decimal_places=2, default=decimal.Decimal('10.00'), max_digits=5)),
        migrations.AddField(model_name='invoiceitem', name='total_amount', field=models.DecimalField(decimal_places=2, default=decimal.Decimal('0.00'), max_digits=16)),
        migrations.AlterField(model_name='invoiceitem', name='unit_fee', field=models.DecimalField(decimal_places=2, default=decimal.Decimal('0.00'), max_digits=14)),
        migrations.RunPython(preserve_old_item_totals, migrations.RunPython.noop),
    ]
