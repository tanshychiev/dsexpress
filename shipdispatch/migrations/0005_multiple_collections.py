from django.db import migrations, models
from django.utils import timezone


def close_expired(apps, schema_editor):
    Assignment = apps.get_model('shipdispatch', 'Assignment')
    now = timezone.now()
    Assignment.objects.using(schema_editor.connection.alias).filter(closed_at__isnull=True, closes_at__lte=now).update(closed_at=now)


class Migration(migrations.Migration):
    dependencies = [('shipdispatch', '0004_delivery_updates')]
    operations = [
        migrations.RunPython(close_expired, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name='assignment', name='dispatch_one_per_period'),
        migrations.AddConstraint(model_name='assignment', constraint=models.UniqueConstraint(fields=['shipper', 'date'], condition=models.Q(closed_at__isnull=True), name='dispatch_one_open_per_day')),
    ]
