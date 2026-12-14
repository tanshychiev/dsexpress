from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('shipdispatch', '0008_supportmessage_image')]
    operations = [
        migrations.AddField(model_name='deliveryupdate', name='support_queue', field=models.PositiveSmallIntegerField(default=0, choices=[(0,'Unassigned'),(1,'Left'),(2,'Right')], db_index=True)),
        migrations.AddField(model_name='deliveryupdate', name='support_voice_reason', field=models.BooleanField(default=False)),
    ]
