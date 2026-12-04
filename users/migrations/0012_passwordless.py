from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('users', '0011_passwordattempt'),
    ]

    operations = [
        migrations.AddField(
            model_name='secondfactor',
            name='passwordless',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='webauthnchallenge',
            name='user',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='webauthnchallenge',
            name='value',
            field=models.CharField(max_length=86, unique=True),
        ),
        migrations.AddField(
            model_name='webauthnchallenge',
            name='expires_at',
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
    ]
