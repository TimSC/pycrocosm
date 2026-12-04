from django.db import transaction

from . import recovery_codes, totp, webauthn
from .models import SecondFactor
from .security_email import notify_account


@transaction.atomic
def verify(request, user, data, *, purpose='login', expected_factor=None):
    device = SecondFactor.objects.select_for_update().filter(user=user).first()
    if expected_factor is not None and (device is None or device.pk != expected_factor):
        return False
    if device is None:
        return purpose == 'login'

    if purpose == 'recover':
        if not recovery_codes.can_remove(request, device):
            return False
        remove_factor(user, device)
        request.session.pop('second_factor_recovery', None)
        return True

    if purpose == 'login' and data.get('recovery_code'):
        return recovery_codes.consume(request, device, data['recovery_code'])

    if device.method == SecondFactor.Method.TOTP:
        valid = purpose in ('login', 'disable', 'recovery-codes') and totp.verify(device, data.get('totp_code', ''))
    elif device.method == SecondFactor.Method.WEBAUTHN:
        if purpose == 'passwordless' and not device.passwordless:
            return False
        valid = webauthn.verify(request, device, data.get('webauthn_response', ''), purpose)
    else:
        return False

    if valid and purpose == 'disable':
        remove_factor(user, device)
    elif valid and purpose in ('enable-passwordless', 'disable-passwordless'):
        device.passwordless = purpose == 'enable-passwordless'
        device.save(update_fields=['passwordless'])
    return valid


@transaction.atomic
def regenerate_recovery_codes(request, user, data):
    if verify(request, user, data, purpose='recovery-codes'):
        return recovery_codes.replace_codes(SecondFactor.objects.get(user=user))
    return None


def remove_factor(user, device):
    deleted, _ = SecondFactor.objects.filter(pk=device.pk, user=user).delete()
    if deleted:
        notify_account(
            user,
            'Two-factor authentication was disabled',
            'Two-factor authentication was disabled for your Pycrocosm account. '
            'You can re-enable it from your account settings. If this was unexpected, '
            'contact your site administrator.',
        )
    return bool(deleted)
