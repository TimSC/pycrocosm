from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('users', '0009_totpdevice'),
    ]

    operations = [
        migrations.RenameModel(old_name='TOTPDevice', new_name='SecondFactor'),
        migrations.AddField(
            model_name='secondfactor',
            name='method',
            field=models.CharField(
                choices=[('totp', 'Authenticator app'), ('webauthn', 'Security key or passkey')],
                default='totp', max_length=8,
            ),
        ),
        migrations.AlterField(
            model_name='secondfactor',
            name='secret',
            field=models.CharField(blank=True, editable=False, max_length=32),
        ),
        migrations.AddField(
            model_name='secondfactor',
            name='credential_id',
            field=models.BinaryField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name='secondfactor',
            name='public_key',
            field=models.BinaryField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name='secondfactor',
            name='sign_count',
            field=models.PositiveBigIntegerField(default=0),
        ),
        migrations.CreateModel(
            name='WebAuthnChallenge',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('value', models.CharField(max_length=86)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
