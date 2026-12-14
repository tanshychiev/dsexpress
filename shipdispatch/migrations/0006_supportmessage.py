from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone
class Migration(migrations.Migration):
    dependencies=[('shipdispatch','0005_multiple_collections'),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name='SupportMessage',fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('text',models.TextField(blank=True,default='')),('audio',models.BinaryField(null=True,editable=False)),('audio_type',models.CharField(max_length=40,blank=True,default='')),('from_staff',models.BooleanField(default=False)),('system',models.BooleanField(default=False)),('created_at',models.DateTimeField(default=django.utils.timezone.now)),('author',models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to=settings.AUTH_USER_MODEL)),('case',models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name='support_messages',to='shipdispatch.deliveryupdate'))])]
