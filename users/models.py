from django.db import models
from django.contrib.auth.models import User
from django.db.models import signals
from django.dispatch import receiver
from django.db.models.signals import post_save

# https://docs.djangoproject.com/en/1.11/topics/auth/customizing/#extending-the-existing-user-model
class UserData(models.Model):
	user = models.OneToOneField(User, on_delete=models.CASCADE)
	home_lat = models.FloatField(default=0.0)
	home_lon = models.FloatField(default=0.0)
	home_zoom = models.IntegerField(default=-1)
	description = models.TextField(default="")
	languages = models.TextField(default="")

@receiver(post_save, sender=User)
def user_post_save(sender, instance, signal, *args, **kwargs):
	# Creates user profile
	profile, new = UserData.objects.get_or_create(user=instance)

class UserPreference(models.Model):
	user = models.ForeignKey(User, on_delete=models.CASCADE)
	key = models.CharField(max_length=255)
	value = models.CharField(max_length=255)



class SecondFactor(models.Model):
    class Method(models.TextChoices):
        TOTP = 'totp', 'Authenticator app'
        WEBAUTHN = 'webauthn', 'Security key or passkey'

    method = models.CharField(max_length=8, choices=Method, default=Method.TOTP)
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    secret = models.CharField(max_length=32, editable=False, blank=True)
    last_step = models.BigIntegerField(default=-1)
    failures = models.PositiveSmallIntegerField(default=0)
    retry_at = models.BigIntegerField(default=0)
    credential_id = models.BinaryField(null=True, editable=False)
    public_key = models.BinaryField(null=True, editable=False)
    sign_count = models.PositiveBigIntegerField(default=0)
    passwordless = models.BooleanField(default=False)
    recovery_code_hashes = models.JSONField(default=list, editable=False)


class WebAuthnChallenge(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    value = models.CharField(max_length=86, unique=True)
    expires_at = models.DateTimeField(db_index=True)


class PasswordAttempt(models.Model):
    address = models.CharField(max_length=45, primary_key=True)
    expires_at = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField()
