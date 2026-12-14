from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('shipdispatch', '0006_supportmessage')]
    operations = [migrations.AddField(model_name='deliveryupdate', name='shipper_seen_message_id', field=models.PositiveBigIntegerField(default=0))]
