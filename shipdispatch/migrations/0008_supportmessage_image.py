from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('shipdispatch', '0007_support_feedback_seen')]
    operations = [migrations.AddField(model_name='supportmessage', name='image', field=models.BinaryField(null=True, editable=False)), migrations.AddField(model_name='supportmessage', name='has_image', field=models.BooleanField(default=False))]
