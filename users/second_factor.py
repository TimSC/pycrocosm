from django.db import transaction

from . import totp, webauthn
from .models import SecondFactor


@transaction.atomic
def verify(request, user, data, *, disable=False):
    device = SecondFactor.objects.select_for_update().filter(user=user).first()
    if device is None:
        return not disable

    if device.method == SecondFactor.Method.TOTP:
        valid = totp.verify(device, data.get('totp_code', ''))
    elif device.method == SecondFactor.Method.WEBAUTHN:
        purpose = 'disable' if disable else 'login'
        valid = webauthn.verify(request, device, data.get('webauthn_response', ''), purpose)
    else:
        return False

    if valid and disable:
        device.delete()
    return valid
