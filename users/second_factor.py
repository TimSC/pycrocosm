from django.db import transaction

from . import totp, webauthn
from .models import SecondFactor


@transaction.atomic
def verify(request, user, data, *, purpose='login'):
    device = SecondFactor.objects.select_for_update().filter(user=user).first()
    if device is None:
        return purpose == 'login'

    if device.method == SecondFactor.Method.TOTP:
        valid = purpose in ('login', 'disable') and totp.verify(device, data.get('totp_code', ''))
    elif device.method == SecondFactor.Method.WEBAUTHN:
        if purpose == 'passwordless' and not device.passwordless:
            return False
        valid = webauthn.verify(request, device, data.get('webauthn_response', ''), purpose)
    else:
        return False

    if valid and purpose == 'disable':
        device.delete()
    elif valid and purpose in ('enable-passwordless', 'disable-passwordless'):
        device.passwordless = purpose == 'enable-passwordless'
        device.save(update_fields=['passwordless'])
    return valid
